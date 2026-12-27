# unit/registry

The registry: finds steps and drivers, builds the catalog, and checks `extends` and the interface number. The package under test is [src/skein/registry](../../../src/skein/registry/README.md).

| File | What it tests |
|---|---|
| `golden/` | The expected catalog of the sample project, as `catalog.md` and `catalog.json`. `test_catalog.py` compares against them. |
| `test_catalog.py` | The catalog and the `describe` and `step` commands on the sample project. The catalog matches the golden files. |
| `test_extends.py` | `extends` between driver bindings: the base is the lowest layer, and the binding's own environment wins. |
| `test_fake_contract.py` | A fake replaces a binding and takes the contract of its use. A use that is no driver class is a problem. |
| `test_interface.py` | `SKEIN_INTERFACE`: the core has an interface number, a package with the right number is accepted, and a missing number is a problem (T12.8). |
| `test_registry.py` | Discovery of steps and drivers in folders, overrides, and broken files that are collected without losing the valid steps. |
| `test_services.py` | `[services.<name>]` (T20.1): the table, the class and the settings of a service. |
| `test_stores.py` | Store plugins (T19.1): which one a scheme gets, why one is not used, and the settings it is opened with. |

## Test

```console
uv run pytest tests/unit/registry -q
```
