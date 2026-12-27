# unit/storage

The run store: paths, copies and clones, fingerprints, journals, logs and the run log. The package under test is [src/skein/storage](../../../src/skein/storage/README.md).

| File | What it tests |
|---|---|
| `test_clone.py` | Copy-on-write clones in the run store: free where the platform allows, no full copy otherwise, and a missing source is no clone. |
| `test_engine_lock.py` | The engine lock in a remote store: two engines, a stale lock and the race for it, a store without conditions, and the renewal while a long job runs. |
| `test_fingerprints.py` | File fingerprints: an unchanged file is read once, a touched file is read again, a broken line is skipped, and a long store is compacted. |
| `test_journal_branch.py` | Every journal record names its branch, including records of older versions and records from the engine and the jobs. |
| `test_journal_segments.py` | The journal in a remote store: one segment per turn, numbers without gaps, a refused segment, restore, and a random history that restores to the local journal. |
| `test_logs.py` | Log files of a run: step lines are prefixed and masked, colour only on a terminal, the summary, and the masking and level of the core log. |
| `test_mirror.py` | A run with a local folder and a remote side: every method, failed writes, files that are only remote, and the keys of a run. |
| `test_once.py` | The records of `ONCE`: one file per key, in the root of the run store. |
| `test_once_owner.py` | Who may change a record of `ONCE`, in a folder and in a remote store. |
| `test_once_remote.py` | The records of ONCE in a remote store: files of outputs, one winner of many jobs, unreadable records. |
| `test_paths.py` | Paths in the run store: a path given as text gets its root, a link that leaves the project is outside, the three roots, and no write helper takes an outside path. |
| `test_prefix.py` | Copying the start of a run for `rerun --from`: records, snapshots and step folders before the cut are copied, and files are hard linked where the store allows. |
| `test_project_archive.py` | The project archive: what is left out (compared with git), the same files are the same key, links, `uv.lock`. |
| `test_runlog.py` | The run-log writer and its default sink: one JSON line per record, base fields on every core record, and the counter. |
| `test_spans.py` | The spans of a run with branches, retries and a fallback: their tree, ids, times and attributes. |
| `test_show_branches.py` | `skein show` with parallel branches: lines sit under their branch, the JSON has the same tree, and every branch has a span. |
| `test_storage.py` | The run store: layout paths, round trips and copies, rejection of outside paths and of symlink escapes, and atomic replace. |

## Test

```console
uv run pytest tests/unit/storage -q
```
