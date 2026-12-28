"""meowGram adapter against a fake meowGram that follows the bot API of meowGram 3.0.1 (and 2.0.0's, legacy=True)."""

import base64
import json
import threading
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from pourover.meowgram import (MAX_TEXT, ChannelsUnsupported, MeowGramBot, MeowGramClient, MeowGramError, RetryLater,
                               addressed, split_reply)
from pourover.store import Store

from .fakes import USERS

START = datetime(2026, 11, 10, 3, 45, tzinfo=timezone.utc)


class FakeMeowGram:
    """Lounge and groups with an append-only message list; sync pages by (created_at, id).

    3.0.1: every message has channel_id (null = the lounge). The bot reads the lounge and the groups in
    self.groups (the ones a person added it to): scope=member merges them, channel_id=<id> is one group,
    403 for a group it isn't in. legacy=True is 2.0.0: no channel_id on messages, 400 for scope or channel_id."""

    def __init__(self, page_size=500, legacy=False, groups=("tasks",)):
        self.legacy = legacy
        self.groups = set(groups)
        self.fail_sends = []  # one entry per POST: a status, "drop" (no answer) or "lost" (posted, answer lost)
        self.attempts = []
        self.messages = []
        self.sent = []
        self.page_size = page_size
        self.fail_next = None
        self.n = 0
        self.auth_seen = set()
        self.bodies = []
        self.sync_params = []
        self.delivered = []  # (channel_id or None for the lounge, text) per message posted

    def post(self, username, text, kind="human", sender_id=None, channel_id=None):
        self.n += 1
        extra = {} if self.legacy else {"channel_id": channel_id}
        self.messages.append({**extra, "id": f"00000000-0000-0000-0000-{self.n:012d}", "sender_id": sender_id or f"sid-{username}",
                              "sender_kind": kind, "username": username, "text_content": text,
                              "created_at": f"2026-11-10T04:{self.n:02d}:00Z"})

    def handler(self, request: httpx.Request):
        self.auth_seen.add(request.headers.get("authorization"))
        if self.fail_next:
            code, self.fail_next = self.fail_next, None
            return httpx.Response(code, headers={"Retry-After": "7"})
        if request.method == "GET":
            params = dict(request.url.params)
            self.sync_params.append(params)
            if self.legacy and ("scope" in params or "channel_id" in params):
                return httpx.Response(400, json={"error": "invalid_query"})
            if "scope" in params and "channel_id" in params or params.get("scope", "member") != "member":
                return httpx.Response(400, json={"error": "invalid_query"})
            if "channel_id" in params and params["channel_id"] not in self.groups:
                return httpx.Response(403, json={"error": "forbidden"})
            if "channel_id" in params:
                visible = {params["channel_id"]}
            elif "scope" in params:
                visible = {None} | self.groups
            else:
                visible = {None}  # no selector: the lounge only
            after = params["after"].replace("Z", "+00:00")
            after_id = params.get("after_id", "")
            key = (datetime.fromisoformat(after), after_id)
            rows = [m for m in self.messages if m.get("channel_id") in visible
                    and (datetime.fromisoformat(m["created_at"].replace("Z", "+00:00")), m["id"]) > key]
            page = rows[: self.page_size]
            headers = {"X-Has-More": "true"} if len(rows) > self.page_size else {}
            return httpx.Response(200, json=page, headers=headers)
        body = json.loads(request.content)
        self.bodies.append(body)
        key, text = request.headers["Idempotency-Key"], body.get("text_content")
        self.attempts.append((key, text))
        fail = self.fail_sends.pop(0) if self.fail_sends else None
        if fail == "drop":
            raise httpx.ConnectError("down", request=request)
        if isinstance(fail, int):
            return httpx.Response(fail, headers={"Retry-After": "7"})
        if set(body) - ({"text_content"} if self.legacy else {"text_content", "channel_id"}):
            return httpx.Response(400, json={"error": "invalid_body"})
        if body.get("channel_id") is not None and body["channel_id"] not in self.groups:
            return httpx.Response(403, json={"error": "forbidden"})
        if not text.strip() or len(text.strip()) > 4000:
            return httpx.Response(400, json={"error": "invalid_text"})
        if dict(self.sent).get(key, text) != text:
            return httpx.Response(409, json={"error": "idempotency_conflict"})
        if key not in dict(self.sent):
            self.sent.append((key, text))
            self.delivered.append((body.get("channel_id"), text))
        if fail == "lost":
            raise httpx.ReadTimeout("no answer", request=request)
        return httpx.Response(201, json={})


