"""The tools an employee can call. Reports run the tested scripts bundled with each agent."""
import csv
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .adapters import COLUMNS, NotConnected
from .catalog import AGENTS, DRAFT_KINDS, REGISTERS

ROOT = Path(__file__).parent / "agents"
MAX_ROWS = 300

num, integer, text = {"type": "number"}, {"type": "integer"}, {"type": "string"}
REPORTS = {  # name: (script, data source, inputs)
    "signup_report": ("signup_report.py", "signups", {}),
    "ab_test_plan": ("ab_test.py", None, {"baseline": num, "lift": num}),
    "ab_test_result": ("ab_test.py", None, {"visitors_a": integer, "conversions_a": integer, "visitors_b": integer, "conversions_b": integer}),
    "pipeline_report": ("pipeline_report.py", "deals", {}),
    "quote": ("quote.py", None, {"account": text, "essentials_seats": integer, "plus_seats": integer, "executive_seats": integer}),
    "activation_report": ("activation_report.py", "users", {}),
    "cohort_plan": ("cohort_plan.py", None, {"people": integer, "cohort_size": integer, "sessions": integer, "hours": num, "weeks": integer, "facilitators": integer, "prep_hours": num}),
    "conversion_report": ("conversion_report.py", "customers", {}),
    "offer_consulting": ("offer_math.py", None, {k: num for k in ("goal", "rate", "hours_available", "hours_per_client", "reply_rate", "call_rate", "close_rate")}),
    "offer_group": ("offer_math.py", None, {k: num for k in ("goal", "price", "max_seats", "page_visit_to_signup", "signup_to_seat")}),
    "introductions_report": ("introductions.py", "introductions", {}),
    "meetings_report": ("meetings_report.py", "meetings", {}),
    "pick_topic": ("pick_topic.py", None, {}),
}


class ToolError(Exception):
    """A problem the agent can read and react to."""


def definitions(agent):
    a = AGENTS[agent]
    hints = "; ".join(f"{r}: {', '.join(REPORTS[r][2]) or 'no inputs'}" for r in a["reports"])
    fn = lambda name, desc, props, req: {"name": name, "description": desc, "input_schema": {
        "type": "object", "properties": props, "required": req, "additionalProperties": False}}
    return [
        fn("run_report", f"Run one of your reports or calculators on live data. Reports and their inputs: {hints}. "
           "The quote report takes rates only from the approved rates register.",
           {"report": {"type": "string", "enum": a["reports"]}, "inputs": {"type": "object"}}, ["report"]),
        fn("read_data", "Read the rows behind your reports, as CSV.", {"source": {"type": "string", "enum": a["data"]}}, ["source"]),
        fn("read_template", "Read one of your templates.", {"name": {"type": "string", "enum": templates(agent)}}, ["name"]),
        fn("save_draft", "Save finished work. Kind 'report' is internal and is filed at once. Every other kind waits for the "
           "admin's approval. Returns the draft id and the publishing check result.",
           {"kind": {"type": "string", "enum": list(DRAFT_KINDS)}, "title": text,
            "content": {"type": "string", "description": "The complete text, in Markdown"},
            "recipient": {"type": "string", "description": "Email address, only if the brief or data gives it"}},
           ["kind", "title", "content"]),
        fn("revise_draft", "Replace the text of a draft you saved in this run. The check runs again.",
           {"draft_id": text, "content": text}, ["draft_id", "content"]),
        fn("finish", "End the run. Call once, after all drafts are saved.",
           {"result": text, "needs_you": text, "not_verified": text, "hand_off": text},
           ["result", "needs_you", "not_verified", "hand_off"]),
    ]


def templates(agent):
    return sorted(p.name for p in (ROOT / AGENTS[agent]["folder"] / "assets").glob("*.md")) or ["none"]


