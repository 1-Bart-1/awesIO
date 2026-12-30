"""Conformance tests for state_schema.yml, its file layout and its examples."""

import warnings
from pathlib import Path

import numpy as np
import pyarrow as pa
import pytest

from awesio.state import column_definitions, read_state, write_state
from awesio.validator import validate
from awesio.yaml import load_yaml

ROOT = Path(__file__).parent.parent
EXAMPLES = [ROOT / "examples/state" / name for name in (
    "awetrim_v3_cycle.arrow", "kps4_reel_out.arrow", "v3_psm_flight.arrow")]
STRUCTURE = ROOT / "examples/structure/fixed_wing_multiple_tether_structure.yml"


def warnings_of(state):
    """What the validator says about a state document or file."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        validate(state)
    return [str(warning.message) for warning in caught]


@pytest.fixture
def flight():
    """Two instants of one wing on one tether, by a model with no points."""
    state = {
        "metadata": {"name": "flight", "description": "", "note": "",
                     "awesIO_version": "0.1.0", "schema": "state_schema.yml"},
        "components": {"wings": ["kite"], "tethers": ["main"]},
        "columns": {"lift_roll": {"unit": "rad", "rows": "wings"}},
    }
    data = {
        "time": np.array([0.0, 0.5]),
        "wing_pos_ENU": np.array([[[100.0, 0.0, 100.0]], [[100.0, 5.0, 100.0]]]),
        "wing_course": np.array([[-1.5], [np.nan]]),
        "tether_rest_length": np.array([[140.0], [141.0]]),
        "lift_roll": np.array([[0.1], [0.2]]),
    }
    return state, data


@pytest.fixture
def with_structure(flight):
    """The flight's state, holding a point of a structure it embeds."""
    state, data = flight
    structure = load_yaml(STRUCTURE)
    state["structure"] = structure
    state["metadata"]["connectivity_sha"] = structure["metadata"]["connectivity_sha"]
    state["components"] = {"points": [structure["points"]["data"][0][0]]}
    return state, {"time": data["time"], "point_pos_ENU": data["wing_pos_ENU"]}


def path_directions(elevation, azimuth):
    """The unit vectors up and right that course and heading are measured between."""
    up = np.stack([-np.sin(elevation) * np.cos(azimuth),
                   -np.sin(elevation) * np.sin(azimuth), np.cos(elevation)], axis=-1)
    right = np.stack([np.sin(azimuth), -np.cos(azimuth), np.zeros_like(azimuth)], axis=-1)
    return up, right


def written(tmp_path, state, data):
    path = tmp_path / "state.arrow"
    write_state(path, state, data)
    return path


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_example_conforms(path):
    assert warnings_of(path) == []


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_an_examples_flight_path_agrees_with_its_position(path):
    """Elevation, `azimuth_east` and distance are those of the wing's position, and course and
    the two speeds those of its velocity, as the conventions page defines them."""
    _, data = read_state(path)
    distance, elevation, azimuth = (
        data[f"wing_{name}"].astype(float) for name in ("distance", "elevation", "azimuth_east"))
    radial = np.stack([np.cos(elevation) * np.cos(azimuth),
                       np.cos(elevation) * np.sin(azimuth), np.sin(elevation)], axis=-1)
    np.testing.assert_allclose(distance[..., None] * radial, data["wing_pos_ENU"], atol=1e-3)
    up, right = path_directions(elevation, azimuth)
    course = data["wing_course"][..., None]
    velocity = (data["wing_radial_speed"][..., None] * radial
                + data["wing_tangential_speed"][..., None]
                * (np.cos(course) * up + np.sin(course) * right))
    np.testing.assert_allclose(velocity, data["wing_vel_ENU"], atol=1e-3)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_an_examples_azimuth_is_its_azimuth_east_from_downwind(path):
    _, data = read_state(path)
    east, north, _ = np.moveaxis(data["wind_vel_ref_ENU"].astype(float), -1, 0)
    downwind = np.arctan2(north, east)[:, None]
    turned = data["wing_azimuth"] + downwind - data["wing_azimuth_east"]
    np.testing.assert_allclose(np.cos(turned), 1.0, atol=1e-10)


def test_an_example_flies_in_a_wind_that_tells_the_azimuths_apart():
    _, data = read_state(ROOT / "examples/state/kps4_reel_out.arrow")
    assert np.all(np.abs(data["wing_azimuth"] - data["wing_azimuth_east"]) > 0.1)


@pytest.mark.parametrize("name", ["kps4_reel_out", "v3_psm_flight"])
def test_an_examples_heading_is_where_its_nose_points(name):
    """The nose is `-x` of the wing's KA frame, which its attitude turns into ENU."""
    _, data = read_state(ROOT / f"examples/state/{name}.arrow")
    elevation, azimuth, heading = (
        data[f"wing_{angle}"].astype(float) for angle in ("elevation", "azimuth_east", "heading"))
    w, x, y, z = np.moveaxis(data["wing_Q_KA2ENU"].astype(float), -1, 0)
    nose = -np.stack([w**2 + x**2 - y**2 - z**2, 2 * (x * y + w * z), 2 * (x * z - w * y)],
                     axis=-1)
    up, right = path_directions(elevation, azimuth)
    nose_up, nose_right = np.sum(nose * up, axis=-1), np.sum(nose * right, axis=-1)
    length = np.hypot(nose_up, nose_right)
    np.testing.assert_allclose(np.cos(heading), nose_up / length, atol=1e-5)
    np.testing.assert_allclose(np.sin(heading), nose_right / length, atol=1e-5)


