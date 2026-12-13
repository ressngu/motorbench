# 019. Applying the cradle calibration

- Status: Accepted
- Date: 2026-12-04
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Decision 018 calibrates the cradle: a sensitivity S for each side, and an expanded uncertainty W (k = 2), relative to the reading, from 20 to 100% of the top torque. Nothing uses them yet. The torque-constant and cogging tests still read the cradle as if it were perfect, and the datasheet's intervals cover the trials' scatter only (decision 009). Decision 016 chose how the calibration reaches torque results: a `CalibratedTorqueSensor` around the cradle, as `SafeDrive` wraps a drive (decision 006), with `run.json` naming the calibration and the datasheet adding its uncertainty.

That leaves four choices: which calibration a run uses, how S corrects a reading, how W joins an interval, and what happens below the calibrated range.

## Options

### Which calibration a run uses

| Option | For | Against |
| --- | --- | --- |
| The newest in the runs folder | Simplest | A simulated calibration would correct the rig's runs, and the reverse |
| The newest on the same kind of bench with the same motor, as the datasheet groups runs by motor | The masses are hung with the motor in the cradle, so the calibration is of that mounting | Moving the motor in the cradle, without changing it, does not show |
| One the operator picks in the window | Full control | One more setting to get wrong, and the window needs a list of calibrations |

### How S corrects a reading

| Option | For | Against |
| --- | --- | --- |
| The two sides' mean | One number | The two sides are different load paths (decision 018), and their S may differ |
| Each side's own S, by the reading's sign | What was measured | A reading near zero, as in cogging, switches between the two |

### How W joins an interval

| Option | For | Against |
| --- | --- | --- |
| W × the value, added in quadrature to the trials' 95% half-width | Both are 95% half-widths; it agrees with the GUM's combination (Sec. 5.1.2) whenever either term dominates | Between those, it simplifies the GUM, which would divide each by its own coverage factor first |
| The GUM's combination of standard uncertainties, with Welch–Satterthwaite degrees of freedom | Exact | W comes with k = 2 and no degrees of freedom, so they would have to be assumed |
| Left out | Nothing to change | E_n then flags a cradle's calibration error as a disagreement (decision 009) |

### Torque below the calibrated range

| Option | For | Against |
| --- | --- | --- |
| Correct it by the same S and add the same W, and say on the datasheet that it lies below the range | Every cradle reading is treated alike; the reader is told | Assumes the cradle is linear down to zero, which the calibration did not check |
| Leave it uncorrected | Nothing assumed | Torque in one run would be corrected or not depending on its size |
| A second calibration with lighter masses | Covers cogging's 0.05 N·m | Needs masses of a few grams and a way to choose between two calibrations |

## Decision