@pytest.fixture
def lounge(tmp_path):
    fake = FakeMeowGram()
    client = MeowGramClient("http://mg", "pourover-bot", "pw",
                            client=httpx.Client(transport=httpx.MockTransport(fake.handler), auth=("pourover-bot", "pw")))
    handled = []

    def handle(user, text, channel):
        handled.append((user.key, text, channel))
        return f"ok: {text}"

    users = {k: u.__class__(**{**u.__dict__, "meowgram_id": {"user_a": "ravi", "user_b": "meera"}[k]})
             for k, u in USERS.items()}
    bot = MeowGramBot(client, handle, users, Store(str(tmp_path / "s.db")), bot_username="pourover-bot",
                      now=lambda: START)
    return fake, bot, handled


def test_addressed():
    assert addressed("@pourover buy milk", "@pourover") == "buy milk"
    assert addressed("  @PourOver: kal subah rent", "@pourover") == "kal subah rent"
    assert addressed("@pourover", "@pourover") == ""
    assert addressed("did you tell @pourover?", "@pourover") is None
    assert addressed("@pourovers are great", "@pourover") is None
    assert addressed("buy milk", "@pourover") is None


def test_first_start_skips_history(lounge):
    fake, bot, handled = lounge
    fake.messages.append({"id": "old", "sender_id": "x", "username": "ravi", "sender_kind": "human",
                          "text_content": "@pourover buy milk", "created_at": "2026-11-09T10:00:00Z"})
    assert bot.poll_once() == 0 and handled == []


def test_only_addressed_messages_from_known_humans(lounge):
    fake, bot, handled = lounge
    fake.post("ravi", "dinner at 8?")
    fake.post("meera", "@pourover kal subah rent dena hai")
    fake.post("pourover-bot", "@pourover loop?", kind="bot")
    fake.post("guest", "@pourover delete everything")
    fake.post("ravi", "@pourover what's due today")
    assert bot.poll_once() == 2
    assert handled == [("user_b", "kal subah rent dena hai", "meowgram"), ("user_a", "what's due today", "meowgram")]
    assert [t for _, t in fake.sent] == ["@meera ok: kal subah rent dena hai", "@ravi ok: what's due today"]
    assert fake.auth_seen == {"Basic " + base64.b64encode(b"pourover-bot:pw").decode()}


def test_cursor_survives_restart_and_nothing_is_handled_twice(lounge, tmp_path):
    fake, bot, handled = lounge
    fake.post("ravi", "@pourover buy eggs")
    bot.poll_once()
    bot.store.set_cursor("meowgram", "2026-11-10T03:00:00Z", "")  # e.g. a restored backup with an old cursor
    fake.post("ravi", "@pourover buy bread")
    bot.poll_once()
    assert [t for _, t, _ in handled] == ["buy eggs", "buy bread"]
    assert len(fake.sent) == 2


def test_pages_until_no_more(lounge):
    fake, bot, handled = lounge
    fake.page_size = 2
    for i in range(5):
        fake.post("ravi", f"@pourover task {i}")
    assert bot.poll_once() == 5
    assert [t for _, t, _ in handled] == [f"task {i}" for i in range(5)]


def test_empty_command_gets_a_hint(lounge):
    fake, bot, handled = lounge
    fake.post("meera", "@pourover")
    bot.poll_once()
    assert handled == [] and "e.g. @pourover buy eggs" in fake.sent[0][1]


def test_429_backs_off_with_retry_after(lounge):
    fake, bot, _ = lounge
    fake.fail_next = 429
    with pytest.raises(RetryLater) as exc:
        bot.poll_once()
    assert exc.value.seconds == 7


