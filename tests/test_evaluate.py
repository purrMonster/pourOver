import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from pourover.evaluate import brief, main

from .conftest import ROOT


def test_runner_on_sample_without_model(tmp_path, capsys):
    code = main(["--messages", str(ROOT / "eval/sample.yaml"), "--world", str(ROOT / "eval/world.yaml"), "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert "4 messages" in out and "exact 75%" in out and "wrong deletes 0" in out
    assert code == 1  # 75% < 90%: no go, as expected without a model
    assert (tmp_path / "no-model.json").exists()


PLAN = {"kind": "plan", "ops": [{"op": "create_task", "title": "Pay rent", "project": "Bills", "labels": [], "assignee": "user_a"}]}


@pytest.fixture
def endpoint():
    """A stand-in for the model behind a login: 302 to a login page without credentials (as Authelia
    does for browsers), 401 with wrong ones, `status` for a signed-in request."""
    state = {"status": 200, "requests": 0}
    good = "Basic " + base64.b64encode(b"siamese:pw").decode()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            state["requests"] += 1
            sent = self.headers.get("Authorization")
            status = 302 if sent is None else 401 if sent != good else state["status"]
            body = json.dumps({"choices": [{"message": {"content": json.dumps(PLAN)}}]}).encode()
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/login")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


def run(endpoint, tmp_path):
    return main(["--messages", str(ROOT / "eval/sample.yaml"), "--world", str(ROOT / "eval/world.yaml"),
                 "--out", str(tmp_path), "--llm-url", endpoint["url"], "--model", "default"])


def test_signs_in_with_the_service_settings(endpoint, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LLM_USER", "siamese")
    monkeypatch.setenv("LLM_PASSWORD", "pw")
    run(endpoint, tmp_path)
    report = json.loads((tmp_path / "default.json").read_text(encoding="utf-8"))
    assert endpoint["requests"] == report["summary"]["paths"]["model"] > 0
    assert "warning" not in capsys.readouterr().out


@pytest.mark.parametrize("password, code", [(None, 302), ("wrong", 401)])
def test_refused_login_stops_without_a_report(endpoint, tmp_path, monkeypatch, capsys, password, code):
    monkeypatch.delenv("LLM_USER", raising=False)
    if password:
        monkeypatch.setenv("LLM_USER", "siamese")
        monkeypatch.setenv("LLM_PASSWORD", password)
    assert run(endpoint, tmp_path) == 2
    err = capsys.readouterr().err
    assert f"answered {code}" in err and "LLM_PASSWORD" in err and "wrong" not in err
    assert endpoint["requests"] == 1 and not list(tmp_path.iterdir())


def test_user_without_password_is_refused_before_any_request(endpoint, tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_USER", "siamese")
    monkeypatch.delenv("LLM_PASSWORD", raising=False)
    with pytest.raises(SystemExit):
        run(endpoint, tmp_path)
    assert endpoint["requests"] == 0


def test_warns_when_the_model_does_not_answer(endpoint, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LLM_USER", "siamese")
    monkeypatch.setenv("LLM_PASSWORD", "pw")
    endpoint["status"] = 503
    run(endpoint, tmp_path)
    assert "didn't answer" in capsys.readouterr().out


def test_a_miss_shows_what_differed(endpoint, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LLM_USER", "siamese")
    monkeypatch.setenv("LLM_PASSWORD", "pw")
    monkeypatch.setitem(PLAN["ops"][0], "project", "Home")
    run(endpoint, tmp_path)
    out = capsys.readouterr().out
    assert "wanted plan: create_task(project='Bills')" in out
    assert "got    plan: create_task(project='Home')" in out


def test_brief_handles_no_plan_and_clarification():
    ask = {"kind": "needs_clarification", "reason": None, "candidates": None, "ops": None}
    assert brief(None, ask) == "no usable plan"
    assert brief(ask, None) == "needs_clarification"
