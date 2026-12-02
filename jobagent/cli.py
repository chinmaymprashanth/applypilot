"""Command line: python -m jobagent <command>."""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
import os
from datetime import date
from pathlib import Path

import typer

from .config import load_settings
from .profile import load_master_resume, load_profile, save_master_resume
from .tracker import STATUSES, Tracker

app = typer.Typer(no_args_is_help=True, add_completion=False)


def _setup_logging(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(logs_dir / f"{date.today().isoformat()}.log"), logging.StreamHandler()],
    )
    # httpx logs full request URLs, and Adzuna's key is a URL parameter.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _save_costs(s) -> dict[str, float]:
    """Add this command's Claude costs to data/costs.json; returns today's totals by step."""
    from .llm import METER

    return METER.flush(s.data_dir / "costs.json")


def _tracker() -> Tracker:
    s = load_settings()
    return Tracker(s.tracker_path, s.jobs_dir)


@app.command("import-resume")
def import_resume(pdf: Path = typer.Option(None, help="Resume PDF (default: the only PDF in data/)")) -> None:
    """Convert your resume PDF into data/master_resume.yaml for review."""
    from . import resume_import
    from .llm import make_client

    s = load_settings()
    _setup_logging(s.logs_dir)
    pdf = pdf or resume_import.find_resume_pdf(s.data_dir)
    profile = load_profile(s.profile_path)

    resume = resume_import.convert(make_client(s.anthropic_api_key), s.model, pdf)
    missing = resume.apply_fixed_dates(profile.fixed_dates)
    save_master_resume(resume, s.master_resume_path)

    typer.echo(f"Wrote {s.master_resume_path}")
    typer.echo(f"  {len(resume.experience)} roles, {len(resume.projects)} projects, {len(resume.all_skills())} skills")
    for company in missing:
        typer.secho(f"  No role matching '{company}' for fixed_dates in profile.yaml", fg="yellow")
    reworded = resume_import.unmatched_bullets(resume, resume_import.pdf_text(pdf))
    if reworded:
        typer.secho(f"  {len(reworded)} bullet(s) don't match the PDF text word for word; check them:", fg="yellow")
        for b in reworded:
            typer.echo(f"    - {b}")
    typer.echo("Review the file, fix anything wrong, then run: python -m jobagent check")


@app.command()
def check() -> None:
    """Validate profile.yaml, master_resume.yaml and the tracker."""
    s = load_settings()
    ok = True
    for label, fn, path in (
        ("profile", load_profile, s.profile_path),
        ("master resume", load_master_resume, s.master_resume_path),
    ):
        try:
            fn(path)
            typer.secho(f"OK   {label}: {path.name}", fg="green")
        except Exception as e:  # noqa: BLE001 - report every problem, not just the first
            ok = False
            typer.secho(f"FAIL {label}: {e}", fg="red")
    try:
        resume = load_master_resume(s.master_resume_path)
        pending = [p.name for p in resume.projects if not p.verified] + [
            f"{a.title}" + (f" ({a.to_confirm})" if a.to_confirm else "")
            for a in resume.achievements if not a.verified
        ]
        for item in pending:
            typer.secho(f"TODO unconfirmed, not used in applications: {item}", fg="yellow")
    except Exception:  # noqa: BLE001 - already reported above
        pass
    t = _tracker()
    typer.secho(f"OK   tracker: {len(t.jobs)} jobs, {len(t.boards)} boards", fg="green")
    if not s.anthropic_api_key:
        ok = False
        typer.secho("FAIL ANTHROPIC_API_KEY missing from .env", fg="red")
    if not (s.adzuna_app_id and s.adzuna_app_key):
        typer.secho("INFO Adzuna keys not set (optional extra source)", fg="cyan")
    raise typer.Exit(0 if ok else 1)


@app.command()
def status(
    job: str = typer.Argument(..., help="Job ID (from the tracker's ID column)"),
    new_status: str = typer.Argument(..., help=" | ".join(STATUSES)),
    note: str = typer.Option(None, help="Append a note"),
) -> None:
    """Update a job's status in tracker.xlsx."""
    t = _tracker()
    matches = [jid for jid in t.jobs if jid.startswith(job)]
    if len(matches) != 1:
        typer.secho(f"{'No' if not matches else 'More than one'} job matches '{job}'", fg="red")
        raise typer.Exit(1)
    jid = matches[0]
    t.set_status(jid, new_status)
    if note:
        old = t.jobs[jid].get("notes")
        t.update(jid, notes=f"{old}; {note}" if old else note)
    t.save()
    r = t.jobs[jid]
    typer.echo(f"{r['company']} - {r['title']}: {new_status}")


@app.command()
def search() -> None:
    """Find new jobs and add them to the tracker."""
    from .search.runner import run_search

    s = load_settings()
    _setup_logging(s.logs_dir)
    t = _tracker()
    report = run_search(s, t)
    t.save()
    _save_costs(s)
    sources = ", ".join(f"{k} {v}" for k, v in sorted(report.by_source.items())) or "none"
    typer.echo(f"Added {report.added} new jobs ({sources}).")
    typer.echo(
        f"Company boards: {report.boards_polled} checked, {report.new_boards} new, "
        f"{report.boards_gone} gone (dropped)."
    )
    typer.echo(
        f"New-grad list: {report.newgrad_listings} recent US tech roles. Alert emails read: {report.emails_read}. "
        f"Skipped {report.stale} older than {s.max_age_days} days."
    )
    if report.slow_lane:
        typer.echo("Workday slow lane: " + ", ".join(f"{n} {k}" for k, n in report.slow_lane.items()))
    if report.hiccups:
        reasons = {"network": "internet connection blips (not counted against the site)",
                   "timeout": "slow sites (not counted against the site)",
                   "slow down": "services asked us to slow down (not counted against the site)",
                   "server error": "the site's own server errors (not counted against the site)",
                   "access refused": "private or blocked sites (dropped after 3 days)",
                   "unexpected reply": "sites that moved (dropped after 3 days)"}
        typer.echo(f"Couldn't check {sum(report.hiccups.values())} sites today (details in the log):")
        for kind, n in sorted(report.hiccups.items(), key=lambda kv: -kv[1]):
            typer.echo(f"  {n:>4}  {reasons.get(kind, kind)}")
    for e in report.errors:
        typer.secho(f"  {e}", fg="yellow")
    return report


