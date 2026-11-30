"""Outreach v2: your network, weekly target companies, the session, conversations, and still nothing sent."""

import json
from datetime import date

from jobagent.outreach.assistant import Assistant, daily, summary_lines
from jobagent.outreach.contacts import funnel_advice, new_contact, record_sent, segment_line, set_status
from jobagent.outreach.draft import Brief, OutreachDraft, check
from jobagent.outreach.network import Network, parse_connections, role_from_position
from jobagent.outreach.session import Session
from jobagent.outreach.targets import messages_this_week, pick_targets, this_week, week_line
from jobagent.tracker import Tracker

from test_outreach import HM_BODY, MASTER, PEER_BODY, PROFILE, FakeGmail, writer

MONDAY = date(2026, 11, 30)
WARM_BODY = ("Hi Riya, it's been a while since we worked together at IBM. I'm still an application developer there "
             "and I start an MS in Computer Science at UMass Amherst in February. I'm looking at the Backend Engineer "
             "role on Acme's payments team and would love 15 minutes to hear what the team is like and how you "
             "found the move. Would that work in the next couple of weeks?")
REPLY = "Thanks so much for getting back to me, Sam. I'm free Tuesday 2-4pm ET or Thursday after 11am ET; whichever suits you."
THANKS = ("Thanks again for the call today, Sam. Your point about owning one service end to end was really useful, "
          "and I'm going to look at how my LLM agent could do the same. I appreciate your time.")
REFERRAL = ("Thanks again for the chat on Tuesday; your point about owning one service end to end helped. I've applied "
            "to the Backend Engineer role. If you're comfortable, would you be willing to refer me? Here's a 3-line "
            "blurb you can paste into the form. Completely fine if not.\n\nAlex Rivera is an application developer "
            "at IBM who resolved 100+ production incidents with 100% SLA compliance. He built an LLM agent on AWS "
            "with Docker. He starts an MS in Computer Science at UMass Amherst.")

CSV = """Notes:
"When exporting your connection data, you may notice that some of the email addresses are missing."

First Name,Last Name,URL,Email Address,Company,Position,Connected On
Riya,Shah,https://www.linkedin.com/in/riyashah,riya@example.com,Acme Inc.,Engineering Manager,12 Mar 2025
Tom,Lee,https://www.linkedin.com/in/tomlee,,Beta,Technical Recruiter,01 Jan 2024
No,Company,https://www.linkedin.com/in/x,,,,01 Jan 2024
"""


def _tracker(tmp_path):
    t = Tracker(tmp_path / "t.xlsx", tmp_path / "data" / "jobs")
    rows = [("Acme", "Backend Engineer", "shortlisted", 80, "full_time"),
            ("Beta", "Data Engineer Intern", "applied", 70, "intern_pt"),
            ("Gamma", "ML Engineer", "applied", 90, "full_time"),
            ("Delta", "SWE", "shortlisted", 85, "full_time"),
            ("Old Co", "SWE", "applied", 95, "full_time"),
            ("Gone", "SWE", "rejected", 99, "full_time"),
            ("LinkedIn Job Wrapping", "SWE", "applied", 99, "full_time")]
    for company, title, status, score, kind in rows:
        t.add_job({"company": company, "title": title, "url": f"https://x.io/{company}", "source": "ashby",
                   "kind": kind, "description": "Payments team. Python, SQL."})
        jid = next(j for j, r in t.jobs.items() if r["company"] == company)
        t.update(jid, status=status, score=score, kind=kind,
                 applied_date="2026-10-01" if company == "Old Co" else "2026-11-25")
    return t


def _network(tmp_path):
    n = Network(tmp_path / "data" / "network.json")
    (tmp_path / "Connections.csv").write_text(CSV)
    n.import_connections(tmp_path / "Connections.csv")
    return n


def _id(t, company):
    return next(j for j, r in t.jobs.items() if r["company"] == company)


# ---- your network ------------------------------------------------------------------------------------------------


def test_linkedin_export_is_read_from_the_file_you_saved(tmp_path):
    people = parse_connections(CSV)
    assert [p["name"] for p in people] == ["Riya Shah", "Tom Lee"]  # no company = no use
    assert people[0]["email"] == "riya@example.com" and people[0]["tie"] == "LinkedIn connection"
    n = _network(tmp_path)
    assert [p["name"] for p in n.at("Acme")] == ["Riya Shah"]          # "Acme Inc." is Acme
    assert n.at("Acmeworks") == [] and n.at("") == []
    again = n.import_connections(tmp_path / "Connections.csv")
    assert again == (0, 2)                                            # re-import updates, doesn't duplicate


