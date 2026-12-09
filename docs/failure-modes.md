# Failure modes

What can go wrong during a run, how motorbench notices, what it does, and the test that shows it (audit item SAF-1). Every reaction goes through the safety latch (decision 006): it disables every drive, then ends the test's current wait, and the run folder records why the run stopped. A latched run can't resume; a new run starts clean.

| Failure | Detected by | Reaction | Shown by |
| --- | --- | --- | --- |
| A current command above the motor's peak | `SafeDrive`, before the command is sent | Refused; the run stops | `test_current_command_above_peak_is_never_sent` |
| A speed command above the limit, or a position that isn't a number | `SafeDrive`, before sending | Refused; the run stops | `test_speed_command_above_limit_is_never_sent`, `test_position_command_must_be_a_number` |
| Winding too hot, too fast, bus voltage outside its window | Every reading, against the motor file's limits | Stop at that reading | `test_reading_out_of_limits_stops_the_drive` |
| A missing reading: a dead thermistor, a lost value | NaN in any reading | Stop at that reading | `test_reading_out_of_limits_stops_the_drive` (NaN cases) |
| A motor already hot when the drive is enabled | `SafeDrive.enable()` | Refused | `test_hot_motor_is_not_enabled`; `test_motor_that_starts_hot_stops_on_temperature` (SIL) |
| Overload over time, above the continuous current | I²t on the measured current (Copley's method) | Stop once the allowance is spent; never at the continuous current | `test_i2t_allows_the_rated_time_above_continuous`, `test_i2t_never_stops_the_continuous_current` |
| The rotor lock slips | Speed above 2 rad/s in any locked test | Stop at the first reading | `test_unlocked_rotor_stops_at_the_first_reading` (SIL) |
| The program stalls while a drive is on | More than 0.5 s between calls to the drive | Stop | `test_long_gap_between_calls_stops_an_enabled_drive` |
| One drive trips | The shared latch | Both drives stop | `test_a_trip_in_the_absorber_stops_both_drives`, `test_a_trip_in_the_motor_stops_the_absorber_too` |
| The operator presses STOP or Esc | The window, from its own thread | Every drive off before `stop()` returns; the run ends as stopped | `test_stop_disables_the_drives_and_ends_every_test` (all 18 tests), `test_stop_from_another_thread_stops_both_drives` |
| The window is closed during a run | `closeEvent` | Stop, "window closed" | `test_closing_stops_a_running_test` |
| An error inside a test | `record_run` | Drives off; the folder records the error | `test_an_error_in_a_test_is_reported`, `test_record_run_notes_how_a_failed_run_ended` |
| The rig isn't set up for the test | `check_rig()`, before anything moves | Refused before a run folder is made | `test_a_wrong_rig_is_refused_before_a_folder_is_made` |
| Measuring the phases with the drive on, too much current, or a winding hot afterwards | `SafeDrive.measure_phase()` | Refused, or the run stops | `test_the_phases_are_measured_with_the_drive_off`, `test_a_measuring_current_above_continuous_is_never_used`, `test_a_winding_too_hot_after_measuring_stops_the_run` |
| Phases shorted while the drive would drive them | The simulated drive refuses to enable; the shorted current can't be read, so the absorber is capped at 7 rad/s (decision 021) | Refused | `test_the_drive_stays_off_while_the_phases_are_shorted`, `test_it_needs_an_operator_the_driven_rig_and_a_capped_speed` |
| The rotor relocked too near another angle, or not turned at all (decision 027) | The drive's angle reading after each relock | Asked again until it is within half a spacing of the angle; the reading is kept in the run folder | `test_a_rotor_left_where_it_was_is_asked_for_again` |
| The lock moved while the drive is on | The simulated operator | Refused | `test_the_operator_moves_the_lock_only_with_the_drive_off` |
| The current probe is on a phase that carries no current | Its share of the step below 0.3 | The test stops and says to move it | `test_a_probe_on_a_phase_that_carries_nothing_stops_it` (SIL) |
| The cradle near its load cells' range (decision 031) | Every raw torque block, against 90% of the rig file's full scale | Every drive off; the run stops with the reading | `test_a_sample_past_90_percent_trips_the_run_and_raises`, `test_the_rig_file_narrows_the_bus_guards_the_cradle_and_is_named` |
| The E-stop pressed, the guard open or the shaft lock wrong at the start (decision 032) | `check_rig()` reads the hub's switches | Refused before a run folder is made | `test_a_start_the_switches_dont_allow_is_refused` |
| A rig file says the bench has interlocks, but the rig gives none | `Run`, before anything moves | Refused | `test_a_rig_file_with_interlocks_needs_a_rig_that_reads_them` |
| A drive goes silent: its newest reading older than the rig file's timeout | Every reading of an enabled drive | Stop at that reading | `test_a_silent_drive_stops_the_run` |
| The hub goes silent: the cradle's newest sample too old | Every torque block | Every drive off; the run stops | `test_a_silent_cradle_trips_the_run` |
| A setting above the motor's limits, such as a current over its continuous rating (decision 030) | `Run`, before anything moves | Refused, naming the setting and the limit | `test_a_setting_above_the_motors_limit_is_refused_before_a_folder` |

## Not covered yet

| Failure | Plan | Finding |
| --- | --- | --- |
| A switch opened during a run, such as the guard | The hub drops the drives' enables itself; software checks only at the start | SAF-3, rig |
| The PC stops entirely | The hub's heartbeat drops the drives' enables after 100 ms; ODrive's own watchdog | RT-10, rig |

AI usage: drafted with Claude; reviewed and edited by me.