@app.command("gmail-login")
def gmail_login() -> None:
    """Sign in to Gmail: read job alerts and replies, and save outreach drafts (jobagent never sends)."""
    from .search import gmail

    s = load_settings()
    try:
        gmail.login(s.data_dir / "gmail_credentials.json", s.data_dir / "gmail_token.json")
    except gmail.GmailAuthError as e:
        typer.secho(str(e), fg="red")
        raise typer.Exit(1)
    from googleapiclient.errors import HttpError

    svc = gmail.service(s.data_dir / "gmail_token.json")
    try:
        found = svc.users().messages().list(userId="me", q=gmail.alert_query(30), maxResults=50).execute()
    except HttpError as e:
        typer.secho(f"Signed in, but Gmail refused: {gmail.explain_http_error(e)}", fg="red")
        raise typer.Exit(1)
    typer.echo(f"Signed in. {len(found.get('messages', []))} job alert emails in the last 30 days.")
    if gmail.can_draft(s.data_dir / "gmail_token.json"):
        typer.echo("Outreach drafts are allowed: they go to Gmail Drafts and you click Send.")
    else:
        typer.secho("Drafts weren't allowed, so outreach messages will go to your clipboard instead. "
                    "Run gmail-login again and tick both boxes to save them as Gmail drafts.", fg="yellow")
    if os.getenv("APPLYPILOT_BUCKET"):
        typer.echo("Run `python -m jobagent cloud-secrets` so the AWS run uses this sign-in too.")


@app.command("add-board")
def add_board(url: str = typer.Argument(..., help="Any job link on Greenhouse, Lever or Ashby")) -> None:
    """Optional: add a company's job board by pasting one of its job links."""
    from .search.common import detect_board

    board = detect_board(url)
    if not board:
        typer.secho("Not a Greenhouse, Lever or Ashby job link.", fg="red")
        raise typer.Exit(1)
    t = _tracker()
    added = t.add_board(*board)
    t.save()
    typer.echo(f"{'Added' if added else 'Already tracking'} {board[0]} board '{board[1]}'.")


STAGE_LABELS = {
    "age": "older than the age limit",
    "link": "no usable apply link (Adzuna only)",
    "1 us": "1. not in the US",
    "2 tech": "2. not a tech role",
    "3 experience": "3. needs 3+ years / senior / clearance",
    "4 career": "4. data entry, internship or no growth",
    "5 fit": "5. weak match with your skills",
    "applied": "already applied",
}


@contextmanager
def _enricher(s, t: Tracker, client):
    """An Enricher with an invisible browser, a web client, and every job board already known by company."""
    import httpx
    from playwright.sync_api import sync_playwright

    from .enrich import Enricher
    from .tracker import company_key

    boards: dict[str, list[tuple[str, str]]] = {}
    for (ats, token), b in t.boards.items():
        if b.get("failures", 0) < 3:
            boards.setdefault(company_key(b.get("company") or token), []).append((ats, token))
    with sync_playwright() as pw, httpx.Client(timeout=30, follow_redirects=True,
                                               headers={"User-Agent": "jobagent/0.1"}) as http:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_default_timeout(20000)
        e = Enricher(client, s.search_model, page, http, boards, s.data_dir / "company_careers.json")
        try:
            yield e
        finally:
            e.save()
            for ats, token, company in e.new_boards:
                if ats in ("greenhouse", "lever", "ashby"):
                    t.add_board(ats, token, company=company)
            browser.close()


@app.command()
def score() -> None:
    """Run the funnel (US, tech, <3 years, real career role, fit) and shortlist the top jobs."""
    from . import batch
    from .llm import make_client
    from .score.funnel import claude_assessor, claude_batch_assessor, run_funnel

    s = load_settings()
    _setup_logging(s.logs_dir)
    batch.STATE = s.data_dir / "batches.json"  # lets a stopped run collect batches it already paid for
    t = _tracker()
    client = make_client(s.anthropic_api_key)
    resume = load_master_resume(s.master_resume_path)
    assess = claude_assessor(client, s.model, resume)
    progress = lambda m: typer.echo(m)  # noqa: E731
    # Haiku screens leniently, Sonnet reads what passes; both through the half-price Batch API when enabled.
    screen = claude_batch_assessor(client, s.screen_model, resume, lenient=True, progress=progress) \
        if s.use_batch else None
    assess_many = claude_batch_assessor(client, s.model, resume, progress=progress) if s.use_batch else None
    if s.use_batch:
        typer.echo("Scoring through the Batch API (half price); this can take a while...")
    with _enricher(s, t, client) as enricher:
        r = run_funnel(t, assess, top_n=s.top_n, max_age_days=s.max_age_days, fresh_hours=s.fresh_hours,
                       enrich=enricher.enrich, enrich_limit=s.enrich_limit, screen=screen, assess_many=assess_many,
                       top_n_intern=s.top_n_intern, limit=s.screen_limit, read_limit=s.read_limit)
    t.save()
    _save_costs(s)

    typer.echo(f"Checked {r.considered} new jobs. First screen dropped {r.screened_out}; "
               f"{r.second_read} read carefully.")
    for stage, label in STAGE_LABELS.items():
        if r.dropped.get(stage):
            typer.echo(f"  dropped {r.dropped[stage]:>3}  {label}")
    typer.echo(f"  passed  {r.passed:>3}  scored on fit")
    typer.echo(f"\nTop {len(r.shortlisted)}:")
    for i, j in enumerate(r.shortlisted, 1):
        flag = " (stretch)" if j.get("stretch") else ""
        typer.echo(f"{i:>2}. {j['score']:>5}  {j['company']} - {j['title']}{flag}")
        typer.echo(f"           {j.get('fit') or ''}")
    if r.enriched or r.not_found:
        typer.echo(f"\nFull postings found for {r.enriched} jobs; {r.not_found} had no usable employer posting.")
    for e in r.errors:
        typer.secho(f"  {e}", fg="yellow")
    return r


