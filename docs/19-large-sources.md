# 19 · Large sources: outlines over rows and over bytes

Skein is built for AI pipelines. By default it assumes **large files** (gigabytes; a single model message can be megabytes), **very many files**, and work that states the **resources** it needs (tags and executor instances, [16](16-placement.md)). This document covers the first two.

## The problem

An outline (`SCENARIO OUTLINE`, ending with `PER [x] IN {ref}`) over a list keeps the whole list in the engine, pushes one frame per item, and collects every `RETURN` value in `results`. That fits a list of checks. It does not fit a 20 GB CSV or a 4 GB video:

- the list would be a step output, capped at `max_output_bytes` (1 MiB);
- every pass is at least one job, so a pass per row is a job per row;
- `results` grows with the source, in memory, in the context and in the journal.

## Two kinds of large source

| | **Rows**: a file that is a list | **Bytes**: any other file |
|---|---|---|
| Formats | CSV, TSV, JSONL, JSON (a top-level array, or an array at a path), YAML (a top-level list), text (one item per line) | anything: video, audio, images, archives, binaries, PDFs, files that do not parse |
| Unit of a pass | a **slice** of rows | a **chunk** of bytes |
| Size of a pass | `IN BATCHES OF 500` (rows; one row by default) | `IN CHUNKS OF 64 MB` (bytes; required) |
| Prepared by | a job of the built-in step `IndexRows`, sent by the `RUN` line when the source is a list file (a path or a `File`): one read of the file, which writes a snapshot and an offsets file; or a step that returns a `Rows` value | nothing: the engine reads the file's size (`stat`) |
| Protection against changes | the run reads its own **snapshot** (rule 5) | a free clone where the storage has one; otherwise size and modification time are checked on every read (rule 5) |
| A pass reads | rows `start` to `stop − 1`, by seeking to the offset of `start` | bytes `start` to `stop − 1`, by seeking |
| Value of the loop variable | a `Slice`; with one row per pass `{x}` and `{x.field}` are that row, read by the worker | `Chunk` |

Byte chunks split a file at fixed offsets, so a chunk of a video is not a playable video. Bytes suit work on raw data (hashing, uploading, scanning, copying, sending ranges). Work that needs meaningful pieces (video by keyframe, PDF by page, audio by silence) uses a step that splits the file and writes a **list** of the pieces (paths, times, pages) to a file; then an outline runs over the rows of that list.

```mermaid
flowchart LR
    subgraph List["A file that is a list"]
        C["tickets.csv"] --> I["IndexRows job<br/>one read,<br/>snapshot + offsets"]
        I -- "Rows" --> E1["PER [part] IN {input.tickets}<br/>IN BATCHES OF 500"]
        E1 -- "Slice [0,500)" --> P1["pass: a step reads its slice"]
        E1 -- "Slice [500,1000)" --> P2["pass"]
    end
    subgraph Bin["Any other file"]
        V["talk.mp4 (a File)"] --> E2["PER [piece] IN {input.video}<br/>IN CHUNKS OF 64 MB"]
        E2 -- "Chunk [0, 64 MB)" --> Q1["pass: a step reads its chunk"]
        E2 -- "Chunk [64 MB, 128 MB)" --> Q2["pass"]
    end
    class I part
    classDef part stroke:#137D75,stroke-width:2px
```

## The rules

