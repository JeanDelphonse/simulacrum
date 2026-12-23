import re
from datetime import timedelta
from decimal import Decimal
import pytest
from conftest import FINISH, reply, text, tool, Client
from ai_team.catalog import AGENTS, REGISTERS
from ai_team.models import now
from ai_team.tools import REPORTS, ROOT, definitions, templates

GOOD = "Hello Dana,\n\nWould a short call next week help?\n\nJD"


def events(e, run): return [x.text for x in e.m.Event.query.filter_by(run_id=run.id).order_by(e.m.Event.seq)]
def draft(e): return e.m.Draft.query.order_by(e.m.Draft.created_at.desc()).first()
def rec(e, kind, *rows):
    cols, key = REGISTERS[kind][1].split(","), REGISTERS[kind][2]
    for r in rows: e.team.put_record(kind, r[key], {c: r.get(c, "") for c in cols}, "JD")


def test_catalog_files_exist():
    for slug, a in AGENTS.items():
        assert (ROOT / a["folder"] / "SKILL.md").exists() and templates(slug)
        for r in a["reports"]: assert (ROOT / a["folder"] / "scripts" / REPORTS[r][0]).exists()
        for d in definitions(slug): assert d["input_schema"]["type"] == "object"


def test_every_page_and_action_needs_admin(env):
    for r in env.app.url_map.iter_rules():
        if not r.endpoint.startswith("ai_team."): continue
        url = re.sub(r"<[^>]+>", "deals", r.rule)
        for method in r.methods & {"GET", "POST"}:
            assert env.web.open(url, method=method).status_code == 403, (method, url)


def test_does_not_run_until_configured(env):
    env.box.client = Client([])
    env.team.enqueue("growth", "weekly-report", "", "JD")
    assert env.team.work() == 0
    env.on(cap_run="")
    assert env.team.work() == 0 and "single run" in env.team.not_ready()


def test_full_run_with_live_data_and_approval(env):
    env.on()
    seen = {}
    def after(kw):
        seen["result"] = kw["messages"][-1]["content"][0]
        return reply(tool("save_draft", kind="email", title="Hello", content=GOOD, recipient="dana@example.com"))
    run = env.play("onboarding", "activation", [reply(text("Reading"), tool("run_report", report="activation_report")), after, reply(tool("finish", **FINISH))])
    assert "50.0% (1/2)" in seen["result"]["content"] and not seen["result"]["is_error"]
    assert run.status == "needs_review" and env.data.sent == []
    assert run.cost_usd == Decimal("0.0105")   # 3 x (1000 x $1 + 500 x $5) / 1M
    d = env.team.decide(draft(env).id, True, "JD", 1)
    assert d.status == "approved" and env.data.sent == [("dana@example.com", "Hello", GOOD, d.id)] and run.status == "done"
    with pytest.raises(ValueError): env.team.decide(d.id, True, "JD", 1)
    assert len(env.data.sent) == 1


def test_missing_data_is_reported_not_invented(env):
    env.on()
    run = env.play("growth", "weekly-report", [reply(tool("run_report", report="signup_report")), reply(tool("finish", **FINISH))])
    assert any("not connected" in t for t in events(env, run)) and run.status == "done"


def test_quote_uses_only_approved_rates(env):
    env.on()
    ask = tool("run_report", report="quote", inputs={"account": "Acme", "essentials_seats": 40})
    run = env.play("sales", "proposal", [reply(ask), reply(tool("finish", **FINISH))])
    assert any("No approved rate" in t for t in events(env, run))
    rec(env, "rate_approvals", dict(id="1", account="Acme", package="Essentials", rate="99.99", discount="5", approved_by="JD", approved_on="2026-12-22"))
    run = env.play("sales", "proposal", [reply(ask), reply(tool("finish", **FINISH))])
    assert any("$3,799.62" in t for t in events(env, run))
    bad = tool("run_report", report="quote", inputs={"account": "Acme", "essentials_seats": 40, "rate": 1})
    run = env.play("sales", "proposal", [reply(bad), reply(tool("finish", **FINISH))])
    assert any("Unknown inputs" in t for t in events(env, run))


