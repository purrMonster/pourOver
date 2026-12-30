"""The web pages: who has what today, the days after, one task, and adding a task as text.

Off unless POUROVER_WEB_TOKEN is set. Sign-in belongs to the reverse proxy: it asks for the login, passes the name on
in Remote-User and adds the shared token. The token is what makes the name believable, because pourOver's port can be
reached without going through the proxy. Vikunja still owns every task; nothing is stored here.
"""

from __future__ import annotations

import hmac
import logging
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from . import __version__, board
from .config import Settings, User
from .schema import CreateTask, DeleteTask, ListDue, Plan
from .service import Service

log = logging.getLogger("pourover")
HERE = Path(__file__).parent
MAX_FORM = 16_384
MAX_TEXT = 2000

HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; script-src 'self'; font-src 'self'; "
                               "img-src 'self'; manifest-src 'self'; connect-src 'self'; form-action 'self'; "
                               "base-uri 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


class Stop(Exception):
    """Ends a request with a page that says what happened."""

    def __init__(self, status: int, title: str, text: str, button: tuple[str, str] | None = None):
        self.status, self.title, self.text, self.button = status, title, text, button


def same_origin(request: Request) -> bool:
    """A form can only be sent from our own pages. Browsers say where it came from; no answer is a no."""
    site = request.headers.get("sec-fetch-site")
    if site:
        return site == "same-origin"
    origin = request.headers.get("origin", "")
    return bool(origin) and urlsplit(origin).netloc == request.headers.get("host")


async def form(request: Request) -> dict[str, str]:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_FORM:
            raise Stop(413, "That’s too long", f"A task can be up to {MAX_TEXT} characters. Nothing changed.",
                       ("Back to adding", "/add"))
    fields = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
    return {k: v[0] for k, v in fields.items()}


