---
name: make-a-change
description: Make one change to motorbench, from a ress/ branch through checks to a squash-merged pull request, and tag it when it is a release. Use for any change to code, tests or documents.
---

# Make a change

Every change since the repository began went through these steps; the course requires the branch and the pull request. Steps 6, 8 and 9 wait for Ress's word in the conversation.

1. **Start from `main`.** `git switch main`, `git pull --ff-only`, and `git status` must show no changes to tracked files. Pick a branch name, `ress/<feature>`, that has never been used: `git ls-remote --heads origin ress/<feature>` prints nothing, and `gh pr list --head ress/<feature> --state all` lists nothing. Then `git switch -c ress/<feature>`.
2. **Plan.** Name the findings and decisions the change touches. For anything beyond a small fix, write the plan, with the sources it relies on, and wait for Ress to approve it.
3. **Change the code and every document it affects.** Typical companions: a dated note in a decision record, a finding and a log line in `docs/audit.md`, the TST-1 counts, `docs/user-manual.md`, `src/motorbench/guide.md`, `docs/references.md`, and for a release the version in `pyproject.toml`, `src/motorbench/__init__.py` and the README. New files carry the AI usage line (AGENTS.md, rule 6).
4. **Check.** `uv run ruff check`, `uv run ruff format`, `uv run mypy` and `uv run pytest --cov` must all pass, with branch coverage at or above 85%. If the change touches an analysis, the simulator, a plot or the run folders, use the `check-results` skill. If plots change, copy the new ones into the guide with `uv run python scripts/guide_figures.py runs/<new>` and look at each one.
5. **Present.** Summarize the diff and give the pull request's title and description as raw Markdown in a code block: a line naming its findings and decisions, `## Changes`, `## Evidence` (the checks run and their results), then "AI usage: drafted with <model> in Antigravity; reviewed and edited by me." A release also gets release notes (`## Changed`, `## Fixed` as needed).
6. **Commit and open the pull request, when Ress says so.** Stage the files by name, never with `git add -A` (the `runs/` folders and `.agents/private/` must stay out). `git commit -m "<title>" -m "<AI usage line>"`, `git push -u origin ress/<feature>`, then `gh pr create --base main --head ress/<feature> --title "<title>" --body-file <file>`.
7. **Wait for CI.** `gh pr checks <number> --watch`. If a check fails, read it with `gh run view <run id> --log-failed`, fix the cause on the same branch, and push again. Never weaken a check to make it pass.
8. **Merge, when Ress says so.** `gh pr merge <number> --squash --delete-branch --subject "<title> (#<number>)" --body "<AI usage line>"`, then `git switch main` and `git pull --ff-only`.
9. **Tag a release, when Ress says so.** Read the merge commit with `gh pr view <number> --json mergeCommit --jq .mergeCommit.oid`, confirm it is on `main` (`git merge-base --is-ancestor <oid> origin/main`) and that its `pyproject.toml` has the new version. Then `git tag -a vX.Y.Z <oid> -m "motorbench X.Y.Z"`, `git push origin vX.Y.Z`, and `gh release create vX.Y.Z --title "motorbench X.Y.Z" --notes-file <notes>`. v0.26.0 was withdrawn because a tag went on the wrong commit; check the commit before tagging.

AI usage: drafted with Claude; reviewed and edited by me.