- **Which tests.** `TestProcedure` gains `calibrated_cradle`, off by default. The torque-constant and cogging tests turn it on. The calibration leaves it off, since it must read the cradle raw.
- **Which calibration.** `latest_calibration(root, rig_info)` returns the newest completed calibration in the runs folder whose rig has the same `type` and `motor`. Other settings, such as the simulator's seed or configuration, do not matter. It never expires: calibrate again after the cradle or the motor's mounting changes.
- **`CradleCalibration`.** What a saved calibration found: its run folder's name, S for each side, W, and the range calibrated, from the lowest step to the top. It is read from the calibration's `run.json` settings and `summary.json`, and refuses an S that is not positive.
- **`CalibratedTorqueSensor`.** For a test with `calibrated_cradle`, `Run` wraps the cradle in it when a calibration applies. `tare()` passes through; `read_block()` divides each tared sample by S of its sign. The test sees an ordinary `TorqueSensor`.
- **The record.** `run.json` gains `cradle_calibration` for these tests: the calibration's values, or null when none applied.
- **The datasheet.** `DatasheetRow` gains `from_cradle`, true for values proportional to the cradle's readings: Kt from the torque-constant test, and the cogging test's peak-to-peak, amplitude and drag. For a run with a calibration, W × the value is added in quadrature to each such row's interval, before E_n and Km use it. A row with no interval keeps none, so that every ± stays a whole 95% interval. A new "Cradle correction" table, beside the table of runs, gives, for each cradle test's run, the calibration it used, or says it had none, and notes that W was found over the calibrated range only.
- **Reading runs back.** `SavedRun` and `completed_runs()` move from `datasheet.py` to `run_folder.py`, which now reads run folders as well as writing them, and the datasheet imports them. This keeps `latest_calibration` out of the datasheet, which imports the window's test list.
- **Below the range,** the same S and W apply, and the datasheet says so. A second, low-range calibration waits until the rig shows whether cogging needs it.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| A reading of +1.02 and one of −0.98 correct to ±1 with S = 1.02 and 0.98; an S of 0, −1 or NaN is refused | The correction by sign |
| A saved calibration of 5 kg at 150 mm in five steps gives 1.47 to 7.36 N·m | The range |
| The calibrated cradle tares the cradle once and corrects both samples | The wrapper |
| Only the torque-constant and cogging tests are corrected | Which tests |
| The newest completed calibration on the same bench and motor is found; a stopped one, another motor's and another bench's are skipped; the seed does not matter; an empty folder gives none | Which calibration |
| A torque-constant run with S = 2 finds half of Kt, and `run.json` names the calibration; with none, it records null; the phase test is not wrapped | The run |
| Kt's 0.0027 and 1% of 0.9509 make 0.0099; the back-EMF test's Kt and an uncalibrated cogging run keep theirs; the table lists both runs; with no cradle test there is no table | The datasheet |
| Simulator: a cradle 2% high reads Kt 2% high; after a calibration in the same runs folder, Kt is within 0.2% of the simulator's, and the datasheet names the calibration | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, the correction, the datasheet's table, the documents and the tests. Torque results change once a calibration exists, and `run.json` gains a field, so the version becomes 0.11.0. No test is added.
- On a simulated cradle 2% high with 2 mN·m of hysteresis (seed 1, default settings), Kt reads 0.9695 N·m/A uncorrected, 1.95% above the simulator's 0.951. After a calibration (S = 1.0192 on both sides, W = 0.44%), it reads 0.9512, 0.025% above. Its datasheet interval grows from ± 0.00032 to ± 0.0042: the cradle's calibration, not the trials, now limits Kt. Against the back-EMF test's Kt (0.95098 ± 0.00010), which no cradle touches, E_n falls from 55, a disagreement, to 0.06.
- A run made before a calibration stays uncorrected; run the cradle tests again after calibrating. The datasheet's table shows which runs were corrected.
- (Added 2026-12-08: decision 031 matches a calibration by the rig file's cradle setup, its arm and load cells, instead of the motor (audit F1), and lets it apply only within the rig file's recalibration interval. The classes moved from `calibration.py` to `cradle.py` (audit F23).)
- `torque_samples.csv` holds the samples as the test read them, corrected. Multiplying each by S of its sign, from `run.json`, gives back the raw readings.
- `summary.json` keeps the trials' interval alone, as before; only the datasheet adds W. The window's headline is the summary's.
- Cogging's torques, about 0.05 N·m, lie below the calibrated 1.47 to 7.36 N·m. Their correction assumes the cradle is linear down to zero, and W may not cover its error there. (Added 2026-12-12: audit F30 added `resolution_nm` to `CradleCalibration`, populated from the rig file's `[cradle] resolution_nm` quantization step δ and defaulting to 0.0 for older runs and the simulator. In `datasheet.with_cradle()`, only this systematic quantization step δ enters `cogging_amplitude_nm` in quadrature as its k = 2 expanded half-width 2 · δ / (2√3) = δ / √3 per JCGM 100:2008 Sec. 4.3.7, propagating automatically into the drag-corrected cogging row. Calibration's fluctuation-based r is excluded because the white noise it measures is already captured in `dominant_ci95_nm`, so including it would double-count noise. On the simulator δ is 0.0, so no simulated cogging interval moves.)

## References

- EURAMET (2007). Guidelines on the calibration of static torque measuring devices, cg-14 v.01. Sec. 4.4.6.7 (fit through zero). https://www.euramet.org/Media/docs/Publications/calguides/previous_versions/EURAMET-cg-14.01_Static_Torque_Measuring_Devices.pdf
- JCGM 100:2008. Evaluation of measurement data: Guide to the expression of uncertainty in measurement (GUM). Sec. 5.1.2, Annex G.
- ISO 13528:2015. *Statistical methods for use in proficiency testing by interlaboratory comparison*. §9.7 (E_n numbers).
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude and Gemini 4 Neon in Antigravity; I made the decisions and reviewed the text.
