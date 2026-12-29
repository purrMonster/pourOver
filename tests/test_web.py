import json
import re
from dataclasses import replace
from datetime import timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from pourover import board
from pourover.app import create_app
from pourover.config import Settings, load_settings
from pourover.model import ModelClient
from pourover.service import Service
from pourover.store import Store
from pourover.world import TaskRef

from .conftest import NOW
from .fakes import USERS, FakeNtfy, FakeVikunja

TOKEN = "w" * 32
SITE = {"Sec-Fetch-Site": "same-origin"}
PEOPLE = {k: replace(u, web_user=u.name.lower()) for k, u in USERS.items()}


class Site:
    def __init__(self, world, tmp_path, web_token=TOKEN):
        self.vik = FakeVikunja(world)
        self.ntfy = FakeNtfy()
        self.answer = None

        def model(_request):
            if self.answer is None:
                raise httpx.ConnectError("asleep")
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(self.answer)}}]})

        settings = Settings(db_path=str(tmp_path / "w.db"), inbound_token="s3cret", vikunja_url="http://v",
                            llm_url=None, llm_model="t", ntfy_url=None, tz=ZoneInfo("Asia/Kolkata"),
                            queue_expiry_hours=6, queue_interval_s=3600, users=PEOPLE, web_token=web_token)
        self.service = Service(PEOPLE, lambda u: self.vik, Store(settings.db_path),
                               ModelClient("http://llm", "t", client=httpx.Client(transport=httpx.MockTransport(model))),
                               self.ntfy, lambda: NOW)
        self.http = TestClient(create_app(settings, self.service), follow_redirects=False)

    def get(self, path, who="ravi", token=TOKEN):
        return self.http.get(path, headers={"X-Pourover-Web-Token": token, "Remote-User": who})

    def post(self, path, who="ravi", headers=SITE, **fields):
        return self.http.post(path, data=fields,
                              headers={"X-Pourover-Web-Token": TOKEN, "Remote-User": who, **headers})

    def write(self, text, who="ravi"):
        once = re.search(r'name="once" value="([^"]+)"', self.get("/add", who).text)[1]
        return self.post("/add", who, text=text, once=once)


@pytest.fixture
def site(world, tmp_path):
    return Site(world, tmp_path)


def section(html, name):
    return re.search(rf'<h2 id="who-\d">{name}</h2>(.*?)</section>', html, re.S)[1]


# ---- who gets in ---------------------------------------------------------
def test_off_unless_a_token_is_set(world, tmp_path):
    off = Site(world, tmp_path, web_token="")
    assert off.get("/").status_code == 404 and off.post("/done", id="101").status_code == 404


def test_needs_the_proxys_token_and_a_known_name(site):
    assert site.http.get("/", headers={"Remote-User": "ravi"}).status_code == 401
    assert site.get("/", token="x" * 32).status_code == 401
    assert site.get("/", who="").status_code == 403
    r = site.get("/", who="<b>stranger")
    assert r.status_code == 403 and "&lt;b&gt;stranger" in r.text and "<b>stranger" not in r.text
    assert site.get("/", who="Ravi").status_code == 200


def test_changes_only_from_our_own_pages(site):
    for headers in ({}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
                    {"Origin": "https://evil.example"}, {"Origin": "null"}):
        assert site.post("/done", headers=headers, id="101").status_code == 403
    assert not site.vik.calls
    assert site.post("/done", headers={"Origin": "http://testserver"}, id="101").status_code == 303


def test_pages_are_locked_down(site):
    r = site.get("/")
    assert "default-src 'none'" in r.headers["content-security-policy"] and r.headers["cache-control"] == "no-store"
    assert " style=" not in r.text and "<style" not in r.text and "onclick" not in r.text


def test_web_token_must_be_a_real_secret(tmp_path):
    (tmp_path / "u.yaml").write_text("users: {}")
    env = {"POUROVER_INBOUND_TOKEN": "i" * 32, "VIKUNJA_URL": "http://v", "POUROVER_USERS_FILE": str(tmp_path / "u.yaml")}
    assert load_settings(env).web_token == ""
    assert load_settings({**env, "POUROVER_WEB_TOKEN": TOKEN}).web_token == TOKEN
    with pytest.raises(RuntimeError, match="POUROVER_WEB_TOKEN"):
        load_settings({**env, "POUROVER_WEB_TOKEN": "short"})