def test_a_state_file_reads_back_as_it_was_written(tmp_path, flight):
    state, data = flight
    state["path_planner"] = {"phase": "reel out"}
    path = written(tmp_path, state, data)
    assert warnings_of(path) == []
    read, series = read_state(path)
    for block in ("metadata", "components", "path_planner"):
        assert read[block] == state[block]
    assert read["columns"]["wing_pos_ENU"] == {
        "unit": "m", "rows": "wings", "shape": [1, 3]}
    assert read["columns"]["lift_roll"] == {"unit": "rad", "rows": "wings", "shape": [1]}
    assert set(series) == set(data)
    for name, values in data.items():
        np.testing.assert_array_equal(series[name], values)


def test_time_alone_is_a_state(tmp_path, flight):
    state, data = flight
    state["components"] = {}
    path = written(tmp_path, state, {"time": data["time"]})
    assert warnings_of(path) == []


def test_a_state_carrying_its_structure_conforms(tmp_path, with_structure):
    path = written(tmp_path, *with_structure)
    assert warnings_of(path) == []
    assert read_state(path)[0]["structure"] == with_structure[0]["structure"]


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda s: s["columns"].pop("time"), "'time' is a required property"),
        (lambda s: s["columns"]["wing_course"].update(unit="deg"),
         "wing_course has unit 'rad'"),
        (lambda s: s["columns"]["wing_course"].update(rows="bodies"),
         "wing_course has rows 'wings'"),
        (lambda s: s["columns"]["wing_course"].update(rows=None),
         "wing_course has rows 'wings'"),
        (lambda s: s["columns"]["wing_pos_ENU"].update(shape=[1, 4]),
         "wing_pos_ENU has shape [3]"),
        (lambda s: s["columns"]["lift_roll"].update(unit=""), "'' should be non-empty"),
        (lambda s: s["components"].update(wings=["left", "right"]), "for 2 wings"),
        (lambda s: s["components"].update(wings=["left", "left"]), "non-unique"),
        (lambda s: s["components"].pop("tethers"), "which components does not name"),
        (lambda s: s["metadata"].update(solver="rk4"), "'solver' was unexpected"),
    ],
)
def test_a_malformed_state_is_refused(tmp_path, flight, mutate, message):
    state, _ = read_state(written(tmp_path, *flight))
    mutate(state)
    [warning] = warnings_of(state)
    assert message in warning


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda s: s["components"].update(points=["nowhere"]),
         "components names 'nowhere' in points, not in the structure"),
        (lambda s: s["metadata"].update(connectivity_sha="0" * 64),
         "not that of its structure"),
        (lambda s: s["structure"].pop("segments"), "'segments' is a required property"),
    ],
)
def test_a_state_that_is_not_its_structures_is_refused(
        tmp_path, with_structure, mutate, message):
    state, _ = read_state(written(tmp_path, *with_structure))
    mutate(state)
    [warning] = warnings_of(state)
    assert message in warning


@pytest.mark.parametrize("times", [[0.5, 0.0], [0.5, 0.5], [0.0, np.nan]])
def test_time_increases_from_row_to_row(tmp_path, flight, times):
    state, data = flight
    [warning] = warnings_of(written(tmp_path, state, {**data, "time": np.array(times)}))
    assert "time does not increase" in warning


def test_a_column_nobody_describes_is_not_written(tmp_path, flight):
    state, data = flight
    with pytest.raises(ValueError, match="gives no unit and rows for power"):
        written(tmp_path, state, {**data, "power": data["time"]})


@pytest.mark.parametrize(
    "column, message",
    [
        (pa.array([0.0, None]), "has a null"),
        (pa.array([[1.0], None], pa.list_(pa.float64(), 1)), "has a null"),
        (pa.array([[1.0, None], [1.0, 2.0]], pa.list_(pa.float64(), 2)), "has a null"),
        (pa.array([[1.0], [2.0]]), "not numbers in fixed-size lists"),
        (pa.array(["a", "b"]), "not numbers in fixed-size lists"),
    ],
)
def test_a_value_a_reader_could_misread_is_refused(tmp_path, flight, column, message):
    """A null could be read as zero, and a list of any length has no known shape."""
    path = written(tmp_path, *flight)
    table = pa.ipc.open_file(path).read_all().append_column("odd", column)
    with pa.ipc.new_file(path, table.schema) as writer:
        writer.write_table(table)
    with pytest.raises(ValueError, match=message):
        validate(path)


def test_a_file_that_is_no_state_is_refused(tmp_path):
    path = tmp_path / "log.arrow"
    table = pa.table({"time": [0.0, 0.1]})
    with pa.ipc.new_file(path, table.schema) as writer:
        writer.write_table(table)
    with pytest.raises(ValueError, match="no 'awesIO' key"):
        validate(path)


def test_every_defined_column_is_fully_defined():
    kinds = {None, "panels", *load_yaml(
        ROOT / "src/awesio/schemas/structure_schema.yml")["properties"]}
    for name, column in column_definitions().items():
        assert set(column) == {"description", "unit", "rows", "shape", "role"}, name
        assert column["role"] in {"state", "input", "output"}, name
        assert column["rows"] in kinds, name
        if name.startswith("set_"):
            assert column["role"] == "input", name


def test_a_column_is_a_vector_where_its_name_says_its_frame():
    for name, column in column_definitions().items():
        shape = [4] if "_Q_" in name else [3] if name.endswith(("_ENU", "_KA")) else []
        assert column["shape"] == shape, name
