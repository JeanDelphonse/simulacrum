"""Runs one job from start to finish. Called by the worker, never inside a web request."""
import math
from decimal import Decimal

from .catalog import AGENTS
from .models import now
from .tools import ROOT, ToolError, Toolbox, definitions


class Halt(Exception):
    """Ends the run early with a reason the admin can read."""


def system_text(agent):
    f = ROOT / AGENTS[agent]["folder"]
    guide = (f / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[2]
    return "\n\n".join([(ROOT / "app_mode.md").read_text(encoding="utf-8"), guide,
                        (f / "references/company-facts.md").read_text(encoding="utf-8"),
                        (f / "references/quality-standard.md").read_text(encoding="utf-8")])


class Engine:
    def __init__(self, team, run, client):
        self.t, self.run, self.client = team, run, client
        self.db, self.seq = team.db, 0
        s = team.setting
        self.model = s("model")
        self.p_in, self.p_out = Decimal(s("price_in")) / 10**6, Decimal(s("price_out")) / 10**6
        self.p_search = Decimal(s("price_search")) / 1000
        self.cap = min(Decimal(s("cap_run")), Decimal(s("cap_month")) - team.month_cost(exclude=run.id))
        self.max_tokens, self.max_turns, self.searches = int(s("max_tokens")), int(s("max_turns")), int(s("max_searches"))

    def log(self, kind, text):
        self.seq += 1
        self.db.session.add(self.t.m.Event(run_id=self.run.id, seq=self.seq, kind=kind, text=text[:20000]))
        self.run.heartbeat_at = now()
        self.db.session.commit()

    def room(self, system, messages, tools):
        """Output tokens the budget still allows, leaving room for the input."""
        size = len(system) + len(repr(messages)) + len(repr(tools))
        left = self.cap - self.run.cost_usd - Decimal(size) / 3 * self.p_in * Decimal("1.25")
        return min(self.max_tokens, math.floor(left / self.p_out)) if left > 0 else 0

    def charge(self, u):
        g = lambda k: getattr(u, k, 0) or 0
        inp, write, read = g("input_tokens"), g("cache_creation_input_tokens"), g("cache_read_input_tokens")
        found = getattr(getattr(u, "server_tool_use", None), "web_search_requests", 0) or 0
        self.run.cost_usd += (inp + write * Decimal("1.25") + read * Decimal("0.1")) * self.p_in + g("output_tokens") * self.p_out + found * self.p_search
        self.run.tokens_in += inp + write + read
        self.run.tokens_out += g("output_tokens")
        self.run.searches += found
        self.db.session.commit()

    def execute(self):
        run, box = self.run, Toolbox(self.t, self.run)
        task = AGENTS[run.agent]["tasks"][run.task]
        system, tools = system_text(run.agent), definitions(run.agent)
        if task["web"] and self.searches > 0:
            tools += [{"type": self.t.setting("web_search_type"), "name": "web_search", "max_uses": self.searches},
                      {"type": self.t.setting("web_fetch_type"), "name": "web_fetch", "max_uses": self.searches, "max_content_tokens": 8000}]
        day = self.t.today()
        messages = [{"role": "user", "content": f"Today is {day:%A} {day.isoformat()}.\n\nTask: {task['text']}\n\nAdmin's brief:\n{run.brief.strip() or '(none)'}"}]
        self.log("note", f"Started: {task['label']}")
        reminded = False
        for _ in range(self.max_turns):
            self.db.session.refresh(run)
            if run.stop_requested:
                raise Halt("Stopped by an admin")
            tokens = self.room(system, messages, tools)
            if tokens < 1000:
                raise Halt(f"Budget reached (${run.cost_usd:.2f} spent). Work saved so far is kept")
            # Hand the database connection back before the call: a long answer (an article
            # with web search) can outlast MySQL's idle timeout (~300 s on GoDaddy), and a
            # connection held open through it is dropped, failing the next save with
            # OperationalError. The next query checks out a fresh, pre-pinged connection.
            self.db.session.commit()
            r = self.client.messages.create(
                model=self.model, max_tokens=tokens, tools=tools, messages=messages,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}])
            self.charge(r.usage)
            for b in r.content:
                if b.type == "text" and b.text.strip():
                    self.log("note", b.text)
                elif b.type == "server_tool_use":
                    self.log("tool", f"{b.name.replace('_', ' ')}: {b.input.get('query') or b.input.get('url') or ''}")
            messages.append({"role": "assistant", "content": r.content})
            if r.stop_reason == "pause_turn":
                continue
            if r.stop_reason == "refusal":
                raise Halt("Claude declined this task")
            if r.stop_reason in ("max_tokens", "model_context_window_exceeded"):
                raise Halt("An answer was cut off because it was too long. Raise the token limit or narrow the brief")
            results = []
            for b in r.content:
                if b.type != "tool_use":
                    continue
                try:
                    out, bad = box.call(b.name, b.input), False
                except ToolError as e:
                    out, bad = str(e), True
                except Exception as e:  # keep the run alive; the detail goes to the server log
                    self.db.session.rollback()
                    self.t.app.logger.exception("AI team tool failed")
                    out, bad = f"The tool failed ({type(e).__name__})", True
                self.log("error" if bad else "result", f"{b.input.get('report') or b.name.replace('_', ' ')}: {out}")
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out, "is_error": bad})
            if box.finished:
                return box.finished
            if results:
                messages.append({"role": "user", "content": results})
            elif reminded:
                raise Halt("The run ended without a final report")
            else:
                reminded = True
                messages.append({"role": "user", "content": "Save any unsaved work with save_draft, then call finish."})
        raise Halt("Step limit reached. Work saved so far is kept")