def test_people_you_add_keep_how_you_know_them(tmp_path):
    n = _network(tmp_path)
    n.add("Riya Shah", "Acme", "ex-IBM colleague")
    n.import_connections(tmp_path / "Connections.csv")
    (riya,) = n.at("Acme")
    assert riya["tie"] == "ex-IBM colleague" and riya["position"] == "Engineering Manager"
    assert json.loads((tmp_path / "data" / "network.json").read_text())


def test_role_from_position():
    assert role_from_position("Engineering Manager") == "hiring_manager"
    assert role_from_position("Senior Technical Recruiter") == "recruiter"
    assert role_from_position("University Relations Partner") == "recruiter"
    assert role_from_position("Software Engineer II") == "engineer"


# ---- this week's companies ----------------------------------------------------------------------------------------


def test_targets_rank_people_you_know_and_internships_and_plan_each(tmp_path):
    t, n = _tracker(tmp_path), _network(tmp_path)
    targets = pick_targets(t, n, MONDAY)
    plans = {x["company"]: x["plan"] for x in targets}
    assert plans == {"Acme": "warm", "Beta": "warm", "Gamma": "cold", "Delta": "apply_first"}
    assert "Old Co" not in plans and "Gone" not in plans              # old applications and rejections drop out
    assert "LinkedIn Job Wrapping" not in plans                       # a job board, not an employer
    assert [x["company"] for x in targets] == ["Acme", "Beta", "Gamma", "Delta"]  # 100, 70+20+5, 90, 85


def test_companies_already_in_conversation_are_left_out(tmp_path):
    t, n = _tracker(tmp_path), _network(tmp_path)
    for name in ("A B", "C D"):
        t.add_contact(new_contact(t.jobs[_id(t, "Gamma")], name, "engineer", "email"))
    assert "Gamma" not in {x["company"] for x in pick_targets(t, n, MONDAY)}


def test_the_week_plan_is_made_once_a_week(tmp_path):
    t, n = _tracker(tmp_path), _network(tmp_path)
    path = tmp_path / "data" / "outreach_week.json"
    w1 = this_week(t, n, path, MONDAY)
    t.update(_id(t, "Delta"), status="skipped")
    assert this_week(t, n, path, date(2026, 12, 3)) == w1             # same week: same list
    assert "Delta" not in {x["company"] for x in this_week(t, n, path, date(2026, 12, 7))["targets"]}
    assert week_line(w1, [], MONDAY).startswith("This week's outreach list: 4 companies (2 where you know someone)")


# ---- the session ------------------------------------------------------------------------------------------------


def _answers(*replies):
    queue = list(replies)
    return lambda prompt: queue.pop(0)


def _session(tmp_path, answers, *drafts, gmail=None, briefs=None):
    t, n = _tracker(tmp_path), _network(tmp_path)
    w = writer(*drafts)
    w.brief_call = (lambda system, content: briefs) if briefs else None
    opened, clip, out, files = [], [], [], []
    a = Assistant(t, w, lambda job, desc: None, PROFILE, MASTER, drafts=(lambda: gmail) if gmail else None,
                  ask=_answers(*answers), echo=out.append, open_url=opened.append, copy=clip.append, today=MONDAY)
    s = Session(a, n, tmp_path / "data" / "outreach_week.json", tmp_path / "out", open_file=files.append, today=MONDAY)
    return s, t, w, opened, clip, out, files


def test_warm_linkedin_message_to_someone_you_know_before_applying(tmp_path):
    s, t, w, opened, clip, out, _ = _session(
        tmp_path, ["1", "l", "y", "q"], OutreachDraft(body=WARM_BODY))   # Acme: Riya, LinkedIn, sent it, quit
    s.run()
    (c,) = t.contacts.values()
    assert c["company"] == "Acme" and c["warm"] and c["tie"] == "LinkedIn connection"
    assert c["role"] == "hiring_manager" and c["status"] == "sent"
    assert opened == ["https://www.linkedin.com/in/riyashah"]            # her profile, in your own Chrome
    assert clip == [WARM_BODY] and w.seen[0]["task"].startswith("Write the WARM NOTE")
    assert w.seen[0]["person"]["tie"] == "LinkedIn connection"
    assert any("haven't applied here yet" in line for line in out)


