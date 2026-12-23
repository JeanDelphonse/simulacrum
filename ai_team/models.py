"""Tables for the AI team. Call build(db, generate_pk) once; it returns a namespace of models."""
from datetime import datetime, timezone
from types import SimpleNamespace


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


_BUILT = {}


def build(db, generate_pk):
    # SimiSI integration: an app factory runs once per app, and tests or cron may build
    # several apps on the same db in one process. Define the tables once per db object.
    if id(db) not in _BUILT:
        _BUILT[id(db)] = (db, _build(db, generate_pk))
    return _BUILT[id(db)][1]


def _build(db, generate_pk):
    Big = db.Text(16_000_000)  # MEDIUMTEXT on MySQL

    class AITeamRun(db.Model):
        __tablename__ = "ai_team_runs"
        id = db.Column(db.String(9), primary_key=True, default=generate_pk)
        agent = db.Column(db.String(60), nullable=False, index=True)
        task = db.Column(db.String(60), nullable=False)
        brief = db.Column(Big, nullable=False, default="")
        # queued, running, needs_review, done, failed, stopped
        status = db.Column(db.String(20), nullable=False, default="queued", index=True)
        requested_by = db.Column(db.String(120), nullable=False)
        slot = db.Column(db.String(120), unique=True)  # one scheduled run per task per day
        stop_requested = db.Column(db.Boolean, nullable=False, default=False)
        created_at = db.Column(db.DateTime, nullable=False, default=now)
        started_at = db.Column(db.DateTime)
        heartbeat_at = db.Column(db.DateTime)
        finished_at = db.Column(db.DateTime)
        cost_usd = db.Column(db.Numeric(12, 6), nullable=False, default=0)
        tokens_in = db.Column(db.Integer, nullable=False, default=0)
        tokens_out = db.Column(db.Integer, nullable=False, default=0)
        searches = db.Column(db.Integer, nullable=False, default=0)
        summary = db.Column(Big)
        error = db.Column(db.Text)

    class AITeamEvent(db.Model):
        __tablename__ = "ai_team_events"
        __table_args__ = (db.UniqueConstraint("run_id", "seq"),)
        id = db.Column(db.String(9), primary_key=True, default=generate_pk)
        run_id = db.Column(db.String(9), db.ForeignKey("ai_team_runs.id"), nullable=False, index=True)
        seq = db.Column(db.Integer, nullable=False)
        kind = db.Column(db.String(20), nullable=False)  # note, tool, result, error
        text = db.Column(Big, nullable=False)
        created_at = db.Column(db.DateTime, nullable=False, default=now)

    class AITeamDraft(db.Model):
        __tablename__ = "ai_team_drafts"
        id = db.Column(db.String(9), primary_key=True, default=generate_pk)
        run_id = db.Column(db.String(9), db.ForeignKey("ai_team_runs.id"), nullable=False, index=True)
        kind = db.Column(db.String(20), nullable=False)
        title = db.Column(db.String(255), nullable=False)
        recipient = db.Column(db.String(255))
        content = db.Column(Big, nullable=False)
        version = db.Column(db.Integer, nullable=False, default=1)
        check_text = db.Column(db.Text, nullable=False, default="")
        check_failed = db.Column(db.Boolean, nullable=False, default=False)
        # filed (internal), pending, working, approved, rejected, action_failed
        status = db.Column(db.String(20), nullable=False, default="pending", index=True)
        decided_by = db.Column(db.String(120))
        decided_at = db.Column(db.DateTime)
        decision_note = db.Column(db.Text)
        created_at = db.Column(db.DateTime, nullable=False, default=now)

    class AITeamRecord(db.Model):
        __tablename__ = "ai_team_records"
        __table_args__ = (db.UniqueConstraint("kind", "rkey"),)
        id = db.Column(db.String(9), primary_key=True, default=generate_pk)
        kind = db.Column(db.String(30), nullable=False, index=True)
        rkey = db.Column(db.String(120), nullable=False)
        data = db.Column(db.JSON, nullable=False)
        updated_by = db.Column(db.String(120), nullable=False)
        updated_at = db.Column(db.DateTime, nullable=False, default=now, onupdate=now)

    class AITeamSetting(db.Model):
        __tablename__ = "ai_team_settings"
        id = db.Column(db.String(9), primary_key=True, default=generate_pk)
        name = db.Column(db.String(60), nullable=False, unique=True)
        value = db.Column(db.String(255), nullable=False, default="")

    class AITeamSchedule(db.Model):
        __tablename__ = "ai_team_schedules"
        __table_args__ = (db.UniqueConstraint("agent", "task"),)
        id = db.Column(db.String(9), primary_key=True, default=generate_pk)
        agent = db.Column(db.String(60), nullable=False)
        task = db.Column(db.String(60), nullable=False)
        days = db.Column(db.String(20), nullable=False, default="0")  # 0=Mon ... 6=Sun
        at = db.Column(db.String(5), nullable=False, default="08:10")
        active = db.Column(db.Boolean, nullable=False, default=False)

    return SimpleNamespace(Run=AITeamRun, Event=AITeamEvent, Draft=AITeamDraft, Record=AITeamRecord,
                           Setting=AITeamSetting, Schedule=AITeamSchedule)
