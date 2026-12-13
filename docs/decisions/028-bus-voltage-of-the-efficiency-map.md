# 028. Bus voltage of the efficiency map

- Status: Accepted
- Date: 2026-12-07
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The rig plan's C1 and C2 map the motor's efficiency and its torque–speed envelope at two bus voltages, 24 and 36 V. The efficiency map (decision 020) runs at whatever the bus is, and the BotWheel's motor file allows only 32 to 40 V, so a 24 V run would stop at its first reading (audit finding F16).

The bus voltage matters to the map. Above the speed where the drive runs out of voltage, the envelope is set by the bus: the drive holds a current only while the voltage it needs stays within what the bus gives (decision 016). The drive's own losses change with the bus too. A map is therefore a map at one bus voltage.

The bus window in the motor file is not the motor's property. Decision 006 set it from the supply and the brake resistor: 36 V nominal, the resistor starting at 38 V, and a 4 V margin on each side. If the rig runs from a 48 V supply, as decision 006 noted, the window moves to about 44 to 49 V.

The studies the tests follow each map at one stated voltage: Lee et al. (2019) tested at 36 V, and Hsieh et al. (2023) at 22 V. (Added 2026-12-12: audit F71. Hsieh et al. (2023) mapped their motor and drive at 24 V and at 36 V, not 22 V; the decision, to name the map's bus voltage, is unchanged.)

## Options

| Option | For | Against |
| --- | --- | --- |
| Two maps, 24 and 36 V, as the rig plan says | Shows how the envelope moves with the bus | The BotWheel's window refuses 24 V; a second map is another long run, with little use unless the motor runs from more than one voltage |
| One map at the bus the motor runs from in use, with that voltage stated | What the studies do; the map that matters for the design | Says nothing about other voltages |
| Maps across the supply's whole range, such as a battery from full to empty | Covers a battery's sag | Only needed for a battery-powered application, and several times as long |

## Decision

- **One map, at the bus the motor runs from in use.** For the BotWheel that is the 36 V bus decision 006 assumed. A second map is worth running only when the motor's own supply varies, such as a battery, and then at its ends.
- **The voltage is part of the result.** The map's summary records the bus voltage measured over its points, and the datasheet's rows for the map, its nominal point and the BWPI and UBUL that use it name it, "at 36.0 V".
- **The window belongs to the rig.** The bus window moves from the motor file to the rig's own settings when the rig file comes (audit items RIG-1 and SAF-5). A map at another voltage is then a change to the rig's file, not to the code. Until then, the BotWheel's file keeps 32 to 40 V.
- **The rig plan's 24 V map is dropped** for the BotWheel.

## Consequences

- The efficiency map and the bandwidth comparisons say which bus they hold for.
- The safety layer keeps its bus check; only where its limits come from changes, later.
- A motor whose application runs from another voltage gets its map there, without a code change once the rig file exists.
- (Added 2026-12-07: as built in v0.20.0. Each point keeps its mean bus voltage, a new column in `trials.csv`. The summary keeps the points' mean, `bus_v`, and its spread, `bus_range_v`, which shows a supply's sag. The datasheet adds a row for the bus and writes "at 36.0 V" into the rows for the nominal point and the peak efficiency; the headline and the plot's title name it too, and the bandwidth-against-the-ideal section heads its ideal column "Ideal at 36.0 V". The simulated bus holds 36.0 V at every point.)

## References

- Hsieh, T.-H., Yeon, S. H., & Herr, H. (2023). Energy efficiency and performance evaluation of an exterior-rotor brushless DC motor and drive system across the full operating range. *Actuators*, 12(8), 318. Their motor at 22 V; Lee et al.'s at 36 V, as their introduction reports. https://doi.org/10.3390/act12080318
- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025.
- Decisions 006 (the bus window), 016 (the drive's voltage limit) and 020 (the efficiency map).
- Rig plan, tests C1 and C2.

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
