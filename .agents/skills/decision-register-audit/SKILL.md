---
name: decision-register-audit
description: Review motorbench's decision records, and then its other documents, against the formal register of decision 034 (audit finding F48). Use when Ress asks for the register or tone audit of the decisions or documents.
---

# The decision records' register (F48)

Decision 034 set a formal register for the program's text: no second person, no contractions, complete sentences, few colons. The decision records predate it; at v1.0.0, 33 of the 34 contain contractions, 172 in all. Ress asked for them to meet the same register after v1.0.0.

## 1. Settle the policy first

`docs/decisions/README.md` says an accepted record is not rewritten, so that each record shows what was known when. Before any edit, present Ress with these options and wait for his choice:

| Option | What changes | Cost |
| --- | --- | --- |
| A. Wording only, recorded | Each record's wording is made formal without changing any decision, option, number or source, and gets a dated note: "(Added YYYY-MM-DD: wording made formal, audit F48; no decision changed.)" The README states that wording-only edits are allowed when so noted | The history of the wording lives in git, not in the record |
| B. Leave the records | The records keep their wording; the README notes that records before decision 034 predate its register | The records stay informal |
| C. New text only | Only dated notes and new records follow the register from now on | The same as B, stated as a rule |

Recommend A if the report or a reader will quote the records, since it keeps every decision while meeting the register. The choice is Ress's.

## 2. Scan

`uv run python .agents/skills/decision-register-audit/scripts/scan_register.py docs/decisions` lists every contraction and every "you" with its line. Read each record as well: the scan cannot find casual lines, rhetorical questions or run-on sentences.

## 3. Edit, if Ress chose A

- Change wording only. Every decision, option, number, citation, date and dated note keeps its content. If an edit would change meaning, leave the sentence and list it for Ress.
- Keep each record's structure and headings, and its existing AI usage line, adding this tool's name to it.
- Work in batches of about ten records, each batch on its own branch and pull request (the `make-a-change` skill), so that each diff can be read.
- Add a test beside `test_the_guide_keeps_a_formal_register` in `tests/unit/test_guide.py`, or in `tests/unit/test_docs.py`, that holds `docs/decisions/` to the same register, and count it in TST-1.
- Mark F48 fixed in `docs/audit.md` with the pull requests, and add a log line for each.

## 4. Then the other documents

Run the same scan on `docs/`, `README.md` and the module docstrings in `src/motorbench/`, and report the counts to Ress before changing anything. Documents other than the decision records are not bound by the no-rewrite rule, but each change still goes through a pull request.

AI usage: drafted with Claude; reviewed and edited by me.