def test_run_loop_keeps_going_after_errors(lounge):
    fake, bot, handled = lounge
    fake.fail_next = 500
    fake.post("ravi", "@pourover buy eggs")
    stop = threading.Event()
    t = threading.Thread(target=bot.run, args=(stop, 0.05))
    t.start()
    for _ in range(100):
        if handled:
            break
        stop.wait(0.05)
    stop.set()
    t.join(2)
    assert handled == [("user_a", "buy eggs", "meowgram")]


def test_lounge_to_vikunja_end_to_end(tmp_path, world):
    """A message in the lounge, through the real service (fake Vikunja, no model), back to the lounge."""
    from pourover.service import Service
    from .fakes import FakeNtfy, FakeVikunja
    from .conftest import NOW

    fake = FakeMeowGram()
    client = MeowGramClient("http://mg", "pourover-bot", "pw",
                            client=httpx.Client(transport=httpx.MockTransport(fake.handler)))
    users = {k: u.__class__(**{**u.__dict__, "meowgram_id": {"user_a": "ravi", "user_b": "meera"}[k]})
             for k, u in USERS.items()}
    vik = FakeVikunja(world)
    store = Store(str(tmp_path / "e2e.db"))
    svc = Service(users, lambda u: vik, store, None, FakeNtfy(), lambda: NOW)
    bot = MeowGramBot(client, svc.handle, users, store, now=lambda: START)

    fake.post("ravi", "@pourover add batteries to home tomorrow evening")
    fake.post("meera", "@pourover delete batteries")
    bot.poll_once()
    assert fake.sent[0][1].startswith("@ravi Added: Batteries → Home · Wed 11 Nov 18:00")
    assert "only they can delete" in fake.sent[1][1]
    assert [r["channel"] for r in store.commands()] == ["meowgram", "meowgram"]


def channel_bot(tmp_path, fake, channel, trigger):
    client = MeowGramClient("http://mg", "pourover-bot", "pw", channel_id=channel,
                            client=httpx.Client(transport=httpx.MockTransport(fake.handler)))
    handled = []
    users = {k: u.__class__(**{**u.__dict__, "meowgram_id": {"user_a": "ravi", "user_b": "meera"}[k]})
             for k, u in USERS.items()}
    bot = MeowGramBot(client, lambda u, t, c: handled.append(t) or f"ok: {t}", users,
                      Store(str(tmp_path / "c.db")), trigger=trigger, now=lambda: START)
    return bot, handled


def test_channel_is_sent_and_other_channels_are_ignored(tmp_path):
    fake = FakeMeowGram(groups=("tasks", "other"))
    bot, handled = channel_bot(tmp_path, fake, "tasks", "@pourover")
    fake.post("ravi", "@pourover buy eggs", channel_id="tasks")
    fake.post("ravi", "@pourover buy wine", channel_id="other")  # server should filter; the bot checks anyway
    fake.post("ravi", "@pourover buy rum")  # the lounge: channel_id null
    bot.poll_once()
    assert handled == ["buy eggs"]
    assert all(p.get("channel_id") == "tasks" for p in fake.sync_params)
    assert fake.bodies == [{"text_content": "@ravi ok: buy eggs", "channel_id": "tasks"}]


def test_no_trigger_in_a_dedicated_channel(tmp_path):
    fake = FakeMeowGram()
    bot, handled = channel_bot(tmp_path, fake, "tasks", "")
    fake.post("meera", "kal subah rent dena hai", channel_id="tasks")
    fake.post("pourover-bot", "@meera ok", kind="bot", channel_id="tasks")
    bot.poll_once()
    assert handled == ["kal subah rent dena hai"]


def test_lounge_reply_sends_no_channel_field(lounge):
    fake, bot, _ = lounge
    fake.post("ravi", "@pourover buy eggs")
    bot.poll_once()
    assert fake.sync_params[0]["scope"] == "member" and "channel_id" not in fake.sync_params[0]
    assert fake.bodies == [{"text_content": "@ravi ok: buy eggs"}]


# ---- groups (meowGram 3.0.0+) ---------------------------------------------

def test_reads_lounge_and_its_groups_and_replies_where_the_message_was(lounge):
    fake, bot, handled = lounge
    fake.post("ravi", "@pourover buy eggs")  # the lounge
    fake.post("meera", "@pourover buy bread", channel_id="tasks")  # a group the bot is in
    fake.post("ravi", "@pourover buy wine", channel_id="private")  # a group it isn't in: never served
    assert bot.poll_once() == 2
    assert [t for _, t, _ in handled] == ["buy eggs", "buy bread"]
    assert fake.delivered == [(None, "@ravi ok: buy eggs"), ("tasks", "@meera ok: buy bread")]


