---
project: pourOver
status: active
status_reason: v0.1.1 released and pinned in the fleet; never started on grinder; its four stack fixes are in fleet PR 147
resume_trigger: n/a
last_activity: 2026-12-25
last_reviewed: 2026-12-25
repo: https://github.com/purrMonster/pourOver
related: ["[[meowGram]]", "[[purrbrews-containers]]", "[[pourover-docs]]"]
tags: [project]
---

# pourOver

## What it is
A translation layer: a plain-text message in meowGram ("kal shaam eggs lena hai") becomes well-filed
Vikunja tasks (project, labels, due, reminder, repeat). A local model on llama-swap writes a JSON plan,
plain code checks it and parses dates, then pourOver files and replies. Vikunja does the rest.
Stack: Python 3.13, FastAPI, SQLite (WAL), httpx, Pydantic; Docker image on GHCR; pytest + GitHub Actions.

## Current state
| Area | State | Evidence |
|---|---|---|
| Code | built: fast path, model path, validator, queue, Vikunja v2 client, meowGram polling bot, ntfy output | [README](README.md), PRs [#1](https://github.com/purrMonster/pourOver/pull/1)–[#7](https://github.com/purrMonster/pourOver/pull/7) on main |
| Release | v0.1.4 (2026-12-30, web pages; once its tag is published), image `ghcr.io/purrmonster/pourover:0.1.4`. Don't pin v0.1.0: it doesn't work with meowGram 2.0.0 | [tags](https://github.com/purrMonster/pourOver/tags) |
| Web pages | built, off by default (`POUROVER_WEB_TOKEN`); needs a login route in the fleet | [README](README.md#web-pages) |
| Deployment | Not started. The fleet pins 0.1.1 and LiteLLM's `pourover` model; its first start needs the stack fixes in fleet PR 147 | [fleet PR 143](https://github.com/purrMonster/purrbrews-containers/pull/143), [fleet PR 147](https://github.com/purrMonster/purrbrews-containers/pull/147) |
| Tests / CI | passing on main (`ci` and `release` green on 5e4e801); Vikunja contract test runs locally only | [ci.yml](.github/workflows/ci.yml), [contract-vikunja.sh](scripts/contract-vikunja.sh) |
| Model quality | at the gate: Gemma 4 31B on Venice, through LiteLLM: 90% exact, 100% valid, 0 wrong deletes, 0 writes from questions (owner's run on grinder, 2026-12-25) | [runbook](docs/runbook.md#log) |

## Open points
1. Done 2026-12-25: v0.1.1 tagged, published and pinned in purrbrews-containers.
2. Done 2026-12-25: Gemma 4 31B on Venice passed the gate, exactly at 90% (see Model quality). Set B not run on it.
3. Try the meowGram adapter against a live meowGram 3.0.1 (needs point 5). Checked against 2.0.0's source on
   2026-12-24 and against 3.0.1's on 2026-12-28: it now reads the lounge and the groups it's added to and replies
   where the message came from (meowGram issue [#76](https://github.com/purrMonster/meowGram/issues/76)).
4. Bring-up on grinder (LLM service account, Vikunja tokens, setup, Gatus alert test): purrbrews-containers
   [stacks/automation/pourover/README.md](https://github.com/purrMonster/purrbrews-containers/blob/main/stacks/automation/pourover/README.md).
5. Turn on meowGram's bot sign-in (a separate auth change in purrbrews-containers, per its 2026-10-23 entry).
6. CalDAV reminders on both users' phones (configuration, no code).
7. Decide whether the Vikunja contract test joins CI.
8. Known weakness: messages with several tasks are rarely split into separate tasks by the model.

## Branches
- `app/v0.1-translator`: v0.1 code, merged in #1. Stale.
- `eval/m0-dataset`: eval sets, merged in #2 and #5. Stale.
- `fix/model-schema`: model wire schema fixes, merged via #3/#5. Stale.
- `vikunja/api-v2`: Vikunja API v2 client, merged in #4. Stale.
- `meowgram/adapter`: meowGram bot, merged in #6. Stale.
- `release/ghcr-image`: release workflow and LLM Basic auth, merged in #7. Stale.

## Key decisions
- 2026-10-14 · v1 is a translator only (meowGram → model → Vikunja); Vikunja owns storage, reminders, repeats · pourover-docs `ideas/pourover.md` (private)
- 2026-10-18 · Eval gate: 100% valid, ≥90% exact, 0 wrong deletes, 0 writes from questions · [README → Eval](README.md#eval)
- 2026-10-18 · Plain-code parser owns dates and repeats; the model may not invent them · [abde943](https://github.com/purrMonster/pourOver/commit/abde943)
- 2026-10-19 · Vikunja API v2, pinned to 2.7.0, with a live contract test · [PR #4](https://github.com/purrMonster/pourOver/pull/4)
- 2026-10-19 · "Delete only your own tasks" enforced by pourOver, not Vikunja · [README → Vikunja notes](README.md#vikunja-notes)
- 2026-10-19 · meowGram bot polls, at most once, `@pourover` trigger, channel configurable · [PR #6](https://github.com/purrMonster/pourOver/pull/6)
- 2026-12-24 · Replies are stored before sending and resent with the same key; commands still run at most once · [README → meowGram](README.md#meowgram)
- 2026-10-20 · Nodes pull a published image, never build; no `latest` tag · [PR #7](https://github.com/purrMonster/pourOver/pull/7)
- 2026-10-21 · Runs on grinder as an optional app, no Traefik route, port for Gatus only · purrbrews-containers [runbook 2026-10-21](https://github.com/purrMonster/purrbrews-containers/blob/main/runbook.md)

## How to resume
1. `git pull` on main, then `git tag v0.1.0 && git push origin v0.1.0`; confirm `0.1.0` appears on GHCR.
2. In purrbrews-containers, pin the digest (`python3 scripts/images.py ghcr.io/purrmonster/pourover:0.1.0`) in a small PR.
3. On roastery, run the gate eval:
   `python -m pourover.evaluate --messages eval/messages.yaml --llm-url http://localhost:9292 --model gemma-4-12b`
   and commit the report.
4. Bring up on grinder per the stack README, then the Gatus alert test.

## Decisions to remake
- **Where the runbook lives.** Decisions, backlog and the dated log are in the private `pourover-docs`
  folder, not in this repo, and the repo has no AGENTS.md. Agents and meowmery reading only the repo
  miss the history. Consider moving the runbook (minus anything personal) into `docs/`.
- **The 90% gate.** If the rerun lands well below it (a replay estimate said about 76%), decide
  between shipping fast path + fallback only, a different model, or a different bar.
- **Channel and trigger defaults.** Right for 2.0.0 (no channels, so empty; `@pourover` in the lounge);
  recheck when meowGram ships channels.

## Questions for Roastmaster
- What did the Gemma rerun after #5 score, if it ran? Nothing is committed in `eval/results/`.
- When do you want `v0.1.0` tagged, now or after the eval rerun?
- Is Vikunja 2.7.0 running on percolator now, so the grinder bring-up can use it?
- Has the second user agreed to native-app reminders and texting through meowGram?
- Should the six merged branches above be deleted?
- Should pourover-docs (or its runbook) move into this repo?

## Card history
- 2026-12-25 · release and deployment rows brought up to date by Claude
- 2026-12-24 · meowGram 2.0.0 check recorded by Claude (other rows not reviewed)
- 2026-10-23 · created by Claude
