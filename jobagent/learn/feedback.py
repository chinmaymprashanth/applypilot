"""What you tell the course about yourself: problems you got stuck on or solved, quiz scores, weak topics and
mock-interview results. Later lessons use it: stuck problems come back to re-solve after 3, 10 and 30 days, and
weak spots get a short re-teach.

Kept in S3 next to the course (learning/<course>/feedback.json), or in data/ when AWS isn't set up.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

RESOLVE_GAPS = (3, 10, 30)   # days after getting stuck that a problem comes back
RECENT_DAYS = 30


class LocalStore:
    """The same get/put as cloud.Store, on a folder (for setups without AWS)."""

    def __init__(self, folder: Path):
        self.folder = folder

    def get_bytes(self, key: str) -> bytes | None:
        path = self.folder / key
        return path.read_bytes() if path.exists() else None

    def put_bytes(self, key: str, data: bytes, content_type: str = "") -> None:
        path = self.folder / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def match_problem(name: str, problems: list[str]) -> str | None:
    """'two sum' -> 'Two Sum'; a close misspelling works too. None when nothing is close."""
    low = {p.lower(): p for p in problems}
    if name.strip().lower() in low:
        return low[name.strip().lower()]
    contains = [p for p in problems if name.strip().lower() in p.lower()]
    if len(contains) == 1:
        return contains[0]
    close = difflib.get_close_matches(name.strip().lower(), list(low), n=1, cutoff=0.75)
    return low[close[0]] if close else None


@dataclass
class Feedback:
    dsa: dict = field(default_factory=dict)      # problem -> {"stuck": [dates], "solved": [dates]}
    scores: dict = field(default_factory=dict)   # day -> {"score": n, "out_of": m, "date": d}
    weak: list = field(default_factory=list)     # [{"date", "topic"}]
    mocks: list = field(default_factory=list)    # [{"date", "kind", "signal", "summary", "weak": [...]}]
    replies_read: list = field(default_factory=list)  # ids of lesson-email replies already read
    questions: list = field(default_factory=list)  # [{"date", "question", "answered_on"}]
    more_on: list = field(default_factory=list)    # [{"date", "topic"}]: topics you want to go deeper on
    got_it: list = field(default_factory=list)     # [{"date", "topic"}]: topics you say you now understand

    KEY = "feedback.json"

    @classmethod
    def load(cls, store, prefix: str) -> "Feedback":
        raw = store.get_bytes(prefix + cls.KEY)
        data = json.loads(raw) if raw else {}
        return cls(**{k: data.get(k, v) for k, v in cls().__dict__.items()})

    def save(self, store, prefix: str) -> None:
        store.put_bytes(prefix + self.KEY, json.dumps(self.__dict__, indent=1).encode(), "application/json")

    # ---- recording ------------------------------------------------------------------------------------------

    def stuck(self, problem: str, today: date) -> None:
        self.dsa.setdefault(problem, {"stuck": [], "solved": []})["stuck"].append(today.isoformat())

    def solved(self, problem: str, today: date) -> None:
        self.dsa.setdefault(problem, {"stuck": [], "solved": []})["solved"].append(today.isoformat())

    def score(self, day: int, score: int, out_of: int, today: date) -> None:
        self.scores[str(day)] = {"score": score, "out_of": out_of, "date": today.isoformat()}

    def add_weak(self, topic: str, today: date) -> None:
        self.weak.append({"date": today.isoformat(), "topic": topic.strip()})

    def ask(self, question: str, today: date) -> None:
        self.questions.append({"date": today.isoformat(), "question": question.strip(), "answered_on": None})

    def want_more(self, topic: str, today: date) -> None:
        self.more_on.append({"date": today.isoformat(), "topic": topic.strip()})

    def understood(self, topic: str, today: date) -> None:
        """Crosses matching topics off the weak and 'more on' lists, so they stop coming back."""
        key = topic.strip().lower()
        self.got_it.append({"date": today.isoformat(), "topic": topic.strip()})
        self.weak = [w for w in self.weak if key not in w["topic"].lower() and w["topic"].lower() not in key]
        self.more_on = [m for m in self.more_on if key not in m["topic"].lower() and m["topic"].lower() not in key]

    def open_questions(self, limit: int = 5) -> list[str]:
        return [q["question"] for q in self.questions if not q["answered_on"]][:limit]

    def mark_answered(self, questions: list[str], day: int) -> None:
        for q in self.questions:
            if q["question"] in questions and not q["answered_on"]:
                q["answered_on"] = day

    def add_mock(self, kind: str, signal: str, summary: str, weak: list[str], today: date) -> None:
        self.mocks.append({"date": today.isoformat(), "kind": kind, "signal": signal, "summary": summary,
                           "weak": weak})
        for w in weak:
            self.add_weak(w, today)

    # ---- using it -------------------------------------------------------------------------------------------

    def resolve_today(self, today: date) -> list[str]:
        """Problems you got stuck on that come back today (3, 10 and 30 days after the last time you got stuck)."""
        due = []
        for problem, log in self.dsa.items():
            if not log.get("stuck"):
                continue
            last = date.fromisoformat(max(log["stuck"]))
            if (today - last).days in RESOLVE_GAPS:
                due.append(problem)
        return sorted(due)

    def weak_spots(self, today: date, titles: dict[int, str] | None = None) -> dict:
        """A short summary for the lesson writer; empty when there's nothing to work on."""
        since = (today - timedelta(days=RECENT_DAYS)).isoformat()
        topics = list(dict.fromkeys(w["topic"] for w in reversed(self.weak) if w["date"] >= since))[:8]
        low = [int(d) for d, s in self.scores.items()
               if s["date"] >= since and s["out_of"] and s["score"] / s["out_of"] < 0.6]
        stuck = [p for p, log in self.dsa.items() if any(d >= since for d in log.get("stuck", []))]
        mocks = [f"{m['kind']} mock: {m['signal']}. {m['summary']}" for m in self.mocks[-3:]]
        got = list(dict.fromkeys(g["topic"] for g in reversed(self.got_it) if g["date"] >= since))[:6]
        more = list(dict.fromkeys(m["topic"] for m in reversed(self.more_on) if m["date"] >= since))[:5]
        out = {}
        if more:
            out["topics you asked to go deeper on (give a deeper treatment, not just a recap)"] = more
        if topics:
            out["topics you said are weak"] = topics
        if low:
            out["lessons where your quiz score was under 60%"] = [f"Day {d}: {(titles or {}).get(d, '')}".strip(": ")
                                                                  for d in sorted(low)[-5:]]
        if stuck:
            out["NeetCode problems you got stuck on"] = stuck[-8:]
        if mocks:
            out["recent mock interviews"] = mocks
        if got and out:
            out["topics the reader says they now understand (don't re-teach these)"] = got
        return out

    def low_score_days(self) -> set[int]:
        return {int(d) for d, s in self.scores.items() if s["out_of"] and s["score"] / s["out_of"] < 0.6}
