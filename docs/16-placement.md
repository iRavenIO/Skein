# 16 · Placement and data across backends

The person who writes a feature or a step knows steps and features. They do not know, and must not need to know, whether a line runs in a subprocess, a container, an Argo pod or a Temporal worker, in which cluster, or how its files get there.

This document is the contract that makes that true. It has four parts: **tags** say what a line needs, **executor instances** say what each place offers, the **run store** carries the data, and the **engine** carries the control.

```mermaid
flowchart LR
    subgraph AUTHOR["What an author writes"]
        S["Step: needs gpu"]
        F["Feature line: @needs:network:internal"]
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
```

## 1. Tags

A tag is a word that states a need: `container`, `isolated`, `gpu`, `size:large`, `network:internal`. Tags are the **only** infrastructure vocabulary in steps and features.

- A tag has no built-in meaning. Its meaning is whatever the executor instances that offer it do with it.
- Steps and features never contain numbers for CPU, memory or GPUs, never an image name, a queue, a namespace or a cluster. Those belong to the executor instances.
- A project can invent tags. Recommended names for common needs: `container` (not in the engine's own environment), `isolated` (nothing shared with other steps), `gpu`, `size:small|medium|large`, `network:<zone>`.

### Where a line's tags come from

The effective tags of a line are the union of:

| Source | Written by | Example |
|---|---|---|
| project defaults | platform owner, in `skein.toml` | `[needs] default = ["container"]` |
| the step's `needs` | step author | `@then("train …", needs=["gpu"])` |
| `@needs:` above the feature, the scenario and the line | feature author | `@needs:network:internal` |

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

An **executor type** is code: `local`, `inline`, later `docker`, `temporal`, `argo`, `airflow`. An **executor instance** is a named, configured use of a type. A project can have many instances of one type.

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
3. The settings a job runs with are: the instance's `options`, then the settings of each of the line's tags in `[executors.<name>.tags.<tag>]`. Two tags that set the same key to different values are a plan problem.
4. What a setting means is the executor type's business. `cpu` becomes a resource request on Kubernetes and `--cpus` on Docker.
5. **An instance may offer a tag without enforcing anything.** A laptop that is on the VPN can offer `network:internal`; the `local` type ignores sizes. Offering a tag is a promise by the platform owner. `skein plan` marks such tags as "accepted, not enforced".
6. `skein plan` prints the placement of every line: instance, tags, settings. This is how an author sees where things go without reading the configuration.

### Resources

CPU, memory and GPU counts are settings of tags, per instance. That answers "what does `size:large` mean locally?": whatever the instance says. On `argo_internal` it is 4 CPUs and 16 GiB; on a `local` instance that offers it, it is a promise that the machine is big enough; on an instance that does not offer it, the line cannot go there.

## 3. The run store

Jobs that run in different places must still read each other's files. They do so through one **run store**: the place that holds everything under `.runs/<run-id>/`.

```toml
[store]
url = "file://.runs"                 # V1: a directory
# later: url = "s3://skein-runs/pet-shop"
```

A job states its data dependencies completely:

| A job reads | A job writes |
|---|---|
| its `job.json` | its `result.json` |
| the files listed in `job.inputs` (every `File` parameter, a watcher's context snapshot, the state of the drivers it uses) | everything under its `workdir` (file outputs, `step.log`), and the state of its drivers |

A `Rows`, `Slice` or `Chunk` parameter adds its index and any source in the run store to `job.inputs`; a source given as a URI is read by the worker itself ([19](19-large-sources.md)).

Nothing else. This is possible because steps get all data through parameters ([05](05-steps.md#what-ctx-offers)): the planner knows every file a line reads.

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
| `"mounted"` | The project directory is visible to the worker (V1; local, Docker bind mount). |
| `"image"` | The image named in `options` already contains the project. |
| `"snapshot"` | The engine uploads an archive of the project to the run store when the run starts; the worker downloads it. |

In every case the job's `step_hash` makes the worker refuse to run a step that differs from the planned one.

## 4. Watchers, hooks and events

Lifecycle events are produced by **whoever drives the run** (the Skein engine in V1), not by the place where a step runs. So they work the same on every backend:

- A watcher is a job like any other. It is placed by its own tags (a `Watch` line can have `@needs`; otherwise it goes to the first instance, next to the engine) and reads its context snapshot from the run store.
- A gate runs before the step's first job is started, wherever that step will run.
- Hooks (`on_failure`, `cleanup`) are jobs of their line and run on the line's instance.

A watcher observes the **run** (events, context, metrics). It does not observe a **process** (live CPU of a pod, a container's stdout as it happens). That kind of observation is the platform's own tooling, such as a sidecar or the cluster's monitoring, and is configured on the executor instance, not in a feature.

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
| Their own data channel | — | payloads: 2 MB each | parameters: the Workflow object must stay under 1 MB; artifacts through an S3-compatible repository | XCom: small values only; larger through an object-storage backend |
| Skein uses that channel for | — | the job id and store URL | the job id and store URL | the job id and store URL |
| Their own retries | — | switched off (the engine retries) | switched off | switched off |
| Reach across clusters | one host per instance | native: workers anywhere poll the task queue | one cluster per instance; a single Workflow does not span clusters | per deployment |
| Events for watchers | from the engine | from the engine | from the engine | from the engine |

Two consequences worth stating:

- **Temporal is the backend whose model is closest to ours.** Routing by task queue is routing by tags, and its workers need no inbound connection, which makes moving steps between clusters ordinary.
- **Argo and Airflow drive whole graphs by design.** As per-job executors they work but show a run as many small workflows. To see one run as one Argo Workflow or one Airflow DAG, a later phase compiles a `Plan` (or a part of it that is placed on one instance) into the backend's own format. The graph of a feature is fixed and every loop has a cap, so this is possible; a gate becomes a task before the step, an after-step watcher becomes a hook on the task. Even then, data still moves through the run store.

## 7. What V1 builds of this

| Part | V1 | Later |
|---|---|---|
| Tags: defaults, step `needs`, `@needs`, the `[steps.<name>]` table | yes | — |
| Executor instances with `type`, `offers`, per-tag settings, `order` | yes, for types `local` and `inline` | `docker`, `temporal`, `argo`, `airflow` |
| Placement in `skein plan` | yes | — |
| `job.inputs` and the `RunStore` interface | yes | — |
| `RunStore.clone(path, to)`: a copy-on-write snapshot of a byte source, or `None` | yes: `FICLONE` on Linux, `clonefile` on macOS ([19](19-large-sources.md#the-rules)) | object stores pin a version id or ETag |
| Stores | `file://`, access `direct` | object stores, access `sync` |
| Project code | `mounted` | `image`, `snapshot` |
| Compiling a plan to a backend's format | no | phases 4 and 5 |

The interfaces are complete in V1 so that adding a backend later means adding an executor type and a store, and changes no feature, no step and no part of the engine.

## Sources

- Temporal: [payload size limits](https://docs.temporal.io/troubleshooting/blob-size-limit-error), [routing specialized workloads with task queues](https://docs.temporal.io/guides/route-specialized-workloads), [standalone activities](https://docs.temporal.io/standalone-activity) (public preview at the time of writing).
- Argo Workflows: [workflow size limit and offloading](https://argo-workflows.readthedocs.io/en/latest/offloading-large-workflows/), [artifact repository](https://argo-workflows.readthedocs.io/en/latest/configure-artifact-repository/), [lifecycle hooks](https://argo-workflows.readthedocs.io/en/latest/lifecyclehook/), [multi-cluster discussion](https://github.com/argoproj/argo-workflows/issues/3523).
- Airflow: [XComs and the object storage backend](https://airflow.apache.org/docs/stable/core-concepts/xcoms.html).
