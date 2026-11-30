"""The weekly outreach session (`python -m jobagent outreach`): conversations first, then this week's companies.

1. Conversations that need you: people who replied (draft a reply with your free times, prepare for the call) and
   people you've talked to (thank-you within 24 hours, then a referral ask with a blurb they can paste).
2. Follow-ups due (already drafted by the daily run).
3. This week's companies, best first. Where you know someone, a warm note to them (before applying, if you
   haven't yet). Where you've applied and know nobody, one person on the team. Up to 15 new people a week.

Nothing is sent: emails go to Gmail Drafts (or the clipboard), LinkedIn messages to the clipboard with the profile
or a search open in your own Chrome. You click Send.
"""

from __future__ import annotations

import re
import subprocess
from datetime import date
from pathlib import Path

from .assistant import ROLE_NAMES, Assistant
from .contacts import due_follow_ups, funnel_line, new_contact, record_sent, segment_line, set_status
from .draft import Brief, DraftRejected, job_context
from .find import linkedin_search_url
from .mail import create_draft
from .network import Network, role_from_position
from .targets import WEEKLY_MESSAGES, messages_this_week, save_week, this_week, week_line

PLAN_TEXT = {"warm": "you know someone here: message them first",
             "cold": "applied, know nobody: contact one person on the team",
             "apply_first": "not applied, know nobody: apply first"}