@app.command()
def tailor(limit: int = typer.Option(None, help="Only prepare this many jobs")) -> None:
    """Write a tailored one-page resume and cover letter for each shortlisted job."""
    from .llm import make_client
    from .tailor.render import Renderer
    from .tailor.research import research_company
    from .tailor.runner import run_tailor
    from .tailor.writer import claude_generator, claude_patcher

    s = load_settings()
    _setup_logging(s.logs_dir)
    t = _tracker()
    client = make_client(s.anthropic_api_key)
    master = load_master_resume(s.master_resume_path)
    generate = claude_generator(client, s.model, master)

    def research(company: str, title: str) -> list[str]:
        return research_company(client, s.search_model, company, title, s.data_dir / "companies")

    with Renderer(s.templates_dir) as renderer:
        r = run_tailor(t, master, load_profile(s.profile_path), generate, renderer, s.output_dir, limit=limit,
                       research=research, patch=claude_patcher(client, s.model, master))
    t.save()
    _save_costs(s)
    typer.echo(f"Prepared {len(r.prepared)} applications:")
    for j in r.prepared:
        typer.echo(f"  {j['company']} - {j['title']}  [{j['track']}, keywords: {j['coverage']}% of the job's, "
                   f"{j['covered']}% of the ones you have]")
        if j["missing"]:
            typer.echo(f"      you have these but they didn't fit: {', '.join(j['missing'][:6])}")
        if j["unsupported"]:
            typer.echo(f"      the job wants these, you don't list them: {', '.join(j['unsupported'][:6])}")
        typer.echo(f"      {j['folder']}")
    for e in r.errors:
        typer.secho(f"  {e}", fg="yellow")
    return r


@app.command()
def rerender() -> None:
    """Rebuild PDFs with the current templates (no Claude cost). Already-submitted ones are left as sent."""
    from .tailor.render import Renderer
    from .tailor.runner import rerender as rerender_folder

    s = load_settings()
    master, profile = load_master_resume(s.master_resume_path), load_profile(s.profile_path)
    t = _tracker()
    sent = {jid for jid, r in t.jobs.items() if r.get("status") in ("applied", "interview", "rejected", "offer")}
    # Documents already sent to an employer are kept exactly as they were sent.
    folders = [f.parent for f in sorted(s.output_dir.glob("*/*/job.json"))
               if json.loads(f.read_text())["job"].get("id") not in sent]
    with Renderer(s.templates_dir) as r:
        for folder in folders:
            pages = rerender_folder(folder, master, profile, r)
            typer.echo(f"  {folder.parent.name}/{folder.name}" + ("" if pages == 1 else f"  ({pages} pages!)"))


def _apply(limit: int | None) -> None:
    _synced(lambda: _apply_local(limit))


def _synced(run) -> None:
    """Run something that changes your data on this Mac, between a download from AWS and an upload back
    (with the lock, so the daily run and this never overlap). Without AWS, just run it."""
    from . import cloud

    s = load_settings()  # reads .env first: APPLYPILOT_BUCKET lives there
    bucket = cloud.bucket_name()
    if not bucket:
        return run()
    store = cloud.Store(bucket)
    try:
        store.lock(cloud.owner_name())
    except cloud.LockHeld as e:
        typer.secho(f"Not starting: {e}. Try again when it finishes (the daily run takes 30-90 minutes).",
                    fg="yellow", bold=True)
        raise typer.Exit(1)
    synced = False
    try:
        _sync_down(store, s.data_dir)
        synced = True  # only data that started from the cloud's latest copy is ever uploaded back
        cloud.mark_dirty(s.data_dir)
        run()
    finally:
        try:
            if synced:
                typer.echo("Uploading your progress to AWS...")
                store.push(s.data_dir)
        finally:
            store.unlock()


def _sync_down(store, data_dir: Path) -> None:
    """Download the cloud's newer data, keeping a backup of anything local that was never uploaded."""
    from . import cloud

    remote, local = store.remote_version(), cloud.read_sync(data_dir)
    if remote is None:
        typer.echo("Nothing in AWS yet; uploading your data first.")
        store.push(data_dir)
        return
    if remote == local.get("version"):
        return
    mine = cloud.edited_since_sync(data_dir)  # e.g. a master resume you just edited
    merged = False
    if local.get("dirty") and local.get("version_id") and (data_dir / "jobagent.db").exists():
        typer.echo("Downloading today's results from AWS and merging in your changes from this Mac...")
        report = cloud.pull_merging(store, data_dir, local["version_id"])
        merged = True
        typer.echo(f"  kept {report.yours} job record(s) you changed here")
        for c in report.conflicts[:10]:
            typer.secho(f"  both sides changed {c}; kept yours", fg="yellow")
    else:
        if local.get("dirty"):  # changed here, but no record of the shared starting point: keep a copy
            backup = cloud.backup_local(data_dir)
            typer.secho(f"Local changes couldn't be merged automatically; a copy is saved at {backup}.",
                        fg="yellow")
        typer.echo("Downloading today's results from AWS...")
        store.pull(data_dir)
    for name, content in mine.items():
        (data_dir / name).write_bytes(content)
        typer.echo(f"  kept your edited {name} (it goes up to AWS when you finish)")
    if mine or merged:
        cloud.mark_dirty(data_dir)  # uploaded when apply finishes (or with cloud-push)


def _apply_local(limit: int | None) -> None:
    import yaml

    from .apply.runner import claude_drafter, run_apply
    from .llm import CREDITS_HELP, has_credits, make_client
    from .tailor.research import research_company
    from .tailor.runner import Preparer
    from .tailor.writer import claude_generator, claude_patcher

    s = load_settings()
    _setup_logging(s.logs_dir)
    t = _tracker()
    profile, master = load_profile(s.profile_path), load_master_resume(s.master_resume_path)
    answers = yaml.safe_load(s.answers_path.read_text()) or {}
    client = make_client(s.anthropic_api_key)
    if not has_credits(client, s.screen_model):
        typer.secho(CREDITS_HELP, fg="red", bold=True)
        raise typer.Exit(1)
    drafter = claude_drafter(client, s.model, master, profile)

    def research(company: str, title: str) -> list[str]:
        return research_company(client, s.search_model, company, title, s.data_dir / "companies")

    preparer = Preparer(t, master, profile, claude_generator(client, s.model, master), s.output_dir, s.templates_dir,
                        research, claude_patcher(client, s.model, master))
    counts = run_apply(t, profile, answers, master, s.browser_profile_dir, drafter, preparer=preparer,
                       echo=typer.echo, limit=limit, card_note=_card_note(s))
    _save_costs(s)
    if counts.get("out_of_credits"):
        typer.secho(f"\nStopped early: {CREDITS_HELP}", fg="red", bold=True)
    typer.echo(f"\nDone: {counts['applied']} applied, {counts['skipped']} skipped, {counts['later']} left for later. "
               f"Tracker: {s.tracker_path}")


def _card_note(s):
    """On each job card while choosing: the people you know at that company (message them before applying)."""
    from .outreach.network import Network

    network = Network(s.data_dir / "network.json")

    def note(job: dict) -> str | None:
        people = network.at(job["company"])
        if not people:
            return None
        names = ", ".join(f"{p['name']} ({p['tie']})" for p in people[:3])
        return f"you know {len(people)} {'person' if len(people) == 1 else 'people'} here: {names}. " \
               "Message them first in `outreach`."

    return note