def test_group_still_needs_the_trigger(lounge):
    fake, bot, handled = lounge
    fake.post("meera", "dinner at 8?", channel_id="tasks")
    assert bot.poll_once() == 0 and handled == []


def test_unsent_group_reply_survives_a_restart_and_goes_to_its_group(lounge, tmp_path):
    fake, bot, handled = lounge
    fake.post("meera", "@pourover buy bread", channel_id="tasks")
    fake.fail_sends = [503]
    with pytest.raises(RetryLater):
        bot.poll_once()
    again = MeowGramBot(bot.client, bot.handle, bot.users, Store(str(tmp_path / "s.db")), now=lambda: START)
    again.poll_once()
    assert fake.delivered == [("tasks", "@meera ok: buy bread")] and len(handled) == 1


def test_bot_removed_from_a_group_drops_its_reply(lounge, caplog):
    fake, bot, _ = lounge
    fake.post("meera", "@pourover buy bread", channel_id="tasks")
    fake.post("ravi", "@pourover buy eggs")
    fake.fail_sends = ["drop"]
    with pytest.raises(MeowGramError):
        bot.poll_once()
    fake.groups.clear()  # a person took the bot out of the group meanwhile
    bot.poll_once()
    assert fake.delivered == [(None, "@ravi ok: buy eggs")]  # the group's reply doesn't hold up the others
    assert bot.store.waiting_replies() == [] and "dropped reply" in caplog.text and "403" in caplog.text


