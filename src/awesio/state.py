"""Reading and writing AWE system state files, laid out as docs/source/state_schema.rst
describes."""

from __future__ import annotations

import json
import os

import numpy as np
import pyarrow as pa

from .schemas import schemaPath
from .yaml import load_yaml

STATE_KEY = "awesIO"
STRUCTURE_KEY = "topology"


def column_definitions() -> dict:
    """The columns state_schema.yml defines, by name: each its `description`, `unit`,
    `rows`, `shape` and `role`."""
    schema = load_yaml(schemaPath / "state_schema.yml")
    return schema["properties"]["columns"]["definedColumns"]


def arrow_column(values: np.ndarray) -> pa.Array:
    """`values`, one row per instant, as fixed-size lists nested to its shape."""
    column = pa.array(values.reshape(-1))
    for size in reversed(values.shape[1:]):
        column = pa.FixedSizeListArray.from_arrays(column, size)
    return column


def numpy_column(name: str, column: pa.ChunkedArray) -> np.ndarray:
    """An Arrow column as an array whose first axis is time. Raises a ValueError where it
    holds anything but numbers or booleans in fixed-size lists, or has a null."""
    values = pa.concat_arrays(column.chunks) if column.chunks else pa.array([], column.type)
    shape = [len(values)]
    while pa.types.is_fixed_size_list(values.type):
        if values.null_count:
            break
        shape.append(values.type.list_size)
        values = values.flatten()
    kind = values.type
    allowed = (pa.types.is_floating, pa.types.is_integer, pa.types.is_boolean,
               pa.types.is_fixed_size_list)
    if not any(is_type(kind) for is_type in allowed):
        raise ValueError(f"column {name!r} holds {kind}, not numbers in fixed-size lists")
    if values.null_count:
        raise ValueError(f"column {name!r} has a null; a value not known is NaN")
    return values.to_numpy(zero_copy_only=False).reshape(shape)


def decoded(metadata: dict | None) -> dict:
    """Arrow metadata, which is bytes, as strings."""
    return {key.decode(): value.decode() for key, value in (metadata or {}).items()}


def write_state(path: str | os.PathLike, state: dict, data: dict) -> None:
    """Write a state file.

    Args:
        path: The Arrow file to write.
        state: The document state_schema.yml describes. Its `columns` gives the `unit`
            and `rows` of a tool's own columns only.
        data: Each column's values by name, one row per instant, then one per component
            where the column has rows.

    Raises:
        ValueError: If a column is neither defined by the schema nor given in `state`.
    """
    definitions = {**column_definitions(), **state.get("columns", {})}
    unknown = sorted(set(data) - set(definitions))
    if unknown:
        raise ValueError(f"state['columns'] gives no unit and rows for {', '.join(unknown)}")
    columns, fields = [], []
    for name, values in data.items():
        column = arrow_column(np.asarray(values))
        about = {"unit": definitions[name]["unit"]}
        if definitions[name]["rows"] is not None:
            about["rows"] = definitions[name]["rows"]
        columns.append(column)
        fields.append(pa.field(name, column.type, nullable=False, metadata=about))
    blocks = {name: block for name, block in state.items()
              if name not in ("columns", "structure")}
    header = {STATE_KEY: json.dumps(blocks)}
    if "structure" in state:
        header[STRUCTURE_KEY] = json.dumps(state["structure"])
    table = pa.Table.from_arrays(columns, schema=pa.schema(fields, metadata=header))
    with pa.ipc.new_file(path, table.schema) as writer:
        writer.write_table(table)


def read_state(path: str | os.PathLike) -> tuple[dict, dict]:
    """The document state_schema.yml describes and the values of a state file, each column
    an array by name whose first axis is time.

    Raises:
        ValueError: If the file is not laid out as a state file.
    """
    with pa.ipc.open_file(path) as reader:
        table = reader.read_all()
    header = decoded(table.schema.metadata)
    if STATE_KEY not in header:
        raise ValueError(f"{path} has no {STATE_KEY!r} key in its Arrow metadata")
    state = json.loads(header[STATE_KEY])
    if STRUCTURE_KEY in header:
        state["structure"] = json.loads(header[STRUCTURE_KEY])
    data = {name: numpy_column(name, table.column(name)) for name in table.column_names}
    state["columns"] = {}
    for field in table.schema:
        about = decoded(field.metadata)
        state["columns"][field.name] = {
            "unit": about.get("unit", ""),
            "rows": about.get("rows"),
            "shape": list(data[field.name].shape[1:]),
        }
    return state, data
