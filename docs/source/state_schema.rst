AWE System State Schema
=======================

The state schema defines **what an AWE system is doing at each instant of a run**: where it is, how it moves, what loads it carries and what is commanded of it. It names each quantity once, with its unit, frame, zero and sign, so that a run of one model can be read, drawn and compared by the tools of another.

It serves models of very different size. A particle model writes the position of every point; a flight path model writes one distance, two angles and a course. A file holds the columns its model has, and ``time`` is the only one it must have.

A state file is written every step of a run. What does not change during a run belongs in the :doc:`structure_schema` and the :doc:`system_schema`. Units, frames, versioning and names follow the :doc:`conventions` every awesIO file shares.

One table
---------

A state file is one table with a row per instant and a column per quantity. A quantity that components have holds one value for each of them, in the order the file's ``components`` names them:

.. code-block:: python

   components = {"points": ["ground", "bridle", "kite"], "winches": ["main"]}

   data["time"]           # shape (instants,)
   data["point_pos_ENU"]  # shape (instants, 3 points, 3)
   data["winch_force"]    # shape (instants, 1 winch)

A kind of component is a block of the structure file, and its names are rows of that block. A model without a structure file names its components as it likes. The one kind a structure has no block for is ``panels``, the panels of a wing's aerodynamic mesh.

**Absent is not zero.** A quantity a model does not have is a column its file leaves out, and a value not known at one instant is NaN. A reader that needs a column refuses a file without it rather than filling it in.

**State, input and output.** Each defined column has a role:

``state``
   What a model may integrate, so what a run restarts from. Which of these a model integrates is the model's: a particle model has the positions and velocities of its points, a flight path model a distance, two angles and a course.
``input``
   What is imposed on the system from outside: the wind, an external force, or a command. A command's name starts with ``set_`` and otherwise repeats what it commands.
``output``
   What follows from the state and the inputs, written so that a reader need not have the model.

**A tool's own columns** stand beside the defined ones, each with its unit and the kind of component it is per. A quantity is defined here when it means the same to any model and more than one tool writes it or would.

The file
--------

A state file is an Arrow IPC file, ``.arrow``, which Julia, Python and a browser read alike:

* Each column of the table is an Arrow column of numbers or booleans. One value per component, and the components of a vector, are nested fixed-size lists: ``point_pos_ENU`` of 44 points is a ``fixed_size_list[44]`` of ``fixed_size_list[3]`` of floats. No column holds a null.
* Each column's metadata gives its ``unit`` and, where it has one value per component, their kind as ``rows``.
* The table's metadata holds, under the key ``awesIO``, the JSON of ``metadata``, ``components`` and any top-level block of a tool's own, and under the key ``topology`` that of the structure document, where there is one.
* It is written uncompressed, since a browser's Arrow reader cannot read a compressed one.

A file that carries its structure is drawn with nothing else beside it. One that does not may quote its structure's ``connectivity_sha``.

``awesio.state`` reads and writes the layout, and the validator checks a file as it does any other:

.. code-block:: python

   from awesio.state import read_state, write_state
   from awesio.validator import validate

   state = {
       "metadata": {"name": "reel_out", "description": "", "note": "",
                    "awesIO_version": "0.1.0", "schema": "state_schema.yml"},
       "components": {"wings": ["kite"], "winches": ["main"]},
       "columns": {"lift_roll": {"unit": "rad", "rows": "wings"}},  # the tool's own
   }
   data = {"time": [0.0, 0.1], "wing_course": [[0.3], [0.4]],
           "winch_force": [[4000.0], [4100.0]], "lift_roll": [[0.02], [0.02]]}
   write_state("reel_out.arrow", state, data)

   validate("reel_out.arrow")
   state, data = read_state("reel_out.arrow")

Beyond the schema, the validator checks that every column has one value for each named component, that ``time`` increases, and, where the file carries its structure, that the structure conforms, has every component named and has the ``connectivity_sha`` quoted.

.. autofunction:: awesio.state.write_state

.. autofunction:: awesio.state.read_state

.. autofunction:: awesio.state.column_definitions

Columns
-------

.. state-columns:: ../../src/awesio/schemas/state_schema.yml

Examples
--------

``examples/state`` holds a run of each kind of model:

``v3_psm_flight.arrow``
   The TU Delft V3 kite as SymbolicAWEModels.jl's particle model flies it: 44 points, 95 segments and 6 pulleys, carrying ``examples/structure/v3_psm_structure.yml``.
``kps4_reel_out.arrow``
   KiteModels.jl's four-point kite on a six-segment tether, reeling out and steering. It names its points and has no structure file.
``awetrim_v3_cycle.arrow``
   A pumping cycle of AWETrim's quasi-steady model, which has one wing, one tether and no points.

From KiteUtils' SysState
------------------------

Every field of the ``SysState`` of `KiteUtils.jl <https://github.com/OpenSourceAWE/KiteUtils.jl>`_ 0.15 and the column that takes its place. ``SysState`` splits a vector into a field for each component; a column here holds the whole vector. Where the tools that write a field disagree on it, the last column says what each converts.