def _script(folder, script, args, cwd):
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "TZ", "SYSTEMROOT", "LD_LIBRARY_PATH")}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    exe = os.environ.get("AI_TEAM_PYTHON") or sys.executable
    r = subprocess.run([exe, str(ROOT / folder / "scripts" / script), *map(str, args)], cwd=cwd, env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def _write(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows({c: "" if r.get(c) is None else r.get(c) for c in cols} for r in rows)


class Toolbox:
    """Bound to one run. `team` is the AITeam object from __init__.py."""

    def __init__(self, team, run):
        self.team, self.run, self.agent = team, run, AGENTS[run.agent]
        self.finished = None

    def call(self, name, args):
        if name not in ("run_report", "read_data", "read_template", "save_draft", "revise_draft", "finish"):
            raise ToolError(f"Unknown tool {name}")
        try:
            return getattr(self, name)(**args)
        except TypeError as e:
            raise ToolError(f"Wrong inputs: {e}") from None
        except NotConnected as e:
            raise ToolError(f"{e}. Say this under 'not verified' and do not estimate the figures.") from None

    def rows(self, source):
        if source in REGISTERS:
            cols = REGISTERS[source][1].split(",")
            return cols, [r.data for r in self.team.records(source)]
        return COLUMNS[source].split(","), list(getattr(self.team.adapters, source)())

    def read_data(self, source):
        if source not in self.agent["data"]:
            raise ToolError("That source is not part of your role")
        cols, rows = self.rows(source)
        with tempfile.TemporaryDirectory() as d:
            _write(f"{d}/x.csv", cols, rows[:MAX_ROWS])
            out = Path(d, "x.csv").read_text(encoding="utf-8")
        return out + (f"\nShowing {MAX_ROWS} of {len(rows)} rows. Use run_report for totals." if len(rows) > MAX_ROWS else "")

    def read_template(self, name):
        if name not in templates(self.run.agent) or name == "none":
            raise ToolError("No such template")
        return (ROOT / self.agent["folder"] / "assets" / name).read_text(encoding="utf-8")

    def run_report(self, report, inputs=None):
        if report not in self.agent["reports"]:
            raise ToolError("That report is not part of your role")
        script, source, spec = REPORTS[report]
        x = dict(inputs or {})
        if set(x) - set(spec):
            raise ToolError(f"Unknown inputs: {', '.join(set(x) - set(spec))}. Allowed: {', '.join(spec) or 'none'}")
        for k, v in x.items():
            ok = isinstance(v, str) if spec[k] is text else isinstance(v, (int, float)) and not isinstance(v, bool)
            if not ok or (spec[k] is integer and int(v) != v):
                raise ToolError(f"{k} has the wrong type")
        flags = [y for k, v in x.items() for y in ("--" + k.replace("_", "-"), v)]
        today = self.team.today().isoformat()
        need = lambda ks: [k for k in ks if k not in x]
        with tempfile.TemporaryDirectory() as d:
            if source:
                cols, rows = self.rows(source)
                if not rows:
                    raise ToolError(f"There are no rows in {source} yet. Report that; do not invent any")
                _write(f"{d}/data.csv", cols, rows)
                args = [f"{d}/data.csv"]
                if report == "signup_report":
                    args += ["--goal", self.team.setting("user_goal")]
                else:
                    args += ["--as-of", today]
                if report == "conversion_report":
                    args += ["--target", self.team.setting("conversion_target")]
                if report == "introductions_report":
                    rates = [r.data for r in self.team.records("commission_rates")]
                    if rates:
                        _write(f"{d}/rates.csv", ["product", "rate"], rates)
                        args += ["--rates", f"{d}/rates.csv"]
                    if self.team.setting("attribution_days"):
                        args += ["--attribution-days", self.team.setting("attribution_days")]
            elif report == "ab_test_plan":
                args = ["plan", *flags]
            elif report == "ab_test_result":
                if need(spec):
                    raise ToolError(f"Missing inputs: {', '.join(need(spec))}")
                args = ["result", "--a", x["visitors_a"], x["conversions_a"], "--b", x["visitors_b"], x["conversions_b"]]
            elif report == "quote":
                args = self._quote_args(x)
            elif report in ("offer_consulting", "offer_group"):
                args = [report.split("_")[1], *flags]
            elif report == "pick_topic":
                return self._pick_topic(d, today)
            else:
                args = flags
            code, out, err = _script(self.agent["folder"], script, args, d)
        if code:
            raise ToolError(re.sub(r"/\S*/", "", (err or out)[-600:]))
        return out

    def _quote_args(self, x):
        seats = {p: x.get(f"{p.lower()}_seats", 0) for p in ("Essentials", "Plus", "Executive")}
        seats = {p: n for p, n in seats.items() if n}
        found = [r.data for r in self.team.records("rate_approvals")
                 if r.data.get("account", "").strip().lower() == x.get("account", "").strip().lower() != ""]
        found.sort(key=lambda r: r.get("approved_on", ""))
        by = {r.get("package", "").strip().title(): r for r in found if r.get("approved_by") and r.get("approved_on")}
        if not seats:
            raise ToolError("Give the seats for at least one package")
        if [p for p in seats if p not in by]:
            raise ToolError(f"No approved rate for {x.get('account') or 'this account'}: {', '.join(p for p in seats if p not in by)}. "
                            "Leave the price out of the proposal and ask the Founder to add the rate under Registers, Approved rates.")
        disc = {by[p].get("discount") or "0" for p in seats}
        if len(disc) > 1:
            raise ToolError("The approved rates have different discounts. Ask the Founder which one applies.")
        args = [y for p, n in seats.items() for y in ("--line", p, n, by[p]["rate"])]
        return args + ["--discount", disc.pop(), "--approved-by", "; ".join(sorted({f"{by[p]['approved_by']}, {by[p]['approved_on']}" for p in seats}))]

    def _pick_topic(self, d, today):
        used = sorted((r.data for r in self.team.records("topics_used")), key=lambda r: r["date"])
        if used:
            _write(f"{d}/used.csv", ["date", "id"], used)
        assets = ROOT / self.agent["folder"] / "assets"
        code, out, err = _script(self.agent["folder"], "pick_topic.py", [assets / "topics.csv", f"{d}/used.csv", "--date", today], d)
        if code:
            raise ToolError(err[-300:])
        with open(f"{d}/used.csv", newline="", encoding="utf-8") as f:
            pick = next(r for r in csv.DictReader(f) if r["date"] == today)
        self.team.put_record("topics_used", today, pick, self.run.agent)
        return out

    def save_draft(self, kind, title, content, recipient=None):
        if kind not in DRAFT_KINDS or not title.strip() or not content.strip():
            raise ToolError("A draft needs a known kind, a title and content")
        if recipient and not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", recipient):
            raise ToolError("recipient must be one email address, or left out")
        d = self.team.m.Draft(run_id=self.run.id, kind=kind, title=" ".join(title.split())[:255], content=content, recipient=recipient,
                              status="filed" if DRAFT_KINDS[kind] is None else "pending")
        d.check_failed, d.check_text = check(kind, d.title, content)
        self.team.db.session.add(d)
        self.team.db.session.commit()
        return f"Saved as {d.id}.\n{d.check_text}"

    def revise_draft(self, draft_id, content):
        d = self.team.db.session.get(self.team.m.Draft, draft_id)
        if not d or d.run_id != self.run.id or d.status not in ("pending", "filed") or not content.strip():
            raise ToolError("Only a draft you saved in this run, and that nobody has decided on, can be revised")
        d.content, d.version = content, d.version + 1
        d.check_failed, d.check_text = check(d.kind, d.title, content)
        self.team.db.session.commit()
        return f"Revised {d.id}, version {d.version}.\n{d.check_text}"

    def finish(self, result, needs_you, not_verified, hand_off):
        self.finished = f"Result: {result}\n\nNeeds you: {needs_you}\n\nNot verified: {not_verified}\n\nHand-off: {hand_off}"
        return "Finished"


def check(kind, title, content):
    """Run the publishing check. Returns (failed, text)."""
    if DRAFT_KINDS[kind] is None:
        return False, "Internal document: no publishing check"
    with tempfile.TemporaryDirectory() as d:
        Path(d, "draft.md").write_text(f"{title}\n\n{content}", encoding="utf-8")
        code, out, err = _script("simisi-event-organizer", "qa_check.py", ["draft.md", "--type", DRAFT_KINDS[kind]], d)
    return code != 0, out or f"FAIL  The check could not run: {err[-200:]}"