def test_warm_email_goes_to_gmail_drafts_with_a_subject(tmp_path):
    g = FakeGmail()
    s, t, w, *_ = _session(tmp_path, ["1", "e", "q"],
                           OutreachDraft(subject="Hello from an old IBM colleague", body=WARM_BODY), gmail=g)
    s.run()
    (c,) = t.contacts.values()
    assert c["email"] == "riya@example.com" and c["status"] == "drafted" and g.calls == ["drafts.create"]


def test_cold_company_finds_someone_on_the_team(tmp_path):
    from jobagent.outreach.find import People, Person

    s, t, w, *_ = _session(tmp_path, ["n", "n", "c", "1", "", "l", "n", "q"],
                           OutreachDraft(body=PEER_BODY, connect_note="Hi Kim, IBM app dev and incoming UMass MS student. I'd love to connect."))
    s.a.finder = lambda job, desc: People(team=None, email_domain=None, people=[
        Person(name="Kim Ro", title="SWE", role="engineer", evidence="Blog post.", source_url="https://gamma.io/b")])
    s.run()
    (c,) = t.contacts.values()
    assert c["company"] == "Gamma" and not c["warm"] and c["channel"] == "linkedin"


def test_apply_first_companies_get_no_cold_outreach(tmp_path):
    s, t, *_ , out, _ = _session(tmp_path, ["n", "n", "n", "n"])
    s.run()
    assert t.contacts == {} and any("apply with `apply`" in line for line in out)


def test_weekly_limit_of_15_new_people(tmp_path):
    s, t, w, opened, clip, out, _ = _session(tmp_path, [])
    for i in range(15):
        t.add_contact(new_contact(t.jobs[_id(t, "Old Co")], f"P {i}", "engineer", "email", today=MONDAY))
    s.run()
    assert messages_this_week(list(t.contacts.values()), MONDAY) == 15
    assert any("That's 15 new people this week" in line for line in out)


def test_skipped_companies_stay_skipped_this_week(tmp_path):
    s, t, *_ = _session(tmp_path, ["s", "q"])
    s.run()
    week = json.loads((tmp_path / "data" / "outreach_week.json").read_text())
    assert week["skipped"] == ["Acme"]


# ---- conversations -------------------------------------------------------------------------------------------


def _replied(t, channel="email"):
    c = t.add_contact(new_contact(t.jobs[_id(t, "Gamma")], "Sam Diaz", "hiring_manager", channel,
                                  title="Engineering Manager", today=date(2026, 11, 20)))
    c.update(email="sam@gamma.io", subject="IBM developer -> ML Engineer", thread_id="t1", first_message_id="<m1>")
    record_sent(c, "2026-11-20", "s1")
    set_status(c, "replied", date(2026, 11, 28))
    return c


def test_reply_with_your_times_is_a_draft_in_the_same_thread(tmp_path):
    g = FakeGmail()
    s, t, w, *_ = _session(tmp_path, ["r", "Tue 2-4pm ET, Thu after 11am ET", "n", "q"],
                           OutreachDraft(body=REPLY), gmail=g)
    _replied(t)
    s.run()
    msg = g.drafts_made[0]["message"]
    assert g.calls == ["drafts.create"] and msg["threadId"] == "t1"
    assert w.seen[0]["your_notes"] == "Tue 2-4pm ET, Thu after 11am ET"   # numbers you typed are allowed


def test_call_happened_drafts_a_thank_you_and_moves_on(tmp_path):
    g = FakeGmail()
    s, t, w, *_ = _session(tmp_path, ["c", "owning one service end to end", "q"], OutreachDraft(body=THANKS), gmail=g)
    c = _replied(t)
    s.run()
    assert c["status"] == "call" and c["call_date"] == MONDAY.isoformat() and "owning one service" in c["notes"]
    assert w.seen[0]["task"].startswith("Write the THANK-YOU")


def test_referral_ask_only_after_a_call_and_then_marked(tmp_path):
    g = FakeGmail()
    s, t, w, *_ = _session(tmp_path, ["a", "Backend Engineer, R-123", "d", "q"],
                           OutreachDraft(body=REFERRAL), gmail=g)
    c = _replied(t)
    set_status(c, "call", date(2026, 11, 29))
    s.run()
    assert c["referral_asked"] == MONDAY.isoformat() and c["status"] == "referral"
    assert "role: Backend Engineer, R-123" in w.seen[0]["your_notes"]