.. list-table::
   :header-rows: 1
   :widths: 3 3 5

   * - SysState
     - Column
     - What changes
   * - ``time``
     - ``time``
     - KiteModels writes the start of the last step; it is the instant the row holds at.
   * - ``t_sim``
     - ``compute_time``
     - KiteControllers writes milliseconds.
   * - ``cycle``, ``fig_8``
     - ``cycle_number``, ``figure_number``
     -
   * - ``e_mech``
     - ``winch_energy``
     - Joules, not watt-hours, and one per winch.
   * - ``X``, ``Y``, ``Z``
     - ``point_pos_ENU``, ``wing_pos_ENU``, ``body_pos_ENU``
     - The slots after the points hold wings and bodies, in an order that differs between tools, and here have columns of their own. The corners of aerodynamic panels between them are a tool's own column.
   * - ``VX``, ``VY``, ``VZ``
     - ``point_vel_ENU``, ``wing_vel_ENU``, ``body_vel_ENU``
     - As the positions.
   * - ``acc_x``, ``acc_y``, ``acc_z``
     - ``point_acc_ENU``, ``wing_acc_ENU``, ``body_acc_ENU``
     - As the positions.
   * - ``Qw``, ``Qx``, ``Qy``, ``Qz``
     - ``wing_Q_KA2ENU``, ``body_Q_KA2ENU``
     - One column for wings and one for bodies.
   * - ``turn_rate_x``, ``turn_rate_y``, ``turn_rate_z``
     - ``wing_turn_rate_KA``, ``body_turn_rate_KA``
     - As the rotations.
   * - ``turn_acc_x``, ``turn_acc_y``, ``turn_acc_z``
     - ``wing_turn_acc_KA``, ``body_turn_acc_KA``
     - SymbolicAWEModels writes them in its view frame.
   * - ``turn_rates``
     - left out
     - Repeats ``turn_rate_x``, ``turn_rate_y`` and ``turn_rate_z`` of the first wing.
   * - ``vel_kite``
     - left out
     - It is ``wing_vel_ENU``.
   * - ``acc``
     - left out
     - The norm of ``wing_acc_ENU``.
   * - ``elevations``
     - ``wing_elevation``
     -
   * - ``azimuths``, ``azimuth_rate``
     - ``wing_azimuth``, ``wing_azimuth_rate``
     - Measured from downwind, as KiteModels writes it. SymbolicAWEModels writes the angle from east, which is ``wing_azimuth_east``.
   * - ``headings``, ``heading_rate``
     - ``wing_heading``, ``wing_heading_rate``
     -
   * - ``courses``
     - ``wing_course``
     - Zero towards zenith, as KiteModels writes it. SymbolicAWEModels' is zero away from zenith, so it adds π.
   * - ``bearing``
     - ``set_wing_course``
     -
   * - ``attractor``
     - a tool's own column
     - The aim point of one flight path controller.
   * - ``sys_state``
     - a tool's own column
     - The numbers are the phases of one flight path planner.
   * - ``l_tether``
     - ``tether_rest_length``
     -
   * - ``v_reelout``, ``winch_acc``
     - ``winch_vel``, ``winch_acc``
     -
   * - ``winch_force``
     - ``winch_force``
     - KPS4 adds half the drag of the tether's first segment.
   * - ``winch_friction``
     - ``winch_friction_torque``
     - A torque in N*m at the motor, as its writers compute it; ``SysState`` says a force in N.
   * - ``set_torque``
     - ``set_winch_torque``, ``set_winch_length``
     - A length-controlled winch writes its target length to ``set_torque``.
   * - ``set_speed``, ``set_force``
     - ``set_winch_vel``, ``set_winch_force``
     -
   * - ``steering``, ``set_steering``
     - ``wing_steering``, ``set_wing_steering``
     - Positive raises the heading, as in V3Kite.jl. KiteModels' is positive to the left, so it changes sign.
   * - ``depower``
     - ``wing_depower``
     -
   * - ``kcu_steering``
     - a tool's own column
     - The steering before KiteModels' own offset and scaling.
   * - ``v_app``
     - ``wing_apparent_wind_speed``
     - KPS4 writes that of its last spring, not of the wing.
   * - ``v_wind_gnd``, ``v_wind_kite``
     - ``wind_vel_ref_ENU``, ``wing_wind_vel_ENU``
     -
   * - ``v_wind_200m``
     - a tool's own column
     - One height of a profile the wind model gives.
   * - ``wind_x``, ``wind_y``, ``wind_z``
     - ``point_wind_vel_ENU``
     -
   * - ``AoAs``, ``side_slip``
     - ``wing_angle_of_attack``, ``wing_sideslip``
     -
   * - ``alpha3``, ``alpha4``
     - a tool's own column
     - Angles of attack of two particles of KPS4.
   * - ``CL2``, ``CD2``
     - ``wing_lift_coefficient``, ``wing_drag_coefficient``
     -
   * - ``aero_force_KA_x``, ``aero_force_KA_y``, ``aero_force_KA_z``
     - ``wing_aero_force_KA``
     -
   * - ``aero_moment_KA_x``, ``aero_moment_KA_y``, ``aero_moment_KA_z``
     - ``wing_aero_moment_KA``
     - About the origin of the wing's KA frame; KPS4 takes it about the point halfway between its tips.
   * - ``aero_force_x``, ``aero_force_y``, ``aero_force_z``
     - ``point_aero_force_ENU``
     -
   * - ``drag_force_x``, ``drag_force_y``, ``drag_force_z``
     - ``point_drag_force_ENU``
     -
   * - ``force_x``, ``force_y``, ``force_z``
     - ``point_force_ENU``
     -
   * - ``set_ext_force_x``, ``set_ext_force_y``, ``set_ext_force_z``
     - ``set_point_force_ENU``
     -
   * - ``spring_force``
     - ``segment_force``
     - Damping is part of it.
   * - ``pulley_len``, ``pulley_vel``
     - ``pulley_rest_length``, ``pulley_vel``
     -
   * - ``twist_angles``, ``twist_vel``
     - ``station_twist``, ``station_twist_rate``
     -
   * - ``flap_angle``
     - ``station_flap_angle``
     -
   * - ``gamma_distribution``
     - ``panel_circulation``
     -
   * - ``var_01`` to ``var_16``
     - a tool's own columns
     - Each with a name and a unit.