def _assistant(s, t: Tracker, client, profile, master):
    """The outreach assistant: finds people, drafts messages (Gmail Drafts or clipboard). Never sends."""
    from .apply.runner import copy_to_clipboard, open_in_users_chrome
    from .outreach.assistant import Assistant
    from .outreach.draft import OutreachWriter, claude_brief_call, claude_call
    from .outreach.find import claude_finder
    from .search import gmail

    token = s.data_dir / "gmail_token.json"
    writer = OutreachWriter(claude_call(client, s.model), master, profile, claude_brief_call(client, s.model))
    return Assistant(t, writer,
                     claude_finder(client, s.model, master, s.data_dir / "people"), profile, master,
                     drafts=(lambda: gmail.drafts_service(token)) if gmail.can_draft(token) else None,
                     hunter_key=s.hunter_api_key, ask=input, echo=typer.echo, open_url=open_in_users_chrome,
                     copy=copy_to_clipboard)


def _outreach_daily(s, t: Tracker):
    """Sent/replied check, follow-up drafts that are due, and the weekly funnel. Never sends."""
    from .llm import make_client
    from .outreach.assistant import daily
    from .outreach.draft import OutreachWriter, claude_call
    from .search import gmail

    token = s.data_dir / "gmail_token.json"
    read_svc = drafts_svc = writer = None
    profile = None
    try:
        read_svc = gmail.service(token)
        drafts_svc = gmail.drafts_service(token) if gmail.can_draft(token) else None
    except Exception as e:  # noqa: BLE001 - follow-ups are still listed from what's known
        typer.secho(f"Outreach: Gmail not checked ({e})", fg="yellow")
    if s.anthropic_api_key and t.contacts:
        profile, master = load_profile(s.profile_path), load_master_resume(s.master_resume_path)
        writer = OutreachWriter(claude_call(make_client(s.anthropic_api_key), s.model), master, profile)
    from .outreach.targets import load_week

    return daily(t, read_svc=read_svc, drafts_svc=drafts_svc, writer=writer, profile=profile,
                 week=load_week(s.data_dir / "outreach_week.json"))


@app.command()
def outreach(
    import_linkedin: Path = typer.Option(None, "--import-linkedin", help="LinkedIn's Connections.csv (your own export)"),
    add: str = typer.Option(None, help="Add someone you know: their full name (with --company and --how)"),
    company: str = typer.Option(None, help="With --add: where they work now"),
    how: str = typer.Option(None, help="With --add: how you know them, e.g. 'ex-IBM colleague', 'UMass Amherst alum'"),
    position: str = typer.Option(None, help="With --add: their job title"),
    email: str = typer.Option(None, help="With --add: their email, if you have it"),
    url: str = typer.Option(None, help="With --add: their LinkedIn profile link, if you have it"),
    new_week: bool = typer.Option(False, "--new-week", help="Pick this week's companies again"),
    status: bool = typer.Option(False, "--status", help="Only show contacts, follow-ups and the funnel"),
    job: str = typer.Option(None, help="Find people for one applied job (its ID, or part of the company name)"),
    mark: str = typer.Option(None, help="A contact's ID (from the Contacts sheet) to update with --to"),
    to: str = typer.Option(None, help="New status: sent, replied, call, referral, no_reply"),
) -> None:
    """The weekly outreach session: conversations, follow-ups, then this week's companies (people you know first).
    Drafts only; you always click Send. LinkedIn is never automated."""
    from .outreach.network import Network

    s = load_settings()
    _setup_logging(s.logs_dir)
    network = Network(s.data_dir / "network.json")
    if import_linkedin or add:
        if import_linkedin:
            added, updated = network.import_connections(import_linkedin)
            typer.echo(f"Imported your LinkedIn connections: {added} new, {updated} updated "
                       f"({len(network.people)} people in your network).")
        if add:
            if not (company and how):
                typer.secho("--add needs --company and --how.", fg="red")
                raise typer.Exit(1)
            p = network.add(add, company, how, position=position, email=email, url=url)
            typer.echo(f"Added {p['name']} ({p['tie']}) at {p['company']}.")
        if os.getenv("APPLYPILOT_BUCKET"):
            from . import cloud

            cloud.mark_dirty_if_synced(s.data_dir)  # goes up to AWS with your next apply or outreach
        return
    _synced(lambda: _outreach_local(s, network, job, mark, to, new_week, status))


def _outreach_local(s, network, job, mark, to, new_week: bool, status_only: bool) -> None:
    from .outreach.assistant import summary_lines
    from .outreach.contacts import set_status
    from .outreach.network import Network

    t = _tracker()
    network = Network(s.data_dir / "network.json")  # read after the download from AWS
    csv_path = s.data_dir / "Connections.csv"
    net_path = s.data_dir / "network.json"
    if csv_path.exists() and (not net_path.exists() or csv_path.stat().st_mtime > net_path.stat().st_mtime):
        added, _ = network.import_connections(csv_path)
        typer.echo(f"Read your LinkedIn connections export: {added} new people.")
    if mark:
        c = t.contacts.get(mark)
        if c is None or not to:
            typer.secho("Give a contact ID from the Contacts sheet and --to <status>.", fg="red")
            raise typer.Exit(1)
        set_status(c, to)
        t.save()
        typer.echo(f"{c['name']} ({c['company']}): {c['status']}")
        return
    if status_only:
        report = _outreach_daily(s, t)
        t.save()
        _save_costs(s)
        for line in summary_lines(report):
            typer.echo(line)
        for c in sorted(t.contacts.values(), key=lambda c: c.get("created") or ""):
            typer.echo(f"  {c['id']}  {c['status']:9} {c['company'][:22]:22} {c['name'][:24]:24} {c['channel']:8} "
                       f"{c.get('email') or ''}")
        return
    from .llm import make_client
    from .outreach.session import Session

    profile, master = load_profile(s.profile_path), load_master_resume(s.master_resume_path)
    assistant = _assistant(s, t, make_client(s.anthropic_api_key), profile, master)
    if job:
        applied = [r for r in t.jobs.values() if r.get("status") in ("applied", "interview")
                   and (r["id"] == job or job.lower() in (r.get("company") or "").lower())]
        if not applied:
            typer.secho("No applied job matches that.", fg="red")
            raise typer.Exit(1)
        for r in applied[:3]:
            typer.secho(f"\n{r['company']} - {r['title']} (applied {r.get('applied_date')})", bold=True)
            assistant.run_for_job(r)
            t.save()
    else:
        _outreach_daily(s, t)  # first catch up on what you sent and who replied
        Session(assistant, network, s.data_dir / "outreach_week.json", s.output_dir / "outreach").run(new_week)
    t.save()
    _save_costs(s)


