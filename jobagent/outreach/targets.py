"""This week's target companies: the unit of outreach is a company, not a single job.

Every week (from Monday, or when the list is a week old) jobagent picks 15-25 companies from your shortlist and
recent applications, ranked by your best job score there, whether you know someone there, and whether it has an
internship open (summer 2027 hiring is happening now). Each company gets a plan:

- warm         you know someone there: message them first (before applying, if you haven't yet)
- cold         you've applied and know nobody: contact one person on the team (manager or engineer)
- apply_first  you know nobody and haven't applied: apply first, then reach out

Saved in data/outreach_week.json, so the plan stays put during the week and syncs with AWS like your other data.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

from ..tracker import company_key
from .network import Network

OPEN = ("shortlisted", "prepared", "filled")          # chosen or ready, not applied yet
APPLIED = ("applied", "interview")
RECENT_DAYS = 21                                     # applications older than this are past the outreach window
WEEKLY_MESSAGES = 15                                 # the plan's 10-15 new personal messages a week
WARM_BONUS, INTERN_BONUS = 20, 5
# Job boards and middlemen that show up as the "company" on some postings: nobody there is hiring you.
MIDDLEMEN = re.compile(r"job wrapping|jobgether|\bjobs via\b|ziprecruiter|lensa|jooble|talent\.com|dice\b", re.I)


def week_start(today: date) -> date:
    return today - timedelta(days=today.weekday())   # Monday


def pick_targets(tracker, network: Network, today: date | None = None, size: int = 20) -> list[dict]:
    today = today or date.today()
    since = (today - timedelta(days=RECENT_DAYS)).isoformat()
    by_company: dict[str, dict] = {}
    for j in tracker.jobs.values():
        status = j.get("status")
        recent = status in APPLIED and str(j.get("applied_date") or "") >= since
        if status not in OPEN and not recent:
            continue
        key = company_key(j.get("company"))
        if not key or MIDDLEMEN.search(j.get("company") or ""):
            continue
        t = by_company.setdefault(key, {"company": j["company"], "jobs": [], "best": 0, "intern": False,
                                        "applied": False})
        t["jobs"].append(j["id"])
        t["best"] = max(t["best"], j.get("score") or 0)
        t["intern"] |= j.get("kind") == "intern_pt"
        t["applied"] |= status in APPLIED
    # Companies with an active conversation or two contacts already don't need new outreach this week.
    busy: dict[str, int] = {}
    for c in tracker.contacts.values():
        if c.get("status") in ("drafted", "sent", "replied", "call"):
            busy[company_key(c.get("company"))] = busy.get(company_key(c.get("company")), 0) + 1
    out = []
    for key, t in by_company.items():
        if busy.get(key, 0) >= 2:
            continue
        warm = network.at(t["company"])
        t["warm"] = [p["id"] for p in warm]
        t["plan"] = "warm" if warm else ("cold" if t["applied"] else "apply_first")
        t["rank"] = t["best"] + (WARM_BONUS if warm else 0) + (INTERN_BONUS if t["intern"] else 0)
        out.append(t)
    out.sort(key=lambda t: (-t["rank"], t["company"]))
    return out[:size]


def load_week(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def this_week(tracker, network: Network, path: Path, today: date | None = None, refresh: bool = False) -> dict:
    """The week's plan, made once per week (or again on request)."""
    today = today or date.today()
    week = load_week(path)
    if refresh or week.get("week") != week_start(today).isoformat():
        week = {"week": week_start(today).isoformat(), "made": today.isoformat(),
                "targets": pick_targets(tracker, network, today), "skipped": []}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(week, indent=1, ensure_ascii=False))
    return week


def save_week(path: Path, week: dict) -> None:
    path.write_text(json.dumps(week, indent=1, ensure_ascii=False))


def messages_this_week(contacts: list[dict], today: date | None = None) -> int:
    """New people contacted (or drafted for) since Monday: the weekly budget counter."""
    start = week_start(today or date.today()).isoformat()
    return sum(str(c.get("created") or "") >= start for c in contacts)


def week_line(week: dict, contacts: list[dict], today: date | None = None) -> str:
    targets = week.get("targets") or []
    if not targets:
        return "No outreach list yet this week: run `python -m jobagent outreach`."
    warm = sum(t["plan"] == "warm" for t in targets)
    done = messages_this_week(contacts, today)
    return (f"This week's outreach list: {len(targets)} companies ({warm} where you know someone); "
            f"{done} of {WEEKLY_MESSAGES} new messages done.")
