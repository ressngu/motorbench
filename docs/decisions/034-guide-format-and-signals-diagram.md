# 034. The guide's form and the Signals diagram

- Status: Accepted
- Date: 2026-12-10

## Context

A review of v0.30.0 before v1.0.0 found three problems with the guide and the Signals view of decision 033 (audit findings F41 to F43).

1. **Register.** The guide and the Signals view were written in a conversational register. They contained fragments such as "Every device a test can talk to." and second-person phrasing such as "the relocks to you". The program's text should be formal, concise and written in complete sentences.
2. **Presentation of the guide.** Constants appeared as Kt and ke rather than K<sub>t</sub> and k<sub>e</sub>. The sources and decision records were named but not linked, and no page had a figure.
3. **The Signals table.** Seven columns of text for eight devices described what happened, but they did not show how the rig is connected or which devices were active at a given moment.

## Options

**Showing the guide in the window.**

| Option | For | Against |
| --- | --- | --- |
| Qt's Markdown, as in decision 033 | No new code | Subscripts and figure sizes depend on how Qt's importer treats inline HTML, which cannot be tested without Qt; relative links cannot be sent to GitHub |
| A Markdown library, such as Python-Markdown | Full Markdown | A new dependency for one window |
| HTML source in place of Markdown | Full control | Difficult to read as text and on GitHub |
| Markdown converted to Qt's HTML subset by a small function | Tested without Qt; keeps `<sub>` and `<sup>`; sends relative links to GitHub; sets each figure's width; GitHub shows the same file | A converter to maintain, limited to the Markdown the guide uses |

Qt's rich text supports a subset of HTML 4 that includes headings, lists, links, `sub`, `sup`, and `img` with its `width` attribute (Qt, *Supported HTML Subset*).

**Figures.**

| Option | For | Against |
| --- | --- | --- |
| The papers' figures | Measured results from the literature | Most of the cited papers remain under their publishers' copyright. Hsieh et al. (2023) is open access under CC BY 4.0, but a guide made only from the open papers would cover few tests |
| Links to the papers' figures | Nothing copied | Nothing visible in the window |
| The program's own plots from the simulated runs | Shows each test's result in the program's own form; made again by a script; no copyright question | Simulated, not measured |

**Showing the signals.**

| Option | For | Against |
| --- | --- | --- |
| The table of decision 033 | Exists | Mostly text; no topology; no activity |
| A diagram drawn with `QPainter` | Native drawing | Its layout and drawing can only be tested on real Qt, in CI |
| A diagram built as SVG text and shown with `QSvgWidget` | Its layout is tested as text without Qt and can be viewed in any SVG viewer; the palette's colours follow the window's theme; Qt SVG is part of PySide6-Essentials | Limited to the static features of SVG 1.2 Tiny, without markers or style sheets (Qt, *Rendering SVG Files*); a fixed size |

## Decision

- **A formal register.** The guide, the Signals view, the window's labels and tooltips, the setup notes and the status messages are written in complete sentences, without the second person or contractions. The parts of a test's page are now Purpose, Procedure, Rig setup and signals, Simulated result, and References, and the general pages are About motorbench, Rig-day workflow, and Signals view. `tests/unit/test_guide.py` checks the guide for second-person words and contractions.
- **The guide as HTML.** `page_html` in `guide.py` converts each page's Markdown to Qt's HTML subset. It keeps `<sub>` and `<sup>`, so constants such as K<sub>t</sub>, k<sub>e</sub>, K<sub>m</sub> and E<sub>n</sub> appear with their subscripts, and it escapes every other tag. A link to a repository document opens it on GitHub. Every source with a DOI or address in `docs/references.md` is linked by it, and the test checks that each web link appears there and that each document link names a file that exists.
- **Figures from the simulated runs.** Each test's page shows its `plot.png` from the seed-1 run of `scripts/run_every_test.py`, copied unchanged into `src/motorbench/guide_figures/` by `scripts/guide_figures.py`. A caption describes each panel. Where a checked source shows a comparable measured figure, the page names it, as for Hsieh et al. (2023), Figs. 4 and 5, beside the efficiency map. The papers' figures are not copied.
- **A diagram in place of the table.** The Signals view draws the computer and each board of the rig, joined by the link that reaches it, as `signal_diagram.py` builds it in SVG. Each board lists its devices with the last command, the last reading and the count of each. Two arrows on each link show the direction of the traffic, and an arrow is highlighted for one second after a message passes along it. A board that the test does not use is drawn dashed. A device now names its board in place of its part on the rig.
- **Results unchanged.** None of this changes a run, its folder or its results.

### Figures at one scale, and the plots checked (added 2026-12-10, review of v0.31.0)

The figures were shown at one width, 640 pixels, so a single-column plot appeared half as large again as the torque constant's two panels, with larger text, and the pages looked uneven. Every plot is saved at 150 dpi with the same fonts, so the guide now shows each figure at 0.45 of its own size: the text is the same size on every page, and the widest figure fits the text area. The italic line under a figure is its caption and is centred with it. The rig checks' plots are lists of text, so the guide gives their checks as tables instead, with the simulated value and the accepted band of each.

Each plot was then checked against its source's way of presenting the result and against its own fit (audit F45 and F46). The plots changed as follows, and no result changed. The torque constant's panel of lock angles shows the sixth harmonic fitted through them (decision 027); the phase test's resistance and inductance show their 95% intervals; the Nyquist plot fills its panel with equal axes, and its title gives the phase margin to the same tenth of a degree as the datasheet; the friction legend no longer covers a point; the cradle resonance names its ±5% band and its coherence limit; the disturbance test marks the lowest stiffness; and the efficiency map is drawn on the grid of speeds and currents measured, where joining scattered points had made long, thin triangles and a false notch near the envelope. The calibration's legend uses the same text size as the others.

(Added 2026-12-10: the sixth harmonic drawn through the torque constant's three lock angles was removed in v0.33.0. Three terms pass through any three points, so the curve tested nothing, as decision 027's note of this date explains.)

## Consequences

- The guide reads the same in the window and on GitHub, with subscripts, links and a figure on every test's page.
- The figures are those of the seed-1 runs made with v0.30.0. A change to a test's plot requires the script to be run again, and no test compares the figures with the current code.
- The package grows by about 2.3 MB of figures.
- The diagram's layout is tested without Qt, and the window tests in CI load it into Qt's SVG widget.
- On the rig, the highlighted arrows show at a glance which boards are communicating, before any result depends on them.

## References

- Hsieh, T.-H., Yeon, S. H., & Herr, H. (2023). Energy efficiency and performance evaluation of an exterior-rotor brushless DC motor and drive system across the full operating range. *Actuators*, 12(8), 318, Figs. 4 and 5. CC BY 4.0. https://doi.org/10.3390/act12080318
- Qt. Supported HTML Subset. https://doc.qt.io/qt-6/richtext-html-subset.html
- Qt. Rendering SVG Files: the static features of SVG 1.2 Tiny. https://doc.qt.io/qt/svgrendering.html
- Decisions 001 (the interfaces) and 033 (the setup choice, the guide and the Signals view).

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
