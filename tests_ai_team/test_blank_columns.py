"""A source SimiSI does not record arrives as a column blank in every row. The adapter
contract says the reports then show "not available"; before the fix they counted it as
"not done" (activation funnel), as $0 "organic" (signup cost) or as "no result yet"
(coaching list). These run the real report scripts on such files."""
import subprocess
import sys
from pathlib import Path

AGENTS = Path(__file__).parent.parent / "ai_team" / "agents"


def run(folder, script, csv_text, *args, tmp_path):
    f = tmp_path / "data.csv"
    f.write_text(csv_text, encoding="utf-8")
    r = subprocess.run([sys.executable, str(AGENTS / folder / "scripts" / script), str(f), *args],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


USERS = """user_id,cohort,signup,resume,zones,bio,simulation,workshop_invited,workshop_completed,nps
U1,,2026-01-02,2026-01-03,,2026-01-04,2026-01-05,,,
U2,,2026-01-02,2026-01-03,,,,,,
U3,,2026-01-02,,,,,,,
"""


def test_activation_unrecorded_step_is_not_available(tmp_path):
    out = run("simisi-onboarding-workshop-lead", "activation_report.py", USERS, "--as-of", "2026-02-01", tmp_path=tmp_path)
    assert "| Expertise zones reviewed | not available | not available |" in out
    assert "| Bio page published | 1 | 33.3% (1/3) |" in out          # a recorded step still counts
    assert "| U2 | 29 | Bio page published |" in out                   # stuck at the next recorded step
    assert "| U3 | 30 | Resume uploaded |" in out
    assert "Expertise zones reviewed: no dates in any row" in out


SIGNUPS = """week_start,channel,visitors,signups,activated,spend
2026-01-05,partner,,4,2,
2026-01-05,untracked,,6,1,
"""


def test_signup_unrecorded_spend_and_visitors(tmp_path):
    out = run("simisi-growth-marketing-lead", "signup_report.py", SIGNUPS, tmp_path=tmp_path)
    assert "organic" not in out
    assert "| partner | 4 | n/a | 40.0% (4/10) | not available | 50.0% (2/4) | not available |" in out
    assert "counted as 0" not in out
    assert "spend is not recorded for any row" in out and "visitors is not recorded for any row" in out


def test_signup_recorded_zero_spend_is_still_organic(tmp_path):
    out = run("simisi-growth-marketing-lead", "signup_report.py",
              "week_start,channel,visitors,signups,activated,spend\n2026-01-05,seo,100,5,1,0\n", tmp_path=tmp_path)
    assert "organic" in out and "5.0% (5/100)" in out


CUSTOMERS = """user_id,signup,activated,first_paid,paid_simulations,zones_simulated,coaching_sessions,first_result,last_contact
C1,2026-01-02,2026-01-03,2026-01-04,1,1,0,,
C2,2026-01-02,2026-01-03,,,1,0,,
"""


def test_conversion_unrecorded_result_is_not_guessed(tmp_path):
    out = run("simisi-coaching-enablement-lead", "conversion_report.py", CUSTOMERS, "--as-of", "2026-02-01", tmp_path=tmp_path)
    assert "no result yet" not in out
    assert "| C2 | Activated, not paid: review the result together | never |" in out
    assert "first_result is not recorded for anyone" in out


def test_conversion_recorded_result_unchanged(tmp_path):
    out = run("simisi-coaching-enablement-lead", "conversion_report.py",
              CUSTOMERS.replace("2026-01-04,1,1,0,,", "2026-01-04,1,1,0,2026-01-06,"), "--as-of", "2026-02-01", tmp_path=tmp_path)
    assert "Has a result: discuss a second expertise zone" in out
