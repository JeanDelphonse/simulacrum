"""Admin pages. Every route is behind admin_required; every change is a POST."""
import csv
import io
import re

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for

from .catalog import AGENTS, REGISTERS, SETTINGS

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WAITING, OPEN = ("queued", "running"), "pending"


def blueprint(team, admin_required):
    bp = Blueprint("ai_team", __name__, url_prefix="/admin/ai-team", template_folder="templates")
    db, m = team.db, team.m

    def route(rule, **kw):
        return lambda f: bp.route(rule, **kw)(admin_required(f))

    def page(view, **kw):
        n = m.Draft.query.filter_by(status=OPEN).count()
        return render_template(f"ai_team/{view}.html", agents=AGENTS, waiting=n, base=team.app.config.get("AI_TEAM_BASE", "ai_team/base.html"), **kw)

    def names(run):
        a = AGENTS.get(run.agent, {"title": run.agent, "tasks": {}})
        return a["title"], a["tasks"].get(run.task, {"label": run.task})["label"]

    @route("/", endpoint="home")
    def home():
        runs = m.Run.query.order_by(m.Run.created_at.desc()).limit(15).all()
        return page("home", runs=runs, names=names, problem=team.not_ready(), spent=team.month_cost(), cap=team.setting("cap_month"))

    @route("/run", methods=["POST"], endpoint="start")
    def start():
        problem = team.not_ready()
        if problem:
            flash(problem)
            return redirect(url_for("ai_team.home"))
        try:
            run = team.enqueue(request.form.get("agent", ""), request.form.get("task", ""), request.form.get("brief", ""), team.admin_name())
        except ValueError:
            abort(400)
        return redirect(url_for("ai_team.run", run_id=run.id))

    @route("/run/<run_id>", endpoint="run")
    def run(run_id):
        r = db.get_or_404(m.Run, run_id)
        return page("run", run=r, name=names(r), live=r.status in WAITING,
                    drafts=m.Draft.query.filter_by(run_id=r.id).order_by(m.Draft.created_at).all())

    @route("/run/<run_id>/events", endpoint="events")
    def events(run_id):
        r = db.get_or_404(m.Run, run_id)
        after = request.args.get("after", 0, type=int)
        rows = m.Event.query.filter(m.Event.run_id == r.id, m.Event.seq > after).order_by(m.Event.seq).limit(200).all()
        res = jsonify(status=r.status, cost=f"{r.cost_usd:.2f}", events=[{"seq": e.seq, "kind": e.kind, "text": e.text} for e in rows])
        res.headers["Cache-Control"] = "no-store"
        return res

    @route("/run/<run_id>/stop", methods=["POST"], endpoint="stop")
    def stop(run_id):
        r = db.get_or_404(m.Run, run_id)
        q = m.Run.query.filter_by(id=r.id, status="queued").update({"status": "stopped", "stop_requested": True, "error": "Stopped before it started"})
        if not q:
            m.Run.query.filter_by(id=r.id, status="running").update({"stop_requested": True})
        db.session.commit()
        if request.form.get("next") == "home":
            flash("Stopped." if q else "Stop requested. The job ends after its current step.")
            return redirect(url_for("ai_team.home"))
        return redirect(url_for("ai_team.run", run_id=r.id))

    @route("/stop-waiting", methods=["POST"], endpoint="stop_waiting")
    def stop_waiting():
        # Only jobs that have not started; a running job is stopped from its own row.
        n = m.Run.query.filter_by(status="queued").update(
            {"status": "stopped", "stop_requested": True, "error": "Stopped before it started"})
        db.session.commit()
        flash(f"Stopped {n} waiting run{'' if n == 1 else 's'}.")
        return redirect(url_for("ai_team.home"))

    @route("/drafts", endpoint="drafts")
    def drafts():
        return page("drafts", names=names, rows=db.session.query(m.Draft, m.Run).join(m.Run, m.Run.id == m.Draft.run_id)
                    .filter(m.Draft.status == OPEN).order_by(m.Draft.created_at).all())

    @route("/draft/<draft_id>", methods=["GET", "POST"], endpoint="draft")
    def draft(draft_id):
        d = db.get_or_404(m.Draft, draft_id)
        if request.method == "POST":
            f, act = request.form, request.form.get("action")
            version = f.get("version", 0, type=int)
            try:
                if act == "save":
                    team.edit(d.id, version, f.get("title", ""), f.get("content", ""), f.get("recipient", ""))
                    flash("Saved and checked again.")
                elif act in ("approve", "reject"):
                    same = (f.get("content", "").replace("\r\n", "\n") == d.content.replace("\r\n", "\n")
                            and f.get("title", "") == d.title and f.get("recipient", "") == (d.recipient or ""))
                    if act == "approve" and not same:
                        raise ValueError("You changed the text. Save it first so it is checked, then approve")
                    d2 = team.decide(d.id, act == "approve", team.admin_name(), version, f.get("override", ""))
                    flash(d2.decision_note or ("Approved." if act == "approve" else "Rejected."))
                else:
                    abort(400)
            except ValueError as e:
                flash(str(e))
            return redirect(url_for("ai_team.draft", draft_id=d.id))
        r = db.session.get(m.Run, d.run_id)
        return page("draft", d=d, run=r, name=names(r))

    @route("/registers", defaults={"kind": "deals"}, endpoint="registers")
    @route("/registers/<kind>", methods=["GET", "POST"], endpoint="register")
    def register(kind):
        if kind not in REGISTERS:
            abort(404)
        label, cols, key = REGISTERS[kind]
        cols = cols.split(",")
        bad = ""
        if request.method == "POST":
            if request.form.get("delete"):
                m.Record.query.filter_by(kind=kind, rkey=request.form["delete"]).delete()
                db.session.commit()
                return redirect(url_for("ai_team.register", kind=kind))
            bad = request.form.get("rows", "")
            try:
                rows = parse(bad, cols, key)
            except ValueError as e:
                flash(f"Nothing was saved. {e}")
            else:
                for r in rows:
                    old = m.Record.query.filter_by(kind=kind, rkey=r[key]).first() or m.Record(kind=kind, rkey=r[key])
                    old.data, old.updated_by = r, team.admin_name()
                    db.session.add(old)
                db.session.commit()
                flash(f"{len(rows)} row(s) saved.")
                return redirect(url_for("ai_team.register", kind=kind))
        return page("registers", kind=kind, label=label, cols=cols, key=key, rows=team.records(kind), registers=REGISTERS, text=bad)

    @route("/settings", methods=["GET", "POST"], endpoint="settings")
    def settings():
        if request.method == "POST":
            for n in SETTINGS:
                if n in request.form:
                    v = request.form[n].strip()[:255]
                    problem = invalid(n, v)
                    if problem:
                        db.session.rollback()
                        flash(f"Nothing was saved. {SETTINGS[n][0]}: {problem}")
                        return redirect(url_for("ai_team.settings"))
                    team.set_setting(n, v)
            db.session.commit()
            flash("Settings saved.")
            return redirect(url_for("ai_team.settings"))
        have = {(s.agent, s.task): s for s in m.Schedule.query.all()}
        return page("settings", settings=[(n, *SETTINGS[n], team.setting(n)) for n in SETTINGS], problem=team.not_ready(), have=have, days=DAYS)

    @route("/schedule", methods=["POST"], endpoint="schedule")
    def schedule():
        f = request.form
        agent, task, at, days = f.get("agent"), f.get("task"), f.get("at", ""), f.getlist("days")
        if agent not in AGENTS or task not in AGENTS[agent]["tasks"] or task == "other":
            abort(400)
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at) or any(d not in "0123456" or len(d) != 1 for d in days) or (f.get("active") and not days):
            flash("Choose at least one day and a time.")
        else:
            s = m.Schedule.query.filter_by(agent=agent, task=task).first() or m.Schedule(agent=agent, task=task)
            s.at, s.days, s.active = at, ",".join(sorted(days)) or "0", bool(f.get("active"))
            db.session.add(s)
            db.session.commit()
            flash("Schedule saved.")
        return redirect(url_for("ai_team.settings") + "#schedule")

    return bp