1. **An outline runs over any source.** No new kind. The source of `PER [x] IN {ref}` is a list, a `Rows` value, a list file (a path or a `File` with the extension `.csv`, `.tsv`, `.jsonl`, `.json`, `.yaml`, `.yml` or `.txt`), or any file with `IN CHUNKS OF`. The file may be outside the project: Skein reads it and never writes there ([09](09-data-and-context.md#file-values)).
2. **The size of a pass is visible.** Over rows, `IN BATCHES OF <n>` is optional and one row is the default; over bytes, `IN CHUNKS OF <size>` is required (`S039` for a known path that is no list file and has none). Over a list neither is allowed (`S038`).
3. **The engine never reads or writes data.** It does arithmetic on `count` (rows) or on the file's size (bytes). Every file a flow can read is made by a job: the index of a list file by an `IndexRows` job, `rejected.jsonl` by a `WriteRejected` job ([04](04-flow-language.md#outlines)); a row is read by the worker of the step that gets it (`skein.rows.read`), never by the engine. A driver runs in the worker, not in the engine.
4. **No live handle crosses a boundary.** A `Slice` or `Chunk` is a small value (a reference and two numbers) that any worker on any executor can use, so the engine process need not exist when the pass runs.
5. **A source does not change under a run: the run reads its own snapshot.** Skein takes no operating-system lock: an advisory lock does not reach across containers and clusters, and the writer may not honour it. A snapshot is a copy that only the run can see, in the run store next to the step that made it. It is made the cheapest way the storage allows:

   | Storage | How the snapshot is made | Cost |
   |---|---|---|
   | Linux on Btrfs or XFS, macOS on APFS | a **copy-on-write clone** (`FICLONE` on Linux, `clonefile` on macOS): the copy shares the blocks until either side is written | instant, no extra space |
   | any other local file system, list file | a full copy, written during the index read | one extra write (indexing reads the file anyway) |
   | any other local file system, byte source | **no copy**: size and modification time are recorded and checked on every read; a change fails the pass without retry | nothing |
   | S3 | the object's **version id** is pinned and every read asks for that version (with versioning on); otherwise its ETag is pinned and every read uses `If-Match`, so a change fails the pass | nothing |

   A list is snapshotted by its index job (rows), a byte source when the `RUN` line starts (the engine asks the run store to clone it, which succeeds only where a clone is free). `Rows.source` and `Chunk.source` point to the snapshot when there is one. The original may then change or disappear; resume reads the same snapshot. The `files` driver setting `snapshot: false` turns snapshots off for lists (then the check of the last two rows applies).
6. **A stored record is one line.** The snapshot of a CSV, TSV, JSON or YAML file is written as JSONL, one record per line, so a record never splits. A quoted CSV or TSV field may hold line breaks. A file that is not valid CSV, such as one with an open quote, fails the index job, which names the line where the record starts.
7. **A pass returns something small.** `results` of every outline is capped at `max_output_bytes` in total; over the cap the line fails with reason `error` and a hint. A pass over rows or bytes writes what it produces into `ctx.workdir` and returns a `File`.
8. **Large values are files.** Any value that can be large (a data file, a document, a prompt or a model answer over 64 KiB) travels as a `File`, never as text in the context.
9. **Data files are `file` parameters.** A step parameter that names a data file has type `file` (or `files`), so the planner checks it and lists it in `job.inputs`, which is how a remote worker gets it. A step does not write into the project; it writes into `ctx.workdir`.

## Values

Frozen dataclasses in `skein.sdk`, exported from `skein`, stored in the context as JSON objects with a `"$type"` key (as `File` is stored as its path).

```python
@dataclass(frozen=True)
class Rows:
    source: str        # the data: the snapshot in the run store (or the original, with snapshot off); later a URI
    index: File        # offsets file in the run store: little-endian uint64, one per row, then the end offset
    count: int
    format: str        # jsonl or text (CSV, TSV, JSON and YAML become jsonl; csv or tsv in a run made before 0.4.0)
    size: int          # of `source`, in bytes
    mtime_ns: int
    sha256: str        # of the original, as read while indexing
    header: list[str]  # csv and tsv: the column names; otherwise []
    snapshot: bool

@dataclass(frozen=True)
class Slice:           # rows [start, stop) of `rows`
    rows: Rows
    start: int
    stop: int

@dataclass(frozen=True)
class Chunk:           # bytes [start, stop) of `source`
    source: str
    start: int
    stop: int
    size: int          # of the whole file, when the RUN line started
    mtime_ns: int
    snapshot: bool     # source is a clone in the run store
```

| | `Rows` | `Slice` | `Chunk` |
|---|---|---|---|
| Step output type | yes | no | no |
| Parameter type | `{r:rows}` | `{s:slice}` | `{c:chunk}` |
| Made by | an `IndexRows` job, or a step (the `files` driver's `index`) | a `PER` over rows | a `PER` over a file with `IN CHUNKS OF` |
| `job.inputs` | `index`, and `source` when it is a path | the same, from its `rows` | `source` when it is a path |
| Fields in references | `{ref.rows.count}` and the others | `{x}` only (`D014` for a field) | `{x}` only (`D014` for a field) |

## Outlines over large sources

```skein
FLOW: Triage a large ticket file

  SCENARIO: Main
    THEN index the rows of data/tickets.csv
    RUN the triage of each part [Triage part]
      AS [triage_part]
    THEN join the files {triage_part.results} into triaged.jsonl

  SCENARIO OUTLINE: Triage part
    THEN classify each row of {part} by text as one of bug, billing, question
    RETURN {classify_slice.output}

    PER [part] IN {index_rows.rows}
      IN BATCHES OF 500
      STOP ON FAILURE
```

```skein
FLOW: Checksum a video

  SCENARIO: Main
    RUN the hash of each piece [Hash piece]
      AS [hash_piece]
    THEN combine the hashes {hash_piece.results}

  SCENARIO OUTLINE: Hash piece
    THEN hash the chunk {piece}
    RETURN {hash_chunk.hash}

    PER [piece] IN {input.video}
      IN CHUNKS OF 64 MB
      STOP ON FAILURE
```

| | List | `Rows` | `File` |
|---|---|---|---|
| Items | the elements | `ceil(count / n)` slices `[0,n)`, `[n,2n)`, … | `ceil(size / s)` chunks of `s` bytes; the last is shorter |
| Held in the engine | the list | the `Rows` and `n` | the path, `size`, `mtime_ns` and `s` |
| `{x}` | the element | a `Slice` (with one row per pass: the row) | a `Chunk` |
| Sub-line | none (`S038`) | `IN BATCHES OF <n>`, `n ≥ 1`, 1 by default | `IN CHUNKS OF <size>`: `512 KB`, `64 MB`, `1 GB` (units `B`, `KB`, `MB`, `GB`, powers of 1024) |
| Empty source | no pass | no pass | no pass (size 0) |
| `results`, `failed`, `rejected`, `STOP ON FAILURE`, `SAMPLE`, `ON [failed]`, loop caps, metrics | the same | the same | the same |
| Cap on `results` | `max_output_bytes` | `max_output_bytes` | `max_output_bytes` |

The type of a source is known at plan time from step outputs, parameter types and given inputs. Where it is not (a `json` value, a returned value), the `RUN` line checks it at run time and fails with `error` on a wrong type or a sub-line that does not fit.

For a `File` source, when the line starts the engine asks the run store to clone the file (rule 5) and reads its size and modification time (`stat`, not a read). The run store gets one method for this: `clone(path, to) -> str | None`, which clones the file at `path` to `to` in the run store (the `RUN` line's step folder, `steps/<NNNN>-<ref>/snapshot/`) and returns the snapshot's path, or `None` when the storage cannot clone for free.

### Journal and resume

The first `call` record of a `RUN` line of an outline also records `source` (`list`, `rows` or `bytes`), `count` (items), and `batch`, or `chunk` with `size` and `mtime_ns` for bytes. Resume rebuilds the source from the context (the `rows` an index job committed under the line's key, or the value of the source) and these fields only. A changed byte source is found by the next read in a pass, not by resume.

## Reading list files in the core

`skein.rows` reads list files with the standard library and PyYAML: `index(path, out_dir, format="") -> dict` (one read; a copy, all but text files as JSONL, and the offsets file; the fields of `Rows`). `read(rows, start, stop) -> list` seeks to the offset of `start` and parses only those rows: rows of a CSV or TSV file as dicts keyed by the header, JSONL rows as JSON, text rows as strings. `csv_records(path, *, delimiter=",", encoding="utf-8")` yields the records of a CSV or TSV file as dicts, also when a field holds line breaks; `index` reads those files the same way. The `IndexRows` job uses `index`, and a worker uses `read` for `{x}` and `{x.field}`.

## The `files` driver

Three capabilities and one setting are added to the `files` driver (an addition to the contract). Full specification: [skein-drivers, files](https://github.com/iRavenIO/skein-drivers/blob/main/docs/files.md).

| Capability | Flags | What it does |
|---|---|---|
| `index(path, out_dir, format="", at="item") -> dict` | `idempotent` | One read of the file: writes the snapshot (unless `snapshot: false`) and the offsets file into `out_dir`; returns the fields of `Rows`. Fails on a file that is not valid CSV or TSV ([rule 6](#the-rules)). |
| `slice(rows: dict, start: int, stop: int) -> Iterable[Any]` | `read_only` | Unless `source` is a snapshot, checks its size and modification time; seeks to the offset of `start`; yields rows `start` to `stop − 1`, parsed. |
| `read_range(chunk: dict) -> bytes` | `read_only` | Unless `source` is a snapshot, checks size and modification time; returns bytes `start` to `stop − 1`. |

| Setting | Default | Meaning |
|---|---|---|
| `snapshot` | `true` | `index` snapshots a list file into the run store (a clone where free, else a copy); `false` reads the original and checks it for changes |

## The steps

skein-steps adds `index_rows`, `join_files` and `hash_chunk` in `data`; `classify_slice` and `ask_file` in `ai`; `list_files` writes its list to a file and returns its `Rows`; and every data-file parameter becomes `file`. Full specification: [skein-steps, steps](https://github.com/iRavenIO/skein-steps/blob/main/docs/steps.md).

## Remote storage (S3)

A `file` parameter, or a part of a `files` parameter, may be a URI, such as `s3://bucket/key`. Core never reads the object. It asks the **source plugin** of the scheme two things for each URI, when the run starts and again when it ends ([09](09-data-and-context.md#inputs-stay-unchanged)):

- `exists(uri, settings) -> bool`: an object that is not there is `P037`, before any job;
- `fingerprint(uri, settings) -> str`: a text that changes with the content, such as the version id or the ETag. It is in the cache key, so a cached step runs again when the object changed.

The job has `{"$file": "s3://bucket/key", "root": "uri", "fingerprint": "…"}`. The step gets a `File` whose `path` is the URI as text and whose `is_remote` is true, and reads it through a driver. A step may also return `File("s3://…")` for an object it wrote.

A package registers a plugin in the entry point group `skein.sources`, with the scheme as its name; the plugin follows `skein.sdk.Source`:

```toml
[project.entry-points."skein.sources"]
s3 = "skein_drivers_s3:S3Source"
```

A scheme without a plugin is `P038`. A plugin that two packages register, or that does not load, is not used and gives one warning. The plugin gets the settings, secrets included, of the driver binding named like the scheme, or of the one that `skein.toml` names ([11](11-config-cli-api.md#skeintoml)). When that binding is replaced by a fake, the plugin is not asked.

`run://` is not such a scheme: Core reads it itself, and only as the value of a run input ([09](09-data-and-context.md#results-of-an-earlier-run)).

| Works | Not yet |
|---|---|
| `file` and `files` parameters that are URIs | `folder` parameters (`P037`) |
| `source` in `Rows` and `Chunk` is a path or a URI. Only paths go into `job.inputs`; a worker reads a URI itself, through the `files` driver. | `PER [x] IN {uri}`: index the file with a step that uses the `files` driver, and write `PER` over its `Rows` |
| The offsets file and any snapshot are always in the run store, wherever the original is. | The `sync` run store on S3 ([16](16-placement.md)) |

## Not in this version

- `range` as a source.
- Parquet, Excel, compressed files.
- Re-indexing a changed file (with no snapshot). A changed file fails the pass; run the index step again.
