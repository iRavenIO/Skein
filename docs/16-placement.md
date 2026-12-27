# 16 · Placement and data across backends

The person who writes a flow or a step knows steps and flows. They do not know, and must not need to know, whether a line runs in a subprocess, a container, an Argo pod or a Temporal worker, in which cluster, or how its files get there.

This document is the contract that makes that true. It has four parts: **tags** say what a line needs, **executor instances** say what each place offers, the **run store** carries the data, and the **engine** carries the control.

```mermaid
flowchart LR
    subgraph AUTHOR["What an author writes"]
        S["Step: needs gpu"]
        F["Flow line: REQUIRES [network:internal]"]
    end
    subgraph PLATFORM["What the platform owner configures"]
        D["Project defaults: container"]
        E1["Executor instance: laptop<br/>type local"]
        E2["Executor instance: argo_internal<br/>type argo · offers container, network:internal"]
        E3["Executor instance: argo_gpu<br/>type argo · offers container, gpu"]
        ST["Run store<br/>one place every instance can reach"]
    end
    S --> T["Effective tags of a line"]
    F --> T
    D --> T
    T --> P{"Planner: first instance<br/>that offers all tags"}
    P --> E1
    P --> E2
    P --> E3
    E1 --- ST
    E2 --- ST
    E3 --- ST
    class P main
    classDef main fill:#FF8A5C,stroke:#C4481A,color:#0C2029,stroke-width:2px
```

## 1. Tags

A tag is a word that states a need: `container`, `isolated`, `gpu`, `size:large`, `network:internal`. Tags are the **only** infrastructure vocabulary in steps and flows.

