# 009. Datasheet summary

- Status: Accepted
- Date: 2026-12-01
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Each run already saves its results, its plot and how it was run (decision 005), but they sit in separate folders, under each test's own names. The project plan calls for a datasheet summary: one table of what the tests measured on a motor, read together and beside what the manufacturer publishes.

Three things shape it:

- **Published values come with conventions and no uncertainty.** ODrive publishes the BotWheel's speed constant (8.7 rpm/V) in line-to-line amplitude and its torque constant (0.951 N·m/A) per amp of phase amplitude, the same conventions the tests use. It calls all its figures approximate. Lee et al. (2023) note that measured constants commonly differ from datasheets by 5 to 10%. (Added 2026-12-07: their figure, in Sec. III-A2, is for the line-to-line back-EMF, about 5 to 10% above what the datasheet's constant implies; the datasheet's note now says so.)
- **Two tests now measure the same constant.** The torque-constant test gets Kt from the cradle, and the back-EMF test gets it from the voltage, with no sensor in common (decision 007). The datasheet is where the two meet, so it needs a way to say whether they agree.
- **Each test reports a 95% interval from its trials.** These cover random scatter only, until the rig's calibrations are added.

## Options

### Which runs it uses

| Option | For | Against |
| --- | --- | --- |
| The operator picks the run folders | Explicit | A file dialog, and nothing stops two motors being mixed |
| The latest completed run of each test, on the motor of the newest run | No choices to make; follows whatever was tested last; the datasheet names each run it used | An older run is used if its test has not been repeated |
| Every completed run, pooled | More data | Mixes settings and days; each interval comes from its own trials, so summaries do not pool properly |

### Where each line comes from

| Option | For | Against |
| --- | --- | --- |
| The datasheet module knows every test's summary | One place | Every new test means editing it |
| Each test supplies its lines from its saved summary, through a hook with a default of none | The template method's hooks (Lecture 18), as with each test's form and headline; a new test brings its own lines, so adding a test stays one line in `TESTS` (Lecture 19, slide 18) | The datasheet's content is spread over the test modules |

### Its format

| Option | For | Against |
| --- | --- | --- |
| Markdown | Plain text, so it can be tested and compared; tables and plots render in VS Code and on GitHub; pastes into the report | Not a finished document on its own |
| HTML | Opens in any browser | More code for the same content |
| PDF | Looks like a datasheet | Layout code, and its text is hard to test |
| CSV | Opens in a spreadsheet | No plots or notes |

### How values are compared

| With | Option | Why |
| --- | --- | --- |
| A published value | Percent difference | The published value has no stated uncertainty, so there is nothing to combine with |
| Another test | E_n: the difference over the two 95% half-widths combined | ISO 13528's measure for comparing two measurements, each with its own uncertainty: \|E_n\| ≤ 1 means they agree within their intervals |

## Decision

- **The datasheet uses the latest completed run of each test whose motor matches the newest completed run.** A run counts if `run.json` says it completed and `summary.json` exists. The motor is however the rig describes it in `run.json`; for the simulator, that is its parameters.
- **Each test supplies its own lines** through `TestProcedure.datasheet_rows(summary)`, a class method that reads the saved `summary.json`, with a default of no lines. Each line is a `DatasheetRow`: a key, a label, the value, its unit and, when the test gives one, the half-width of its 95% interval.
  - Torque constant: Kt.
  - Back-EMF: Kt as (√3/2)·ke_ll, Kv, ke_ll, Ke, and the THD. Kv and Ke are proportional to ke_ll or its inverse, so they carry its relative interval.
  - Cogging: the peak-to-peak value, the main order and its amplitude, and the drag.