@app.command()
def apply(limit: int = typer.Option(None, help="Only open this many applications")) -> None:
    """Choose from your shortlist, then each chosen job gets its resume and letter and its form filled.
    You click Submit."""
    _apply(limit)


@app.command()
def inbox(days: int = typer.Option(30, help="How far back to look")) -> None:
    """Read employer replies in Gmail (read-only) and update each application's status and notes."""
    from googleapiclient.errors import HttpError

    from . import inbox as inbox_mod
    from .llm import make_client
    from .search import gmail

    s = load_settings()
    _setup_logging(s.logs_dir)
    t = _tracker()
    try:
        svc = gmail.service(s.data_dir / "gmail_token.json")
        r = inbox_mod.check_inbox(t, svc, inbox_mod.claude_classifier(make_client(s.anthropic_api_key), s.screen_model),
                                  s.data_dir / "inbox_seen.json", days=days)
    except gmail.GmailAuthError as e:
        typer.secho(f"Inbox not checked: {e}", fg="yellow")
        return
    except HttpError as e:
        typer.secho(f"Inbox not checked: {gmail.explain_http_error(e)}", fg="yellow")
        return
    t.save()
    _save_costs(s)
    typer.echo(f"Checked {r.checked} new hiring emails; {r.read} were about your applications.")
    for u in r.updates:
        typer.echo(f"  {u}")
    for a in r.actions:
        typer.secho(f"  TO DO: {a}", fg="cyan", bold=True)
    for e in r.errors:
        typer.secho(f"  {e}", fg="yellow")
    return r


@app.command()
def insights() -> None:
    """Which kinds of applications lead to interviews (by track, source, hiring site and score)."""
    from .insights import insights as report

    for line in report(_tracker()):
        typer.echo(line)


@app.command()
def prepare() -> str:
    """Check replies, find jobs and pick today's best: everything except the browser. Safe to schedule.
    Ends with a summary, also saved as output/<date>/summary.md. Resumes are written when you apply."""
    from .summary import build_summary, save_summary

    from .llm import CREDITS_HELP, METER, has_credits, make_client

    s = load_settings()
    if s.anthropic_api_key and not has_credits(make_client(s.anthropic_api_key), s.screen_model):
        typer.secho(f"{CREDITS_HELP}\nNot starting: without Claude, jobs can't be scored.", fg="red", bold=True)
        raise typer.Exit(1)
    typer.secho("\n== 1. inbox: replies from employers ==", bold=True)
    inbox_report = inbox(days=30)
    typer.secho("\n== outreach: sends, replies, follow-ups due ==", bold=True)
    try:
        t = _tracker()
        outreach_report = _outreach_daily(s, t)
        t.save()
    except Exception as e:  # noqa: BLE001 - outreach never stops the daily run
        typer.secho(f"Outreach skipped: {e}", fg="yellow")
        outreach_report = None
    typer.secho("\n== 2. search: new jobs from every source ==", bold=True)
    search_report = search()
    typer.secho("\n== 3. score: your funnel, full postings, top picks ==", bold=True)
    funnel_report = score()
    costs = _save_costs(s)
    # Resumes and cover letters are written at apply time, only for the jobs you choose.
    text = build_summary(_tracker(), search_report, funnel_report, None, inbox_report,
                         max_age_days=s.max_age_days, costs=costs, outreach=outreach_report)
    if METER.out_of_credits:
        text = ("> **Claude credits ran out during this run.** Some jobs weren't scored or traced and today's "
                f"shortlist may be short. {CREDITS_HELP}\n\n" + text)
    path = save_summary(text, s.output_dir)
    typer.secho("\n" + "=" * 70, bold=True)
    typer.echo(text)
    typer.secho(f"\n(Saved to {path})", fg="cyan")
    return text


@app.command()
def run() -> None:
    """Full daily run: prepare, then choose and apply (resumes are written for the jobs you choose)."""
    prepare()
    typer.secho("\n== apply ==", bold=True)
    _apply(None)


LAUNCH_LABEL = "com.jobagent.prepare"


@app.command()
def schedule(
    at: str = typer.Option("07:30", help="Time of day, HH:MM (24-hour)"),
    off: bool = typer.Option(False, "--off", help="Remove the daily schedule"),
) -> None:
    """Run 'prepare' every day at a set time (macOS launchd). Applying stays manual: run 'apply' when ready."""
    import os
    import plistlib
    import shutil
    import subprocess

    s = load_settings()
    plist = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_LABEL}.plist"
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", domain, str(plist)], capture_output=True)
    if off:
        plist.unlink(missing_ok=True)
        typer.echo("Daily schedule removed.")
        return
    hour, minute = (int(x) for x in at.split(":"))
    uv = shutil.which("uv")
    if not uv:
        typer.secho("Can't find 'uv' on PATH.", fg="red")
        raise typer.Exit(1)
    s.logs_dir.mkdir(parents=True, exist_ok=True)
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps({
        "Label": LAUNCH_LABEL,
        "ProgramArguments": [uv, "run", "--project", str(s.root), "python", "-m", "jobagent", "prepare"],
        "WorkingDirectory": str(s.root),
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "StandardOutPath": str(s.logs_dir / "daily.log"),
        "StandardErrorPath": str(s.logs_dir / "daily.log"),
    }))
    subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)
    typer.echo(f"Scheduled: search, score and tailor every day at {hour:02d}:{minute:02d}. "
               f"Output: {s.logs_dir / 'daily.log'}. Then run: python -m jobagent apply")


@app.command("eval-label")
def eval_label(n: int = typer.Option(40, help="How many jobs to label this time")) -> None:
    """Build your answer key: say whether you'd apply to real jobs (about 15 minutes for 40)."""
    from .evals import label_jobs

    s = load_settings()
    done = label_jobs(_tracker(), s.data_dir / "eval" / "jobs.jsonl", n, input, typer.echo)
    typer.echo(f"\nSaved {done} labels to {s.data_dir / 'eval' / 'jobs.jsonl'}. Run: python -m jobagent eval")