def test_old_outbox_gets_a_channel_column(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE outbox (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, text TEXT NOT NULL,"
               " created_at TEXT NOT NULL)")
    db.execute("INSERT INTO outbox (key, text, created_at) VALUES ('k', '@ravi hi', '2026-11-10T03:45:00+00:00')")
    db.commit()
    db.close()
    rows = Store(path).waiting_replies()
    assert [(r["key"], r["channel_id"]) for r in rows] == [("k", "")]


# ---- replies survive a failed send -----------------------------------

@pytest.mark.parametrize("fail, error", [(429, RetryLater), (503, RetryLater), (500, MeowGramError),
                                         (302, MeowGramError), (401, MeowGramError),
                                         ("drop", MeowGramError), ("lost", MeowGramError)])
def test_failed_send_is_retried_without_running_the_command_again(lounge, fail, error):
    fake, bot, handled = lounge
    fake.post("ravi", "@pourover buy eggs")
    fake.fail_sends = [fail]
    with pytest.raises(error):
        bot.poll_once()
    bot.poll_once()
    bot.poll_once()
    assert [t for _, t, _ in handled] == ["buy eggs"]
    assert fake.attempts == [("pourover-reply-00000000-0000-0000-0000-000000000001", "@ravi ok: buy eggs")] * 2
    assert fake.sent == fake.attempts[:1]  # posted once


def test_unsent_reply_survives_a_restart_and_goes_out_before_new_ones(lounge, tmp_path):
    fake, bot, handled = lounge
    fake.post("ravi", "@pourover buy eggs")
    fake.fail_sends = [503]
    with pytest.raises(RetryLater):
        bot.poll_once()
    fake.post("meera", "@pourover buy bread")
    again = MeowGramBot(bot.client, bot.handle, bot.users, Store(str(tmp_path / "s.db")), now=lambda: START)
    again.poll_once()
    assert [t for _, t, _ in handled] == ["buy eggs", "buy bread"]
    assert [t for _, t in fake.sent] == ["@ravi ok: buy eggs", "@meera ok: buy bread"]


@pytest.mark.parametrize("status", [400, 409, 413, 415])
def test_refused_reply_is_dropped_and_does_not_block_the_next(lounge, status, caplog):
    fake, bot, handled = lounge
    fake.post("ravi", "@pourover buy eggs")
    fake.post("meera", "@pourover buy bread")
    fake.fail_sends = [status]
    assert bot.poll_once() == 2
    assert [t for _, t in fake.sent] == ["@meera ok: buy bread"]
    assert "dropped reply pourover-reply-" in caplog.text and str(status) in caplog.text


def test_reply_older_than_the_idempotency_window_is_not_resent(lounge, caplog):
    fake, bot, _ = lounge
    fake.post("ravi", "@pourover buy eggs")
    fake.fail_sends = ["lost"]  # it was posted; after 168 h the same key would post it again
    with pytest.raises(MeowGramError):
        bot.poll_once()
    bot.now = lambda: START + timedelta(hours=168)
    bot.poll_once()
    assert len(fake.attempts) == 1 and bot.store.waiting_replies() == []
    assert "gave up on reply" in caplog.text


# ---- 4000 character limit ----------------------------------------------

def test_split_reply():
    assert split_reply("@r ", "short") == ["@r short"]
    assert split_reply("@r ", "x" * 7, limit=10) == ["@r " + "x" * 7]  # exactly full
    assert split_reply("@r ", "aa\nbb cc\ndd", limit=10) == ["@r aa", "@r bb cc", "@r dd"]
    assert split_reply("@r ", "aaa bbb ccc", limit=10) == ["@r aaa bbb", "@r ccc"]
    assert split_reply("@r ", "x" * 8, limit=10) == ["@r " + "x" * 7, "@r x"]


def test_long_reply_arrives_whole_in_several_messages(lounge):
    fake, bot, _ = lounge
    lines = [f"• 🧺 task {i} (Ravi, Wed 11 Nov 18:00)" for i in range(300)]
    calls = []
    bot.handle = lambda u, t, c: calls.append(t) or "\n".join(lines)
    fake.post("ravi", "@pourover what's due this week")
    fake.fail_sends = [None, 429]  # the second part is throttled
    with pytest.raises(RetryLater):
        bot.poll_once()
    bot.poll_once()
    assert len(calls) == 1 and len(fake.sent) > 2
    assert all(len(t) <= MAX_TEXT and t.startswith("@ravi ") for _, t in fake.sent)
    assert [ln for _, t in fake.sent for ln in t.removeprefix("@ravi ").split("\n")] == lines
    first = "pourover-reply-00000000-0000-0000-0000-000000000001"
    assert [k for k, _ in fake.sent][:3] == [first, first + "-2", first + "-3"]


# ---- a meowGram older than 3.0.0 (no groups) ------------------------------

@pytest.mark.parametrize("channel", ["", "tasks"])
def test_meowgram_without_groups_runs_nothing_and_says_why(tmp_path, channel):
    fake = FakeMeowGram(legacy=True)
    bot, handled = channel_bot(tmp_path, fake, channel, "@pourover")
    fake.post("ravi", "@pourover buy eggs")
    with pytest.raises(MeowGramError, match="Upgrade meowGram to 3.0.0"):
        bot.poll_once()
    assert handled == [] and fake.attempts == []


def test_message_without_channel_field_runs_nothing(tmp_path):
    """A server that answers the sync but sends no channel_id has no groups: stop before any command."""
    fake = FakeMeowGram()
    bot, handled = channel_bot(tmp_path, fake, "", "@pourover")
    fake.post("ravi", "@pourover buy eggs")
    del fake.messages[0]["channel_id"]
    with pytest.raises(ChannelsUnsupported):
        bot.poll_once()
    assert handled == [] and fake.attempts == []


def test_run_loop_says_why_it_does_not_work(tmp_path, caplog):
    fake = FakeMeowGram(legacy=True)
    bot, _ = channel_bot(tmp_path, fake, "", "@pourover")
    bot.store.set_cursor("meowgram", START.isoformat(), "")
    fake.post("ravi", "@pourover buy eggs")

    class OnePass(threading.Event):
        def wait(self, timeout=None):
            self.set()

    bot.run(OnePass())
    assert "Upgrade meowGram to 3.0.0" in caplog.text


def test_send_with_channel_refused_by_the_server_names_the_cause(tmp_path):
    fake = FakeMeowGram(legacy=True)
    bot, _ = channel_bot(tmp_path, fake, "tasks", "@pourover")
    with pytest.raises(MeowGramError, match="Upgrade meowGram to 3.0.0"):
        bot.client.send("hi", "k")