@pytest.mark.parametrize("agent,report,inputs,want", [
    ("growth", "ab_test_plan", {"baseline": .05, "lift": .2}, "8,158"),
    ("growth", "ab_test_result", {"visitors_a": 1200, "conversions_a": 60, "visitors_b": 1180, "conversions_b": 84}, "p = 0.030"),
    ("onboarding", "cohort_plan", {"people": 1000, "cohort_size": 25, "sessions": 2, "hours": 1.5, "weeks": 12, "facilitators": 1, "prep_hours": 1}, "200 hours"),
    ("coaching", "offer_consulting", dict(goal=6000, rate=125, hours_available=60, hours_per_client=20, reply_rate=.08, call_rate=.5, close_rate=.25), "300 messages"),
    ("coaching", "offer_group", dict(goal=3000, price=200, max_seats=12, page_visit_to_signup=.2, signup_to_seat=.1), "DOES NOT FIT")])
def test_calculators(env, agent, report, inputs, want):
    env.on()
    run = env.play(agent, "other", [reply(tool("run_report", report=report, inputs=inputs)), reply(tool("finish", **FINISH))])
    assert any(want in t for t in events(env, run)), events(env, run)


def test_register_reports(env):
    env.on(attribution_days=90)
    rec(env, "deals", dict(id="1", account="Acme", segment="employer", stage="lead"))
    rec(env, "introductions", dict(id="1", date="2026-01-05", ambassador="A", client="Acme", contact="HR", product="transition-package", part_played="intro",
        disclosed="yes", status="won", close_date="2026-01-20", payment_cleared="2026-01-25", refund_end="2026-02-01", net_revenue="4000"))
    rec(env, "commission_rates", dict(product="transition-package", rate="0.1"))
    rec(env, "meetings", dict(id="1", person_id="P1", type="member", joined="2026-01-05", status="to-schedule"))
    for agent, report, want in (("sales", "pipeline_report", "no owner"), ("ambassador", "introductions_report", "$400.00"), ("events", "meetings_report", "waiting")):
        run = env.play(agent, "other", [reply(tool("run_report", report=report)), reply(tool("finish", **FINISH))])
        assert any(want in t for t in events(env, run)), events(env, run)


def test_topic_is_kept_for_the_day(env):
    env.on()
    got = [events(env, env.play("events", "article", [reply(tool("run_report", report="pick_topic")), reply(tool("finish", **FINISH))]))[1] for _ in range(2)]
    assert got[0].split(";")[0] == got[1].split(";")[0] and len(env.team.records("topics_used")) == 1


def test_failed_check_blocks_until_fixed_or_reasoned(env):
    env.on()
    env.play("growth", "content", [reply(tool("save_draft", kind="social", title="T", content="You will earn $5,000. The simulation is $20.")), reply(tool("finish", **FINISH))])
    d = draft(env)
    assert d.check_failed
    with pytest.raises(ValueError): env.team.decide(d.id, True, "JD", 1)
    env.team.edit(d.id, 1, "T", "A calmer post about planning a next step.", "")
    env.db.session.refresh(d)
    assert not d.check_failed and d.version == 2
    with pytest.raises(ValueError): env.team.decide(d.id, True, "JD", 1)   # old version
    assert env.team.decide(d.id, True, "JD", 2).status == "approved"


def test_send_failure_is_visible_and_not_repeated(env):
    env.on(); env.data.fail = True
    env.play("sales", "other", [reply(tool("save_draft", kind="email", title="Hi", content=GOOD, recipient="a@example.com")), reply(tool("finish", **FINISH))])
    d = env.team.decide(draft(env).id, True, "JD", 1)
    assert d.status == "action_failed" and "smtp" not in d.decision_note
    with pytest.raises(ValueError): env.team.decide(d.id, True, "JD", 1)


def test_budget_stops_the_run(env):
    env.on(cap_run="0.05")
    run = env.play("growth", "content", [reply(text("a"), tool("read_template", name="none"), tin=20000, tout=4000), reply(tool("finish", **FINISH))])
    assert run.status == "failed" and "Budget" in run.error and len(env.box.client.calls) == 1


