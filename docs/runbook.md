# Runbook

pourOver's single record of decisions, changes, work done and work planned. Newest entries first. Every session ends with a dated log entry and a **Where we stopped / next step** line. Story IDs (S…) refer to [planning/backlog.md](planning/backlog.md).

**Status (19 Oct 2026):** main is green (128 tests passed, 6 skipped) with PRs #1–#6 merged. Not deployed. Vikunja client verified against the real Vikunja 2.7.0. Model accuracy not yet at the gate. Update 24 Dec 2026: meowGram 2.0.0 shipped its bot API and the adapter matches it; bot sign-in there is still off.

## Where we stopped / next step

0. 2026-12-30: owner merges the 0.1.4 pull request, then publishes `v0.1.4` as a GitHub release, so the fleet can pin it. See the log entry of that date.

1. Owner: `git pull` on roastery, then rerun the gate eval on Gemma, then Qwen3.5 9B (S1.2.3):
   `.\.venv\Scripts\python -m pourover.evaluate --messages eval/messages.yaml --llm-url http://localhost:9292 --model gemma-4-12b`
2. Owner: merge pourOver #7, tag `v0.1.0`, make the GHCR package public; then purrbrews-containers #76 gets its digest and the bring-up starts.
3. Owner: yes or no on adding the Vikunja contract test to CI (S5.2.1).
4. Owner: ask the partner about reminders in her phone's own app and texting via meowGram (S0.1.3).

## Release 1 readiness (19 Oct 2026)

A passing eval is not a release. v1 is releasable when all of these hold:

