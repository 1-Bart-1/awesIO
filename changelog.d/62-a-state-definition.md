### Added

- `state_schema.yml` defines what an AWE system does at each instant of a run: 70 quantities, each with one name, unit, frame, sign and role, of which a file must hold only `time`. A state file is an Arrow table that `awesio.state` reads and writes and `validate` checks. The schema page maps every field of KiteUtils' `SysState` and every AWETrim quantity to its column, and `examples/state` holds a run of SymbolicAWEModels, KiteModels and AWETrim each.
- The conventions page defines a kite's distance, elevation, azimuth from downwind and from east, course and heading. The package now depends on `pyarrow`.