def test_month_cap_counts_earlier_runs(env):
    env.on(cap_month="0.10")
    env.play("growth", "other", [reply(tool("finish", **FINISH), tin=100000, tout=100)])
    assert "used up" in env.team.not_ready()


def test_paused_turn_continues_and_searches_are_charged(env):
    env.on()
    run = env.play("events", "article", [reply(text("searching"), stop="pause_turn", search=2), reply(tool("finish", **FINISH))])
    c = env.box.client.calls
    assert run.status == "done" and run.searches == 2 and run.cost_usd == Decimal("0.027")
    assert [m["role"] for m in c[1]["messages"]] == ["user", "assistant"] and c[1]["tools"] == c[0]["tools"]
    assert {t["name"] for t in c[0]["tools"]} >= {"web_search", "web_fetch"}


def test_reminder_then_fail(env):
    env.on()
    assert env.play("growth", "other", [reply(text("done")), reply(text("really"))]).status == "failed"


def test_stop_and_dead_worker(env):
    env.on()
    def stop(kw):
        env.m.Run.query.update({"stop_requested": True}); env.db.session.commit()
        return reply(text("x"), tool("read_template", name="none"))
    assert env.play("growth", "other", [stop, reply()]).status == "stopped"
    r = env.team.enqueue("growth", "other", "", "JD")
    r.status, r.heartbeat_at = "running", now() - timedelta(hours=2); env.db.session.commit()
    env.team.work(); env.db.session.refresh(r)
    assert r.status == "failed"


def test_schedule_runs_once_a_day(env):
    env.on(timezone="UTC")
    env.db.session.add(env.m.Schedule(agent="growth", task="weekly-report", days="0,1,2,3,4,5,6", at="00:00", active=True)); env.db.session.commit()
    env.box.client = Client([reply(tool("finish", **FINISH))])
    assert env.team.work() == 1 and env.team.work() == 0


def test_roles_cannot_reach_each_others_data(env):
    env.on()
    run = env.play("growth", "other", [reply(tool("read_data", source="users"), tool("run_report", report="quote")), reply(tool("finish", **FINISH))])
    assert sum("not part of your role" in t for t in events(env, run)) == 2


def test_pages(env):
    env.on()
    evil = "<script>alert(1)</script>"
    run = env.play("sales", "other", [reply(text(evil), tool("save_draft", kind="email", title=evil, content=evil + GOOD, recipient="a@example.com")), reply(tool("finish", **FINISH))], brief=evil)
    d, w, h = draft(env), env.web, env.h
    for u in ("/", "/drafts", "/registers", "/registers/deals", "/settings", f"/run/{run.id}", f"/draft/{d.id}"):
        r = w.get("/admin/ai-team" + u, headers=h)
        assert r.status_code == 200 and evil.encode() not in r.data, u
    assert w.get(f"/admin/ai-team/run/{run.id}/events", headers=h).json["events"][1]["text"] == evil
    post = lambda **k: w.post(f"/admin/ai-team/draft/{d.id}", headers=h, data=k, follow_redirects=True).data
    assert b"Save it first" in post(action="approve", version=1, title=evil, content="changed", recipient="a@example.com")
    assert env.data.sent == []
    post(action="approve", version=1, title=evil, content=(evil + GOOD).replace("\n", "\r\n"), recipient="a@example.com")
    assert len(env.data.sent) == 1
    r = w.post("/admin/ai-team/registers/deals", headers=h, data={"rows": "id,account,stage\n1,Acme,lead\n2,Beta"}, follow_redirects=True).data
    assert b"Nothing was saved" in r and not env.team.records("deals")
    w.post("/admin/ai-team/registers/deals", headers=h, data={"rows": 'id,account,stage\n1,"Acme, Inc",lead'})
    assert env.team.records("deals")[0].data["account"] == "Acme, Inc"
    assert b"Nothing was saved" in w.post("/admin/ai-team/settings", headers=h, data={"cap_run": "lots"}, follow_redirects=True).data
    r = w.post("/admin/ai-team/run", headers=h, data={"agent": "growth", "task": "content", "brief": "x"})
    assert r.status_code == 302 and env.m.Run.query.filter_by(status="queued").count() == 1
