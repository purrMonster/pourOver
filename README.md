# pourOver

Text a task in meowGram; it lands in Vikunja, filed properly. You pour text in, it brews a task.

```
meowGram bot ──► POST /inbound ──► fast path ──┐
                                   (no model)  ├─► validator ──► Vikunja (tasks, reminders, repeats)
                     llama-swap ◄── model path ┘        │
                     (JSON-schema plan only)            └─► reply in chat · ntfy for queued results and errors
```

Design and decisions live in the private `pourover-docs` folder; this repo is the code.

## What v1 does

| Message | Result |
| --- | --- |
| `remind me to pay rent tmrw evening` | Task in Bills, due and reminder Wed 18:00 |
| `kal shaam eggs aur bread lena hai` | Two tasks in Groceries, labelled shopping |
| `done electricity bill` | Marks the matching open task done |
| `done milk` | Asks which one, when two tasks match |
| `what's due today` / `anything overdue?` / `this week` | Lists everyone's open tasks, read only |
| `delete bike insurance` → `yes` | Deletes, only if the sender owns the task |
| `undo` | Offers to delete what pourOver just created for you |

Reminders ring on phones through Vikunja's CalDAV in the native reminders app. pourOver never schedules anything itself.

## How a message is handled

1. **Fast path** (plain code): what's due, done, delete, `add X to <project>`. No model call.
2. **Model path**: anything else goes to the model with the household snapshot (projects, labels, users, open tasks), the message fenced as data, and a date hint from the plain-code parser. Output is constrained to the plan JSON schema.
3. **Validator**: every plan, from either path, must point at existing projects, labels, users and open tasks. Deleting someone else's task is refused. Anything else: "Couldn't file that. Nothing changed."
4. **Model offline** (roastery off or in game mode): a message with a time is filed in Inbox straight away; one without a time waits in a queue, runs when the model is back, and reports on ntfy. It gives up after 6 hours.
5. Deletes always wait for `yes`. Every message, plan and outcome goes into the command log (SQLite, WAL).

## Run locally

```sh
pip install ".[dev]"
pytest -q
cp .env.example .env && cp config/users.example.yaml config/users.yaml   # fill in real values, never commit them
uvicorn pourover.app:create_app --factory --port 8000
```

`POST /inbound` with header `X-Pourover-Token` and body `{"sender": "<meowGram id>", "text": "..."}` returns `{"reply": "..."}`. `GET /healthz` is for Gatus.

## Eval

```sh
python -m pourover.evaluate --check --messages eval/messages.yaml          # lint the set
python -m pourover.evaluate --messages eval/messages.yaml \
    --llm-url http://roastery.lan:8080 --model gemma-4-12b                 # score a model
```

If the endpoint needs a login (LiteLLM on the fleet does), set `LLM_USER` and `LLM_PASSWORD` in the environment first; the eval signs in with Basic auth, like the service. A refused login stops the run without a report.

Runs the full planner (fast path, then model) against expected plans, with no Vikunja writes, and writes a report to `eval/results/<model>.json`. A model ships only with 100% valid plans, at least 90% exact, zero wrong deletes and zero writes from questions. Titles are compared without case, punctuation or articles.

| Set | Items | What |
| --- | --- | --- |
| `eval/messages.yaml` | 50 | Set A, the main gate (m001–m050) |
| `eval/messages-b.yaml` | 51 | Set B, a second opinion (m100–m150) |
| `eval/sample.yaml` | 4 | Smoke test for the runner |

Both sets were generated with the prompt in `pourover-docs/eval/` and reviewed by hand plus `--check`. Without `--llm-url` the runner scores the fast path and offline fallback alone (set A: 22% exact, no wrong deletes, no writes from questions): the floor a model has to beat.

## Status

v0.1, not deployed.

- **Vikunja: verified.** The client speaks Vikunja's API v2 and is checked against the real, pinned Vikunja 2.7.0 (the version purrBrews runs) by `scripts/contract-vikunja.sh`: it downloads the release binary, checks its sha256, starts it on localhost with a throwaway SQLite, and runs `tests/contract` (client calls plus the whole service end to end). Bump the version and `scripts/vikunja.sha256` together with the stack.
- **llama-swap:** accepts `response_format: json_schema` (first real eval runs on roastery, Oct 2026).
- **meowGram: checked against 3.0.1's source, not yet run against a live server.** The adapter matches the bot API (Basic-auth bot, polling `GET /api/messages/sync?scope=member`, `POST /api/messages` with `{"text_content": ..., "channel_id": ...}` and an `Idempotency-Key`; meowGram [runbook](https://github.com/purrMonster/meowGram/blob/main/runbook.md) 13.8, 13.9 and 16). Needs meowGram 3.0.0 or newer: 2.0.0 has no groups and the bot stops with an error that says so. Bot sign-in is off in meowGram by default (`BOT_BASIC_AUTH_ENABLED`) and has to be switched on before pourOver can connect.
- **To do:** the Compose stack in `purrbrews-containers` (internal only behind Traefik, Gatus check).