def add_web(app: FastAPI, settings: Settings, service: Service) -> None:
    env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True)
    env.globals.update(version=__version__)
    look = board.coats(service.users)

    def page(name: str, status: int = 200, **values) -> HTMLResponse:
        return HTMLResponse(env.get_template(name).render(**{"lights": ("violet", "violet"), **values}), status,
                            HEADERS)

    def go(path: str, **query) -> RedirectResponse:
        return RedirectResponse(path + ("?" + urlencode(query) if query else ""), 303, HEADERS)

    def home(view: str) -> RedirectResponse:
        return go("/") if view == "today" else go("/", day=view)

    @app.exception_handler(Stop)
    async def stopped(_request: Request, stop: Stop):
        return page("message.html", stop.status, title=stop.title, text=stop.text, button=stop.button)

    def viewer(request: Request) -> User:
        token = request.headers.get("x-pourover-web-token", "")
        if not hmac.compare_digest(token.encode(), settings.web_token.encode()):
            raise Stop(401, "Open pourOver through its usual address", "This way in doesn’t have a sign-in.")
        login = request.headers.get(settings.web_user_header, "")
        user = settings.user_by_web(login)
        if user is None:
            raise Stop(403, "pourOver doesn’t know you yet",
                       f"You’re signed in as {login or 'nobody'}. That name has to be added to pourOver’s users.")
        if request.method == "POST" and not same_origin(request):
            raise Stop(403, "That didn’t come from pourOver", "Nothing changed.", ("Go to Today", "/"))
        return user

    def tasks(user: User):
        now = service.now()
        try:
            found = service.backend_for(user).board(now.replace(hour=0, minute=0, second=0, microsecond=0))
        except Exception as exc:
            log.exception("board failed")
            raise Stop(502, "Your tasks can’t be shown right now",
                       "Vikunja, where they’re kept, isn’t answering. Nothing changed.", ("Try again", "/")) from exc
        return now, found

    def one(user: User, task_id: int):
        now, (projects, open_tasks, _) = tasks(user)
        found = next((t for t in open_tasks if t["id"] == task_id), None)
        if found is None:
            raise Stop(404, "That task isn’t open any more", "It was marked done or deleted. Nothing changed.",
                       ("Go to Today", "/"))
        return now, board.card(found, projects, service.owners, now.tzinfo)

    def tap(user: User, action: str, task_id: str) -> str:
        try:
            return service.tap(user, action, int(task_id))
        except (LookupError, ValueError) as exc:
            raise Stop(404, "That task isn’t there any more", "Someone may have changed it first. Nothing changed.",
                       ("Go to Today", "/")) from exc
        except PermissionError as exc:
            raise Stop(403, "Only the person who added a task can delete it", "Nothing changed.",
                       ("Go to Today", "/")) from exc
        except Exception as exc:
            log.exception("tap failed")
            raise Stop(502, "That may not have been saved",
                       "Vikunja, where your tasks are kept, stopped answering. Check Today before you try again.",
                       ("Go to Today", "/")) from exc

    def named(key: str, user: User) -> str:
        return "you" if key == user.key else service.names.get(key, "someone else")

    # ---- pages -------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def today(day: str = "today", user: User = Depends(viewer)):
        now, found = tasks(user)
        b = board.build(board.valid_view(day, now.date()), user.key, service.users, *found, now)
        cats = [p.coat for p in b.people if p.coat]
        return page("board.html", b=b, lights=(cats[0], cats[-1]))

    @app.get("/add", include_in_schema=False)
    def add_page(user: User = Depends(viewer)):
        return page("add.html", text="", problem="", once=secrets.token_urlsafe(16), lights=("siamese", "siamese"))

    @app.post("/add", include_in_schema=False)
    def add(user: User = Depends(viewer), sent: dict = Depends(form)):
        text = sent.get("text", "").strip()
        again = {"text": text, "once": secrets.token_urlsafe(16), "lights": ("siamese", "siamese")}
        if not text or len(text) > MAX_TEXT:
            problem = "Write what needs doing first." if not text else f"Keep it under {MAX_TEXT} characters."
            return page("add.html", 422, problem=problem, **again)
        if not service.store.mark_seen(f"web:{user.key}", sent.get("once", "")):
            return go("/")  # the same form sent twice: it was filed the first time
        reply = service.run(user, text, "web")
        if reply.outcome in ("no_plan", "invalid"):
            return page("add.html", 422, problem="That couldn’t be turned into a task. Nothing changed.", **again)
        ops = reply.plan.ops or [] if reply.plan else []
        if reply.outcome == "applied" and ops and all(isinstance(op, ListDue) for op in ops):
            return go("/")
        return go(f"/said/{reply.log_id}")

    @app.get("/said/{command_id}", include_in_schema=False)
    def said(command_id: int, user: User = Depends(viewer)):
        r = service.store.command(command_id, user.key)
        if r is None:
            return go("/")
        now, (projects, open_tasks, _) = tasks(user)
        cards = {t["id"]: board.card(t, projects, service.owners, now.tzinfo) for t in open_tasks}
        plan = Plan.model_validate_json(r["plan"]) if r["plan"] else None
        ops = (plan.ops or []) if plan else []
        made = [cards[i] for i in service.store.created_by(r) if i in cards]
        picks, title, text = [], "", ""
        if r["outcome"] == "applied" and any(isinstance(op, CreateTask) for op in ops):
            title = "Added" if made else "Removed again"
            text = "The AI is away, so it went to Inbox." if r["path"] == "fallback" and made else ""
        elif r["outcome"] == "applied":
            title, text = "Done", r["reply"].removeprefix("Done: ").replace(" ✓", "")
        elif r["outcome"] == "clarify":
            picks = [cards[i] for i in plan.candidates or [] if i in cards]
            title = "Which one did you mean?" if picks else "No open task matches that"
            text = "Nothing changed yet." if picks else "Nothing changed."
        elif r["outcome"] == "awaiting_confirm":
            picks = [cards[op.task_id] for op in ops if isinstance(op, DeleteTask) and op.task_id in cards]
            title = "Open the task to delete it" if picks else "Nothing left to delete"
            text = "Nothing changed yet." if picks else ""
        elif r["outcome"] == "refused":
            title, text = "Only the person who added a task can delete it", "Nothing changed."
        elif r["outcome"] == "queued":
            hours = int(service.expiry.total_seconds() // 3600)
            title = "Saved for later"
            text = (f"The AI is away. pourOver will file this when it’s back and send you a notification, "
                    f"or give up after {hours} hours.")
        else:
            title = "Something went wrong"
            text = "Some of it may have been saved. Check Today before you try again."
        return page("said.html", title=title, text=text, made=made, picks=picks, command_id=command_id,
                    wrote=r["text"], now=now, when=board.when, people=lambda c: " and ".join(named(k, user) for k in c.holders), look=look,
                    lights=("siamese", "siamese"))

    @app.get("/task/{task_id}", include_in_schema=False)
    def task_page(task_id: int, day: str = "today", user: User = Depends(viewer)):
        now, c = one(user, task_id)
        cats = [look[k] for k in c.holders]
        return page("task.html", c=c, cats_=cats, when=board.when(c.due, now), late=bool(c.due and c.due < now),
                    who=" and ".join(named(k, user) for k in c.holders) or "someone else",
                    maker=named(c.maker, user), mine=c.maker == user.key, day=board.valid_view(day, now.date()),
                    lights=(cats[0], cats[-1]) if cats else ("violet", "violet"))

    @app.get("/task/{task_id}/delete", include_in_schema=False)
    def delete_page(task_id: int, user: User = Depends(viewer)):
        _, c = one(user, task_id)
        if c.maker != user.key:
            raise Stop(403, "Only the person who added a task can delete it", "Nothing changed.",
                       ("Back to the task", f"/task/{task_id}"))
        return page("delete.html", c=c)

    # ---- changes -----------------------------------------------------
    @app.post("/{action}", include_in_schema=False)
    def change(action: str, user: User = Depends(viewer), sent: dict = Depends(form)):
        if action not in ("done", "reopen", "delete"):
            raise Stop(404, "There’s nothing here", "", ("Go to Today", "/"))
        tap(user, action, sent.get("id", ""))
        return home(board.valid_view(sent.get("day", ""), service.now().date()))

    @app.post("/said/{command_id}/undo", include_in_schema=False)
    def undo(command_id: int, user: User = Depends(viewer)):
        r = service.store.command(command_id, user.key)
        for task_id in service.store.created_by(r) if r else []:
            try:
                service.tap(user, "delete", task_id)
            except LookupError:
                pass  # already done or deleted
            except Exception as exc:
                log.exception("undo failed")
                raise Stop(502, "That may not have been undone",
                           "Vikunja, where your tasks are kept, stopped answering. Check Today.",
                           ("Go to Today", "/")) from exc
        return go(f"/said/{command_id}")

    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
