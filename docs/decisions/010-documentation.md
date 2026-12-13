# 010. Documentation

- Status: Accepted
- Date: 2026-12-03
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The software works on the simulated bench, so the project now needs the documentation its plan calls for: a README, a user manual and a class diagram. Lecture 14 (slide 22) lists documentation beside the tests and the final release as part of the workflow for the term project, and slide 6 makes the people who build a feature responsible for its documentation. Lecture 18 (slide 14) shows how a class diagram presents a design: abstract base classes, inheritance (is-a) and composition (has-a).

Three things shape it:

- **Every change goes through a pull request** (the instructor's condition for this project), and documentation is part of the repository.
- **Documentation drifts.** The code changes in every pull request, and nothing warns when a document describes a class, setting or limit that has since changed. A user manual with the wrong safety limit, or a diagram with a renamed class, misleads more than no document.
- **The report draws on it.** The class diagram and the description of the tests go into the report, so they must be correct and easy to export.

## Options

### Where the documents live

| Option | For | Against |
| --- | --- | --- |
| Markdown files in the repository (`README.md`, `docs/`) | Reviewed in the same pull requests as the code; tagged with each release; GitHub renders them; plain text, so tests can read them | Not a finished document on its own |
| The GitHub wiki | Separate pages with their own navigation | GitHub says wikis are edited "directly on GitHub" or locally, outside pull requests, so they would escape the project's review rule; not tagged with releases |
| PDF documents | Look finished | Binary, so pull requests cannot show what changed; drift is invisible |

### How the class diagram is made

| Option | For | Against |
| --- | --- | --- |
| Drawn by hand in a drawing tool and saved as an image | Any layout | Binary; drifts silently |
| Generated from the code by pyreverse (pylint) | Always matches the code; writes Mermaid or PlantUML | Shows every class and field, 67 classes here, including the data classes; cannot show intent, such as `SafeDrive` being a decorator; adds pylint as a development dependency |
| Written as Mermaid text in Markdown | GitHub draws Mermaid diagrams from fenced code blocks; plain text, so pull requests show changes; shows the classes that explain the design, in Lecture 18's notation | Can drift, unless something checks it |

### How the documents stay correct

| Option | For | Against |
| --- | --- | --- |
| Review only | No extra code | Relies on remembering every document in every pull request |
| Tests that compare the documents with the code | Drift fails CI, in the pull request that causes it (Lecture 14, slide 10: pull-request tests catch side effects) | Tests to maintain; they check names and values, not prose |

## Decision

- **Markdown in the repository.** `README.md` is the front page: what motorbench is, how to install and run it, and where everything else is. `docs/user-manual.md` is for the person running tests. `docs/architecture.md` is for the person changing the code. Decision records stay in `docs/decisions`.
- **The class diagrams are written in Mermaid** in `docs/architecture.md`, in three parts: devices and the rig, the tests, and running a test from the window. A sequence diagram shows one run from Start to the result. They show the classes and members that explain the design, in Lecture 18's notation.
- **Tests keep the documents matched to the code** (`tests/unit/test_docs.py`):
  - every class a class diagram names exists, and so does every member it lists;
  - every implementation of a device interface, `EventSink` or `TestProcedure` appears in a diagram, so a new one cannot be left out;
  - the user manual has a section for every test in the window, a row for every setting with its range and default, and the safety limits in force;
  - every link between documents points to a file that exists.
- **Screenshots of the window** go in `docs/images/` once they are taken. Until then, the user manual shows the layout sketch from decision 004.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| Each class and member named in a class diagram is defined in `src/motorbench` | A renamed or removed class fails CI instead of leaving the diagram wrong |
| Each subclass of `MotorDrive`, `TorqueSensor`, `VoltageSensor`, `ShaftEncoder`, `Clock`, `EventSink` and `TestProcedure` is in a diagram | A new device, sink or test must be added to the diagram |
| Each test's settings appear in the user manual with the same label, range and default as `params()` | The operator reads the limits the code enforces (Lecture 19, slide 20) |
| The user manual's safety limits equal `BOTWHEEL_LIMITS` | A changed limit cannot leave the manual wrong about safety |
| Relative links in `README.md` and `docs/` resolve | No broken links in the documents |

## Consequences

- One pull request: this decision, the README, the user manual, the architecture document and the tests. It changes no code, so the version stays at 0.3.0.
- A pull request that adds a test, setting, device or sink must also update the documents, or CI fails.
- The tests check names and values, not prose. Descriptions still need reading in review.
- The diagrams render on GitHub. For the report, they can be exported with the Mermaid command-line tool or copied from GitHub as images.

## References

- Gao, J. (2026). MECH 410G Lecture 14, *Development Workflow*: slide 6 (the feature's group is responsible for its documentation), slide 10 (pull-request tests), slide 22 (adapting the workflow to the term project).
- Gao, J. (2026). MECH 410G Lecture 18, *Object-Oriented Programming*: slide 14 (class diagram).
- Gao, J. (2026). MECH 410G Lecture 19, *GUI Design*: slide 20 (validation).
- GitHub Docs. Creating diagrams ("To create a Mermaid diagram, add Mermaid syntax inside a fenced code block with the `mermaid` language identifier"). https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams
- GitHub Docs. About wikis ("You can edit wikis directly on GitHub, or you can edit wiki files locally"). https://docs.github.com/en/communities/documenting-your-project-with-wikis/about-wikis
- Pylint. Pyreverse ("creates UML diagrams from your Python code"; writes Graphviz, PlantUML and MermaidJS). https://pylint.readthedocs.io/en/stable/additional_tools/pyreverse/index.html

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
