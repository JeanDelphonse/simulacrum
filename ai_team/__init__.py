"""SimiSI AI team: six AI employees that run inside Admin.

    from ai_team import AITeam
    ai_team = AITeam(app, db, generate_pk, admin_required, current_admin_name, SimiSIAdapters())
"""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import click
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError

from .adapters import Adapters, NotConnected
from .catalog import AGENTS, SETTINGS
from .engine import Engine, Halt
from .models import build, now
from .tools import check


def api_error_text(e):
    """The Claude API's own error message, safe to show admins (no keys or prompts), or None for other errors."""
    try:
        import anthropic
    except ImportError:
        return None
    if not isinstance(e, anthropic.APIError):
        return None
    body = getattr(e, "body", None)
    msg = (body.get("error") or {}).get("message") if isinstance(body, dict) else None
    msg = (msg or getattr(e, "message", "") or str(e)).strip()
    code = getattr(e, "status_code", None)
    return f"Claude API error{f' {code}' if code else ''} ({type(e).__name__}): {msg[:300]}"


class AITeam:
    def __init__(self, app, db, generate_pk, admin_required, admin_name, adapters=None, client_factory=None):
        self.app, self.db, self.adapters = app, db, adapters or Adapters()
        self.admin_name, self.client_factory = admin_name, client_factory or self._client
        self.m = build(db, generate_pk)
        from .routes import blueprint
        app.register_blueprint(blueprint(self, admin_required))
        app.extensions["ai_team"] = self

        @app.cli.command("ai-team-work")
        @click.option("--max-jobs", default=1)
        def work(max_jobs):
            """Queue due schedules, then run waiting jobs. Call from cron."""
            click.echo(f"{self.work(max_jobs)} job(s) run")

    def _client(self):
        import anthropic
        return anthropic.Anthropic(timeout=600, max_retries=2)  # reads ANTHROPIC_API_KEY

    # --- settings and records ---
    def setting(self, name):
        row = self.m.Setting.query.filter_by(name=name).first()
        return row.value if row else SETTINGS[name][1]

    def set_setting(self, name, value):
        row = self.m.Setting.query.filter_by(name=name).first() or self.m.Setting(name=name)
        row.value = value
        self.db.session.add(row)

    def today(self):
        return datetime.now(ZoneInfo(self.setting("timezone"))).date()

    def records(self, kind):
        return self.m.Record.query.filter_by(kind=kind).order_by(self.m.Record.rkey).all()

    def put_record(self, kind, key, data, by):
        row = self.m.Record.query.filter_by(kind=kind, rkey=key).first() or self.m.Record(kind=kind, rkey=key)
        row.data, row.updated_by = data, by
        self.db.session.add(row)
        self.db.session.commit()

    def month_cost(self, exclude=None):
        start = now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        q = self.db.session.query(func.coalesce(func.sum(self.m.Run.cost_usd), 0)).filter(self.m.Run.created_at >= start)
        return Decimal(str(q.filter(self.m.Run.id != exclude).scalar() if exclude else q.scalar()))

    def not_ready(self):
        """Why runs cannot start, or None."""
        if self.setting("enabled") != "on":
            return "The AI team is switched off in Settings."
        if not self.setting("model"):
            return "Choose a Claude model in Settings."
        for n in ("price_in", "price_out", "price_search", "cap_run", "cap_month"):
            try:
                if Decimal(self.setting(n)) <= 0:
                    raise InvalidOperation
            except InvalidOperation:
                return f"Set '{SETTINGS[n][0]}' in Settings."
        if self.month_cost() >= Decimal(self.setting("cap_month")):
            return "This month's budget is used up."

    # --- jobs ---
    def enqueue(self, agent, task, brief, by, slot=None):
        if agent not in AGENTS or task not in AGENTS[agent]["tasks"]:
            raise ValueError("Unknown employee or task")
        run = self.m.Run(agent=agent, task=task, brief=brief[:20000], requested_by=by, slot=slot)
        self.db.session.add(run)
        try:
            self.db.session.commit()
        except IntegrityError:
            self.db.session.rollback()
            if slot:
                return None
            raise
        return run

    def queue_due(self):
        local = datetime.now(ZoneInfo(self.setting("timezone")))
        for s in self.m.Schedule.query.filter_by(active=True).all():
            if str(local.weekday()) in s.days.split(",") and local.strftime("%H:%M") >= s.at:
                slot = f"{s.agent}/{s.task}/{local.date()}"
                if not self.m.Run.query.filter_by(slot=slot).first():
                    self.enqueue(s.agent, s.task, "", "schedule", slot)

    def work(self, max_jobs=1):
        R, n = self.m.Run, 0
        # A job whose process died is closed, not repeated, so nothing is done or paid for twice.
        self.db.session.execute(update(R).where(R.status == "running", R.heartbeat_at < now() - timedelta(minutes=45))
                                .values(status="failed", error="The worker stopped before the job finished", finished_at=now()))
        self.db.session.commit()
        if self.not_ready():
            return 0
        self.queue_due()
        while n < max_jobs and not self.not_ready():
            if R.query.filter_by(status="running").first():
                break  # one at a time keeps the budget exact and shared hosting calm
            run = R.query.filter_by(status="queued").order_by(R.created_at).first()
            if not run:
                break
            got = self.db.session.execute(update(R).where(R.id == run.id, R.status == "queued")
                                          .values(status="running", started_at=now(), heartbeat_at=now()))
            self.db.session.commit()
            if got.rowcount != 1:
                continue
            self.run_job(run.id)
            n += 1
        return n

    def run_job(self, run_id):
        run = self.db.session.get(self.m.Run, run_id)
        engine = None
        try:
            engine = Engine(self, run, self.client_factory())
            run.summary = engine.execute()
            waiting = self.m.Draft.query.filter_by(run_id=run_id, status="pending").count()
            run.status = "needs_review" if waiting else "done"
        except Halt as e:
            run.status, run.error = "stopped" if run.stop_requested else "failed", str(e)
        except Exception as e:
            self.db.session.rollback()
            self.app.logger.exception("AI team run %s failed", run_id)
            run = self.db.session.get(self.m.Run, run_id)
            run.status, run.error = "failed", api_error_text(e) or f"{type(e).__name__}. See the server log for details"
        run.finished_at = now()
        self.db.session.commit()
        if engine:
            engine.log("note" if not run.error else "error", run.error or "Finished")

    # --- decisions ---
    def decide(self, draft_id, approve, by, version, override="", note=""):
        """Approve or reject one exact version of a draft. The action can run only once."""
        D = self.m.Draft
        d = self.db.session.get(D, draft_id)
        if not d:
            raise ValueError("No such draft")
        if approve and d.check_failed and not override.strip():
            raise ValueError("The publishing check failed. Fix the text, or give a reason to approve anyway")
        got = self.db.session.execute(update(D).where(D.id == draft_id, D.status == "pending", D.version == version)
                                      .values(status="working" if approve else "rejected", decided_by=by, decided_at=now(),
                                              decision_note=(f"Approved despite a failed check: {override.strip()}" if override.strip() and approve else note)[:2000]))
        self.db.session.commit()
        if got.rowcount != 1:
            raise ValueError("This draft changed or was already decided. Reload the page")
        self.db.session.refresh(d)
        if approve:
            try:
                if d.kind in ("email", "ambassador") and d.recipient:
                    msg = self.adapters.send_email(d.recipient, d.title, d.content, d.id)
                elif d.kind == "article":
                    msg = self.adapters.publish_article(d.title, d.content, by, d.id)
                else:
                    msg = "Approved. Copy the text to use it"
                d.status = "approved"
            except NotConnected as e:
                d.status, msg = "approved", str(e)
            except Exception as e:
                self.app.logger.exception("AI team action failed for draft %s", d.id)
                d.status, msg = "action_failed", f"The action failed ({type(e).__name__}). Check whether it went out before you try again"
            d.decision_note = " ".join(x for x in (d.decision_note, msg) if x)
        self.db.session.commit()
        run = self.db.session.get(self.m.Run, d.run_id)
        if run.status == "needs_review" and not D.query.filter_by(run_id=run.id, status="pending").count():
            run.status = "done"
            self.db.session.commit()
        return d

    def edit(self, draft_id, version, title, content, recipient):
        D = self.m.Draft
        d = self.db.session.get(D, draft_id)
        if not d or not title.strip() or not content.strip():
            raise ValueError("A draft needs a title and text")
        failed, text = check(d.kind, title, content)
        got = self.db.session.execute(update(D).where(D.id == draft_id, D.status == "pending", D.version == version)
                                      .values(title=" ".join(title.split())[:255], content=content, recipient=recipient.strip() or None,
                                              version=D.version + 1, check_failed=failed, check_text=text))
        self.db.session.commit()
        if got.rowcount != 1:
            raise ValueError("This draft changed or was already decided. Reload the page")