class Session:
    def __init__(self, assistant: Assistant, network: Network, week_path: Path, briefs_dir: Path,
                 open_file=None, today: date | None = None):
        self.a, self.network, self.week_path, self.briefs_dir = assistant, network, week_path, briefs_dir
        self.t = assistant.tracker
        self.ask, self.echo = assistant.ask, assistant.echo
        self.open_file = open_file or (lambda path: subprocess.run(["open", "-e", str(path)]))
        self.today = today or date.today()

    # ---- the whole session ---------------------------------------------------------------------------------------

    def run(self, refresh: bool = False) -> None:
        contacts = list(self.t.contacts.values())
        week = this_week(self.t, self.network, self.week_path, self.today, refresh)
        self.echo(funnel_line(contacts, list(self.t.jobs.values()), self.today))
        self.echo(week_line(week, contacts, self.today))
        if segment_line(contacts):
            self.echo(segment_line(contacts))
        if not self.network.people:
            self.echo("  Tip: save LinkedIn's Connections.csv in data/ (or use `outreach --add`) so people you know "
                      "come first.")
        if self.conversations() == "q":
            return
        due = due_follow_ups(list(self.t.contacts.values()), self.today)
        if due:
            self.echo("\nFollow-ups due (drafted by the daily run in Gmail Drafts, or in the summary email):")
            for c, n in due:
                self.echo(f"  - {c['name']} ({c['company']}): follow-up {n} of 2")
        self.queue(week)

    # ---- 1. conversations -------------------------------------------------------------------------------------------

    def conversations(self) -> str | None:
        talking = [c for c in self.t.contacts.values() if c.get("status") in ("replied", "call")]
        if not talking:
            return None
        self.echo(f"\nConversations that need you ({len(talking)}):")
        for c in sorted(talking, key=lambda c: c.get("replied_date") or ""):
            while True:
                stage = (f"talked on {c['call_date']}" if c["status"] == "call" else f"replied {c.get('replied_date')}")
                self.echo(f"\n  {c['name']}, {c.get('title') or ROLE_NAMES.get(c['role'])} at {c['company']} ({stage})")
                if c["status"] == "replied":
                    choice = self.pick("  [r]eply with your free times / [b]rief for the call / [c]all happened / "
                                       "[n]ext / [q]uit: ", "rbcnq")
                else:
                    asked = f" (asked {c['referral_asked']})" if c.get("referral_asked") else ""
                    choice = self.pick(f"  [t]hank-you / [a]sk for a referral{asked} / [d]one: they referred you / "
                                       "[n]ext / [q]uit: ", "tadnq")
                if choice in ("n", "q"):
                    if choice == "q":
                        return "q"
                    break
                try:
                    self.converse(c, choice)
                except DraftRejected as e:
                    self.echo(f"  ! The draft kept failing the fact check ({e}). Write this one yourself.")
                if choice in ("c", "d"):
                    break
        self.t.save()
        return None

    def converse(self, c: dict, choice: str) -> None:
        ctx = job_context(self.t, self._job(c), self.a.profile)
        w = self.a.writer
        if choice == "r":
            times = self.ask("  When are you free? (e.g. Tue 2-4pm ET, Thu after 11am ET): ").strip()
            self.deliver(c, w.write("reply", ctx, c, notes=times))
        elif choice == "b":
            path = self.write_brief(c, w.brief(ctx, c))
            self.open_file(path)
            self.echo(f"  Call brief saved and opened: {path}")
        elif choice == "c":
            talked = self.ask("  One or two things you talked about (for the thank-you and your notes): ").strip()
            set_status(c, "call", self.today)
            c["notes"] = "; ".join(x for x in (c.get("notes"), f"{self.today}: call - {talked}") if x)
            self.deliver(c, w.write("thank_you", ctx, c, notes=talked))
            self.echo("  Send the thank-you today. Ask for a referral only if the call went well (option a, later).")
        elif choice == "t":
            self.deliver(c, w.write("thank_you", ctx, c, notes=c.get("notes")))
        elif choice == "a":
            role = self.ask("  Which role (and req ID if you have it)? Enter for the job you're tracking: ").strip()
            notes = "; ".join(x for x in (c.get("notes"), f"role: {role}" if role else None) if x)
            self.deliver(c, w.write("referral_ask", ctx, c, notes=notes))
            c["referral_asked"] = self.today.isoformat()
        elif choice == "d":
            set_status(c, "referral", self.today)
            self.echo(f"  Marked: {c['name']} referred you. Great. Note it on the application if the form asks.")

    def write_brief(self, c: dict, b: Brief) -> Path:
        self.briefs_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{c['company']}_{c['name']}").strip("_")
        path = self.briefs_dir / f"{self.today.isoformat()}_{slug}_call_brief.md"
        lines = [f"# Call with {c['name']} ({c.get('title') or ''}, {c['company']})", "",
                 "## Who they are", b.background, "", "## Things to mention", *[f"- {x}" for x in b.talking_points],
                 "", "## Questions to ask", *[f"{i}. {q}" for i, q in enumerate(b.questions, 1)], "",
                 "## Your 30 seconds", b.pitch, "", "## At the end", b.ask, ""]
        path.write_text("\n".join(lines))
        return path

    def deliver(self, c: dict, d) -> None:
        """A reply in an existing conversation: Gmail draft in the same thread, or the clipboard. Never sent."""
        if c["channel"] == "email" and c.get("email"):
            body = d.body + self.a.writer.signature()
            try:
                svc = self.a._service()
            except Exception as e:  # noqa: BLE001 - the clipboard still works
                self.echo(f"  ! {e}")
                svc = None
            if svc is not None:
                subject = c.get("subject") or c.get("job_title") or "Thanks"
                subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
                c.setdefault("draft_ids", []).append(create_draft(svc, c["email"], subject, body,
                                                                  thread_id=c.get("thread_id"),
                                                                  in_reply_to=c.get("first_message_id")))
                where = "Gmail Drafts (same thread)"
            else:
                self.a.copy(body)
                where = "your clipboard"
        else:
            body = d.body
            self.a.copy(body)
            self.a.open_url(c.get("linkedin_url") or linkedin_search_url(c["name"], c["company"]))
            where = "your clipboard (LinkedIn is open in your Chrome)"
        self.echo(f"  Draft in {where}:")
        for line in body.splitlines():
            self.echo(f"    {line}")

    # ---- 3. this week's companies -------------------------------------------------------------------------------

    def queue(self, week: dict) -> None:
        targets = [t for t in week.get("targets") or [] if t["company"] not in week.get("skipped", [])]
        if not targets:
            self.echo("\nNo companies on this week's list. Shortlist or apply to a few jobs first.")
            return
        self.echo(f"\nThis week's companies ({len(targets)}):")
        for i, t in enumerate(targets, 1):
            left = WEEKLY_MESSAGES - messages_this_week(list(self.t.contacts.values()), self.today)
            if left <= 0:
                self.echo(f"\nThat's {WEEKLY_MESSAGES} new people this week, the plan's limit. Quality over volume; "
                          "the rest wait for next week.")
                return
            if self._contacted_this_week(t["company"]):
                continue
            jobs = [self.t.jobs[j] for j in t["jobs"] if j in self.t.jobs]
            warm = [self.network.people[p] for p in t.get("warm", []) if p in self.network.people]
            self.echo(f"\n[{i}/{len(targets)}] {t['company']}  (best score {t['best']}"
                      f"{', internship open' if t['intern'] else ''}; {left} messages left this week)")
            self.echo(f"  Plan: {PLAN_TEXT[t['plan']]}")
            for j in jobs[:3]:
                self.echo(f"    - {j['title']} [{j['status']}]")
            for k, p in enumerate(warm[:9], 1):
                self.echo(f"   {k}. {p['name']}, {p.get('position') or 'role unknown'} ({p['tie']})")
            if t["plan"] == "apply_first":
                self.echo("  It's on your shortlist: apply with `apply` first, then it comes back here.")
                choice = self.pick("  [n]ext / [s]kip this week / [q]uit: ", "nsq")
            elif warm:
                choice = self.pick("  Number to message someone you know / [c]old: someone on the team / "
                                   "[s]kip this week / [n]ext / [q]uit: ", "csnq" + "".join(map(str, range(1, len(warm[:9]) + 1))))
            else:
                choice = self.pick("  [c] find someone on the team / [s]kip this week / [n]ext / [q]uit: ", "csnq")
            if choice == "q":
                break
            if choice == "s":
                week.setdefault("skipped", []).append(t["company"])
                save_week(self.week_path, week)
            elif choice == "c":
                job = self._best(jobs, applied_first=True)
                if job is not None:
                    self.a.run_for_job(job)
            elif choice.isdigit():
                self.reach_warm(self._best(jobs), warm[int(choice) - 1])
            self.t.save()

    def reach_warm(self, job: dict, person: dict) -> dict | None:
        channel = "linkedin"
        if person.get("email"):
            channel = "email" if self.pick(f"  {person['name']}: [e]mail ({person['email']}) / [l]inkedIn message: ",
                                           "el") == "e" else "linkedin"
        c = new_contact(job, person["name"], role_from_position(person.get("position")), channel,
                        title=person.get("position"), source_url=person.get("url"),
                        evidence=f"{person['tie']}; {person.get('position') or 'works'} at {person['company']}",
                        tie=person["tie"], today=self.today)
        c["email"] = person.get("email") if channel == "email" else None
        c["email_status"] = "from your own records" if c["email"] else None
        try:
            d = self.a.writer.write("warm", job_context(self.t, job, self.a.profile), c)
        except DraftRejected as e:
            self.echo(f"  ! The draft kept failing the fact check ({e}); nothing saved for {person['name']}.")
            return None
        if channel == "email":
            self.a._email(c, d)
        else:
            # You're already connected (or know them): a direct message, no connection note.
            url = person.get("url") or linkedin_search_url(person["name"], person["company"])
            c["linkedin_url"], c["first_body"] = url, d.body
            self.a.copy(d.body)
            self.a.open_url(url)
            self.echo(f"  {person['name']}'s LinkedIn is open in your Chrome; the message is on your clipboard:")
            for line in d.body.splitlines():
                self.echo(f"    {line}")
            if self.pick("  Did you send it? [y]es / [n]ot yet: ", "yn") == "y":
                record_sent(c, self.today)
        if job.get("status") not in ("applied", "interview"):
            self.echo("  You haven't applied here yet. Give them a day or two to reply, then apply either way; if "
                      "they offer to refer you, apply through their referral.")
        self.t.add_contact(c)
        return c

    # ---- helpers -----------------------------------------------------------------------------------------------

    def pick(self, prompt: str, allowed: str) -> str:
        while True:
            c = self.ask(prompt).strip().lower()[:1]
            if c and c in allowed:
                return c

    def _contacted_this_week(self, company: str) -> bool:
        from .targets import week_start
        from ..tracker import company_key

        start = week_start(self.today).isoformat()
        return any(company_key(c["company"]) == company_key(company) and str(c.get("created") or "") >= start
                   for c in self.t.contacts.values())

    def _job(self, c: dict) -> dict:
        return self.t.jobs.get(c["job_id"]) or {"id": c["job_id"], "company": c["company"],
                                                "title": c.get("job_title") or ""}

    @staticmethod
    def _best(jobs: list[dict], applied_first: bool = False) -> dict | None:
        if not jobs:
            return None
        key = lambda j: ((j.get("status") in ("applied", "interview")) if applied_first else 0, j.get("score") or 0)  # noqa: E731
        return max(jobs, key=key)