def invalid(name, v):
    """Return what is wrong with a setting, or None. Blank is allowed where the starting value is blank."""
    if name == "enabled":
        return None if v in ("on", "off") else "use on or off"
    if name == "timezone":
        from zoneinfo import ZoneInfo
        try:
            ZoneInfo(v)
            return None
        except Exception:
            return "not a known time zone, for example America/Los_Angeles"
    if name in ("model", "web_search_type", "web_fetch_type"):
        return None if v or name == "model" else "cannot be blank"
    if not v:
        return None if SETTINGS[name][1] == "" else "cannot be blank"
    whole = name in ("max_searches", "max_turns", "max_tokens", "attribution_days", "user_goal")
    if not re.fullmatch(r"\d{1,9}" if whole else r"\d{1,9}(\.\d{1,6})?", v):
        return "use a whole number" if whole else "use a number"
    if name == "conversion_target" and not 0 < float(v) <= 1:
        return "use a value from 0 to 1"
    if name in ("max_turns", "user_goal") and int(v) < 1 or name == "max_tokens" and not 1000 <= int(v) <= 20000:
        return "out of range"


def parse(text, cols, key):
    """Read pasted CSV with a header row. Raises ValueError with a readable reason."""
    reader = csv.DictReader(io.StringIO(text.strip()))
    head = [c.strip() for c in reader.fieldnames or []]
    if key not in head:
        raise ValueError(f"The first line must be the column names, including '{key}'")
    if set(head) - set(cols):
        raise ValueError(f"Unknown column(s): {', '.join(sorted(set(head) - set(cols)))}")
    reader.fieldnames = head
    out, seen = [], set()
    for n, r in enumerate(reader, 2):
        if None in r or None in r.values():
            raise ValueError(f"Line {n} does not have {len(head)} values. Put quotes around a value that contains a comma")
        r = {c: r.get(c, "").strip() for c in cols}
        if not r[key] or len(r[key]) > 120:
            raise ValueError(f"Line {n} needs a '{key}' of up to 120 characters")
        if r[key] in seen:
            raise ValueError(f"'{r[key]}' appears twice")
        seen.add(r[key])
        out.append(r)
    if not out:
        raise ValueError("There are no rows under the column names")
    return out