# ---- today and the other days ----------------------------------------------
def test_today_shows_who_has_what(site):
    html = site.get("/").text
    mine, hers = section(html, "You"), section(html, "Meera")
    assert "Pay electricity bill" in mine and ">6 pm<" in mine and "Clean litter box" in mine
    assert "Yesterday, 9 am" in mine and "Call plumber" in mine  # overdue stays on Today
    assert "Buy milk<" in hers and "Was due 9 am" in hers and "8 Nov, 9 am" in hers
    assert "Buy cat food" not in mine and "3 to do" in mine
    assert html.index(">You<") < html.index(">Meera<")
    other = site.get("/", who="meera").text
    assert other.index(">You<") < other.index(">Ravi<") and "Buy milk<" in section(other, "You")


def test_a_task_shows_under_who_it_was_given_to(site):
    site.vik.makers[101] = "user_b"  # Meera wrote it down for Ravi
    assert "Pay electricity bill" in section(site.get("/").text, "You")
    site.vik.makers[105] = "guest"
    site.vik.tasks[600] = TaskRef(600, "From a guest", "Home", "nobody", NOW)
    assert "From a guest" in section(site.get("/").text, "Someone else")


def test_other_days(site):
    html = site.get("/").text
    days = re.findall(r'<a href="(/\?day=[^"]+)"', html)
    assert days == ["/?day=2026-11-11", "/?day=2026-11-12", "/?day=2026-11-13", "/?day=later"]
    assert "Buy cat food" in site.get(days[0]).text and "<h1>Tomorrow</h1>" in site.get(days[0]).text
    assert "20 Nov, 9 am" in site.get("/?day=later").text
    for odd in ("2020-01-01", "soon", "<script>"):
        assert "<h1>Today</h1>" in site.get("/?day=" + odd).text


def test_nothing_left(site):
    site.vik.tasks.clear()
    html = site.get("/").text
    assert "Nothing left today" in html and "Nothing for Meera today" in html


def test_titles_are_escaped(site):
    site.vik.tasks[601] = TaskRef(601, '<img src=x onerror=alert(1)>"', "Home", "user_a", NOW)
    assert "<img" not in site.get("/").text and "<img" not in site.get("/task/601").text


def test_vikunja_down(site):
    site.vik.down = True
    r = site.get("/")
    assert r.status_code == 502 and "Nothing changed" in r.text and "unreachable" not in r.text
    r = site.post("/done", id="101")
    assert r.status_code == 502 and "may not have been saved" in r.text


# ---- changes ----------------------------------------------------------------
def test_tick_and_untick(site):
    r = site.post("/done", id="105", day="today")  # anyone may tick anyone's task, as in chat
    assert r.status_code == 303 and r.headers["location"] == "/"
    hers = section(site.get("/").text, "Meera")
    assert "Mark Buy milk not done" in hers and "Done today" in hers
    site.post("/reopen", id="105")
    assert "Mark Buy milk done" in section(site.get("/").text, "Meera")
    assert [r["text"] for r in site.service.store.commands()] == ["done #105: Buy milk", "reopen #105: Buy milk"]


def test_ticking_on_another_day_stays_there(site):
    assert site.post("/done", id="102", day="2026-11-11").headers["location"] == "/?day=2026-11-11"
    assert site.post("/done", id="106", day="//evil.example").headers["location"] == "/"


def test_a_task_that_is_gone(site):
    site.post("/done", id="101")
    for r in (site.post("/done", id="101"), site.post("/done", id="x"), site.post("/done"), site.get("/task/101")):
        assert r.status_code == 404
    assert site.vik.calls == [("complete", 101)]


def test_delete_asks_first_and_only_your_own(site):
    assert "Delete this task" in site.get("/task/101").text and "Delete this task" not in site.get("/task/105").text
    assert "Pay electricity bill" in site.get("/task/101/delete").text and not site.vik.calls
    assert site.get("/task/105/delete").status_code == 403 and site.post("/delete", id="105").status_code == 403
    assert not site.vik.calls
    site.post("/delete", id="101")
    assert site.vik.calls == [("delete", 101)]