def test_call_brief_is_saved_and_a_made_up_pitch_is_dropped(tmp_path):
    b = Brief(background="Leads the ML platform team.", talking_points=["Their feature store post"],
              questions=["What does a new hire own first?", "How do you measure model quality?", "What's next?"],
              pitch="I have 5 years of Kafka experience.", ask="Ask what would make a candidate stand out.")
    s, t, w, opened, clip, out, files = _session(tmp_path, ["b", "n", "q"], briefs=b)
    _replied(t)
    s.run()
    (path,) = files
    text = path.read_text()
    assert "## Questions to ask" in text and "What does a new hire own first?" in text
    assert "Kafka" not in text and "dropped" in text


def test_linkedin_reply_goes_to_clipboard_and_opens_their_profile(tmp_path):
    s, t, w, opened, clip, *_ = _session(tmp_path, ["r", "Tue 2-4pm ET, Thu after 11am ET", "n", "q"],
                                                OutreachDraft(body=REPLY))
    c = _replied(t, channel="linkedin")
    c["linkedin_url"] = "https://www.linkedin.com/in/samdiaz"
    s.run()
    assert clip == [REPLY] and opened == ["https://www.linkedin.com/in/samdiaz"]


# ---- drafts, learning and the summary -----------------------------------------------------------------------------


def test_a_tie_allows_fellow_and_warm_email_needs_a_subject(tmp_path):
    w = writer(OutreachDraft(body="x"))
    c = new_contact({"id": "j", "company": "Acme", "title": "SWE"}, "Riya Shah", "engineer", "email",
                    tie="ex-IBM colleague")
    d = OutreachDraft(body="Hi Riya, fellow IBMer here. " + WARM_BODY[60:])
    problems = check(d, "warm", w.record_nums | {"15", "2"}, w.allowed_tech, c)
    assert problems == ["an email needs a subject"]


def test_segments_and_advice_favour_what_gets_replies():
    contacts = []
    for i in range(12):
        c = new_contact({"id": "j", "company": "A", "title": "T"}, f"Cold {i}", "engineer", "email")
        record_sent(c, "2026-11-01")
        contacts.append(c)
    for i in range(4):
        c = new_contact({"id": "j", "company": "A", "title": "T"}, f"Warm {i}", "engineer", "linkedin", tie="UMass")
        record_sent(c, "2026-11-01")
        if i < 2:
            set_status(c, "replied", date(2026, 11, 3))
        contacts.append(c)
    line = segment_line(contacts)
    assert "people you know 2/4 (50%)" in line and "strangers 0/12 (0%)" in line
    assert funnel_advice(contacts).startswith("People you know reply 50% of the time, strangers 0%")


def test_summary_shows_the_week_and_reply_rates(tmp_path):
    t, n = _tracker(tmp_path), _network(tmp_path)
    week = this_week(t, n, tmp_path / "w.json", MONDAY)
    lines = summary_lines(daily(t, today=MONDAY, week=week))
    assert any(line.startswith("- This week's outreach list: 4 companies") for line in lines)


def test_job_card_shows_people_you_know(tmp_path, monkeypatch):
    from jobagent import cli
    from jobagent.apply.runner import choose_jobs

    n = _network(tmp_path)
    monkeypatch.setattr(cli, "load_settings", lambda: None)

    class S:
        data_dir = tmp_path / "data"

    note = cli._card_note(S())
    t = _tracker(tmp_path)
    out = []
    monkeypatch.setattr("jobagent.apply.runner.job_card", lambda tracker, job: [job["company"]])
    choose_jobs(t, [t.jobs[_id(t, "Acme")], t.jobs[_id(t, "Delta")]], _answers("n", "n"), out.append,
                lambda u: None, note)
    assert any("you know 1 person here: Riya Shah (LinkedIn connection)" in line for line in out)
    assert sum("you know" in line for line in out) == 1


def test_network_and_week_plan_survive_a_download_from_aws():
    from jobagent import cloud

    assert {"network.json", "Connections.csv", "outreach_week.json"} <= set(cloud.YOUR_FILES)
