from __future__ import annotations

from pathlib import Path, PosixPath, WindowsPath
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
import copy
import hashlib
import jsonschema
import jsonschema.validators
import math
import warnings

from .state import read_state
from .yaml import _get_YAML, load_yaml
from .schemas import schemaPath, schema_validation_error_formatter


def retrieve_yaml(uri: str):
    if not uri.endswith(".yaml"):
        raise NoSuchResource(ref=uri)
    uri = uri.removeprefix("src/awesio/")
    path = schemaPath / Path(uri)
    contents = load_yaml(path)
    return Resource.from_contents(contents)


registry = Registry(retrieve=retrieve_yaml)

TOLERANCE = 1e-9  # relative, for floats a writer summed or printed


def rows_match_headers(validator, enabled, instance, schema):
    """The `rowsMatchHeaders` keyword: the units and every row of a headers/units/data
    table are as long as its headers."""
    if not (enabled and validator.is_type(instance, "object")):
        return
    headers = instance.get("headers")
    if not validator.is_type(headers, "array"):
        return
    units, rows = instance.get("units"), instance.get("data")
    if validator.is_type(units, "array") and len(units) != len(headers):
        yield jsonschema.ValidationError(
            f"{len(units)} units for {len(headers)} headers", path=["units"]
        )
    if not validator.is_type(rows, "array"):
        return
    for i, row in enumerate(rows):
        if validator.is_type(row, "array") and len(row) != len(headers):
            yield jsonschema.ValidationError(
                f"row has {len(row)} columns for {len(headers)} headers", path=["data", i]
            )


def optional_columns(validator, columns, instance, schema):
    """The `optionalColumns` keyword: a column of a headers/units/data table under a
    header it names has the unit and the values it gives that header, wherever the
    column stands."""
    if not validator.is_type(instance, "object"):
        return
    headers, units, rows = (instance.get(key) for key in ("headers", "units", "data"))
    if not validator.is_type(headers, "array"):
        return
    for i, header in enumerate(headers):
        column = columns.get(header) if validator.is_type(header, "string") else None
        if column is None:
            continue
        unit = units[i] if validator.is_type(units, "array") and i < len(units) else None
        if unit is not None and unit != column["unit"]:
            yield jsonschema.ValidationError(
                f"{header} is in {column['unit']!r}, not {unit!r}", path=["units", i]
            )
        for row_number, row in enumerate(rows if validator.is_type(rows, "array") else []):
            if not (validator.is_type(row, "array") and i < len(row)):
                continue
            for error in validator.descend(row[i], column["value"], path=i):
                error.path.extendleft([row_number, "data"])
                yield error


def defined_columns(validator, definitions, instance, schema):
    """The `definedColumns` keyword: a column of a state file under a name it defines has
    the unit, the rows and the shape it gives that name."""
    if not validator.is_type(instance, "object"):
        return
    for name, column in instance.items():
        if name not in definitions or not validator.is_type(column, "object"):
            continue
        shape = column.get("shape")
        if column.get("rows") is not None and validator.is_type(shape, "array"):
            shape = shape[1:]
        stated = {"unit": column.get("unit"), "rows": column.get("rows"), "shape": shape}
        for key, value in stated.items():
            if value != definitions[name][key]:
                yield jsonschema.ValidationError(
                    f"{name} has {key} {definitions[name][key]!r}, not {value!r}",
                    path=[name, key],
                )


def table_rows(document: dict, block: str) -> list[dict]:
    """The rows of a headers/units/data table as mappings by header; none if it is absent."""
    table = document.get(block, {"headers": [], "data": []})
    return [dict(zip(table["headers"], row)) for row in table["data"]]


def defined_twice(kind: str, names: list[str]) -> list[str]:
    """An error for each of `names` that appears more than once."""
    return [f"{kind} {name!r} is defined twice"
            for name in sorted({name for name in names if names.count(name) > 1})]


def system_errors(system: dict) -> list[str]:
    """What a system document gets wrong that its schema cannot say: a material or tether
    defined twice, or a tether, wing or bridle naming a material it does not define."""
    names = [material["name"] for material in system["materials"]]
    components = system["components"]
    tether_names = [tether["name"] for tether in components["tethers"]]
    errors = [*defined_twice("material", names), *defined_twice("tether", tether_names)]
    kites = components.get("kites", [])
    parts = [*components["tethers"], *(kite["wing"] for kite in kites),
             *(kite["bridle"] for kite in kites if "bridle" in kite)]
    for part in parts:
        material = part["structure"].get("material")
        if material is not None and material not in names:
            errors.append(f"{part['name']!r} names material {material!r}, not in the system")
    return errors


