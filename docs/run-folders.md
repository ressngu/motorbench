# Run folders

What a run folder holds, name by name (audit item DAT-2). The user manual's "Results" section says what each file is for; this page lists the names inside them, so that a run analyzed years from now can be read without the code. The names are also a format: the datasheet, the calibration lookup and the inertia test read older runs' `summary.json` by these keys, so renaming one breaks every run saved before.

Two sets of tests hold the names to this page. The software-in-the-loop tests check every run they complete: each key in its `summary.json` and each column in its CSV files must be listed here, and every key listed under "Always" must be there. The unit tests read 18 runs saved by v0.25.0 (`tests/data/runs-0.25.0`) and check them the same way, and that the datasheet, the calibration lookup and the measured-Kt lookup still read them.

When two attempts start in the same second, the numeric suffix of the folder name determines their order. The suffix `_10` follows `_9`. Unit IDs that differ only in case cannot safely share a datasheet directory. A legacy run without a motor file can supply a measured torque constant only while the unassigned archive has no motor digest, including on stopped attempts (decision 035).

## Names and units

A key or column ends in its unit. Inside the files every quantity is in SI units, with temperatures in °C (`conventions.md`), except where the unit in the name says otherwise.

| Ending | Unit | Ending | Unit |
| --- | --- | --- | --- |
| `_s`, `_ms`, `_min` | s, ms, min | `_hz`, `_db`, `_deg` | Hz, dB, degrees |
| `_a` | A, the q-axis current (`conventions.md`) | `_pct` | percent |
| `_v`, `_w` | V, W | `_c` | °C |
| `_ohm`, `_h`, `_mh` | Ω, H, mH | `_k_w`, `_j_k` | K/W, J/K |
| `_nm`, `_nm_a` | N·m, N·m per A | `_kg`, `_kg_m2` | kg, kg·m² |
| `_nm_s_rad`, `_nm_rad` | N·m·s/rad, N·m/rad | `_nm_sqrt_w` | N·m/√W |
| `_rad`, `_rad_s` | rad, rad/s | `_rpm`, `_rpm_v` | rpm, rpm per volt |
| `_v_s_rad` | V·s/rad | `_vrms_krpm` | V rms line to line per 1000 rpm |

`_ci95` before the unit marks the half-width of the value's 95% interval, in the same unit: `kt_ci95_nm_a` belongs to `kt_nm_a`. A level at the end, such as `_10a`, names the current step the value was measured at.

Names without a unit are counts, ratios or flags: `r_squared`, `fit_r2`, `min_fit_r2`, `friction_r2`, `thd` and `smallest_projection` are ratios; `lock_angles`, `points`, `envelope_points`, `frequencies_used`, `coherent_frequencies`, `failed` and the `_order` and `harmonic` keys are counts; `flat_is_lower_bound` is 1 or 0. The loop tests' `sine_amplitude` and `step_size` are in rpm for the speed loops and in degrees for the position loops, as their forms show them.

## Configuration archive (added in v1.3.0)

When the corresponding files were supplied, `motor.toml` and `rig.toml` contain their UTF-8 text as loaded, with LF line endings. The SHA-256 values in `run.json` cover this text. The copies precede the measurements and survive a stopped run. Older folders and programmatic benches without files can lack these copies. Opening a run never applies archived limits (decision 036).

## run.json

| Field | What it holds |
| --- | --- |
| `format` | The folder's format, 2 since v0.24.0. A run in a newer format is refused (decision 031) |
| `test` | The test's short name, as below |
| `settings` | Every setting, by its parameter name and in the unit the window's form shows for it: SI for most, but rpm, degrees, minutes and milliseconds where the name says so (audit F80) |
| `rig`, `configuration` | The bench as the rig describes itself, the simulator's seed among it, and its setup: locked, free, driven or loaded |
| `limits`, `absorber_limits`, `current_convention` | The safety limits in force, and how currents are stated |
| `motorbench_version`, `git_commit`, `python_version`, `packages` | What made the run; the commit ends in `+dirty` if the code had changes. The abbreviated revision on both sheets retains this suffix |
| `unit` | Added in v1.3.0. The object holds `id` and `label`. An absent unit means `unassigned` with an empty label (decision 035). |
| `motor_file`, `rig_file` | Each file's name and SHA-256; the rig file also records the cradle's arm and load cells, and `positive`, the way positive turns, when the file gives it |
| `cradle_calibration` | The calibration run the cradle's readings went through (including the rig file's quantization step `resolution_nm` since v1.1.0, defaulting to 0.0 for older runs; audit F30), or null |
| `started`, `finished` | ISO 8601 times with the computer's offset |
| `outcome` | `completed` (written atomically only after `plot.png` and `summary.json` succeed; audit F78), `stopped:` and the reason, or `interrupted`. Same-second folder collisions append `_2`, `_3`, and so on, and `completed_runs()` skips folders with corrupt JSON |
| `timing` | `ticks`, `late_max_ms`, `late_p9999_ms` and `late_over_period`: how late the run's periodic loops woke (decision 029) |