@app.command("eval")
def eval_cmd(no_screen: bool = typer.Option(False, "--no-screen", help="Test Sonnet alone, without the Haiku screen")) -> None:
    """Run the funnel on your labelled jobs and report what it gets wrong. Doesn't change the tracker."""
    from .evals import load_labels, run_eval
    from .llm import METER, make_client
    from .score.funnel import SCREEN_NOTE, claude_assessor

    s = load_settings()
    labels = load_labels(s.data_dir / "eval" / "jobs.jsonl")
    if not labels:
        typer.echo("No labels yet. Run: python -m jobagent eval-label")
        raise typer.Exit(1)
    client = make_client(s.anthropic_api_key)
    resume = load_master_resume(s.master_resume_path)
    assess = claude_assessor(client, s.model, resume)
    screen = None
    if not no_screen:
        from .llm import parse
        from .score.funnel import SYSTEM, Assessment, candidate_brief, posting

        system = SYSTEM.format(candidate=candidate_brief(resume)) + SCREEN_NOTE

        def screen(job, desc):
            return parse(client, model=s.screen_model, schema=Assessment, system=system, content=posting(job, desc),
                         max_tokens=4000, effort="low", cache_system=True, step="eval")

    report = run_eval(_tracker(), labels, assess, screen)
    cost = sum(METER.dollars.values())
    _save_costs(s)
    typer.echo(f"Eval on {report.yes + report.no} labelled jobs "
               f"({'Sonnet only' if no_screen else 'Haiku screen + Sonnet'}), cost ${cost:.2f}:")
    for line in report.lines():
        typer.echo(line)


# ---- AWS ------------------------------------------------------------------------------------------------------
def _store():
    from . import cloud

    bucket = cloud.bucket_name()
    if not bucket:
        typer.secho(f"Set {cloud.BUCKET_ENV} in .env first (the bucket name Terraform printed).", fg="red")
        raise typer.Exit(1)
    return cloud.Store(bucket)


@app.command("cloud-secrets")
def cloud_secrets() -> None:
    """Store your Anthropic key and Gmail sign-in in AWS Parameter Store (encrypted). Re-run after gmail-login."""
    from . import cloud

    s = load_settings()
    values = {}
    if s.anthropic_api_key:
        values[cloud.PARAM_ANTHROPIC] = s.anthropic_api_key
    token = s.data_dir / "gmail_token.json"
    if token.exists():
        values[cloud.PARAM_GMAIL] = token.read_text()
    for name in cloud.put_secrets(values):
        typer.echo(f"  stored {name} (encrypted)")


@app.command("cloud-push")
def cloud_push() -> None:
    """Upload data/ to AWS (normally automatic: apply does it when it finishes)."""
    from . import cloud

    s = load_settings()
    store = _store()
    store.lock(cloud.owner_name())
    try:
        typer.echo(f"Uploaded, version {store.push(s.data_dir)}")
    finally:
        store.unlock()


@app.command("cloud-pull")
def cloud_pull() -> None:
    """Download the latest data from AWS (normally automatic: apply does it when it starts)."""
    s = load_settings()
    _sync_down(_store(), s.data_dir)
    typer.echo("Up to date with AWS.")


@app.command("cloud-prepare", hidden=True)
def cloud_prepare(backup: bool = typer.Option(False, help="The 9:30 backup run: only if today's run didn't finish")) -> None:
    """The daily run inside AWS: lock, download, prepare, upload, email, unlock."""
    import signal
    import traceback
    from datetime import date

    from . import cloud
    from .llm import CREDITS_HELP, has_credits, make_client

    s = load_settings()
    store = _store()
    today = date.today().isoformat()  # the container's TZ is your time zone
    done_key = f"runs/{today}/done"
    email = os.getenv("SUMMARY_EMAIL")
    version = os.getenv("APP_VERSION", "dev")
    if backup and store.exists(done_key):
        typer.echo("Today's run already finished; nothing to do.")
        return
    if not has_credits(make_client(s.anthropic_api_key), s.screen_model):
        if email:
            cloud.send_email(email, f"ApplyPilot {today}: not run, Claude credits are out", CREDITS_HELP)
        raise typer.Exit(1)

    held = {"locked": False, "pulled": False}

    def stop(signum, frame):  # Spot or a manual stop: save and leave within the stop timeout (see emergency_stop)
        typer.echo("AWS is stopping this run: uploading what's saved and releasing the lock.")
        cloud.emergency_stop(store, s.data_dir, held["pulled"], held["locked"])

    signal.signal(signal.SIGTERM, stop)
    cloud.wait_for_lock(store, cloud.owner_name(), minutes=90, echo=typer.echo)
    held["locked"] = True
    if backup and store.exists(done_key):  # today's run finished while the backup waited for the lock
        store.unlock()
        typer.echo("Today's run finished while the backup was waiting; nothing to do.")
        return
    outcome, text, pulled = "failed", "", False
    try:
        if store.pull(s.data_dir) is None:
            raise RuntimeError("No data in S3 yet: run `python -m jobagent cloud-push` on your Mac first.")
        pulled = held["pulled"] = True
        if os.getenv("GMAIL_TOKEN"):
            (s.data_dir / "gmail_token.json").write_text(os.environ["GMAIL_TOKEN"])
        text = prepare()
        store.put_text(f"summaries/{today}.md", text)
        store.put_text(done_key, version)
        outcome = "ok"
    except BaseException:
        text = traceback.format_exc()[-3000:]
        raise
    finally:
        try:
            if pulled:  # never upload a container that didn't start from your real data
                store.push(s.data_dir)
        finally:
            store.unlock()
        if email:  # (an interrupted run never gets here: emergency_stop exits, and the backup run finishes the day)
            subject = f"ApplyPilot {today}: " + ("your daily picks" if outcome == "ok" else "the daily run failed")
            cloud.send_email(email, subject, f"(ApplyPilot version {version}, run in AWS)\n\n{text}")



# ---- the daily lesson ------------------------------------------------------------------------------------------------


def _lesson_parts(s, master_text: str | None = None):
    """(LessonWriter, render function, curriculum) built from your master resume."""
    import yaml

    from .learn.lesson import LessonWriter, claude_call, day_plan, dsa_for, load_curriculum
    from .learn.render import render_pdf
    from .llm import make_client
    from .profile import MasterResume
    from .tailor.writer import record_text

    master = MasterResume.model_validate(yaml.safe_load(master_text)) if master_text \
        else load_master_resume(s.master_resume_path)
    from .learn.quality import claude_reviewer

    curriculum = load_curriculum()
    client = make_client(s.anthropic_api_key)
    # Sonnet and Haiku write the parts (PART_MODELS); Sonnet reviews (Opus is kept for mock interviews).
    writer = LessonWriter(claude_call(client), record_text(master), curriculum,
                          reviewer=claude_reviewer(client, s.model), run_code=True)
    total = len(curriculum["days"])

    def render(lesson, day: int) -> bytes:
        return render_pdf(lesson, day, total, day_plan(curriculum, day), date.today().strftime("%A %d %B %Y"),
                          s.templates_dir, dsa_for(curriculum, day))

    return writer, render, curriculum


