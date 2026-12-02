"""The `study` menu: knows which course day it is and suggests the right thing first.

Sundays suggest the STAR story for the week's Leadership Principle; other days suggest telling the course how the
day went, in your own words (the same as replying to the lesson email). Mock interviews start once the 100 days are
done (you need the material first); after that, they are suggested, rotating coding, behavioural, AI design,
coding and system design.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

MOCK_ROTATION = ("coding", "behavioral", "ai", "coding", "design")
MOCK_LABELS = {"coding": "coding mock interview (an unseen problem, about 35 min)",
               "behavioral": "behavioural mock interview (a Leadership Principle, about 25 min)",
               "ai": "AI system design mock (RAG, agents, evals, cost; about 40 min)",
               "design": "system design mock (about 40 min)"}


@dataclass
class Suggestion:
    action: str        # "tell", "mock", "story"
    label: str
    kind: str = ""     # the mock kind, or the principle for a story


def course_day(progress: dict, today: date, total: int) -> int:
    """Today's lesson: the one sent today, else the latest sent, else day 1."""
    sent = progress.get("sent") or {}
    if not sent:
        return 1
    for d, when in sent.items():
        if when == today.isoformat():
            return int(d)
    return min(total, max(map(int, sent)))


def suggest(plan: dict, today: date, mocks_done: int, principle: str | None, has_story: bool,
            finished: bool = False) -> Suggestion:
    if finished:
        kind = MOCK_ROTATION[mocks_done % len(MOCK_ROTATION)]
        return Suggestion("mock", f"Suggested now the course is done: {MOCK_LABELS[kind]}", kind)
    if today.weekday() == 6 and principle and not has_story:
        return Suggestion("story", f"Suggested for Sunday: your STAR story for '{principle}'", principle)
    return Suggestion("tell", "Tell me how today went, in your own words")


def menu(tip: Suggestion, finished: bool = False) -> list[Suggestion]:
    """The suggestion first, then everything else (without repeating it). Mocks only once the course is done."""
    rest = [Suggestion("tell", "Tell me how today went, in your own words"),
            Suggestion("mock", "A mock interview (choose the kind)"),
            Suggestion("story", "Write a STAR story"),
            Suggestion("progress", "See my progress")]
    rest = [r for r in rest if finished or r.action != "mock"]
    return [tip] + [r for r in rest if r.action != tip.action or r.action == "mock"]


def week_principle(curriculum: dict, day: int) -> str | None:
    lps = curriculum.get("leadership_principles") or []
    week = (day - 1) // 7
    return lps[week] if week < len(lps) else None


def progress_lines(day: int, total: int, plan: dict, fb, bank: dict) -> list[str]:
    stuck = sorted(p for p, log in fb.dsa.items() if log.get("stuck"))
    scores = [s["score"] / s["out_of"] for s in fb.scores.values() if s.get("out_of")]
    weak = list(dict.fromkeys(w["topic"] for w in reversed(fb.weak)))[:6]
    lines = [f"Day {day} of {total}: {plan['title']}",
             f"Problems in your re-solve rotation: {len(stuck)}" + (f" ({', '.join(stuck[:6])})" if stuck else ""),
             f"Tricky-question average: {round(100 * sum(scores) / len(scores))}%" if scores else
             "Tricky-question average: no scores yet",
             "Topics being re-taught: " + (", ".join(weak) if weak else "none"),
             f"Questions waiting for an answer: {len(fb.open_questions())}",
             f"Mock interviews: {len(fb.mocks)}" + (f" (last: {fb.mocks[-1]['kind']}, {fb.mocks[-1]['signal']})"
                                                    if fb.mocks else ""),
             f"STAR stories saved: {sum(len(v) for v in bank.values())} across {len(bank)} principles"]
    return lines