## Readings

| File | Columns |
| --- | --- |
| `drive_states.csv`, `absorber_states.csv` | `t_s`, `iq_a`, `speed_rad_s`, `angle_rad`, `vbus_v`, `temp_c`, `ibus_a` |
| `torque_samples.csv` | `t_s`, `torque_nm` |
| `voltage_samples.csv` | `t_s`, `voltage_v` |
| `angle_samples.csv` | `t_s`, `angle_rad` |
| `current_samples.csv` | `t_s`, `current_a` |

## Each test's keys

Each test lists the keys of its `summary.json` and the columns of its `trials.csv`. Keys under "Always" are in every completed run. Keys under "Each" repeat, with `{n}` standing for a number. Keys under "When" are left out when the run cannot give them, as when a loop's gain never falls 3 dB within the frequencies tried.

### `torque_constant`

- Always: `kt_nm_a`, `kt_ci95_nm_a`, `intercept_nm`, `r_squared`, `lock_angles`, `kt_ripple_pct`, `kt_ripple_ci95_pct`
- Each lock angle `{n}`, from 1: `electrical_angle_{n}_deg`, `kt_angle_{n}_nm_a`, `kt_angle_{n}_ci95_nm_a`
- `trials.csv`: `start_s`, `commanded_a`, `current_a`, `torque_nm`, `angle` (the lock angle, from 1), `electrical_deg`

### `phase`

- Always: `phase_resistance_ohm`, `phase_resistance_ci95_ohm`, `phase_inductance_mh`, `phase_inductance_ci95_mh`, `lowest_temp_c`, `highest_temp_c`, `calibration_current_a`
- `trials.csv`: `trial`, `resistance_ohm`, `inductance_h`, `temp_c`, `resistance_25c_ohm`

### `back_emf`

- Always: `ke_ll_v_s_rad`, `ke_ci95_v_s_rad`, `intercept_v`, `r_squared`, `ke_forward_v_s_rad`, `ke_reverse_v_s_rad`, `kv_rpm_v`, `ke_vrms_krpm`, `kt_nm_a`, `kt_ci95_nm_a`, `thd`, `thd_top_harmonic`
- `trials.csv`: `start_s`, `commanded_rad_s`, `speed_rad_s`, `amplitude_v`, `thd`, `periods`, `top_harmonic`

### `cogging`

- Always: `peak_to_peak_nm`, `dominant_order`, `dominant_amplitude_nm`, `dominant_ci95_nm`, `drag_nm`, `offset_nm`, `max_order`, `above_band_order`, `above_band_nm`, `speed_rpm`, `speed_ripple_rad_s`, `speed_ripple_ci95_rad_s`, `speed_ripple_quadrature_rad_s`
- `trials.csv`: `start_s`, `pass`, `trial`, `direction` (+1 or −1), `speed_rpm`, `mean_nm`, `ripple_nm`

### `shorted_drag`

- Always: `damping_nm_s_rad`, `damping_ci95_nm_s_rad`, `km_nm_sqrt_w`, `km_ci95_nm_sqrt_w`, `fit_r2`, `largest_drag_nm`, `largest_drag_speed_rpm`, `temp_range_c`
- When the drag curvature resolves a positive electrical time constant L/R (audit F54): `time_constant_ms`, `time_constant_ci95_ms`, `peak_drag_nm`, `peak_drag_speed_rpm`
- `trials.csv`: `shorted` (1 or 0), `command_rad_s`, `speed_rad_s`, `torque_nm`, `temp_c`

### `thermal`

- Always: `continuous_current_a`, `continuous_ci95_a`, `peak_current_20s_a`, `peak_current_20s_ci95_a`, `rated_c`, `tau_winding_s`, `tau_motor_s`, `r_wh_k_w`, `r_wh_ci95_k_w`, `r_ha_k_w`, `r_ha_ci95_k_w`, `c_w_j_k`, `c_w_ci95_j_k`, `c_h_j_k`, `c_h_ci95_j_k`, `air_c`, `resistance_ohm`, `rms_error_k`, `max_temp_c`
- `trials.csv`: `time_min`, `current_a`, `temp_c`

### `speed_loop`, `position_loop`, `speed_loop_load` and `position_loop_load`

- Always: `frequencies_used`, `min_fit_r2`, `sine_amplitude`, `step_size`, `outside_delay_ms`
- When every trial gives it: `bandwidth_hz`, `bandwidth_ci95_hz`, `crossover_hz`, `crossover_ci95_hz`, `phase_margin_deg`, `phase_margin_ci95_deg`, `phase_crossover_hz`, `phase_crossover_ci95_hz`, `gain_margin_db`, `gain_margin_ci95_db`, `rise_time_s`, `rise_time_ci95_s`, `overshoot_pct`, `overshoot_ci95_pct`, `settling_time_s`, `settling_time_ci95_s`, `steady_error_pct`, `steady_error_ci95_pct`, `dss_pct`, `dss_ci95_pct`
- When a load step is set: `load_nm`, `load_dip_rad_s` (speed loops), `load_dip_ci95_rad_s`, `load_dip_rad` (position loops), `load_dip_ci95_rad`, `load_recovery_s`, `load_recovery_ci95_s`
- `trials.csv`: `trial`, `frequency_hz`, `gain_db`, `phase_deg`, `fit_r2`