def structure_errors(structure: dict, system: dict) -> list[str]:
    """Where a structure disagrees with the system it discretises: a material or tether
    name that does not resolve, a tether naming a segment the structure lacks, or a
    tether segment the system's tether disagrees with. A column left out states nothing."""
    materials = {material["name"] for material in system["materials"]}
    errors = []
    for block, column in (("segments", "material"), ("tubes", "material"),
                          ("wings", "canopy_material")):
        for row in table_rows(structure, block):
            material = row.get(column)
            if material is not None and material not in materials:
                errors.append(
                    f"{block} row {row['name']!r} names material {material!r}, "
                    "not in the system"
                )
    tethers = {tether["name"]: tether["structure"]
               for tether in system["components"]["tethers"]}
    segments = {row["name"]: row for row in table_rows(structure, "segments")}
    for row in table_rows(structure, "tethers"):
        name = row["name"]
        if name not in tethers:
            errors.append(f"tether {name!r} is not in the system")
            continue
        errors += [f"tether {name!r} names segment {member!r}, not in the structure"
                   for member in row["segments"] if member not in segments]
        members = [segments[member] for member in row["segments"] if member in segments]
        errors += tether_errors(name, tethers[name], members)
    return errors


def tether_errors(name: str, tether: dict, segments: list[dict]) -> list[str]:
    """Where a tether's segments disagree with the system's tether: a segment naming
    another material or not repeating its diameter, or rest lengths not adding up to its
    length."""
    errors = [
        f"tether {name!r} segment {segment['name']!r} names material "
        f"{segment['material']!r}, the system says {tether['material']!r}"
        for segment in segments
        if segment.get("material") is not None and "material" in tether
        and segment["material"] != tether["material"]
    ]
    if "diameter" in tether:
        errors += [
            f"tether {name!r} segment {segment['name']!r} has diameter "
            f"{segment.get('diameter')} m, the system says {tether['diameter']} m"
            for segment in segments
            if segment.get("diameter") is None
            or not math.isclose(segment["diameter"], tether["diameter"], rel_tol=TOLERANCE)
        ]
    if all("rest_length" in segment for segment in segments):
        total = math.fsum(segment["rest_length"] for segment in segments)
        if not math.isclose(total, tether["length"], rel_tol=TOLERANCE):
            errors.append(
                f"tether {name!r} segments add up to {total} m, "
                f"the system says {tether['length']} m"
            )
    return errors


def state_errors(state: dict) -> list[str]:
    """Where a state's parts disagree: a column that does not hold one value for each named
    component, or components and a hash that are not its structure's."""
    components = state["components"]
    errors = []
    for name, column in state["columns"].items():
        kind = column["rows"]
        if kind is None:
            continue
        if kind not in components:
            errors.append(f"column {name!r} is per {kind}, which components does not name")
        elif column["shape"][:1] != [len(components[kind])]:
            errors.append(f"column {name!r} has shape {column['shape']} for "
                          f"{len(components[kind])} {kind}")
    if "structure" not in state:
        return errors
    structure = state["structure"]
    check_document(structure, load_yaml(schemaPath / "structure_schema.yml"))
    quoted = state["metadata"].get("connectivity_sha")
    if quoted not in (None, structure["metadata"]["connectivity_sha"]):
        errors.append(f"metadata.connectivity_sha is {quoted}, not that of its structure")
    for kind, names in components.items():
        if kind == "panels":
            continue
        rows = {row["name"] for row in table_rows(structure, kind)}
        errors += [f"components names {name!r} in {kind}, not in the structure"
                   for name in names if name not in rows]
    return errors


def check_series(data: dict) -> None:
    """Raise a ValueError unless the `time` of a state file's `data` increases."""
    if not (data["time"][1:] > data["time"][:-1]).all():
        raise ValueError("time does not increase from row to row")


def includes_a_file(node) -> bool:
    """Whether a composed YAML `node` or any node under it is an `!include` tag."""
    if node.tag == "!include":
        return True
    if not isinstance(node.value, list):
        return False
    children = (part for child in node.value
                for part in (child if isinstance(child, tuple) else (child,)))
    return any(includes_a_file(child) for child in children)


