"""meowGram adapter: pourOver as a bot in the household lounge.

Checked against meowGram 2.0.0 (its runbook 13.8 and 13.9, handler/send.go and
sync.go, chat/message_service.go):

- Bots authenticate with HTTP Basic (an LLDAP account in the bot group). The
  server ships with this switched off (BOT_BASIC_AUTH_ENABLED=false).
- New messages: GET /api/messages/sync?after=<RFC 3339>&after_id=<uuid>, oldest
  first, at most 500 a page, header X-Has-More: true when there may be more.
- Sending: POST /api/messages, body exactly {"text_content": ...}, 1 to 4000
  characters, with an Idempotency-Key header. The same key and text replays the
  first answer without posting again, for 168 hours; the same key with another
  text is a 409. Any 2xx is success.
- 429 and 503 carry Retry-After in whole seconds.

Channels: 2.0.0 has none, and answers 400 to a send with channel_id, so
MEOWGRAM_CHANNEL must stay empty until meowGram ships them. When it is set, the
bot sends channel_id on sync and send and acts only on messages from that
channel. A message with no channel_id field at all means the server has no
channels: the bot then stops with ChannelsUnsupported before running any command.

The trigger (default "@pourover") decides which messages are for pourOver. In
a dedicated channel it can be switched off (MEOWGRAM_TRIGGER empty): then every
message there is a command. The bot always ignores other bots including
itself, and senders it doesn't know.

Commands run at most once: a message id is recorded before it is handled, so
the same task is never filed twice. The reply is then stored before it is sent,
and resent with the same key and text until meowGram takes it, without running
the command again. Only a crash while a command is running can still lose a
reply (the sender just asks again).
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import httpx

from .config import User

log = logging.getLogger("pourover.meowgram")

SYNC_PATH = "/api/messages/sync"
SEND_PATH = "/api/messages"
MAX_TEXT = 4000  # characters per message; meowGram counts code points, as len() does
REPLY_TTL = timedelta(hours=168)  # meowGram forgets idempotency keys after this, so a later resend could post twice
REFUSED = {400, 409, 413, 415}  # sending the same reply again can never succeed
CHANNEL_HINT = ("MEOWGRAM_CHANNEL is set, but meowGram 2.0.0 has no channels and rejects channel_id. "
                "Leave MEOWGRAM_CHANNEL empty until meowGram ships channels.")


class MeowGramError(Exception):
    pass


class RetryLater(MeowGramError):
    def __init__(self, seconds: float):
        super().__init__(f"retry in {seconds:.0f}s")
        self.seconds = seconds


class SendRefused(MeowGramError):
    """meowGram will never accept this message as it is."""


class ChannelsUnsupported(MeowGramError):
    def __init__(self):
        super().__init__(CHANNEL_HINT)


@dataclass(frozen=True)
class Message:
    id: str
    sender_id: str
    username: str
    sender_kind: str
    text: str
    created_at: str
    channel_id: Optional[str] = None  # None: the server sent no such field; "": the lounge


class MeowGramClient:
    def __init__(self, base_url: str, bot_user: str, bot_password: str, client: Optional[httpx.Client] = None,
                 channel_id: str = ""):
        self.base = base_url.rstrip("/")
        self.channel_id = channel_id
        self.client = client or httpx.Client(timeout=15.0, auth=(bot_user, bot_password))

    def _check(self, r: httpx.Response) -> httpx.Response:
        if r.status_code == 429 or r.status_code == 503:
            try:
                wait = float(r.headers.get("Retry-After", "30"))
            except ValueError:
                wait = 30.0
            raise RetryLater(max(wait, 1.0))
        if not r.is_success:  # a redirect (say, to a login page) is a failure too
            raise MeowGramError(f"meowGram {r.request.method} {r.request.url.path} -> {r.status_code}: {r.text[:200]}")
        return r

    def sync(self, after: str, after_id: str = "") -> tuple[list[Message], bool]:
        params = {"after": after}
        if after_id:
            params["after_id"] = after_id
        if self.channel_id:
            params["channel_id"] = self.channel_id
        try:
            r = self._check(self.client.get(self.base + SYNC_PATH, params=params))
        except httpx.HTTPError as exc:
            raise MeowGramError(f"meowGram unreachable: {exc}") from exc
        msgs = [
            Message(
                id=m["id"],
                sender_id=str(m.get("sender_id", "")),
                username=m.get("username", ""),
                sender_kind=m.get("sender_kind") or "human",
                text=m.get("text_content", ""),
                created_at=m["created_at"],
                channel_id=str(m["channel_id"] or "") if "channel_id" in m else None,
            )
            for m in r.json() or []
        ]
        return msgs, r.headers.get("X-Has-More", "").lower() == "true"

    def send(self, text: str, idempotency_key: str) -> None:
        try:
            body = {"text_content": text}
            if self.channel_id:
                body["channel_id"] = self.channel_id
            r = self.client.post(self.base + SEND_PATH, json=body, headers={"Idempotency-Key": idempotency_key})
        except httpx.HTTPError as exc:
            raise MeowGramError(f"meowGram unreachable: {exc}") from exc
        if r.status_code in REFUSED:
            hint = f" ({CHANNEL_HINT})" if r.status_code == 400 and self.channel_id else ""
            raise SendRefused(f"meowGram refused a message: {r.status_code} {r.text[:200]}{hint}")
        self._check(r)


def addressed(text: str, trigger: str) -> Optional[str]:
    """The command if the message is for pourOver ("@pourover buy milk" -> "buy milk"), else None.
    With no trigger (a dedicated channel) every message is a command."""
    if not trigger:
        return text.strip()
    m = re.match(rf"^\s*{re.escape(trigger)}\b[\s,:\-]*(.*)$", text, re.I | re.S)
    if not m:
        return None
    return m.group(1).strip()


def split_reply(prefix: str, text: str, limit: int = MAX_TEXT) -> list[str]:
    """The reply as messages meowGram accepts, each starting with prefix. Splits between lines where
    it can, else between words, else mid-word."""
    room = limit - len(prefix)
    text = text.strip()
    parts = []
    while len(text) > room:
        cut = text.rfind("\n", 0, room + 1)
        if cut <= 0:
            cut = text.rfind(" ", 0, room + 1)
        if cut <= 0:
            cut = room
        parts.append(prefix + text[:cut].rstrip())
        text = text[cut:].lstrip()
    return parts + [prefix + text]


class MeowGramBot:
    """Polls meowGram, hands addressed messages to the service, posts the replies."""

    def __init__(self, client: MeowGramClient, handle: Callable[[User, str, str], str], users: dict[str, User],
                 store, trigger: str = "@pourover", bot_username: str = "", now: Callable[[], datetime] = None):
        self.client = client
        self.handle = handle
        self.users = users
        self.store = store
        self.trigger = trigger
        self.bot_username = bot_username.lower()
        self.now = now or (lambda: datetime.now(timezone.utc))

    def _user(self, msg: Message) -> Optional[User]:
        for u in self.users.values():
            if u.meowgram_id in (msg.sender_id, msg.username):
                return u
        return None

    def poll_once(self) -> int:
        """Send any replies still waiting, then one sync pass. Returns how many messages it answered."""
        self._send_waiting()
        after, after_id = self.store.get_cursor("meowgram")
        if after is None:  # first start: begin from now, never replay old history
            after, after_id = self.now().astimezone(timezone.utc).isoformat(), ""
            self.store.set_cursor("meowgram", after, after_id)
        answered = 0
        while True:
            msgs, more = self.client.sync(after, after_id)
            for msg in msgs:
                answered += self._process(msg)
                after, after_id = msg.created_at, msg.id
                self.store.set_cursor("meowgram", after, after_id)
                self._send_waiting()
            if not more or not msgs:
                return answered

    def _process(self, msg: Message) -> int:
        if self.client.channel_id:
            if msg.channel_id is None:
                raise ChannelsUnsupported()
            if msg.channel_id != self.client.channel_id:
                return 0  # another channel: not ours, even if the server sent it
        if msg.sender_kind == "bot" or (self.bot_username and msg.username.lower() == self.bot_username):
            return 0
        command = addressed(msg.text, self.trigger)
        if command is None:
            return 0
        if not self.store.mark_seen("meowgram", msg.id):
            return 0  # already handled (at most once)
        user = self._user(msg)
        if user is None:
            log.warning("ignoring message from unknown meowGram user %r", msg.username or msg.sender_id)
            return 0
        if not command:
            reply = f"Tell me what to do, e.g. {(self.trigger + ' ') if self.trigger else ''}buy eggs tomorrow evening"
        else:
            reply = self.handle(user, command, "meowgram")
        key = f"pourover-reply-{msg.id}"
        parts = split_reply(f"@{msg.username or user.name} ", reply)
        self.store.save_replies([(key if n == 1 else f"{key}-{n}", part) for n, part in enumerate(parts, 1)],
                                self.now())
        return 1

    def _send_waiting(self) -> None:
        """Send stored replies, oldest first. Each stays stored until meowGram takes it, so a failure
        here (it propagates) only delays the reply."""
        for row in self.store.waiting_replies():
            if self.now() - datetime.fromisoformat(row["created_at"]) >= REPLY_TTL:
                log.error("gave up on reply %s: not delivered within %s", row["key"], REPLY_TTL)
            else:
                try:
                    self.client.send(row["text"], idempotency_key=row["key"])
                except SendRefused as exc:
                    log.error("dropped reply %s: %s", row["key"], exc)
            self.store.drop_reply(row["key"])

    def run(self, stop: threading.Event, interval_s: float = 3.0) -> None:
        if self.client.channel_id:
            log.warning("MEOWGRAM_CHANNEL is set: this needs a meowGram newer than 2.0.0, which has no channels")
        wait = interval_s
        while not stop.is_set():
            try:
                self.poll_once()
                wait = interval_s
            except RetryLater as exc:
                wait = exc.seconds
                log.info("meowGram asked to back off: %s", exc)
            except ChannelsUnsupported as exc:
                wait = 300
                log.error("meowGram bot is not working: %s", exc)
            except Exception:
                wait = min(max(wait * 2, interval_s), 300)
                log.exception("meowGram poll failed; next try in %.0fs", wait)
            stop.wait(wait)
