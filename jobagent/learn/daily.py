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

PROGRESS_KEY = "learning/progress.json"   # the first (30-day) course, kept for its history


def folder(course: str) -> str:
    """The course's own folder in S3 (or data/): feedback.json and the overnight batch live here."""
    return f"learning/{course}/"


def keys(course: str) -> tuple[str, str]:
    """(progress key, lesson key prefix) for a course: each course keeps its own progress and lessons."""
    if course == "fde-30":
        return PROGRESS_KEY, "learning/day-"
    return f"learning/{course}/progress.json", f"learning/{course}/day-"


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

    return max(15, round(words(lesson) / 160))


def lesson_email(to: str, lesson: Lesson, day: int, total: int, pdf: bytes, today: date) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = to
    msg["To"] = to
    msg["Subject"] = f"Day {day}/{total}: {lesson.title}"
    topics = "".join(f"<li>{_esc(s.heading)}</li>" for s in lesson.sections)
    dsa_html = "".join(f"<li>{_esc(h.problem)}</li>" for h in lesson.dsa_hints) or "<li>Review day: redo this week's</li>"
    text = (f"Good morning! Day {day} of {total}: {lesson.title}\n\n{lesson.subtitle}\n\n"
            f"Today you'll build: {lesson.build_goal}\n\nThe lesson is attached as a PDF "
            f"(about {reading_minutes(lesson)} minutes).\n\nTonight, just reply to this email: which problems you "
            "solved or got stuck on, how many tricky questions you got right, and anything that confused you.")
    msg.set_content(text)
    msg.add_alternative(f"""<div style="font-family:Helvetica,Arial,sans-serif;max-width:560px;color:#0f172a">
<div style="height:8px;border-radius:6px;background:linear-gradient(90deg,#6d28d9,#1a56db,#0d9488)"></div>
<p style="color:#6d28d9;font-weight:700;letter-spacing:.1em;text-transform:uppercase;font-size:12px;margin:18px 0 4px">
Day {day} of {total} · about {reading_minutes(lesson)} minutes</p>
<h1 style="font-size:24px;margin:0 0 8px">{_esc(lesson.title)}</h1>
<p style="font-size:16px;color:#475569;margin:0 0 14px">{_esc(lesson.subtitle)}</p>
<div style="background:#e5e7eb;border-radius:6px;height:8px;overflow:hidden"><div style="background:#6d28d9;height:8px;width:{round(100 * day / total)}%"></div></div>
<p style="font-weight:700;margin:18px 0 4px">Today you'll learn</p><ul style="margin:0 0 12px">{topics}</ul>
<p style="font-weight:700;margin:0 0 4px">Today you'll build (by hand)</p><p style="margin:0 0 12px">{_esc(lesson.build_goal)}</p>
<p style="font-weight:700;margin:0 0 4px">DSA today (1 hour, no AI)</p><ul style="margin:0 0 16px">{dsa_html}</ul>
<p>The full lesson is the attached PDF: read it, then about 1 hour of DSA and 1-1.5 hours of building, by hand.</p>
<p style="background:#f5f3ff;border-left:4px solid #6d28d9;padding:10px 12px"><b>Tonight, just reply to this email</b>
in your own words: what you understood, what you didn't, problems you solved or got stuck on, how many tricky
questions you got right, what you want more of, and any questions. Tomorrow's lesson is written with it and answers
your questions.</p>
<p style="color:#64748b;font-size:12px">From ApplyPilot · {today.isoformat()}</p></div>""", subtype="html")
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=f"Day_{day:03d}_{_slug(lesson.title)}.pdf")
    return msg


def send_raw(msg: EmailMessage, ses=None) -> None:
    """One email to yourself through SES (the address the daily summary already uses)."""
    if ses is None:
        import boto3

        from ..cloud import region

        ses = boto3.client("sesv2", region_name=region())
    ses.send_email(FromEmailAddress=msg["From"], Destination={"ToAddresses": [msg["To"]]},
                   Content={"Raw": {"Data": msg.as_bytes()}})


def load_lesson(store, prefix: str, day: int) -> Lesson | None:
    raw = store.get_bytes(f"{prefix}{day:03d}.json")
    if not raw:
        return None
    try:
        return Lesson.model_validate_json(raw)
    except ValueError:  # a lesson from an older format: no flashcards to bring back
        return None


def submit_overnight(store, writer, submit, today: date, total: int, course: str = "ai-engineer-100",
                     inbox=None) -> str:
    """1:00 a.m.: read replies, then send today's lesson to the half-price batch. submit(writer, day, feedback,
    today, store, prefix) -> batch id."""
    from .feedback import Feedback

    progress_key, prefix = keys(course)
    home = folder(course)
    day = next_day(json.loads(store.get_bytes(progress_key) or b"{}"), today, total)
    if day is None:
        return "nothing to prepare (already sent today, paused or finished)"
    if load_lesson(store, prefix, day) is not None:
        return f"day {day} is already written"
    feedback = Feedback.load(store, home)
    _read_inbox(inbox, feedback, store, home)
    return f"submitted day {day}: batch {submit(writer, day, feedback, today, store, home)}"


def _read_inbox(inbox, feedback, store, prefix: str) -> None:
    if inbox is None:
        return
    try:
        inbox(feedback)
        feedback.save(store, prefix)
    except Exception as e:  # noqa: BLE001 - a Gmail hiccup never costs you the lesson
        import logging

        logging.getLogger(__name__).warning("couldn't read lesson replies: %s", e)


def run(store, writer, render, email: str, today: date, total: int, ses=None, course: str = "ai-engineer-100",
        inbox=None, collect=None) -> str:
    """inbox(feedback) reads your replies to earlier lesson emails into the feedback before today's lesson;
    collect(day) returns parts written overnight (half price), {} if there are none."""
    progress_key, prefix = keys(course)
    progress = json.loads(store.get_bytes(progress_key) or b"{}")
    day = next_day(progress, today, total)
    if day is None:
        return "nothing to send today (already sent, paused or finished)"
    lesson = load_lesson(store, prefix, day)
    if lesson is None:
        from .feedback import Feedback

        home = folder(course)
        feedback = Feedback.load(store, home)
        _read_inbox(inbox, feedback, store, home)   # replies sent after the overnight batch still count
        parts = collect(day) if collect else {}
        lesson = writer.write(day, lambda d: load_lesson(store, prefix, d), feedback=feedback, today=today,
                              parts=parts)
        feedback.save(store, home)  # questions answered today are marked as answered
        store.put_bytes(f"{prefix}{day:03d}.json", lesson.model_dump_json().encode(), "application/json")
    pdf = render(lesson, day)
    store.put_bytes(f"{prefix}{day:03d}.pdf", pdf, "application/pdf")
    send_raw(lesson_email(email, lesson, day, total, pdf, today), ses)
    progress.setdefault("sent", {})[str(day)] = today.isoformat()
    progress.setdefault("started", today.isoformat())
    store.put_bytes(progress_key, json.dumps(progress, indent=1).encode(), "application/json")
    return f"sent day {day}: {lesson.title}"


def _esc(text: str) -> str:
    from html import escape

    return escape(text or "")


def _slug(text: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:60]