@app.command("cloud-lesson", hidden=True)
def cloud_lesson(submit: bool = typer.Option(False, "--submit", help="The 1:00 a.m. step: send to the half-price batch")) -> None:
    """The lesson tasks in AWS: at 1:00 send today's lesson to the batch; at 6:30 collect, check, review, email."""
    import traceback

    from . import cloud
    from .learn import daily, overnight
    from .llm import CREDITS_HELP, has_credits, make_client

    s = load_settings()
    store = _store()
    email = os.getenv("SUMMARY_EMAIL")
    today = date.today()
    if not has_credits(make_client(s.anthropic_api_key), s.screen_model):
        if email:
            cloud.send_email(email, f"ApplyPilot lesson {today}: not written, Claude credits are out", CREDITS_HELP)
        raise typer.Exit(1)
    try:
        writer, render, curriculum = _lesson_parts(s, (store.read_member("master_resume.yaml") or b"").decode() or None)
        course = curriculum.get("course", "ai-engineer-100")
        client = make_client(s.anthropic_api_key)
        if submit:
            typer.echo(daily.submit_overnight(
                store, writer, lambda w, day, fb, t, st, prefix: overnight.submit(client, w, day, fb, t, st, prefix),
                today, len(curriculum["days"]), course, inbox=_reply_reader(s, curriculum)))
            return
        home = daily.folder(course)
        typer.echo(daily.run(store, writer, render, email, today, len(curriculum["days"]), course=course,
                             inbox=_reply_reader(s, curriculum),
                             collect=lambda day: overnight.collect(client, store, home, day, today)))
        _save_costs(s)
    except Exception:
        if email and not submit:  # a failed 1:00 submit is fine: 6:30 writes the lesson directly
            cloud.send_email(email, f"ApplyPilot lesson {today}: it failed (tomorrow retries the same day)",
                             traceback.format_exc()[-3000:])
        raise


def _reply_reader(s, curriculum):
    """Reads your replies to lesson emails (Gmail, read-only) into the course feedback."""
    import tempfile

    from .learn.lesson import neetcode_order
    from .learn.replies import claude_parser, read_replies
    from .llm import make_client
    from .search import gmail

    token = os.getenv("GMAIL_TOKEN")
    if not token and not (s.data_dir / "gmail_token.json").exists():
        return None
    problems = [p for _, p in neetcode_order(curriculum)]

    def inbox(feedback) -> None:
        if token:
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                f.write(token)
            path = Path(f.name)
        else:
            path = s.data_dir / "gmail_token.json"
        noted = read_replies(feedback, gmail.service(path), claude_parser(make_client(s.anthropic_api_key),
                                                                           s.screen_model), problems)
        typer.echo("From your replies: " + ("; ".join(noted) if noted else "nothing new"))

    return inbox


def _learning_store(s):
    """Where the course keeps progress and feedback: your S3 bucket, or data/ without AWS."""
    from . import cloud
    from .learn.feedback import LocalStore

    return _store() if cloud.bucket_name() else LocalStore(s.data_dir)


@app.command()
def learn(
    preview: int = typer.Option(None, help="Write day N's lesson here and open it (about $0.35; progress unchanged)"),
    pause: bool = typer.Option(False, help="Stop the morning emails until --resume"),
    resume: bool = typer.Option(False, help="Start the morning emails again"),
    restart: bool = typer.Option(False, help="Start the course again from day 1 tomorrow"),
    stuck: str = typer.Option(None, help="A NeetCode problem you got stuck on: it comes back after 3, 10 and 30 days"),
    solved: str = typer.Option(None, help="A NeetCode problem you solved on your own"),
    score: str = typer.Option(None, help="Your tricky-questions score for the latest lesson, e.g. 4/6"),
    weak: str = typer.Option(None, help="A topic you feel weak on, e.g. 'decorators' or 'sharding'"),
) -> None:
    """Your daily lesson: progress, what you got stuck on, quiz scores, a local preview, pause or restart."""
    import json
    import subprocess

    from .learn.daily import folder, keys
    from .learn.feedback import Feedback, match_problem
    from .learn.lesson import load_curriculum, neetcode_order

    s = load_settings()
    curriculum = load_curriculum()
    course = curriculum.get("course", "ai-engineer-100")
    progress_key, _ = keys(course)
    prefix = folder(course)
    _setup_logging(s.logs_dir)
    if preview:
        writer, render, curriculum = _lesson_parts(s)
        typer.echo(f"Writing day {preview} (a few minutes: written, run, reviewed)...")
        lesson = writer.write(preview)
        path = s.output_dir / "lessons" / f"day-{preview:03d}.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(render(lesson, preview))
        _save_costs(s)
        typer.echo(f"Saved {path}")
        subprocess.run(["open", str(path)])
        return
    store = _learning_store(s)
    progress = json.loads(store.get_bytes(progress_key) or b"{}")
    sent = progress.get("sent") or {}
    today = date.today()
    if stuck or solved or score or weak:
        fb = Feedback.load(store, prefix)
        names = [p for _, p in neetcode_order(curriculum)]
        for raw, record in ((stuck, fb.stuck), (solved, fb.solved)):
            if raw:
                name = match_problem(raw, names)
                if name is None:
                    typer.secho(f"'{raw}' isn't a NeetCode 150 problem I know; check the spelling.", fg="yellow")
                    raise typer.Exit(1)
                record(name, today)
                typer.echo(f"Noted: {name} ({'stuck: back in 3, 10 and 30 days' if record == fb.stuck else 'solved'}).")
        if score:
            try:
                got, out_of = (int(x) for x in score.split("/"))
            except ValueError:
                typer.secho("Give the score like 4/6.", fg="red")
                raise typer.Exit(1)
            day = max(map(int, sent)) if sent else 1
            fb.score(day, got, out_of, today)
            typer.echo(f"Noted: day {day}, {got}/{out_of}" + (". Its cards will come back more often." if got / max(1, out_of) < 0.6 else "."))
        if weak:
            fb.add_weak(weak, today)
            typer.echo(f"Noted: '{weak}' will get a short re-teach in the next lessons.")
        fb.save(store, prefix)
        return
    if pause or resume or restart:
        if restart:
            progress = {}
        progress["paused"] = bool(pause)
        store.put_bytes(progress_key, json.dumps(progress, indent=1).encode(), "application/json")
        sent = progress.get("sent") or {}
    total = len(curriculum["days"])
    state = "paused" if progress.get("paused") else "on"
    typer.echo(f"Morning lessons ({course}): {state}. Sent {len(sent)} of {total}"
               + (f"; last: day {max(map(int, sent))} on {sent[str(max(map(int, sent)))]}" if sent else "") + ".")
    fb = Feedback.load(store, prefix)
    stuck_now = [p for p, log in fb.dsa.items() if log.get("stuck")]
    if stuck_now or fb.mocks:
        typer.echo(f"Stuck problems in rotation: {len(stuck_now)}; mock interviews done: {len(fb.mocks)}.")