def system_sha(path: str | Path) -> str:
    """Lowercase hex SHA-256 of the bytes of the system file at `path`."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_against_system(structure: dict, system_path: Path) -> None:
    """Raise a ValueError unless the file at `system_path` is the valid system whose hash
    `structure` quotes, and `structure` agrees with it."""
    if not system_path.is_file():
        raise ValueError(f"system file {system_path} not found")
    root = _get_YAML().compose(system_path)
    if root is not None and includes_a_file(root):
        raise ValueError(f"system file {system_path} pulls in another file with !include")
    digest = system_sha(system_path)
    if digest != structure["metadata"]["system_sha"]:
        raise ValueError(
            f"metadata.system_sha is {structure['metadata']['system_sha']}, "
            f"but {system_path} hashes to {digest}"
        )
    system = load_yaml(system_path)
    check_document(system, load_yaml(schemaPath / "system_schema.yml"))
    errors = structure_errors(structure, system)
    if errors:
        raise ValueError("\n".join(errors))


def _enforce_no_additional_properties(schema):
    """Recursively set additionalProperties: false for all objects in the schema"""
    if isinstance(schema, dict):

        # If this is an object type schema, and additionalProperties is not specified,
        #   set additionalProperties: false
        if (schema.get("type") == "object" or "properties" in schema
        ) and "additionalProperties" not in schema:
            schema["additionalProperties"] = False

        # Recursively process all nested schemas
        for key, value in schema.items():
            if key == "properties":
                # Process each property's schema
                for prop_schema in value.values():
                    _enforce_no_additional_properties(prop_schema)
            elif key in ["items", "additionalItems"]:
                # Process array item schemas
                _enforce_no_additional_properties(value)
            elif key in ["oneOf", "anyOf", "allOf"]:
                # Process each subschema in these combining keywords
                for subschema in value:
                    _enforce_no_additional_properties(subschema)
    return schema


def load_schema(data: dict, restrictive: bool = False) -> dict:
    """The schema `data` names in `metadata.schema`.

    Raises:
        FileNotFoundError: If the schema file is not found.
        ValueError: If `data` has no `metadata.schema`.
    """
    if "metadata" not in data or "schema" not in data["metadata"]:
        raise ValueError(
            "Schema type could not be automatically determined. "
            "The input data must contain 'metadata.schema' field."
        )
    schema_filename = data["metadata"]["schema"]
    schema_type = schema_filename.replace(".yml", "").replace(".yaml", "")

    schema_file = schemaPath / f"{schema_type}.yaml"
    if not schema_file.exists():
        schema_file = schemaPath / f"{schema_type}.yml"
    if not schema_file.exists():
        raise FileNotFoundError(f"Schema file {schema_file} not found.")

    schema = load_yaml(schema_file)
    return _enforce_no_additional_properties(schema) if restrictive else schema


def check_document(data: dict, schema: dict) -> None:
    """Raise unless `data` conforms to `schema`, a system to its own material names and a
    state to its own components and structure."""
    _jsonschema_validate_modified(data, schema, registry=registry)
    own_errors = {"system_schema.yml": system_errors, "state_schema.yml": state_errors}
    find_errors = own_errors.get(data["metadata"]["schema"])
    errors = find_errors(data) if find_errors else []
    if errors:
        raise ValueError("\n".join(errors))


def validate(
    input: dict | str | Path, restrictive: bool = False, system: str | Path | None = None,
) -> None:
    """
    Validates a given AWESIO input by auto-detecting the schema type from metadata.

    A structure is also checked against its system file: `system` where given, else
    `metadata.system` relative to the structure's own file. A structure passed as a
    dictionary without `system` has no file to resolve against, so only its schema is
    checked.

    A state is an `.arrow` file, or a dictionary as `awesio.state.read_state` returns it.

    Args:
        input (dict | str | Path): Input data as a dictionary or a path to a YAML or Arrow
            file containing the data to be validated.
        restrictive (bool, optional): If True, the schema will be modified to enforce
            that no additional properties are allowed. Defaults to False.
        system (str | Path, optional): The system file of a structure, in place of the
            one it names.

    Raises:
        FileNotFoundError: If the schema file corresponding to the schema type is not found.
        TypeError: If the input type is not supported (must be dict, str, or Path-like).
        ValueError: If the schema type cannot be determined from the input data, or an
            `.arrow` file is not laid out as a state file.

    Returns:
        dict: The validated input data. If validation fails, the data
        is still returned but a validation error message is printed.
    """
    series = None
    if type(input) is dict:
        data = copy.deepcopy(input)
    elif type(input) in [str, Path, PosixPath, WindowsPath] and Path(input).suffix == ".arrow":
        data, series = read_state(input)
    elif type(input) in [str, Path, PosixPath, WindowsPath]:
        data = load_yaml(input)
    else:
        raise TypeError(f"Input type {type(input)} is not supported.")
    
    schema = load_schema(data, restrictive)

    try:
        check_document(data, schema)
        if series is not None:
            check_series(series)
        if data["metadata"]["schema"] == "structure_schema.yml":
            if system is not None:
                check_against_system(data, Path(system))
            elif type(input) is not dict:
                check_against_system(data, Path(input).parent / data["metadata"]["system"])

    except (ValueError, jsonschema.ValidationError) as e:
        warnings.warn(f"Validation failed: {e}", UserWarning, stacklevel=2)
        return data

    return data


def _jsonschema_validate_modified(instance, schema, cls=None, *args, **kwargs):
    """`jsonschema.validate` with awesIO's own keywords and a clearer error message."""
    if cls is None:
        cls = jsonschema.validators.extend(
            jsonschema.validators.validator_for(schema),
            {"rowsMatchHeaders": rows_match_headers, "optionalColumns": optional_columns,
             "definedColumns": defined_columns},
        )

    cls.check_schema(schema)
    validator = cls(schema, *args, **kwargs)
    schema_validation_error_formatter(validator.iter_errors(instance), schema['$id'])