| Blocker | Owner | Story | State |
| --- | --- | --- | --- |
| Model eval run and reported; if no model reaches the gate, v1 runs fast path + fallback only | Owner | S1.2.3 | First runs 32% → 36%; fixes merged (#5); replay estimate 76%; rerun pending |
| meowGram bot API (bot auth, sender_kind, bot sync, idempotent send) merged | meowGram | S3.1.1 | Shipped in 2.0.0; adapter matched on 24 Dec 2026; bot sign-in off, live try pending |
| The partner agrees to native reminders and texting via meowGram | Owner | S0.1.3 | To ask |
| CalDAV reminders ring on both phones | Owner, partner | S4.1.1–2 | To do (config only) |
| Compose stack on grinder + Gatus check | Claude (PR), owner merges | S5.1.1–2 | To do |
| SQLite in backup, restore drill, MAP, promote to percolator | Both | S5.3.1–2 | To do |
| Contract test in CI | Owner decides | S5.2.1 | Waiting for OK |

Recommended order (owner to pick): do the hardening now (about 2 sessions, fits before 8 Nov) and go live once meowGram's bot sign-in is on (its bot API shipped in 2.0.0). Not recommended: building meowGram's bot stories inside the pourOver budget (scope creep).

Good enough after release: both use it for two weeks and every reminder that should have rung did. Stop there.

## Decisions

| Date | Decision | Why / note | By |
| --- | --- | --- | --- |
| 2026-10-14 | v1 is a translation layer: meowGram text → local model → well-filed Vikunja tasks. Vikunja does storage, reminders, repeats, sharing | Stir 3; everything else lives in other apps or later versions | Owner |
| 2026-10-14 | Gate 2 bypassed with a guardrail: any free time until 8 Nov; from 9 Nov only the weekly purrBrews slot, max 4 sessions, never in place of the job-switch sprint | If something slips, pourOver slips | Owner |
| 2026-10-14 | Model runs on roastery via llama-swap (about 99% uptime); kettle is a later upgrade; model pick settled by the eval | | Owner |
| 2026-10-14 | v1 commands: add / done / what's due (reports all tasks) / delete (sender's own tasks only, with a yes confirm) | | Owner |
| 2026-10-14 | meowGram is the input (its bot hook treated as available); ntfy is output only (replies to queued messages, errors) | | Owner |
| 2026-10-14 | Reminders through Vikunja CalDAV in the phones' native apps; no own scheduler | | Owner |
| 2026-10-14 | Own public repo `purrMonster/pourOver`; deploy stack in purrbrews-containers | | Owner |
| 2026-10-18 | Planning in Markdown here; move to a GitHub Project once stories are many; never in Vikunja (it is the product's data) | | Owner |
| 2026-10-18 | Eval gate: 100% valid plans, ≥90% exact, 0 wrong deletes, 0 writes on queries. Set A (50) is the gate, set B (51) a cross-check | If no model passes, v1 runs fast path + fallback only | Owner |
| 2026-10-18 | Plain-code parser owns dates, times and repeats; the model may not invent dates | Models invented dates in the first runs | Claude, merged by owner |
| 2026-10-18 | Offline: a message with a time goes to Inbox via the fallback; others queue for 6 h; a message ending in "?" is never filed | | Claude, merged by owner |
| 2026-10-19 | Vikunja client uses API v2, pinned to Vikunja 2.7.0, with a live contract test | v1's `/tasks/all` returns 400 on 2.7.0 | Claude, merged by owner (#4) |
| 2026-10-19 | "Delete own tasks only" is enforced by pourOver | Vikunja lets anyone with write access delete any task in a shared project | Claude, merged by owner (#4) |
| 2026-10-19 | Model gets a grammar-friendly wire schema (every key required, `op` first, no length limits); the app fills `reminder_at` | Optional `op` made llama.cpp's grammar force list_due | Claude, merged by owner (#5) |
| 2026-10-19 | Trust the model's operations over its label; `chores` only on repeating tasks; `pourover` label always added | Fixed bad envelopes in the Gemma run | Claude, merged by owner (#5) |
| 2026-10-19 | meowGram adapter is a polling bot (sync every 3 s), at most once, starts from "now" on first run, ignores bots and unknown senders, replies `@username …` with a retry-safe key | | Claude, merged by owner (#6) |
| 2026-10-19 | Channel is configurable (`MEOWGRAM_CHANNEL`); trigger `@pourover` by default, and can be switched off in a dedicated channel (`MEOWGRAM_TRIGGER=`) | Owner can add channels in meowGram | Owner asked, merged (#6) |
| 2026-10-19 | Contract proposed to meowGram: field and parameter `channel_id`, header `Idempotency-Key`, body `text_content`. Eight open questions in the requirements doc | [meowGram requirements for pourOver](https://claude.ai/code/artifact/e808ef01-c438-4057-8009-54b3715ef2f2) | Pending owner (meowGram side) |
| 2026-12-24 | Replies are stored before sending and resent with the same `Idempotency-Key`; replies over 4,000 characters are split; with `MEOWGRAM_CHANNEL` set on a meowGram without channels the bot runs nothing and logs why | meowGram 2.0.0 rejects long texts and `channel_id`; a busy server used to lose the reply | Claude, for owner's review |
| 2026-12-29 | pourOver gets its own web pages, built around "two big cats: who has what today" | Picked from three drafts; replaces the mockup shelved in October | Owner |
| 2026-10-20 | purrbrews-containers pulls a prebuilt image published by the pourOver repo; nodes never build from source | Owner's call. Proposed (not approved): CI builds after tests and pushes to GHCR `ghcr.io/purrmonster/pourover`, tagged by version and commit; Compose pins a version | Owner |

## Log

- **2026-12-30** · Version set to 0.1.4, which adds the web pages (#23). They stay off until `POUROVER_WEB_TOKEN` is set, so nothing changes for an install that only updates. New dependency: Jinja2.
  Evidence: `ci` and `release` passed on the merge commit 005edd1. The live contract test, which covers the calls the pages make, passed against Vikunja 2.8.0, the version the fleet runs.
  **Where we stopped / next step:** owner merges this PR and publishes `v0.1.4`; then a fleet PR pins the image by digest and adds the pages' login route.
- **2026-12-29** · Web pages added: Today with a cat for each person, the days after, one task, adding as text. The owner asked for a redesign in the house look and picked "two big cats" from three drafts; v1 had no pages. Off unless `POUROVER_WEB_TOKEN` is set. New dependency: Jinja2.
  Evidence: unit tests, plus the live contract test against Vikunja 2.7.0 (assignees, done today, reopen). Not checked: a real phone, Vikunja 2.8.0, a real login in front.
  Undo: leave the token empty, or revert.
  **Where we stopped / next step:** owner reviews; then a release, and a login route for pourOver in purrbrews-containers.
- **2026-12-28** · Version set to 0.1.3: pourOver works in meowGram's groups (meowGram issue [#76](https://github.com/purrMonster/meowGram/issues/76), the requirement for a bot API). meowGram 3.0.1 already has the bot API; pourOver was written for 2.0.0's lounge only. With `MEOWGRAM_CHANNEL` empty it now syncs with `scope=member` (the lounge plus every group a person added the bot to) and sends each reply to the chat its message came from; the outbox keeps that chat (`channel_id` column, added to an existing database at start). A 403 on a group reply (the bot was taken out) drops that reply instead of holding up the others. The trigger stays required everywhere. meowGram older than 3.0.0 is refused with an error that says to upgrade. `.env.example` now uses meowGram's HTTPS address, because bot sign-in only works through its proxy.
  Evidence: `pytest` 170 passed, 6 skipped (37 in `test_meowgram.py`, against a fake that follows 3.0.1's sync and send rules: lounge, member scope, 403 outside a group, 2.0.0 mode). Not checked: a live meowGram; the fleet's bot sign-in is still off.
  Undo: revert this PR and pin 0.1.2; the added outbox column is ignored by 0.1.2.
  **Where we stopped / next step:** owner merges, tags `v0.1.3`; the fleet PR for bot sign-in pins it.
- **2026-12-26** · Version set to 0.1.2, a security release: pourOver refuses to start with an empty, placeholder or short `POUROVER_INBOUND_TOKEN` (#14), because an empty one let `/inbound` requests with no header through. CI actions are pinned by SHA with weekly Dependabot (#15). No behaviour change for a long random token.
  **Where we stopped / next step:** owner merges this PR, then tags `v0.1.2` on its merge commit; a fleet PR pins `ghcr.io/purrmonster/pourover:0.1.2` by digest once the image is on GHCR. Before deploying, check grinder's token is at least 24 random characters.
- **2026-12-25** · The model gate is passed (S1.2.3): Gemma 4 31B, a private Venice model (`google-gemma-4-31b-it`, thinking and Venice's system prompt off), through a temporary LiteLLM on grinder. Set A: 50 messages, 100% valid, 90% exact (94% ignoring titles), 0 wrong deletes, 0 writes from questions, median 1.73 s. That is exactly the bar, so one more miss would have failed. Missed: m002, m005, m022, m023, m038; the run didn't record what the model answered. From 0.1.1 the eval prints that. Version set to 0.1.1, which carries the meowGram 2.0.0 fixes (#10) and the eval login and spending-cap handling (#11).
  **Where we stopped / next step:** owner merges the 0.1.1 pull request; then tag `v0.1.1`, pin its digest in purrbrews-containers, give pourOver its own model name in LiteLLM, and bring it up on grinder without meowGram.

- **2026-12-24** · Eval runner signs in with Basic auth (`LLM_USER`, `LLM_PASSWORD`, as the service does), so the gate eval (S1.2.3) can run through LiteLLM. A refused login or a redirect to a login page stops the run with exit code 2 and no report; a model that doesn't answer some messages gets a warning beside its score. When the provider's spending cap is reached (402), the service now files or queues the message as if the model were off, instead of answering with an error. Checked with LiteLLM 1.83.14 and the fleet's config in front of a stand-in: the strict plan schema reaches the provider intact. No model was scored.
  **Where we stopped / next step:** owner settles the cloud provider, then the eval runs against it.

- **2026-12-24** · meowGram adapter (S3.1.1) checked against meowGram 2.0.0's source ([runbook 13.8 and 13.9](https://github.com/purrMonster/meowGram/blob/v2.0.0/runbook.md), `send.go`, `sync.go`, `message_service.go`). Endpoint, field and header names match. Fixed: replies over 4,000 characters were rejected (now split), a reply was lost when the send failed (now stored and resent with the same key, the command never rerun), and a set `MEOWGRAM_CHANNEL` failed after the task was filed (now nothing runs and the log names the setting). A redirect no longer counts as sent. Tested against a fake only. Nothing deployed.
  **Where we stopped / next step:** owner reviews the PR; the live try waits for meowGram's bot sign-in, a separate owner step.

- **2026-10-21** · Image and stack built. pourOver [PR #7](https://github.com/purrMonster/pourOver/pull/7): release workflow (tests, then GHCR `ghcr.io/purrmonster/pourover`; `sha-<commit>` on main, `X.Y.Z` on a `v` tag, no `latest`, matching the fleet's pins) and Basic auth plus `LLM_TIMEOUT_S` for the model behind Authelia; 129 tests. purrbrews-containers [PR #76](https://github.com/purrMonster/purrbrews-containers/pull/76) (draft): `stacks/grinder/pourover/`, optional in `fleet.json`, no route, port 8790 open to sieve only for a new Gatus check; 112 fleet tests pass, the image pin waits for the digest.
  **Where we stopped / next step:** owner merges #7, tags `v0.1.0`, makes the GHCR package public; Claude puts the digest into #76; owner names and creates the LLM service account, makes both Vikunja tokens, then the bring-up in that stack's README.

- **2026-10-19 (evening)** · PRs [#5](https://github.com/purrMonster/pourOver/pull/5) (model fixes) and [#6](https://github.com/purrMonster/pourOver/pull/6) (meowGram adapter with configurable channel) merged by owner. main: 128 passed, 6 skipped. Wrote the doc [meowGram requirements for pourOver](https://claude.ai/code/artifact/e808ef01-c438-4057-8009-54b3715ef2f2): 10 requirements with acceptance checks, exact API calls, mapping to meowGram Release 2 (7 of 10 planned; channels are new), 8 open questions. Release 1 readiness reviewed (table above). Safety-net check-in on #5/#6 removed. Backlog and plan statuses updated. This runbook created; the old log in [planning/README.md](planning/README.md) moved here.
  Note: the roastery clone shows 6 files modified on `fix/model-schema`; the change is line endings only (no content), safe to discard with `git checkout -- .` before `git switch main`.
  **Where we stopped / next step:** see the top of this file.
- **2026-10-19** · PRs #2–#4 merged; #3 had landed on the stacked base branch, so [PR #5](https://github.com/purrMonster/pourOver/pull/5) brings its model fixes into main. meowGram adapter (S3.1.1) built as a polling bot against meowGram Release 2's planned bot API: [PR #6](https://github.com/purrMonster/pourOver/pull/6). Gemma runs on roastery: 32% (grammar forced list_due), then 36% (envelope, invented dates); both causes fixed in #5. Median about 15 s a message: check llama-swap runs Gemma with `-ngl 99`.
  **Where we stopped / next step:** owner merges #5, reviews #6; Gemma rerun on main; next build item is the Compose stack (S5.1.1).
- **2026-10-19** · Vikunja contract test (S5.2.1) run against the real Vikunja 2.7.0 that purrBrews pins: the v0.1 client used v1's `/tasks/all`, which 2.7.0 rejects, so every message would have failed. Client moved to API v2; 6 live tests pass, including the service end to end. [PR #4](https://github.com/purrMonster/pourOver/pull/4).
  **Where we stopped / next step:** owner reviews PRs #2–#4, reruns the Gemma eval, decides on the contract test in CI.
- **2026-10-18** · Eval sets added from the owner's generated output: set A (50, the gate) and set B (51); a third set dropped. Cross-checking them fixed parser gaps and an offline bug that filed greetings and questions as tasks. [PR #2](https://github.com/purrMonster/pourOver/pull/2), 103 tests. roastery set up for evals (Python 3.13 via winget, venv).
  **Where we stopped / next step:** owner reviews PR #2; then run both sets on roastery.
- **2026-10-18** · Repo created by owner; v0.1 pushed and [PR #1](https://github.com/purrMonster/pourOver/pull/1) merged. Docs rewritten to the translator shape (S0.1.1–S0.1.2); old design moved to `later/pages-design/`.
  **Where we stopped / next step:** M0 eval set and runs.
- **2026-10-18** · v0.1 code built in a session sandbox: schema, time parser, fast path, model client, validator, planner, Vikunja client, store, queue, replies, FastAPI app, eval runner, Dockerfile, CI. 72 tests against fakes.
  **Where we stopped / next step:** owner creates the repo.
- **2026-10-14** · Stir 3 of the idea; start gates cleared (gate 2 bypassed with the guardrail). Planning folder with epics, features and stories created.
  **Where we stopped / next step:** build v0.1.
