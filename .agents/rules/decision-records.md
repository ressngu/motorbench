---
trigger: glob
globs: docs/decisions/*.md
description: How decision records are written and corrected.
---

# Decision records

- A record is numbered and titled, `NNN-title.md`, and starts with `# NNN. Title`, then `- Status: Accepted` and `- Date: YYYY-MM-DD`.
- Its sections, in order: `## Context`, `## Options` (each option with its evidence, often a table), `## Decision`, `## Consequences`, `## References`. Its last line is "AI usage: options researched and text drafted with <model> in Antigravity; I made the decisions and reviewed the text."
- Each option and claim cites its source with section, equation, table or page, and the source is in `docs/references.md`.
- An accepted record is not rewritten, except to make its wording formal with every decision, option, number, citation, quotation and published title unchanged and the note "(Added YYYY-MM-DD: wording made formal, audit F48; no decision changed.)" (`docs/decisions/README.md`). A correction or addition goes in as a dated note, "(Added YYYY-MM-DD: ...)", in the section it changes, or as a section "### Title (added YYYY-MM-DD, reason)". Update the dated-notes count for that record in `docs/decisions/README.md`; `tests/unit/test_docs.py` checks it.
- A new record is added to the index table in `docs/decisions/README.md`.
- Ress makes the decisions. Present the options with their evidence and a recommendation, and write the record after he chooses.

AI usage: drafted with Claude; reviewed and edited by me.
