import random, string, sys
from pathlib import Path
from types import SimpleNamespace as N
import pytest
from flask import Flask, abort, request
from flask_sqlalchemy import SQLAlchemy
sys.path.insert(0, str(Path(__file__).parent.parent))
from ai_team import AITeam
from ai_team.adapters import Adapters

USERS = """U001,A,2026-01-02,2026-01-02,2026-01-03,2026-01-03,2026-01-04,yes,yes,10
U002,A,2026-01-02,2026-01-05,2026-01-05,,,yes,no,"""


class Data(Adapters):
    def __init__(self):
        self.sent, self.fail = [], False

    def users(self):
        from ai_team.adapters import COLUMNS
        return [dict(zip(COLUMNS["users"].split(","), l.split(","))) for l in USERS.splitlines()]

    def send_email(self, to, subject, body, idempotency_key):
        if self.fail:
            raise RuntimeError("smtp down")
        self.sent.append((to, subject, body, idempotency_key))
        return "Sent"


def text(t): return N(type="text", text=t)
def tool(_n, **i): return N(type="tool_use", name=_n, input=i, id="t" + _n + str(random.random()))
def reply(*content, stop=None, tin=1000, tout=500, search=0):
    return N(content=list(content), stop_reason=stop or ("tool_use" if any(c.type == "tool_use" for c in content) else "end_turn"),
             usage=N(input_tokens=tin, output_tokens=tout, cache_creation_input_tokens=0, cache_read_input_tokens=0,
                     server_tool_use=N(web_search_requests=search)))
FINISH = dict(result="ok", needs_you="none", not_verified="none", hand_off="none")


class Client:
    """Stands in for the Claude API: plays back a list of replies and records each request."""
    def __init__(self, script): self.script, self.calls, self.messages = list(script), [], self
    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        r = self.script.pop(0)
        return r(kw) if callable(r) else r


@pytest.fixture
def env(tmp_path):
    app = Flask(__name__)
    app.config.update(SECRET_KEY="x", SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path}/t.db", TESTING=True)
    db = SQLAlchemy(app)
    import functools
    def admin(f):
        @functools.wraps(f)
        def w(*a, **k):
            if request.headers.get("X-Admin") != "1": abort(403)
            return f(*a, **k)
        return w
    box = N(client=None)
    data = Data()
    team = AITeam(app, db, lambda: "".join(random.choices(string.ascii_uppercase + string.digits, k=9)), admin, lambda: "JD", data, lambda: box.client)
    with app.app_context():
        db.create_all()
        def on(**kw):
            for k, v in {**dict(enabled="on", model="test-model", price_in="1", price_out="5", price_search="10", cap_run="1", cap_month="20"), **kw}.items():
                team.set_setting(k, str(v))
            db.session.commit()
        def play(agent, task, script, brief=""):
            box.client = Client(script)
            run = team.enqueue(agent, task, brief, "JD")
            team.work()
            db.session.refresh(run)
            return run
        yield N(app=app, db=db, team=team, data=data, on=on, play=play, box=box, m=team.m, web=app.test_client(), h={"X-Admin": "1"})
