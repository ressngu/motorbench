# 020. Efficiency map and envelope

- Status: Accepted
- Date: 2026-12-04
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The rig plan's C1 and C2 map the motor's efficiency and its torque–speed envelope. Decision 016 planned the test as its third follow-up. In that plan, the absorber holds each speed while the motor sweeps its current. Output is the cradle's torque times the speed, and input is the bus voltage times the bus current. The simulated drive already holds its current within its voltage and reports the bus current (decision 016), and the cradle's readings are now corrected by its calibration (decision 019).

Two papers map a motor this way:
- **Hsieh et al. (2023, Sec. 2.2).** A servo regulates each speed, from 0 to 1500 rpm in 100 rpm steps, while the motor under test is current-controlled, from 0 to 50 A in 5 A steps. Each point runs 3.5 s, and the first and last 20% are trimmed. The motor then cools below 25 °C before the next point. Input power is the bus voltage times the bus current (their Eq. 2), and output power is the torque times the speed (Eq. 3). They do not say how they found the envelope.
- **Lee et al. (2019, Sec. II-A).** Two motors share a shaft. One runs on an open-loop voltage, and the other is current-controlled. Each of 678 points ramps for 1 s, holds for 1 s and ramps down for 1 s. Efficiency is the torque times the speed over the bus current times the bus voltage. Points below 0.1 rad/s are left out.

Decision 015 left out Torres et al.'s BWPI and UBUL for want of a nominal speed. Their ideal bandwidths (Sec. 5.1.1) need one:
- for speed, the time to reach the nominal speed at the peak torque, t = J ω_N / (τ_peak − τ_k − b ω_N) (Eq. 2), gives 0.35 / (0.8 t) (Eqs. 3 and 4);
- for position, a π step at the nominal speed gives 0.35 ω_N / (0.8 π) (Eq. 5).

BWPI is the free bandwidth over the ideal (Eq. 7), and UBUL the bandwidth under load over it (Eq. 11). Their NL-1 steps to the nominal speed, and NL-3 steps by π. They call ω_N "a known nominal value" and do not define it. ODrive publishes no nominal speed for the BotWheel.

The absorber limits the map. It holds 7.17 N·m at its peak and 2.39 N·m continuously (decision 014), while the BotWheel's 15 A peak makes 14.3 N·m.

## Options

### How each point is held

| Option | For | Against |
| --- | --- | --- |
| The absorber holds the speed; the motor's drive holds a current (Hsieh et al.) | The current is the map's axis, and where the drive cannot reach it, its voltage limit is the envelope | The absorber's speed loop must hold against the motor's torque |
| The motor holds the speed; the absorber loads it, as in the loaded tests (decision 014) | The arrangement the loaded tests already use | The envelope would need a search for the largest load the motor can hold at each speed |
| An open-loop voltage on one motor (Lee et al.) | Their method | The speed sags with the load, so the points do not fall on a grid of speeds |

### The top current

| Option | For | Against |
| --- | --- | --- |
| The BotWheel's 15 A peak | The whole envelope | 14.3 N·m: twice the absorber's peak |
| 6 A | Above the continuous 5 A, so the voltage limit's crossing shows; 5.7 N·m is 80% of the absorber's peak | Below about 170 rpm the envelope is the test's, not the motor's |

### The nominal speed

| Option | For | Against |
| --- | --- | --- |
| A published rated speed | What Torres et al. use for their two actuators | ODrive publishes none for the BotWheel |
| Where the voltage limit cuts the continuous current at the bus voltage: maxon's rated working point, at the nominal voltage and nominal current | Measured, and a working point the motor can hold indefinitely | Moves with the bus voltage and the winding's temperature |
| The no-load speed | Easy to measure | A speed with no torque, not a working point |

### The peak torque in Torres et al.'s Eq. 2

| Option | For | Against |
| --- | --- | --- |
| Kt times the published 15 A peak, the drive's limit | The torque the motor can make while accelerating | The map cannot confirm it |
| The map's largest torque | Measured | Set by the absorber, not the motor |

## Decision