### `inertia_friction`

- Always: `inertia_kg_m2`, `inertia_ci95_kg_m2`, `coulomb_friction_nm`, `coulomb_friction_ci95_nm`, `viscous_friction_nm_s_rad`, `viscous_friction_ci95_nm_s_rad`, `friction_r2`, `frequencies_used`
- `trials.csv`: `command_rad_s`, `speed_rad_s`, `torque_nm`

### `disturbance`

- Always: `frequencies_used`, `min_fit_r2`
- When every trial gives it: `vri_rad`, `vri_ci95_rad`, `min_stiffness_nm_rad`, `min_stiffness_ci95_nm_rad`, `min_stiffness_freq_hz`, and `min_stiffness_freq_ci95_hz` (the frequency interval is omitted when any trial's minimum falls on an endpoint of the kept frequencies; audit F63)
- `trials.csv`: `trial`, `frequency_hz`, `stiffness_db`, `fit_r2`

### `efficiency_map`

- Always: `points`, `envelope_points`, `top_torque_nm`, `temp_range_c`, `bus_v`, `bus_range_v`
- When the map reaches it: `nominal_speed_rpm`, `nominal_torque_nm`, `peak_efficiency_pct`, `peak_efficiency_speed_rpm`, `peak_efficiency_torque_nm`
- When the points' sub-windows give them (audit F24; runs before v1.1.0 have none): `nominal_speed_ci95_rpm`, `nominal_torque_ci95_nm`, `peak_efficiency_ci95_pct`
- `trials.csv`: `command_rad_s`, `command_a`, `speed_rad_s`, `iq_a`, `torque_nm`, `input_w`, `output_w`, `temp_c`, `bus_v`, `efficiency_pct`, `efficiency_ci95_pct` (added in v1.1.0, audit F24; NaN for a recording too short to split), `saturated` (1 or 0)

### `calibration`

- Always: `sensitivity_pos`, `sensitivity_ci95_pos`, `sensitivity_neg`, `sensitivity_ci95_neg` (the cradle's reading per newton-metre of reference torque, each way), `uncertainty_pct`, `reversibility_pct`, `repeatability_pct`, `fit_error_pct`, `zero_error_nm`, `resolution_nm`, `temp_range_c`
- `trials.csv`: `direction` (+1 or −1), `series`, `rising` (1 or 0), `mass_kg`, `reference_nm`, `reading_nm`, `temp_c`

### `cradle_resonance`

- Always: `gain_nm_a`, `gain_ci95_nm_a`, `flat_hz`, `flat_is_lower_bound`, `coherent_frequencies`, `rms_current_a`
- When a mode is found: `natural_hz`, `natural_ci95_hz`, `damping_ratio`, `damping_ci95`

### `current_step`

- Always: `smallest_step_a`, `torque_per_amp_nm_a`, `torque_per_amp_ci95_nm_a`, `largest_overshoot_pct`, `smallest_projection`
- When raw steady-state normalized probe noise is at most 2% (SNR at least 50; audit F61): `bandwidth_hz`, `bandwidth_ci95_hz`, and per-level `rise_time_ms_{n}a`, `rise_time_ci95_ms_{n}a`
- Each level `{n}` in amperes: `overshoot_pct_{n}a`, `settling_ms_{n}a`, `torque_per_amp_nm_a_{n}a`, `torque_per_amp_ci95_nm_a_{n}a`
- Each level `{n}` above the smallest: `torque_per_amp_ratio_{n}a`, `torque_per_amp_ratio_ci95_{n}a`
- `trials.csv`: `trial`, `level_a`, `command_s`, `rise_time_ms`, `overshoot_pct`, `settling_ms`, `bandwidth_hz`, `projection`, `current_a`, `torque_per_amp_nm_a`

### `rig_check_locked`

- Always: `clock_wait_s`, `drive_lag_s`, `cradle_rate_hz`, `cradle_lag_s`, `cradle_span_s`, `cradle_zero_nm`, `drive_current_pos_a`, `torque_per_amp_pos_nm_a`, `drive_current_neg_a`, `torque_per_amp_neg_nm_a`, `failed`
- Since v1.1.0 (audit F86): `drive_temp_c`

### `rig_check_driven`

- Always: `clock_wait_s`, `drive_lag_s`, `absorber_lag_s`, `absorber_speed_rad_s`, `motor_speed_rad_s`, `encoder_speed_rad_s`, `encoder_rate_hz`, `encoder_lag_s`, `encoder_span_s`, `voltage_amplitude_v`, `voltage_rate_hz`, `voltage_lag_s`, `voltage_span_s`, `failed`

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity, GPT-6.3 Astra and GPT-6 in Codex; reviewed and edited by me.