def _pick(title: str, options, ask=input) -> int | None:
    """Show a numbered menu; returns the 0-based choice, or None for Enter."""
    typer.echo(f"\n{title}")
    for i, label in enumerate(options, 1):
        typer.echo(f"  {i}. {label}")
    while True:
        answer = ask("Type a number (Enter to finish): ").strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer) - 1


@app.command()
def study() -> None:
    """One menu for the course: it knows today's lesson and suggests what to do first."""
    import json

    from .learn import study as st
    from .learn.daily import folder, keys
    from .learn.feedback import Feedback
    from .learn.lesson import day_plan, load_curriculum, neetcode_order
    from .learn.replies import apply_text, claude_parser
    from .learn.stories import load_bank
    from .llm import make_client

    s = load_settings()
    _setup_logging(s.logs_dir)
    curriculum = load_curriculum()
    total = len(curriculum["days"])
    progress_key, _ = keys(curriculum.get("course", "ai-engineer-100"))
    prefix = folder(curriculum.get("course", "ai-engineer-100"))
    store = _learning_store(s)
    today = date.today()
    while True:
        progress = json.loads(store.get_bytes(progress_key) or b"{}")
        fb = Feedback.load(store, prefix)
        bank = load_bank(s.data_dir / "story_bank.json")
        day = st.course_day(progress, today, total)
        plan = day_plan(curriculum, day)
        principle = st.week_principle(curriculum, day)
        finished = len(progress.get("sent") or {}) >= total
        tip = st.suggest(plan, today, len(fb.mocks), principle, bool(bank.get(principle or "", [])), finished)
        typer.secho(f"\nDay {day} of {total} · {today.strftime('%A')} · {plan['title']}", bold=True)
        actions = st.menu(tip, finished)
        choice = _pick("What would you like to do?", [("★ " if i == 0 else "") + a.label for i, a in enumerate(actions)])
        if choice is None:
            return
        act = actions[choice]
        if act.action == "tell":
            typer.echo("Type it all in one go, in your own words: what you understood, what you didn't, problems you "
                       "solved or got stuck on, your score on the tricky questions, what you want more of, and any "
                       "questions. Then press Enter.")
            text = input("> ").strip()
            if text:
                noted = apply_text(fb, text, day, claude_parser(make_client(s.anthropic_api_key), s.screen_model),
                                   [p for _, p in neetcode_order(curriculum)], today)
                fb.save(store, prefix)
                _save_costs(s)
                typer.echo("Got it. For your next lessons:" + "".join(f"\n  • {n}" for n in noted) if noted
                           else "Nothing to note there.")
        elif act.action == "mock":
            if act.kind:
                mock(act.kind)
            else:
                kinds = ["coding", "behavioral", "design", "ai"]
                k = _pick("Which kind?", [st.MOCK_LABELS[x] for x in kinds])
                if k is not None:
                    mock(kinds[k])
        elif act.action == "story":
            stories()
        else:
            for line in st.progress_lines(day, total, plan, fb, bank):
                typer.echo(f"  {line}")


@app.command()
def mock(kind: str = typer.Option("coding", help="coding, behavioral, design or ai")) -> None:
    """A mock interview in the terminal: Claude interviews you, follows up, then scores you."""
    from .learn import mock as m
    from .learn.daily import folder
    from .learn.feedback import Feedback
    from .learn.lesson import load_curriculum, neetcode_order
    from .learn.stories import load_bank
    from .llm import make_client
    from .tailor.writer import record_text

    if kind not in m.KINDS:
        typer.secho(f"--kind must be one of {', '.join(m.KINDS)}", fg="red")
        raise typer.Exit(1)
    s = load_settings()
    _setup_logging(s.logs_dir)
    curriculum = load_curriculum()
    client = make_client(s.anthropic_api_key)
    bank = load_bank(s.data_dir / "story_bank.json")
    lps = curriculum.get("leadership_principles") or ["Ownership"]
    principle = min(lps, key=lambda p: len(bank.get(p, [])))  # practise where your bank is thinnest
    result = m.run_mock(kind, m.claude_chat(client, s.review_model), m.claude_grade(client, s.review_model),
                        record=record_text(load_master_resume(s.master_resume_path)),
                        role="Applied AI / Forward Deployed Engineer", ask=input, echo=typer.echo,
                        avoid=[p for _, p in neetcode_order(curriculum)], principle=principle,
                        stories=m.stories_text(bank))
    m.show(result, typer.echo)
    path = m.save(result, s.output_dir / "mocks", date.today())
    store = _learning_store(s)
    prefix = folder(curriculum.get("course", "ai-engineer-100"))
    fb = Feedback.load(store, prefix)
    fb.add_mock(kind, result.card.signal, result.card.summary, result.card.weak_topics, date.today())
    fb.save(store, prefix)
    _save_costs(s)
    typer.echo(f"Saved {path}. Weak topics go into your next lessons: {', '.join(result.card.weak_topics) or 'none'}.")


@app.command()
def stories() -> None:
    """Your STAR story bank: write a story for a Leadership Principle and get it critiqued."""
    from .learn.lesson import load_curriculum
    from .learn.stories import claude_review, run_stories
    from .llm import make_client

    s = load_settings()
    _setup_logging(s.logs_dir)
    client = make_client(s.anthropic_api_key)
    principles = [p.strip() for x in load_curriculum().get("leadership_principles") or [] for p in x.split(";")]
    run_stories(s.data_dir / "story_bank.json", principles, claude_review(client, s.review_model), input, typer.echo,
                date.today())
    _save_costs(s)
    if os.getenv("APPLYPILOT_BUCKET"):
        from . import cloud

        cloud.mark_dirty_if_synced(s.data_dir)  # goes up to AWS with your next apply or outreach