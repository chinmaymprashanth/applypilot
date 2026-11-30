"""The 7 a.m. lesson: which day is next, write it, render it, keep a copy, email it.

Progress lives in S3 (learning/progress.json), apart from your job-search data, so the lesson task never touches
the daily run's data or its lock. Each lesson's PDF and text are kept in S3 too (learning/day-07.pdf), so a lesson
can be re-sent without paying for it twice. A day that fails is retried the next morning: no lesson is skipped.
"""

from __future__ import annotations

import json
from datetime import date
from email.message import EmailMessage

from .lesson import Lesson

PROGRESS_KEY = "learning/progress.json"


def next_day(progress: dict, today: date, total: int) -> int | None:
    """The day to send today, or None (already sent today, paused, or the course is finished)."""
    if progress.get("paused"):
        return None
    sent = progress.get("sent") or {}
    if today.isoformat() in sent.values():
        return None
    day = max((int(d) for d in sent), default=0) + 1
    return day if day <= total else None


def reading_minutes(lesson: Lesson) -> int:
    from .lesson import words

    return max(10, round(words(lesson) / 180))


def lesson_email(to: str, lesson: Lesson, day: int, total: int, pdf: bytes, today: date) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = to
    msg["To"] = to
    msg["Subject"] = f"Day {day}/{total}: {lesson.title}"
    topics = "".join(f"<li>{_esc(s.heading)}</li>" for s in lesson.sections)
    text = (f"Good morning! Day {day} of {total}: {lesson.title}\n\n{lesson.subtitle}\n\n"
            f"Today you'll build: {lesson.project_goal}\n\nThe lesson is attached as a PDF "
            f"(about {reading_minutes(lesson)} minutes).")
    msg.set_content(text)
    msg.add_alternative(f"""<div style="font-family:Helvetica,Arial,sans-serif;max-width:560px;color:#0f172a">
<div style="height:8px;border-radius:6px;background:linear-gradient(90deg,#6d28d9,#1a56db,#0d9488)"></div>
<p style="color:#6d28d9;font-weight:700;letter-spacing:.1em;text-transform:uppercase;font-size:12px;margin:18px 0 4px">
Day {day} of {total} · about {reading_minutes(lesson)} minutes</p>
<h1 style="font-size:24px;margin:0 0 8px">{_esc(lesson.title)}</h1>
<p style="font-size:16px;color:#475569;margin:0 0 14px">{_esc(lesson.subtitle)}</p>
<div style="background:#e5e7eb;border-radius:6px;height:8px;overflow:hidden"><div style="background:#6d28d9;height:8px;width:{round(100 * day / total)}%"></div></div>
<p style="font-weight:700;margin:18px 0 4px">Today you'll learn</p><ul style="margin:0 0 12px">{topics}</ul>
<p style="font-weight:700;margin:0 0 4px">Today you'll build</p><p style="margin:0 0 12px">{_esc(lesson.project_goal)}</p>
<p style="font-weight:700;margin:0 0 4px">Interview pattern</p><p style="margin:0 0 12px">{_esc(lesson.interview.pattern)}</p>
<p style="font-weight:700;margin:0 0 4px">Role spotlight</p><p style="margin:0 0 16px">{_esc(lesson.career_corner.role)}</p>
<p>The full lesson, with diagrams, code, exercises and solutions, is the attached PDF.</p>
<p style="color:#64748b;font-size:12px">From ApplyPilot · {today.isoformat()}</p></div>""", subtype="html")
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=f"Day_{day:02d}_{_slug(lesson.title)}.pdf")
    return msg


def send_raw(msg: EmailMessage, ses=None) -> None:
    """One email to yourself through SES (the address the daily summary already uses)."""
    if ses is None:
        import boto3

        from ..cloud import region

        ses = boto3.client("sesv2", region_name=region())
    ses.send_email(FromEmailAddress=msg["From"], Destination={"ToAddresses": [msg["To"]]},
                   Content={"Raw": {"Data": msg.as_bytes()}})


def run(store, writer, render, email: str, today: date, total: int, ses=None) -> str:
    """The whole morning: returns what happened, for the logs."""
    progress = json.loads(store.get_bytes(PROGRESS_KEY) or b"{}")
    day = next_day(progress, today, total)
    if day is None:
        return "nothing to send today (already sent, paused or finished)"
    cached = store.get_bytes(f"learning/day-{day:02d}.json")
    lesson = Lesson.model_validate_json(cached) if cached else writer.write(day)
    if not cached:
        store.put_bytes(f"learning/day-{day:02d}.json", lesson.model_dump_json().encode(), "application/json")
    pdf = render(lesson, day)
    store.put_bytes(f"learning/day-{day:02d}.pdf", pdf, "application/pdf")
    send_raw(lesson_email(email, lesson, day, total, pdf, today), ses)
    progress.setdefault("sent", {})[str(day)] = today.isoformat()
    progress.setdefault("started", today.isoformat())
    store.put_bytes(PROGRESS_KEY, json.dumps(progress, indent=1).encode(), "application/json")
    return f"sent day {day}: {lesson.title}"


def _esc(text: str) -> str:
    from html import escape

    return escape(text or "")


def _slug(text: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:60]