## meowGram

By default pourOver reads meowGram's shared lounge and every group a person has added it to, and only answers messages that start with `@pourover` (`MEOWGRAM_TRIGGER`), replying in the same chat, addressed to the sender:

```
Ravi:     @pourover kal shaam eggs aur bread lena hai
pourOver: @ravi Added: Buy eggs → Groceries · Wed 11 Nov 18:00 · #shopping
          Added: Buy bread → Groceries · Wed 11 Nov 18:00 · #shopping
```

- **Groups:** a person adds pourOver's bot account to a group in meowGram (it shows in the member picker once the bot has signed in once). From then on pourOver hears `@pourover` there and answers there; meowGram never shows it a group it isn't in. Adding it doesn't replay the group's older messages. If a person takes it out again, a reply still waiting for that group is dropped (meowGram answers 403), and the others go on.
- **One group only:** set `MEOWGRAM_CHANNEL` to a group's id and pourOver reads and posts only there. In its own group you can set `MEOWGRAM_TRIGGER=` (empty) so every message is a command.
- **Older meowGram:** 2.0.0 has no groups and answers 400; the bot then runs no commands and logs an error that says to upgrade meowGram.
- **Long replies** (over meowGram's 4,000 characters) are split between lines into several messages, each addressed to the sender.
- It ignores other bots (itself included) and senders not in `config/users.yaml` (`meowgram_id` is the meowGram username).
- On first start it begins from "now"; it never replays old chat.
- The cursor and the ids of handled messages live in SQLite, so a restart resumes where it stopped and nothing is filed twice.
- Replies are stored before they are sent. If meowGram is busy or unreachable, the same reply is resent with the same `Idempotency-Key` until it is accepted, without running the command again. It gives up after 7 days, when meowGram forgets the key, and drops a reply meowGram refuses for good (400, 409, 413, 415, and 403 for a group it was taken out of), with an error in the log. Only a crash while a command is running can still lose its reply.
- 429/503 from meowGram are honoured with `Retry-After`; other errors back off up to 5 minutes.

## Web pages

Off by default. With them on, pourOver also shows who has what today, the days after, and one task, and takes a new task as text. Tasks still live only in Vikunja.

| Phone, by day | Phone, by night |
| --- | --- |
| <img src="docs/screens/phone-day.jpg" width="280" alt="Today: Ravi's tasks under an orange cat, Meera's under a black and white cat"> | <img src="docs/screens/phone-night.jpg" width="280" alt="The same screen in dark colours"> |

- **Sign-in is the reverse proxy's job.** Set `POUROVER_WEB_TOKEN` (24 random characters or more). On the pages' route, the proxy must ask for a login, pass the name on as `Remote-User`, and add the token as `X-Pourover-Web-Token`. The proxy must overwrite both headers if a browser sends them. Without the right token, pourOver answers 401.
- **Who's who:** the login name is matched to `web_user` in `config/users.yaml`, or to `meowgram_id` when that isn't set. `coat` picks a person's cat.
- **Whose task it is:** whoever it's assigned to; with nobody assigned, whoever added it.
- **Ticking** works on anyone's task, as in chat, and so does unticking. A repeating task re-opens with its next date, so it can't be unticked here.
- **Deleting** works only on tasks you added, on a page that asks first. Undo removes what you just added.
- **Adding** goes through the same path as a chat message. Every tap and message leaves a row in the command log.
- Vikunja token permissions are the same as before; reopening uses the task update permission.

## Vikunja notes

- API v2 (`/api/v2`). v1 is frozen at 2.4.0 and its `/tasks/all` already fails on 2.7.0.
- Labels belong to the user who made them, so pourOver creates its four labels (`chores`, `pourover`, `shopping`, `urgent`) for each user on first use.
- Anyone with write access to a shared project can delete any task in it. "Delete only your own tasks" is enforced by pourOver.
- Marking a repeating task done re-opens it with the next due date; the reply says when.

## How this was built

Claude Code wrote most of pourOver from my specs. It works on branches and opens pull requests, and I review and merge each one.