# ---- adding -----------------------------------------------------------------
def test_add_and_undo(site):
    r = site.write("add batteries to home tomorrow 6pm")
    html = site.get(r.headers["location"]).text
    assert "<h1>Added</h1>" in html and "Batteries" in html and "Tomorrow at 6 pm, Home, for you" in html
    assert site.get(r.headers["location"], who="meera").headers["location"] == "/"  # not hers to see
    site.post(r.headers["location"] + "/undo", who="meera")
    assert not any(c[0] == "delete" for c in site.vik.calls)
    site.post(r.headers["location"] + "/undo")
    assert ("delete", 501) in site.vik.calls
    assert "Removed again" in site.get(r.headers["location"]).text


def test_the_same_form_twice_files_once(site):
    for _ in range(2):
        assert site.post("/add", text="add batteries to home", once="abc").status_code == 303
    assert len(site.vik.calls) == 1


def test_add_nothing_or_nonsense_keeps_the_text(site):
    assert site.write("  ").status_code == 422
    r = site.write("hello there")
    assert r.status_code == 422 and "Nothing changed" in r.text and ">hello there</textarea>" in r.text
    assert site.post("/add", text="x" * 20_000).status_code == 413


def test_add_when_the_ai_is_away(site):
    inbox = site.get(site.write("remind me to call the bank friday 5pm").headers["location"]).text
    assert "went to Inbox" in inbox and "Friday at 5 pm" in inbox
    later = site.get(site.write("palak paneer ka saman").headers["location"]).text
    assert "Saved for later" in later and "6 hours" in later


def test_commands_written_as_text(site):
    assert site.write("what's due today").headers["location"] == "/"
    which = site.get(site.write("done milk").headers["location"]).text
    assert "Which one did you mean?" in which and "/task/105" in which and "/task/106" in which
    assert "Pay electricity bill" in site.get(site.write("done electricity bill").headers["location"]).text


def test_delete_written_as_text_never_waits_for_a_yes_in_chat(site):
    html = site.get(site.write("delete bike insurance").headers["location"]).text
    assert "Open the task to delete it" in html and "/task/104" in html
    site.service.handle(PEOPLE["user_a"], "yes")
    assert not any(c[0] == "delete" for c in site.vik.calls)


def test_a_yes_waiting_in_chat_survives_the_web(site):
    site.service.handle(PEOPLE["user_a"], "delete bike insurance")
    site.write("add batteries to home")
    assert site.service.handle(PEOPLE["user_a"], "yes") == "Deleted: Renew bike insurance"


def test_failed_add_says_to_check(site):
    site.vik.fail_on_create = True
    html = site.get(site.write("add batteries to home").headers["location"]).text
    assert "Something went wrong" in html and "Vikunja said no" not in html


# ---- words and coats --------------------------------------------------------
def test_when_in_words():
    assert board.when(NOW, NOW) == "Today at 9:15 am"
    assert board.when(NOW.replace(hour=0, minute=0) + timedelta(days=1), NOW) == "Tomorrow at 12 am"
    assert board.when(NOW.replace(hour=12, minute=5) + timedelta(days=3), NOW) == "Friday at 12:05 pm"
    assert board.when(NOW + timedelta(days=60), NOW) == "9 Jan at 9:15 am"
    assert board.when(None, NOW) == "No date"


def test_repeats_in_words():
    raw = {"id": 1, "title": "t", "project_id": 1}
    said = [board.card({**raw, **r}, {}, {}, NOW.tzinfo).repeat for r in (
        {}, {"repeat_mode": 1}, {"repeat_after": 86400}, {"repeat_after": 14 * 86400}, {"repeat_after": 3600})]
    assert said == ["", "every month", "every day", "every 2 weeks", "repeats"]


def test_coats_differ_and_stay_put():
    look = board.coats(USERS)
    assert len(set(look.values())) == len(USERS) and "siamese" not in look.values()
    assert board.coats(dict(reversed(USERS.items()))) == look
    assert board.coats({**USERS, "user_a": replace(USERS["user_a"], coat="calico")})["user_a"] == "calico"
