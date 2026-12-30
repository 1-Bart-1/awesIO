"""Sphinx directives rendering the columns a schema defines."""

import re
from pathlib import Path

from docutils import nodes
from docutils.parsers.rst import Directive
from docutils.statemachine import StringList
from ruamel.yaml import YAML
from sphinx.util.nodes import nested_parse_with_titles


def described(description):
    """A schema description as one line of reStructuredText."""
    return re.sub(r"`([^`]+)`", r"``\1``", " ".join(description.split()))


def columns(block):
    """A table block's columns, required then optional, as (header, unit, meaning)."""
    required = []
    for part in block.get("allOf", []):
        table = part.get("properties", {})
        if "headers" in table:
            required = [(header["const"], unit["const"],
                         described(header.get("description", "")))
                        for header, unit in zip(table["headers"]["items"],
                                                table["units"]["items"])]
    optional = [(header, column["unit"], "*Optional.* " + described(column["description"]))
                for header, column in block.get("optionalColumns", {}).items()]
    return required + optional


def column_table(name, rows):
    """A list-table of one block's columns, as reStructuredText lines."""
    lines = [f".. list-table:: ``{name}``", "   :header-rows: 1", "   :widths: 2 1 6", "",
             "   * - Column", "     - Unit", "     - Meaning"]
    for header, unit, meaning in rows:
        lines += [f"   * - ``{header}``", f"     - ``{unit}``", f"     - {meaning}"]
    return lines + [""]


def block_tables(schema):
    """One column table per headers/units/data block of a schema."""
    tables = {name: columns(block) for name, block in schema["properties"].items()}
    return {name: rows for name, rows in tables.items() if rows}


def state_tables(schema):
    """The columns the state schema defines, one table for each kind of component."""
    tables = {}
    for name, column in schema["properties"]["columns"]["definedColumns"].items():
        meaning = f"*{column['role'].capitalize()}.* " + described(column["description"])
        kind = column["rows"] or "one value for the whole system"
        tables.setdefault(kind, []).append((name, column["unit"], meaning))
    return tables


class SchemaColumns(Directive):
    """`.. schema-columns:: <path>` and `.. state-columns:: <path>`: the column tables of
    a schema, in schema order."""

    required_arguments = 1
    tables = {"schema-columns": block_tables, "state-columns": state_tables}

    def run(self):
        source = Path(self.state.document.current_source).parent / self.arguments[0]
        schema = YAML(typ="safe").load(source.read_text())
        lines = []
        for name, rows in self.tables[self.name](schema).items():
            lines += column_table(name, rows)
        section = nodes.container()
        nested_parse_with_titles(self.state, StringList(lines, source=str(source)), section)
        return section.children


def setup(app):
    for name in SchemaColumns.tables:
        app.add_directive(name, SchemaColumns)
    return {"parallel_read_safe": True}