From AWETrim
------------

Every quantity of the ``State`` of `AWETrim <https://github.com/awegroup/AWETrim>`_, and those its saved time series add, with the column that takes its place. AWETrim names no compass direction for its ``x`` axis; ``direction_wind`` is the angle from it to the direction the wind blows to. A run whose ``x`` is not east turns its positions and winds into ENU.

.. list-table::
   :header-rows: 1
   :widths: 3 3 5

   * - AWETrim
     - Column
     - What changes
   * - ``t``
     - ``time``
     -
   * - ``distance_radial``, ``angle_elevation``, ``angle_azimuth``
     - ``wing_distance``, ``wing_elevation``, ``wing_azimuth``
     - AWETrim measures the azimuth from ``x``, so it subtracts ``direction_wind``, which is 0 unless a run sets it. Where ``x`` is east, ``angle_azimuth`` is ``wing_azimuth_east``.
   * - ``x``, ``y``, ``z``
     - ``wing_pos_ENU``
     -
   * - ``angle_course``, ``timeder_angle_course``
     - ``wing_course``, ``wing_course_rate``
     - Changes sign: AWETrim's is positive to the left seen from the ground.
   * - ``speed_radial``, ``timeder_speed_radial``
     - ``wing_radial_speed``, ``wing_radial_speed_rate``
     -
   * - ``speed_tangential``, ``timeder_speed_tangential``
     - ``wing_tangential_speed``, ``wing_tangential_speed_rate``
     -
   * - ``length_tether``, ``tether_length``
     - ``tether_rest_length``
     - One name for the unstretched length of either tether model.
   * - ``tension_tether_ground``
     - ``winch_force``
     -
   * - ``tension_tether_kite``
     - ``tether_kite_force``
     -
   * - ``input_steering``
     - ``wing_steering``
     - Changes sign: AWETrim's is positive to the left.
   * - ``input_depower``
     - a tool's own column
     - A tape length or an angle, depending on the kite. ``wing_depower`` is the share of the actuator's range.
   * - ``angle_of_attack``, ``speed_apparent_wind``
     - ``wing_angle_of_attack``, ``wing_apparent_wind_speed``
     -
   * - ``lift_coefficient``, ``drag_coefficient``, ``side_force_coefficient``
     - ``wing_lift_coefficient``, ``wing_drag_coefficient``, ``wing_side_force_coefficient``
     -
   * - ``circulation_distribution``
     - ``panel_circulation``
     -
   * - ``lift_distribution``, ``drag_distribution``, ``angle_of_attack_sections``
     - a tool's own columns
     - One value per panel.
   * - ``loaded_geometry``
     - ``point_pos_ENU``
     - AWETrim's are in its solver's frame.
   * - ``angle_roll``
     - a tool's own column
     - The roll of the lift about the apparent wind, not the attitude of the wing.
   * - ``angle_pitch``, ``angle_yaw``
     - left out
     - AWETrim never sets them. An attitude is ``wing_Q_KA2ENU``.
   * - ``elevation_last_element``, ``azimuth_last_element``
     - a tool's own columns
     - Unknowns of one tether model.
   * - ``s``, ``s_dot``, ``s_ddot``
     - a tool's own columns
     - The parameter of a prescribed path.
   * - ``mechanical_power``
     - left out
     - ``winch_force`` times ``winch_vel``.
   * - ``u``, ``v``, ``w``, ``z``, ``phi``, ``theta``, ``psi``, ``p``, ``q``, ``r`` of a stability analysis
     - left out
     - Small deviations from a trim, in axes fixed at that trim, not a state of the system.

Schema Structure
----------------

.. jsonschema:: ../../src/awesio/schemas/state_schema.yml
   :auto_reference:
