# Failure modes

What can go wrong during a run, how motorbench notices, what it does, and the test that shows it (audit item SAF-1). Every reaction goes through the safety latch (decision 006): it disables every drive, then ends the test's current wait, and the run folder records why the run stopped. A latched run cannot resume; a new run starts clean.

Drive monitoring covers readings from either drive while at least one is enabled. This includes a motor with open or shorted phases while the absorber turns it. Only an enabled drive needs regular commands or readings to meet its call deadline. Idle readings with both drives off do not trip the latch. The checks at enable and before and after phase measurement still apply.

| Failure | Detected by | Reaction | Shown by |
| --- | --- | --- | --- |
| A current command above the motor's peak | `SafeDrive`, before the command is sent | Refused; the run stops | `test_current_command_above_peak_is_never_sent` |
| A speed command above the limit, or a position that is not a number | `SafeDrive`, before sending | Refused; the run stops | `test_speed_command_above_limit_is_never_sent`, `test_position_command_must_be_a_number` |
| Winding too hot, too fast, bus voltage outside its window | Each monitored reading against that drive's limits | Stop at that reading | `test_reading_out_of_limits_stops_the_drive`; `test_motor_that_starts_hot_stops_on_temperature` (SIL), which starts below the limit and trips mid-run (audit F91), and `test_hot_shorted_motor_stops_the_absorber` (SIL) |
| A missing or non-finite reading, such as a dead thermistor, lost value, or infinite field | Non-finite value in a monitored drive reading or a cradle sample | Stop at that reading | `test_reading_out_of_limits_stops_the_drive` (NaN cases), `test_infinite_drive_readings_stop_the_drive`, `test_non_finite_cradle_samples_or_timestamps_trip_the_run` |
| A motor already hot when the drive is enabled | `SafeDrive.enable()` | Refused | `test_hot_motor_is_not_enabled` |
| Overload over time, above the continuous current | I²t on the measured current (Copley's method) | Stop once the allowance is spent; never at the continuous current | `test_i2t_allows_the_rated_time_above_continuous`, `test_i2t_never_stops_the_continuous_current` |
| The rotor lock slips | Speed above 2 rad/s in any locked test | Stop at the first reading | `test_unlocked_rotor_stops_at_the_first_reading` (SIL) |
| The program stalls while a drive is on | More than 0.5 s between calls to the drive | Stop | `test_long_gap_between_calls_stops_an_enabled_drive` |
| One drive trips | The shared latch | Both drives stop | `test_a_trip_in_the_absorber_stops_both_drives`, `test_a_trip_in_the_motor_stops_the_absorber_too` |
| The operator presses STOP or Esc | The window, from its own thread | Every drive off before `stop()` returns; the run ends as stopped | `test_stop_disables_the_drives_and_ends_every_test` (all 18 tests), `test_stop_from_another_thread_stops_both_drives` |
| The window is closed during a run | `closeEvent` | Stop, "window closed" | `test_closing_stops_a_running_test` |
| An error inside a test | `record_run` | Drives off; the folder records the error | `test_an_error_in_a_test_is_reported`, `test_record_run_notes_how_a_failed_run_ended` |
| The rig is not set up for the test | `check_rig()`, before anything moves | Refused before a run folder is made | `test_a_wrong_rig_is_refused_before_a_folder_is_made` |
| Measuring the phases with the drive on, too much current, a winding hot afterwards, or STOP before or during calibration | `SafeDrive.measure_phase()` | The latch blocks the start, or the drive is disabled concurrently and again in `finally` before stopping | `test_the_phases_are_measured_with_the_drive_off`, `test_a_measuring_current_above_continuous_is_never_used`, `test_a_winding_too_hot_after_measuring_stops_the_run`, `test_stop_before_phase_start_blocks_energizing`, `test_stop_during_measure_phase_reissues_disable_and_raises` |
| Phases shorted while the drive would drive them | The simulated drive refuses to enable; the shorted current cannot be read, so the absorber is capped at 55 rpm for the BotWheel (decision 021) | Refused | `test_the_drive_stays_off_while_the_phases_are_shorted`, `test_it_needs_an_operator_the_driven_rig_and_a_capped_speed` |
| The rotor relocked too near another angle, or not turned at all (decision 027) | The drive's angle reading after each relock | Asked again until it is within half a spacing of the angle; the reading is kept in the run folder | `test_a_rotor_left_where_it_was_is_asked_for_again` |
| The lock moved while the drive is on | The simulated operator | Refused | `test_the_operator_moves_the_lock_only_with_the_drive_off` |
| The current probe is on a phase that carries no current | Its share of the step below 0.3 | The test stops and says to move it | `test_a_probe_on_a_phase_that_carries_nothing_stops_it` (SIL) |
| The cradle near its load cells' range (decision 031) | Overlapping raw blocks during waits and each recorded block, against 90% of the rig file's full scale | Every drive off; the run stops with the reading | `test_cradle_fault_during_settling_stops_within_two_ticks`, `test_a_sample_past_90_percent_trips_the_run_and_raises`, `test_the_rig_file_narrows_the_bus_guards_the_cradle_and_is_named` |
| The E-stop pressed, the guard open or the shaft lock wrong at the start (decision 032) | `check_rig()` reads the hub's switches | Refused before a run folder is made | `test_a_start_the_switches_dont_allow_is_refused` |
| A rig file says the bench has interlocks, but the rig gives none | `Run`, before anything moves | Refused | `test_a_rig_file_with_interlocks_needs_a_rig_that_reads_them` |
| A drive goes silent or stamps readings ahead of the clock beyond the rig file's timeout | Each monitored drive reading | Stop at that reading | `test_a_silent_drive_stops_the_run`, `test_a_future_drive_timestamp_stops_the_run`, `test_passive_motor_limits_apply_only_while_absorber_runs` |
| The hub goes silent, returns an empty block, or stamps samples ahead of the clock beyond the timeout | Each recording and the 0.1 s cradle checks | Every drive off; the run stops | `test_a_silent_cradle_trips_the_run`, `test_an_empty_block_trips_the_run`, `test_a_future_cradle_timestamp_trips_the_run` |
| A setting above the motor's limits, such as a current over its continuous rating (decision 030), or inconsistent motor and rig limits | `Run` and `SafetyLimits`, before anything moves | Refused before a run folder is made, naming the setting or window | `test_a_setting_above_the_motors_limit_is_refused_before_a_folder`, `test_safety_limits_reject_inconsistent_current_or_bus_window`, `test_disjoint_bus_window_is_refused_before_a_folder` |
| One drive's `disable()` fails during STOP or a trip (audit F75) | `SafetyLatch.trip()`, `Run.stop()`, `SafeDrive._disable()`, and window shutdown | Remaining drives still disable, clock stop is requested in `finally`, limit checks stay active on the failing drive, and shutdown still joins the worker | `test_a_failing_disable_still_stops_other_drives_and_keeps_limits`, `test_run_stop_requests_clock_stop_even_when_disable_fails`, `test_close_joins_worker_even_when_drive_disable_fails`, `test_stop_button_reports_when_disable_fails` |
| The shaft lock or guard left open after a mid-run operator step (decisions 027 and 032, audit F81) | `TorqueConstantTest` relock loop and `ShortedDragTest` post-shorting `check_interlocks()` | `TorqueConstantTest` re-prompts until the shaft lock is engaged; `ShortedDragTest` refuses to re-enable the absorber with the guard open | `test_relock_reasks_until_the_shaft_lock_is_in`, `test_shorted_drag_refuses_to_restart_with_guard_open` |

## Not covered yet

Drive monitoring covers readings from either drive while at least one is enabled. This includes a motor with open or shorted phases while the absorber turns it. Only an enabled drive needs regular commands or readings to meet its call deadline. Idle readings with both drives off do not trip the latch. The checks at enable and before and after phase measurement still apply.

| Failure | Plan | Finding |
| --- | --- | --- |
| A switch opened during a run, such as the guard | The hub drops the drives' enables itself; software checks the switches at a test's start and again after an operator step during a run (audit F81) | SAF-3, rig |
| The PC stops entirely | The hub's heartbeat drops the drives' enables after 100 ms; ODrive's own watchdog | RT-10, rig |

Runs on two units of the same model can be mistaken for one series. Decision 035 separates the datasheet and measured Kt by unit, motor file and bench. An incorrect ID still requires operator review.

An archived or restored form can exceed present limits. Review reports file differences and adjusted values. Session restoration rejects inadmissible values, and Start repeats the equipment checks (decision 036).

A completed rig check with a failed band counts as failed. Missing checks, an unavailable calibration or missing measured Kt produce separate warnings before Start (decision 037). A stopped repeat remains visible even when the datasheet retains an earlier result.

The numbered panel keeps the requested action beside Continue while STOP and Esc remain available. Each rig check exposes failed bands in the window. The setting source identifies a previous measurement even when its value resembles a default (decision 038).

An active close request keeps the test running until the operator confirms the stop. STOP and Esc remain available. A new motor file cannot overwrite an existing one. Unsupported models cannot replace the simulated BotWheel. The window report excludes runs with a different or missing rig digest when a rig file is selected. A missing plot is identified in the report (decision 038).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.