- **The test.** `EfficiencyMapTest` runs in the loaded configuration with the cradle's calibration, if there is one. The cradle is tared with both drives off. The absorber then holds each speed from 20 to 240 rpm in 20 rpm steps. At each speed, the motor's current ramps at 10 A/s to each level from 1 to 6 A in 1 A steps. Each point settles for 0.5 s and is recorded for 1 s. The current then ramps back to zero for a 4 s rest, so that the absorber's I²t budget and the winding recover. Both drives are read every 10 ms, the rate decision 016 set for the bus current.
- **Each point.** Speed, current, bus power and temperature are averaged from the motor's drive's readings, and torque from the cradle's samples. Efficiency is output over input (Hsieh et al.'s Eqs. 2 and 3), for a point drawing at least 1 W. A point whose current reaches less than 98% of the command is held by the voltage limit. (Added 2026-12-12: audit F24. Each point's recording is split into five contiguous sub-windows, and the scatter of their means gives the 95% intervals of the point's efficiency and of the peak efficiency, with 4 degrees of freedom; readings within one hold are correlated in time, so the scatter of the samples themselves would understate the uncertainty (GUM, Sec. 4.2.7; Flyvbjerg and Petersen 1989). The nominal speed and its torque are found again from each sub-window's means for their Type A part, and the difference between the straight line and the parabola through three saturated envelope points, taken as rectangular (GUM, Sec. 4.3.7), adds the interpolation's error. The cradle's W is added on the datasheet as for every cradle result.)
- **The envelope and the nominal point.** At each speed, the envelope is the point at the top current. The nominal speed is where the envelope's current falls to the continuous current, 5 A by default. It is found by linear interpolation between the two speeds on either side. The torque there is the continuous current times the torque per amp, interpolated the same way. (Added 2026-12-12: audit F69 showed that interpolating across an unsaturated point triggers false low-speed crossings from small noise when the top current equals the continuous current, biases nominal speed low on coarse speed grids, and introduces a `1 / b.iq_a` pole in torque near zero current. Nominal-point extraction now uses at least two voltage-saturated envelope points (`p.saturated`), interpolating speed and torque linearly when bracketed by saturated points, or extrapolating backward from the first two saturated points only when current decreases with speed and the extrapolated speed lies between the last unsaturated speed, if any, and the first saturated speed, returning NaN otherwise. `EfficiencyMapTest.for_motor()` scales `top_current_a` to 1.2 times the motor's continuous current capped by its peak current while keeping `top_current_a >= continuous_current_a` valid, and `map_grid()` keeps finite speed and torque coordinates with NaN efficiency so `plot_efficiency_map()` renders contours over all valid cells. On the simulated BotWheel defaults, nominal speed shifts by +0.0344 rpm (+0.019%) from 180.3469 to 180.3812 rpm (180.3 to 180.4 rpm on the datasheet, closer to the 180.7 rpm closed form), and nominal torque shifts by +1.03e-5 N·m (4.646530 to 4.646541 N·m, unchanged at 4.647 N·m on the datasheet and 4.65 N·m in the guide).)
- **The window and the datasheet.** The live plot shows each point's torque against its speed, and the time plot shows the drive's current. The plot is the map, filled where it was measured, with the envelope and the nominal point. Below it, the envelope's current is plotted against speed. The datasheet lists the nominal speed, the torque there and the peak efficiency, with its speed and torque. The torque rows are proportional to the cradle's readings (decision 019).
- **BWPI and UBUL.** A datasheet section computes Torres et al.'s ideal bandwidths. ω_N comes from the map; J, τ_k and b from the inertia and friction test; and τ_peak is Kt times the published peak current. It then gives BWPI and UBUL for each loop, in percent, as Torres et al. report them. θ is π, the position test's own step. The section appears when the inputs and at least one loop's bandwidth are there. (Added 2026-12-12: audit F24. The ideal bandwidths, BWPI and UBUL carry the intervals of J, τ_k, b, Kt, ω_N and each bandwidth, propagated through Eqs. 2 to 5, 7 and 11 with each input moved by its half-width either way (GUM, Sec. 5.1.3, Note 2) and taken as independent; the published peak current is taken as exact.)
- **`AbsorberSpeed.ramp_motor_current`.** It ramps the motor's current while the absorber holds its speed, reading both drives each period, like `ramp_to`.
- **The test list.** The map comes after the disturbance test and before the calibration.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| The default speeds and currents; a top current between steps is added; a highest speed below the lowest is refused | The settings |
| 36 V × 2.5 A in and 4 N·m × 5 rad/s out give 22%; 4.2 of 5 A is held by the voltage; below 1 W there is no efficiency | Each point |
| An envelope from 6 A at 160 rpm to 4 A at 200 rpm crosses 5 A at 180 rpm, at 0.9 N·m per amp; one that never reaches 5 A has no nominal point, and the summary, datasheet and headline say so | The analysis, against a closed form |
| The datasheet's lines carry the cradle's calibration; the test corrects its cradle | The calibration (decision 019) |
| A short run ramps each current at each speed, never steps it, reads every 10 ms and ends at rest; the free rig is refused | The protocol |
| The motor's current ramps by 1 A each 0.1 s at 10 A/s while the absorber's command stays | The helper |
| Known J, friction, Kt, nominal speed and bandwidths give Torres et al.'s Eqs. 2–5, 7 and 11; without the nominal speed there is no section | The datasheet |
| Simulator: every point's efficiency within 1% of (Kt i − friction) ω / (Kt i ω + 1.5 i² R); the envelope's current within 1% of the voltage limit's closed form from 180 rpm up; the nominal speed and torque within 0.5% of where 5 A meets that limit; a run reaches the datasheet | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, `efficiency_map.py`, the current ramp, BWPI and UBUL on the datasheet, the documents and the tests. It adds a test, so the version becomes 0.12.0.
- On the simulated BotWheel (seed 1, default settings):
  - 72 points, 15 of them held by the voltage limit.
  - The nominal point is 180.3 rpm at 4.65 N·m. The closed form at the run's last 28.8 °C gives 180.7 rpm.
  - Efficiency peaks at 84.7%, at 221 rpm and 1.68 N·m. At 20 rpm and 6 A, it is 21%.
  - Each efficiency is within 0.46% of the closed form, and each envelope current within 0.76%.
  - The winding warms from 25.0 to 28.8 °C.
  - The run takes 7.6 minutes at 1× and 4 s as fast as possible.