- **Published values** sit beside the lines with the same key, with the percent difference. The BotWheel's are written in `BOTWHEEL_PUBLISHED`, citing ODrive's table. Published values that no test measures yet are listed separately, so the gaps are visible.
- **Two lines with the same key, from different tests, are compared by E_n** (ISO 13528), and the datasheet says whether they agree.
- **Numbers are rounded as NIST advises.** Each interval keeps two significant digits, and its value is rounded to the same decimal place (NIST GLP 9). A value without an interval keeps four significant digits. (Added 2026-12-03 with decision 012: a value keeps at most six significant digits, so an interval far narrower than that, as between noiseless simulated trials, shows as zero instead of a dozen digits.) (Added 2026-12-07: "± 0.00000" read as an interval of zero, so such an interval is now written as less than half of the last digit shown, such as 3.76006 ± < 0.000005. Every test's headline now rounds the same way, with the same function (`rounding.with_interval`); before, each headline had its own fixed decimals and showed, for example, 12.67 ± 0.00 Hz.) (Added 2026-12-12: audit F73. An interval of exactly half the last digit is written as that digit rather than as less than half, a value that rounds to zero is written without a minus sign, the six significant digits are counted after rounding, so 0.9999996 becomes 1.00000, and a negative interval is refused.)
- **It is written as `datasheet.md` in the runs folder**, with notes on the intervals, the conventions and the source of the published values. It also includes each test's method and paper, each run's plot, and a table of the runs it used (folder, start, bench, version and commit). A datasheet made from simulated runs says so at the top.
- **Two ways to make it:** a "Make datasheet" button in the window, which writes it and opens it, and the command `uv run motorbench-datasheet`, for use without the window.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| Hand-written run folders: the latest completed run of each test is chosen; stopped runs, runs without a summary and runs on another motor are left out | The selection rule, with known answers |
| Intervals and values are rounded to two significant digits of the interval, including one that rounds up a decade | NIST GLP 9 |
| E_n is the difference over the combined half-widths; two Kts that differ say so, and two that agree say so | ISO 13528 |
| Kv and Ke carry ke_ll's relative interval | The propagation stated above |
| The datasheet lists published values beside the measured ones, the unmeasured ones apart, each run's plot and folder, and labels simulated runs | What the datasheet promises |
| The command and the window's button write it, or explain why not | Both ways in (Lecture 19, slide 20: the model decides, the GUI explains) |
| Simulator: the three tests, then the datasheet: the two Kts agree, Kv is within 1% of 8.7, and the cogging order is 270 | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, `datasheet.py`, the hook on each test, the button, and the command.
- On the simulated BotWheel, with each test's default protocol:

  | Quantity | Measured | Published |
  | --- | --- | --- |
  | Kt, torque-constant test | 0.95090 ± 0.00027 N·m/A | 0.951 |
  | Kt, back-EMF test | 0.95098 ± 0.00010 N·m/A | 0.951 |
  | Kv | 8.69619 ± 0.00095 rpm/V | 8.7 |
  | Cogging | 0.05127 N·m peak to peak, order 270 | |
  | Drag at 1 rpm | 0.06038 N·m | |

  The two Kts differ by 0.009%, an E_n of −0.30, so they agree.
- On the rig, the intervals must also include calibration: the cradle's (test A1) and the voltage probe's. With scatter alone, E_n is too strict, and a small calibration error shows up as a disagreement. That is useful in itself, since a disagreement points to a calibration to check. (Added 2026-12-04: decision 019 adds the cradle's calibration to the intervals of results from the cradle, and lists the calibration each run used; the voltage probe's is still to come.)
- (Added 2026-12-08: audit UNC-3. E_n takes its two results as independent. When both come from the cradle under one calibration, its W moves them together, and counting it in both intervals in quadrature makes E_n too small: with W = 1% the two Km values would almost never be found to disagree. E_n now takes the shared part out of the difference's variance (GUM, Sec. 5.2.2, Eq. 13): W for Km from Kt, W / 2 for Km from the shorted drag, and W for any two cradle results in the cross-checks. Results under different calibrations, or from other sensors, stay independent. `uncertainty.md` lists each pair.)
- The BotWheel's published values are written in the code. The hardware phase needs a motor file (the rig plan's "DUT file") that keeps a motor's published values and its safety limits together. The rig's description in `run.json` must then name the motor, so its runs can be told apart. (Added 2026-12-07: decision 024 adds motor files, and the datasheet now refuses published values for another motor than the one a rig names.)
- `runs/` is not committed, so the datasheet is made again whenever it is needed. The report takes its tables from one.

## References

- ODrive Robotics. ODrive Motors: BotWheel table (speed constant in line-to-line amplitude, current in phase amplitude, "all performance figures are approximate"). https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html
- ISO 13528:2015, *Statistical methods for use in proficiency testing by interlaboratory comparison*, §9.7, E_n numbers. Formula and interpretation as summarized by NIST, Dataplot reference manual, "ENSCORE". https://itl.nist.gov/div898/software/dataplot/refman2/auxillar/enscore.htm
- NIST (2019). *Rounding expanded uncertainties and calibration values* (GLP 9, NISTIR 6969-2019). https://www.nist.gov/document/glp-9-rounding-20190506pdf
- Lee, U. H., et al. (2023). How to model brushless electric motors for the design of lightweight robotic systems. arXiv:2310.00080. https://arxiv.org/abs/2310.00080
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18; Lecture 18 (template method); Lecture 19, slides 18 and 20.

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