- A tag has no built-in meaning. Its meaning is whatever the executor instances that offer it do with it.
- Steps and flows never contain numbers for CPU, memory or GPUs, never an image name, a queue, a namespace or a cluster. Those belong to the executor instances.
- A project can invent tags. Recommended names for common needs: `container` (not in the engine's own environment), `isolated` (nothing shared with other steps), `gpu`, `size:small|medium|large`, `network:<zone>`.

### Where a line's tags come from

The effective tags of a line are the union of:

| Source | Written by | Example |
|---|---|---|
| project defaults | platform owner, in `skein.toml` | `[needs] default = ["container"]` |
| the step's `needs` | step author | `@then("train …", needs=["gpu"])` |
| `REQUIRES` under the flow, under the title of a scenario, and under a line | flow author | `REQUIRES a card [gpu] AND the internal network [network:internal]` |

```skein
FLOW: Train the classifier
  REQUIRES the internal network [network:internal]

  SCENARIO: Train
    REQUIRES a graphics card [gpu]
    THEN train on {input.set}
      REQUIRES much memory [size:large]
```

The line has the tags `network:internal`, `gpu` and `size:large`, plus those of the project and the step. A tag that no executor instance offers is `P022`, on the `REQUIRES` line that names it.

A project can change what a packaged step needs without touching its code:

```toml
[steps.classify]              # by step name
needs = ["gpu"]               # replaces the needs the step declared
default_needs = false         # this step does not take the project defaults
timeout = "10m"
retry = { attempts = 5, delay = "5s" }
```

To change what a step **does** (its code, a hook), subclass it in the project's `steps/` folder ([05](05-steps.md#overriding-a-package-step)). The table is for placement and limits; the subclass is for behaviour.

## 2. Executor instances

An **executor type** is code: `local`, `inline`, those of a package such as `docker` and `kubernetes`, later `temporal`, `argo`, `airflow`. An **executor instance** is a named, configured use of a type. A project can have many instances of one type.

```toml
[executors]
order = ["laptop", "argo_internal", "argo_gpu"]

[executors.laptop]
type = "local"
offers = []                                   # only lines with no tags

[executors.argo_internal]
type = "argo"
offers = ["container", "isolated", "size:large", "network:internal"]
store = "sync"
options = { context = "prod-eu", namespace = "skein", image = "registry.example.com/pet-shop:1.4" }

[executors.argo_internal.tags."size:large"]
cpu = "4"
memory = "16Gi"

[executors.argo_gpu]
type = "argo"
offers = ["container", "gpu"]
store = "sync"
options = { context = "gpu-us", namespace = "skein", image = "registry.example.com/pet-shop-cuda:1.4" }

[executors.argo_gpu.tags.gpu]
node_selector = { "accelerator" = "a100" }
limits = { "nvidia.com/gpu" = 1 }
```

Rules:

1. A line goes to the **first instance in `order` whose `offers` contain all of the line's effective tags**. If none does, that is a plan problem that names the tags no instance offers.
2. All jobs of a line (attempts, `begin`, `check`, hooks) run on that instance.
3. The settings a job runs with are: the instance's `options`, then the settings of each of the line's tags in `[executors.<name>.tags.<tag>]`. Two tags that set the same key to different values are a plan problem. Each job has the result in `job.options["settings"]`; it holds no secret.
4. What a setting means is the executor type's business. `cpu` becomes a resource request on Kubernetes and `--cpus` on Docker.
5. **An instance may offer a tag without enforcing anything.** A laptop that is on the VPN can offer `network:internal`; the `local` type ignores sizes. Offering a tag is a promise by the platform owner. `skein plan` marks such tags as "accepted, not enforced".
6. `skein plan` prints the placement of every line: instance, tags, settings. Each tag stands with where it comes from: `gpu (step, scenario)`. The words are `project`, `step`, `flow`, `scenario` and `line`. This is how an author sees where things go without reading the configuration.

### Secrets of an instance

A job names the environment variables that hold its secrets. The executor puts their values into the environment of the worker, by the means of its platform; Skein reads no secret manager. Where the values come from is written per instance:

```toml
[executors.cluster.secrets]
OPENAI_API_KEY = "openai/api-key"    # the variable, and where its value comes from
```

The text on the right is for the type of the executor: `kubernetes` reads it as the name of a Secret and a key. A name that is not in the table comes from the environment of the engine, if the type can pass that on. The `local` type takes the values from the environment of the engine and does not read the table.

`skein config` ends with one line for each instance and each secret of the project: `executors.<instance>.secrets.<NAME>`, and as the source the table or the environment of the engine. It never prints a value, nor the text on the right.

An optional secret setting of a driver ([17](17-settings-and-services.md)) that the engine does not have is asked for where the table names it: then the worker reads it there. The table is what says so; without it the setting keeps its default. All lines of the run that use the binding must be on instances whose tables have the name, because the settings of a binding are the same for the whole run.

Before a run starts, and in `skein plan` and `skein check`, the planner asks each instance which of the secrets of its lines are not defined there: those of the steps, of the drivers and of the project settings. It also asks for those of the run store when the workers open it.

| Code | Meaning |
|---|---|
| `P048` | a secret is not defined there. The problem names the instance, the line and the variable |
| `P049` | the instance cannot say it, for example because its platform does not answer |

The engine does not need such a secret itself: a run starts without it. A variable that is no secret must be set beside the engine, which passes its value on. For `local` and `inline` a missing secret keeps the codes `P017` and `C003`, because the engine sees it itself. An instance without lines is not asked.

### Resources

CPU, memory and GPU counts are settings of tags, per instance. That answers "what does `size:large` mean locally?": whatever the instance says. On `argo_internal` it is 4 CPUs and 16 GiB; on a `local` instance that offers it, it is a promise that the machine is big enough; on an instance that does not offer it, the line cannot go there.

## 3. The run store

Jobs that run in different places must still read each other's files. They do so through one **run store**: the place that holds everything under `.runs/<run-id>/`.

```toml
[store]
url = "file://.runs"                 # a folder: the default
# url = "s3://<your-bucket>/pet-shop"   # any scheme that an installed package offers (18)
# cache = ".runs"                    # the local folder of a store that is no folder
# binding = "storage"                # the driver binding whose settings the store gets
```

A store that is no folder has two sides. The engine keeps a local folder, `<cache>/<run id>/`, that looks as it does with `file://`, and `skein show`, `skein export` and every other command read it. Each file that the engine writes goes to the local folder and then to the store, and the engine goes on only after both. A file that is only in the store is fetched when it is first needed. A write of the journal that fails stops the engine with exit status 4; another file that cannot be written fails the line that needs it, or stops the engine when no line is at work. A store that cannot be opened is problem `C009`, before the run starts. The first request to the store takes the lock of the run, so a wrong bucket, key or address shows there: the command prints the store's reason, with the secrets of the store masked, and ends with exit status 4 before the first line.

**Reading runs.** `skein runs`, `show`, `export`, `rerun`, `last` and `run://` inputs see every run in the store, whichever computer ran it. What a command reads comes to the local folder: `show` brings the state, the journal and the records of the steps, and `export` also the files that it copies. A run that is newer in the store replaces the older copy here. When the store does not answer, a list of runs is refused with exit status 2, because it would lack some, and `show` still reads a run that is here.

The journal goes to the store in segments ([09](09-data-and-context.md#the-journal-in-a-remote-store)).

The keys in the store are the paths of the run folder with the run id in front: `<run id>/run.json`, `<run id>/steps/0001-fetch/attempt-1/result.json`. The records of `ONCE` are under `once/`, beside the runs. The result cache, the slots of `max_concurrent` and the run log are not part of a run folder and stay on the machine.

A job states its data dependencies completely:

| A job reads | A job writes |
|---|---|
| its `job.json` | its `result.json` |
| the files listed in `job.inputs` (every `File` parameter, a watcher's context snapshot, the state of the drivers it uses) | everything under its `workdir` (file outputs, `step.log`), and the state of its drivers |

A `Rows`, `Slice` or `Chunk` parameter adds its index and any source in the run store to `job.inputs`; a source given as a URI is read by the worker itself ([19](19-large-sources.md)).

Nothing else. This is possible because steps get all data through parameters ([05](05-steps.md#what-ctx-offers)): the planner knows every file a line reads.

`job.json` also has a W3C `traceparent` (`00-<trace id>-<span id>-01`): one trace per run, which `run.json` has as `trace_id`, and one span per branch of the run and one per execution of a line. `parent_span_id` in `job.json` is the span of the branch ([03](03-execution.md#branches)), so branches that ran at the same time stand side by side in a trace. The call records of every worker, on any machine, hang under that span ([08](08-drivers.md#call-records)); a driver may send it to a service that keeps traces.

Each executor instance says how its workers reach the store:

| `store =` | Meaning | Typical for |
|---|---|---|
| `"direct"` | The worker sees the store as a directory (the same disk, a bind mount, a shared volume). Nothing is copied. | `local`, Docker on the same host, pods with a shared volume |
| `"sync"` | The worker downloads `job.json` and `job.inputs` before the step and uploads its outputs after it. The store must be an object store that the worker can reach. | another cluster, Temporal workers, anything without a shared disk |

```mermaid
sequenceDiagram
    participant Engine
    participant Store as Run store
    participant A as Worker on argo_internal
    participant G as Worker on argo_gpu

    Engine->>Store: write job 7 (inputs: none)
    Engine->>A: start job 7 (job id, store url)
    A->>Store: read job.json
    A->>Store: write result.json, files/data.parquet
    A-->>Engine: finished
    Engine->>Store: read result.json, commit
    Engine->>Store: write job 8 (inputs: files/data.parquet)
    Engine->>G: start job 8 (job id, store url)
    G->>Store: read job.json, download data.parquet
    G->>Store: write result.json, files/model.bin
    G-->>Engine: finished
    Engine->>Store: read result.json, commit
```

### Control carries references, never data

A backend is asked to do one thing: start the worker with a job id and the store's address, and report when it ends. Step parameters, outputs and files never travel through the backend's own data channels (Temporal payloads, Argo parameters and artifacts, Airflow XComs).

This is deliberate. Those channels are small and all different (see section 6), and each backend's own advice for large data is the same: put it in object storage and pass a reference. Skein always does that, so a step's inputs and outputs look identical on every backend.

### Project code

A worker must be able to import the project's steps. Each instance says how the code gets there:

| `project =` | Meaning |
|---|---|
| `"mounted"` | The project directory is visible to the worker (`local`, a bind mount of Docker). |
| `"image"` | The image named in `options` already contains the project, in the folder that its variable `SKEIN_PROJECT_ROOT` names. |
| `"snapshot"` | An archive of the project goes to the run store when the run starts; the worker unpacks it into its temporary folder and works there. |

Not every pair of `store` and `project` can work. These are problems of the configuration (`C002`):

| Written | Why it cannot work |
|---|---|
| `store = "sync"` with a `file://` store | the worker has no folder to copy from |
| `project = "mounted"` with `store = "sync"` | a worker that does not share the store shares no project folder either |
| `project = "snapshot"` with `store = "direct"` | the archive is fetched from the store, which only `"sync"` does |

Without `project`, an instance has `"mounted"`, or `"snapshot"` when its store is `"sync"`.

**The archive.** When a line of the plan is placed on an instance with `project = "snapshot"`, a built-in job makes a tar of the project before the first line runs; the engine itself writes no data. The key is `snapshots/<SHA-256 of the tar>.tar`. Times and owners are not in it, so the same files give the same key, and an archive that the store has is not sent again. A resume makes it again. When it cannot be made, the run ends with exit status 4 before its first line.

The archive holds the files of the project folder without:

- what `.gitignore` leaves out, by the rules of git, also those of the folders above it in the same repository;
- the folders that runs write to: the runs folder and the run log;
- `.git`, `.runs`, virtual environments, `node_modules`, and the caches of Python and its tools;
- `.env`: it holds secrets, which a worker gets from its executor.

A link to a place in the project stays a link. A link to a file elsewhere becomes that file; one to a folder elsewhere is an error.

**Packages.** The archive has no packages: the image has them. `job.options["project"]` is `{"mode", "snapshot", "lock_hash"}`: the mode of the instance, the key of the archive or null, and the SHA-256 of `uv.lock` or null. An image that was built from a `uv.lock` has its SHA-256 in `SKEIN_LOCK_HASH`. A worker there refuses a job with another `lock_hash`, and its message names `skein image build`.

### Input files

A path that a run is given names a file of the engine's machine. For a line on an instance with `store = "sync"` the core puts that file into the store, and the worker finds it there. A line beside the engine reads the original.

- Before the first line, a built-in job sends every local file and folder whose path is known then: a literal, an input or a config value of a `file`, `files` or `folder` parameter, and the list file of a `PER` line there. `skein plan` lists them under `Inputs to stage`, with their sizes in bytes.
- A path that is known only later, such as one item of `PER [file] IN {input.files}`, is sent when the first job that reads it is made; so is a file that is read `IN CHUNKS OF`, unless the file system cloned it into the run for free ([19](19-large-sources.md#the-rules)). The engine starts no other job meanwhile.
- The key is `inputs/<SHA-256 of the content>`, in the root of the store, beside the runs. An object that is there is not sent again. A folder has its files under `inputs/<hash>/`, where the hash is that of the list of its files and their hashes; files and folders whose name starts with a dot are left out, as in [05](05-steps.md).
- The job gets `{"$file": "inputs/<hash>", "root": "store", "name": "a.csv"}`, and `inputs/<hash>` is in `job.inputs`. The worker writes the file under its own name, because the ending of a name says what a file holds. The file has a fixed time (the first second of 2000), so equal inputs give equal results. A folder has `$folder`.
- The run keeps what it sent in `staged.json`. Every such line, also after a resume, reads the bytes that were sent, whatever happens to the original.
- A file that changes while it is sent, or that the store refuses, ends the run with exit status 4 before the first line, or fails the line that needs it later.

A URI is left as it is: the worker reads it itself. So is a path that does not exist on the engine's machine, because it may be in the image. A path that a step gets as text, not as a `file` parameter, is only text and is not sent.

**What stays in the store.** The core never deletes `inputs/` or `snapshots/`: several runs share an object, and a run that is paused may still need it. Give those two prefixes a lifecycle rule in the store, with more days than a run may be paused.

In every case the job's `step_hash` makes the worker refuse to run a step that differs from the planned one.

### The engine as a job

`skein run <flow> --on <instance>` runs the engine itself as one job on an executor instance. The computer that started it may go away: a run can wait for days without it.

1. The command plans the flow here, so every problem shows at once, and asks the instance for the secrets that the run needs there.
2. It makes the run id and writes `run.json` with status `submitted`, puts the project archive and every local input into the store, submits the job, prints the run id and ends with status 0. With `--wait`, alone, it follows the run, prints what the engine said and returns the exit status of the run. Ctrl-C ends only the following.
3. The worker of that job runs the engine for that run id, from the project that it got as any worker does. It plans again and refuses a project that gives another plan, such as that of an old image.

The job is a `StepJob` like any other, with the step `skein.builtin.engine:run`, the folder `engine/<n>` in the run and a limit of 30 days. An executor needs nothing new for it.

| A line | Runs |
|---|---|
| without tags | beside the engine, as a process of its worker. The executor in its jobs is `<instance>:engine` |
| with tags, on an instance with `store = "direct"` | beside the engine too: the instance is there where the engine is |
| with tags, on an instance with `store = "sync"` | on that instance, as always. The engine must reach its platform from where it runs |

**Needs.** The run store is no folder, the instance has `store = "sync"`, and the flow is in the project; anything else is problem `P051`. An executor or driver objects given in Python, and `settings` of `Skein(...)`, cannot go along.

**Environment.** The job gets the variables that the lines beside the engine declare, those that begin with `SKEIN_`, and by name the secrets of those lines. A secret setting that no line needs is not among them. `.env` stays here; what it gives is in the variables.

**One engine.** The engine takes the lock of the run ([09](09-data-and-context.md#the-journal-in-a-remote-store)). A second engine job for the same run ends at once and changes nothing.

**What stays behind.** The worker's folder goes with it: `skein show` reads the run from the store, on any computer with the project, and the run log is `engine/<n>/run.jsonl` in the run. The result cache of such an engine is empty at every start. A run whose job ends before its engine began, such as one that the platform could not start, stays `submitted` unless somebody follows it.

**Changed steps.** Resume, here or on another machine, is refused (`R003`) when the values or outputs of a step have changed since the run started ([03](03-execution.md#7-resume)).

**Another folder.** `run.json` has under `origin` the folder of the project where the run started, the path of the flow in it, and what the patterns of `files` parameters stood for. Every run has it, so a copy of the project, or a checkout at another path, uses those names, and the plan has the same hash there. A run that 0.10 or older began in a folder store has no `origin` and goes on only at its own path.

### Resume on another machine

A run in a remote store can go on from any computer that has the project and may read the store.

1. `skein resume <run>` with no journal of the run here brings `run.json`, `plan.json`, the context and the records of the steps, and makes the journal again from its parts. Files that a step made come when something reads them.
2. Then the rules of [03 §7](03-execution.md#7-resume) hold as they are. A result that is only in the store is found there, and every executor is asked for its job by the job id, so a job that still runs is waited for and not started again.
3. The plan must have the hash of the run. The folder of the project may be another: the run knows the names of the first (`origin`).
4. An input that went into the store is read from there when it is not on this computer. The check at the end cannot compare it with an original, and says so in the summary; it is no change. A file of the project is compared with the one in this copy.

`skein resume <run> --on <instance>` does the same with an engine that is a job there. `--wait` alone follows it, as with `run`.

A computer whose own journal is older than that in the store is refused (`R006`): its engine may have done something that the store does not know. `skein show <run>` brings the newer state here, and then `resume` works.

A `local` job of the first computer is not found on another one. It counts as interrupted there: a safe step runs again, any other one needs `--rerun-interrupted`.

## 4. Watchers, hooks and events

Lifecycle events are produced by **whoever drives the run** (the Skein engine in V1), not by the place where a step runs. So they work the same on every backend:

- A watcher is a job like any other. It is placed by its own tags (a `Watch` line can have `REQUIRES`; otherwise it goes to the first instance, next to the engine) and reads its context snapshot from the run store.
- A gate runs before the step's first job is started, wherever that step will run.
- Hooks (`on_failure`, `cleanup`) are jobs of their line and run on the line's instance.

A watcher observes the **run** (events, context, metrics). It does not observe a **process** (live CPU of a pod, a container's stdout as it happens). That kind of observation is the platform's own tooling, such as a sidecar or the cluster's monitoring, and is configured on the executor instance, not in a flow.

## 5. Common shapes

**Everything on one machine.** One `local` instance. This is V1.

**The whole workflow in one container.** Start the container and run `skein run` inside it: the engine and a `local` instance live in the container, and every step is a subprocess there. No design is needed for this; it is packaging.

**One container for most steps, a separate one for a few.** Add a `docker` instance that offers `isolated` or `gpu`. Lines with those tags get their own container; everything else stays a subprocess next to the engine. Both see the same run store (`direct`, through a bind mount). Ten such lines are ten containers, each with exactly its inputs.

**Two clusters, one with GPUs.** Two instances with different `options.context` and different `offers`. The store is an object store both clusters reach (`sync`). Only lines tagged `gpu` go to the GPU cluster. The engine needs to reach both clusters' APIs, or, with Temporal, neither: workers in each cluster poll their own task queue.

**Different backends in one run.** A line on Argo followed by a line on Temporal is two jobs on two instances. Each backend sees only its own job. The store connects them.

## 6. How this maps to each backend

Facts about the backends were checked against their documentation in December 2026; see Sources.

| | Docker | Temporal | Argo Workflows | Airflow |
|---|---|---|---|---|
| An instance is | a Docker host | a namespace and a task queue per tag set | a cluster and namespace | a deployment and a queue or pool |
| One job is | one container | one activity, started directly by the engine as a standalone activity | one single-pod Workflow | one task run |
| Tags become | `--cpus`, `--memory`, `--gpus`, `--network` | the task queue the activity is sent to; workers with the right hardware poll it | resource requests, node selectors, tolerations | queue, pool, executor config |
| Their own data channel | none | payloads: 2 MB each | parameters: the Workflow object must stay under 1 MB; artifacts through an S3-compatible repository | XCom: small values only; larger through an object-storage backend |
| Skein uses that channel for | none | the job id and store URL | the job id and store URL | the job id and store URL |
| Their own retries | none | switched off (the engine retries) | switched off | switched off |
| Reach across clusters | one host per instance | native: workers anywhere poll the task queue | one cluster per instance; a single Workflow does not span clusters | per deployment |
| Events for watchers | from the engine | from the engine | from the engine | from the engine |

Two consequences worth stating:

- **Temporal is the backend whose model is closest to ours.** Routing by task queue is routing by tags, and its workers need no inbound connection, which makes moving steps between clusters ordinary.
- **Argo and Airflow drive whole graphs by design.** As per-job executors they work but show a run as many small workflows. To see one run as one Argo Workflow or one Airflow DAG, a later phase compiles a `Plan` (or a part of it that is placed on one instance) into the backend's own format. The graph of a flow is fixed and every loop has a cap, so this is possible; a gate becomes a task before the step, an after-step watcher becomes a hook on the task. Even then, data still moves through the run store.

## 7. What is built

| Part | In the core | Elsewhere or later |
|---|---|---|
| Tags: defaults, step `needs`, `REQUIRES`, the `[steps.<name>]` table | yes | |
| Executor instances with `type`, `offers`, per-tag settings, `order` | yes, with the types `local`, `inline` and, for tests, `remote-test` | `docker` and `kubernetes` are packages of the platform; `temporal`, `argo`, `airflow` later |
| Placement in `skein plan` | yes | |
| `job.inputs` and the `RunStore` interface | yes | |
| `RunStore.clone(path, to)`: a copy-on-write snapshot of a byte source, or `None` | yes: `FICLONE` on Linux, `clonefile` on macOS ([19](19-large-sources.md#the-rules)) | object stores pin a version id or ETag |
| Stores | `file://`, the interface for others, and `memory://` for tests | `s3://` is a package of the platform |
| Access `direct` and `sync` | yes | |
| Project code: `mounted`, `image`, `snapshot` | yes | `skein image build`, a package of the platform, builds the image |
| Secrets per instance, asked for before a run | yes | where they come from is up to each type |
| Contract suites: `store_contract`, `executor_contract` | yes ([18](18-interface-and-packages.md#store-packages), [07](07-executors.md#executor-packages)) | |
| Copying local input files into the store | yes | reading only a part of a large object |
| The engine as a job | yes: `skein run --on` | |
| Compiling a plan to a backend's format | no | phases 4 and 5 |

A new backend is an executor type and a store. It changes no flow, no step and no part of the engine.

## Sources

- Temporal: [payload size limits](https://docs.temporal.io/troubleshooting/blob-size-limit-error), [routing specialized workloads with task queues](https://docs.temporal.io/guides/route-specialized-workloads), [standalone activities](https://docs.temporal.io/standalone-activity) (public preview at the time of writing).
- Argo Workflows: [workflow size limit and offloading](https://argo-workflows.readthedocs.io/en/latest/offloading-large-workflows/), [artifact repository](https://argo-workflows.readthedocs.io/en/latest/configure-artifact-repository/), [lifecycle hooks](https://argo-workflows.readthedocs.io/en/latest/lifecyclehook/), [multi-cluster discussion](https://github.com/argoproj/argo-workflows/issues/3523).
- Airflow: [XComs and the object storage backend](https://airflow.apache.org/docs/stable/core-concepts/xcoms.html).