- With the default runs of the other tests, the ideal bandwidths are 82.1 Hz for speed and 2.63 Hz for position.
  - Speed: BWPI 15% free and UBUL 15% under load. The drive's 10 Hz speed loop, not the motor, sets the bandwidth.
  - Position: BWPI 152% and UBUL 143%. The position test's ±5° sines are small-signal (decision 012), while the ideal assumes the whole π step at the nominal speed. Torres et al. call UBUL descriptive, and these ratios show why.
- The simulated drive loses nothing, so its map is the motor's. On the rig, the bus power includes the drive's losses, as Hsieh et al.'s does, and the map is the motor's and drive's together.
- The map covers one quadrant: positive speed and motoring current. Lee et al. also map braking. The same test with negative currents would add it.
- Below about 170 rpm, where 6 A meets the voltage limit, the envelope is the test's 6 A, not the motor's limit. A larger absorber, or short points at higher current within its I²t, would extend it.
- The nominal speed follows the bus voltage and the winding's temperature. The run records both.

## References

- Hsieh, T.-H., Yeon, S. H., & Herr, H. (2023). Energy efficiency and performance evaluation of an exterior-rotor brushless DC motor and drive system across the full operating range. *Actuators*, 12(8), 318. Sec. 2.2 (Eqs. 2–3). https://www.mdpi.com/2076-0825/12/8/318
- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. II-A. https://par.nsf.gov/servlets/purl/10297861
- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. Sec. 4.1 (NL-1, NL-3), Sec. 5.1.1 (Eqs. 2–5), Sec. 5.1.3 (Eq. 7), Sec. 5.1.7 (Eq. 11). https://doi.org/10.3390/act15060301
- maxon motor (2009). *maxon DC motor and maxon EC motor: key information*. "Rated working point", p. 37. https://people.ece.ubc.ca/leos/pdf/datasheets/Maxon/MaxonSpecs.pdf
- (Added 2026-12-12, audit F24.) JCGM 100:2008 (GUM), Secs. 4.2.7, 4.3.7 and 5.1.3, Note 2. https://doi.org/10.59161/JCGM100-2008E; Flyvbjerg, H., & Petersen, H. G. (1989). Error estimates on averages of correlated data. *Journal of Chemical Physics*, 91(1), 461–466. https://doi.org/10.1063/1.457480
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude and Gemini 4 Neon in Antigravity; I made the decisions and reviewed the text.
