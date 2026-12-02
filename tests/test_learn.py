"""The 100-day course: curriculum, NeetCode schedule, lesson checks, spaced review, the PDF and the morning run."""

import io
import json
import tarfile
from datetime import date
from pathlib import Path

import pytest
from pypdf import PdfReader

from jobagent.learn import daily
from jobagent.learn.lesson import (PART_WORDS, QA, Code, Diagram, Edge, Gotcha, Hint, LearnPart, Lesson, LessonWriter,
                                   Link, Message, Node, Part, Pic, PracticePart, RememberPart, Scenario, Snippet,
                                   Solved, Term, assemble, check, dsa_for, dsa_schedule, load_curriculum,
                                   neetcode_order, source_files, spaced_review, text_words)
from jobagent.learn.render import diagram_html, md, render_pdf

CUR = load_curriculum()
ALLOWED = set(CUR["allowed_links"])
ROOT = Path(__file__).resolve().parent.parent


def words(n: int, topic: str = "an itinerary") -> str:
    base = (f"When a traveller asks about {topic}, the system has to fetch the right facts, reason about them and "
            "answer clearly, which is exactly why this idea matters for an AI engineer building real products. ")
    out = []
    while text_words(" ".join(out)) < n:
        out.append(base)
    return " ".join(out)


def learn_part(**over) -> LearnPart:
    pics = [
        Pic(section=1, kind="steps", caption="From question to answer",
            nodes=[Node(label="Ask", icon="✈️"), Node(label="Retrieve"), Node(label="Answer", detail="with citations")]),
        Pic(section=2, kind="sequence", caption="One request", actors=["App", "Model", "Database"],
            messages=[Message(from_actor=0, to_actor=1, text="question"), Message(from_actor=1, to_actor=2, text="look up")]),
        Pic(section=3, kind="layers", caption="The stack", nodes=[Node(label="API"), Node(label="Service"), Node(label="Postgres")]),
        Pic(section=4, kind="graph", caption="Architecture",
            nodes=[Node(label="Users", icon="👥"), Node(label="Load balancer"), Node(label="API"), Node(label="Cache"),
                   Node(label="Database")],
            edges=[Edge(from_node=0, to_node=1), Edge(from_node=1, to_node=2, label="HTTP"), Edge(from_node=2, to_node=3),
                   Edge(from_node=2, to_node=4, label="SQL")]),
        Pic(section=5, kind="compare", caption="Options", columns=["Option", "When"],
            rows=[["pgvector", "you already run Postgres"], ["FAISS", "in memory"]]),
    ]
    base = dict(
        title="Hash maps and sets", subtitle="Look things up in O(1) and know when not to.", hook=words(90, "a lost bag"),
        why_it_matters=words(100), you_already_know="Day 2: names and objects.",
        sections=[Part(heading=f"Part {i}", level=lvl, text=words(420), analogy="Like a hotel key rack.",
                       try_it="Time a lookup.") for i, lvl in enumerate(["basic"] * 3 + ["intermediate"] * 3 + ["advanced"], 1)],
        pictures=pics,
        snippets=[Snippet(section=1, language="python", filename="lookup.py",
                          code="def find(d: dict[str, int], k: str) -> int | None:\n    return d.get(k)\n",
                          walkthrough=["dict.get returns None when missing."])],
        gotchas=[Gotcha(mistake="Using a list for lookups.", why="O(n) each time.", fix="Use a set or dict.")] * 5)
    base.update(over)
    return LearnPart(**base)


def solved(name: str) -> Solved:
    return Solved(problem=name, approach=words(90), complexity="O(n) time, O(n) space.",
                  code=Code(language="python", code="def solve(nums: list[int]) -> bool:\n    return len(set(nums)) != len(nums)\n"))


def practice_part(day: int = 2, **over) -> PracticePart:
    dsa = dsa_for(CUR, day)
    base = dict(build_goal="Store expenses so lookups are O(1).", build_steps=[words(80)] * 6,
                build_code=[Code(language="python", filename="ledger.py", code="EXPENSES: dict[str, float] = {}\n")],
                build_check="Run `pytest` and see 5 passed.", decision_log=["Why a dict and not a list?"] * 3,
                dsa_pattern=words(330), dsa_example=solved("Ransom Note"),
                dsa_hints=[Hint(problem=p, hint="Count first.") for _, p in dsa["today"]],
                yesterday=[solved(p) for _, p in dsa["yesterday"]],
                unseen=[Hint(problem="Ransom Note", hint="Count letters."), Hint(problem="Isomorphic Strings", hint="Two maps.")]
                if day % 7 == 0 else [])
    base.update(over)
    return PracticePart(**base)


def remember_part(**over) -> RememberPart:
    base = dict(
        would_you_use=[Scenario(situation="A list of 10 airports checked once.", verdict="Don't use it",
                                why=words(40))] * 5,
        tricky=[QA(question=f"Tricky {i}?", answer=words(50)) for i in range(6)],
        interview_questions=[QA(question=f"Interview {i}?", answer=words(70)) for i in range(5)],
        flashcards=[QA(question=f"Card {i}?", answer=f"Answer {i}.") for i in range(10)],
        recap=["Hashing makes lookups O(1) on average."] * 6, glossary=[Term(term="Hash", meaning=words(12))] * 8,
        further_reading=[Link(title="Python tutorial", url="https://docs.python.org/3/tutorial/"),
                         Link(title="Made up", url="https://example.com/fake")],
        tomorrow="Functions, closures and decorators.", weak_spots=[], behavioral=[],
        your_questions=[])
    base.update(over)
    return RememberPart(**base)


def lesson(day: int = 2) -> Lesson:
    return assemble(learn_part(), practice_part(day), remember_part())


def fake(*answers, seen=None):
    """Stand-in for Claude: answers each part from the queues given (last answer repeats)."""
    queues = {LearnPart: [], PracticePart: [], RememberPart: []}
    for a in answers:
        queues[type(a)].append(a)

    def call(system, content, schema):
        if seen is not None:
            seen.append((schema.__name__, json.loads(content)))
        q = queues[schema]
        return q.pop(0) if len(q) > 1 else q[0]

    return call


# ---- the curriculum and the NeetCode schedule -------------------------------------------------------------------


def test_curriculum_covers_everything_in_100_days():
    days = CUR["days"]
    assert [d["day"] for d in days] == list(range(1, 101))
    assert [d["day"] for d in days if d["type"] == "review"] == list(range(7, 99, 7))
    assert sum(d["type"] == "applypilot" for d in days) >= 8
    text = " ".join(d["title"].lower() + " " + " ".join(d["concepts"]).lower() for d in days)
    for topic in ("python", "oop", "solid", "pytest", "asyncio", "sql", "index", "transaction", "docker", "git",
                  "overfitting", "precision", "neural", "embedding", "transformer", "prompt", "structured", "tool",
                  "cost", "rag", "rerank", "vector", "agent", "langgraph", "mcp", "memory", "prompt injection",
                  "opentelemetry", "terraform", "kubernetes", "fine-tun", "low-level design", "high-level design",
                  "url shortener", "news feed", "llm system design", "forward deployed", "star"):
        assert topic in text, topic
    for d in days:
        assert set(d["resources"]) <= ALLOWED, d["day"]
        for path in d.get("code", []):
            assert (ROOT / path).exists(), path


def test_projects_are_travel_and_sports():
    p = " ".join(CUR["projects"].values()).lower()
    assert "wikivoyage" in p and ("statsbomb" in p or "cricsheet" in p) and "fan trip planner" in p


def test_all_150_neetcode_problems_two_a_day_then_revisit():
    order = neetcode_order(CUR)
    assert len(order) == 150 and len({p for _, p in order}) == 150
    sched = dsa_schedule(CUR)
    first_150 = [p for d in sorted(sched) for p in sched[d]][:150]
    assert first_150 == order
    last_new = next(d for d in sorted(sched) if sum(len(sched[x]) for x in sched if x <= d) >= 150)
    assert last_new <= 90
    assert all(sched[d] == [] for d in sched if d % 7 == 0)                     # review days: redo instead
    assert dsa_for(CUR, 2)["yesterday"] == sched[1] and dsa_for(CUR, 8)["yesterday"] == []
    assert dsa_for(CUR, 7)["redo"] and not dsa_for(CUR, 7)["today"]
    assert not dsa_for(CUR, 50)["revisit"] and dsa_for(CUR, 95)["revisit"]


def test_applypilot_days_read_the_real_source():
    plan = next(d for d in CUR["days"] if d["type"] == "applypilot" and "jobagent/score/funnel.py" in d.get("code", []))
    src = source_files(plan, ROOT)
    assert "===== jobagent/score/funnel.py =====" in src and "def " in src
    assert len(source_files(plan, ROOT, limit=1000)) < 1200                       # trimmed to fit
    seen = []
    LessonWriter(fake(learn_part(), practice_part(plan["day"]), remember_part(), seen=seen), "R", CUR, ROOT).write(plan["day"])
    assert "applypilot_source" in seen[0][1] and "own your ApplyPilot" in seen[0][1]["note"]


# ---- the lesson checks and the writer -------------------------------------------------------------------------


def test_a_good_lesson_passes_and_is_long_enough_for_20_pages():
    parts = {"LEARN": learn_part(), "PRACTICE": practice_part(), "REMEMBER": remember_part()}
    l = assemble(*parts.values())
    assert check(l, dsa_for(CUR, 2), parts) == []
    assert text_words(l) >= sum(lo for lo, _ in PART_WORDS.values())


@pytest.mark.parametrize("parts,problem", [
    ({"PRACTICE": practice_part(build_code=[Code(language="python", code="def f(:")])}, "PRACTICE: Python"),
    ({"LEARN": learn_part(sections=[Part(heading="x", level="basic", text="short", analogy="", try_it="")] * 6)},
     "LEARN: this part is"),
    ({"LEARN": learn_part(pictures=learn_part().pictures[:2])}, "at least 4 diagrams"),
    ({"PRACTICE": practice_part(yesterday=[])}, "solutions for yesterday's"),
    ({"PRACTICE": practice_part(dsa_hints=[])}, "hints for today's"),
    ({"REMEMBER": remember_part(flashcards=[QA(question="q", answer="a")] * 3)}, "8 flashcards"),
    ({"LEARN": learn_part(pictures=[*learn_part().pictures[:4], Pic(section=5, kind="graph", caption="c",
                                                                     nodes=[Node(label="A")], edges=[Edge(from_node=0, to_node=4)])])},
     "edge to a node that doesn't exist"),
])
def test_lesson_rules(parts, problem):
    full = {"LEARN": learn_part(), "PRACTICE": practice_part(), "REMEMBER": remember_part(), **parts}
    problems = check(assemble(*full.values()), dsa_for(CUR, 2), full)
    assert any(problem in p for p in problems), problems


def test_only_the_failing_part_is_written_again_and_links_stay_on_the_checked_list():
    bad = practice_part(build_code=[Code(language="python", code="def f(:")])
    seen = []
    l = LessonWriter(fake(learn_part(), bad, practice_part(), remember_part(), seen=seen), "RECORD", CUR, ROOT).write(2)
    assert [n for n, _ in seen] == ["LearnPart", "PracticePart", "RememberPart", "PracticePart"]
    assert "doesn't parse" in seen[3][1]["fix_these"][0]
    assert seen[1][1]["dsa_today"] == ["Two Sum (Arrays & Hashing)", "Group Anagrams (Arrays & Hashing)"]
    assert seen[1][1]["dsa_yesterday"][0].startswith("Contains Duplicate")
    assert seen[1][1]["today_sections"][0] == "Part 1"
    assert [x.url for x in l.further_reading] == ["https://docs.python.org/3/tutorial/"]
    w = LessonWriter(fake(learn_part()), "RECORD", CUR, ROOT)
    assert "RECORD" in w.system and "TripMind" in w.system and "rusty" in w.system


def test_a_lesson_still_failing_is_sent_with_a_note():
    bad = practice_part(build_code=[Code(language="python", code="def f(:")])
    l = LessonWriter(fake(learn_part(), bad, remember_part()), "R", CUR, ROOT).write(2)
    assert "Note from ApplyPilot's checks" in l.recap[-1]


def test_review_days_redo_the_week():
    seen = []
    LessonWriter(fake(learn_part(), practice_part(7), remember_part(), seen=seen), "R", CUR, ROOT).write(7)
    assert "review day" in seen[0][1]["note"].lower() and len(seen[0][1]["dsa_redo_this_week"]) == 12


def test_spaced_review_brings_back_cards_from_1_3_7_14_and_30_days_ago():
    old = {d: lesson().model_copy(update={"flashcards": [QA(question=f"D{d} q{i}", answer=f"a{i}") for i in range(10)]})
           for d in range(1, 40)}
    cards = spaced_review(40, old.get)
    assert sorted({c.from_day for c in cards}) == [10, 26, 33, 37, 39] and len(cards) == 10
    assert all(c.question.startswith(f"D{c.from_day} ") for c in cards)
    assert spaced_review(1, old.get) == []
    assert {c.question for c in spaced_review(40, old.get)} != {c.question for c in spaced_review(47, old.get)}


# ---- the PDF --------------------------------------------------------------------------------------------------


def test_every_diagram_kind_draws_including_architecture_graphs():
    for p in learn_part().pictures:
        html = str(diagram_html(Diagram(**p.model_dump(exclude={"section"}))))
        assert "<figure" in html and p.caption in html
    g = str(diagram_html(Diagram(**learn_part().pictures[3].model_dump(exclude={"section"}))))
    assert "👥 Users" in g and "HTTP" in g and g.count("<path") >= 4
    loop = Diagram(kind="graph", caption="cycle", nodes=[Node(label="A"), Node(label="B")],
                   edges=[Edge(from_node=0, to_node=1), Edge(from_node=1, to_node=0), Edge(from_node=0, to_node=9)])
    assert "<svg" in str(diagram_html(loop))                                     # cycles and bad edges don't crash
    assert "<script>" not in str(md("hi <script>alert(1)</script>"))
    from jobagent.learn.render import mdi
    assert str(mdi("use `deque`")) == "use <code>deque</code>" and "<script>" not in str(mdi("<script>x</script>"))


def test_the_pdf_has_every_part_and_is_long():
    from jobagent.config import ROOT as APP

    l = lesson(2)
    l.spaced = spaced_review(10, lambda d: lesson())
    pdf = render_pdf(l, 2, 100, CUR["days"][1], "Friday 4 December 2026", APP / "templates", dsa_for(CUR, 2))
    reader = PdfReader(io.BytesIO(pdf))
    text = "\n".join(p.extract_text() for p in reader.pages)
    assert len(reader.pages) >= 15
    for part in ("2 of 100 days", "Hash maps and sets", "Common mistakes", "Would you use it?", "Build it yourself",
                 "Why a dict and not a list?", "Two Sum", "Group Anagrams", "solved", "Interview corner", "Tricky questions",
                 "Remember it", "Do you still remember?", "Recap", "Answers", "def find"):
        assert part in text, part


def test_review_day_pdf_lists_the_week_to_redo():
    from jobagent.config import ROOT as APP

    pdf = render_pdf(lesson(7), 7, 100, CUR["days"][6], "d", APP / "templates", dsa_for(CUR, 7))
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "redo these from memory" in text and "Contains Duplicate" in text


# ---- the morning run and the email ------------------------------------------------------------------------------


class FakeStore:
    def __init__(self):
        self.files = {}

    def get_bytes(self, key):
        return self.files.get(key)

    def put_bytes(self, key, data, content_type="x"):
        self.files[key] = data


class FakeSES:
    def __init__(self):
        self.sent = []

    def send_email(self, **kw):
        self.sent.append(kw)


def test_next_day_rules():
    today = date(2026, 12, 5)
    assert daily.next_day({}, today, 100) == 1
    assert daily.next_day({"sent": {"1": "2026-12-04"}}, today, 100) == 2
    assert daily.next_day({"sent": {"1": "2026-12-05"}}, today, 100) is None
    assert daily.next_day({"sent": {"1": "2026-12-04"}, "paused": True}, today, 100) is None
    assert daily.next_day({"sent": {str(d): "2026-11-01" for d in range(1, 101)}}, today, 100) is None


def test_the_new_course_keeps_its_own_progress():
    assert daily.keys("ai-engineer-100") == ("learning/ai-engineer-100/progress.json", "learning/ai-engineer-100/day-")
    assert daily.keys("fde-30")[0] == daily.PROGRESS_KEY


def test_morning_run_writes_with_earlier_lessons_and_emails_the_pdf():
    store, ses, calls = FakeStore(), FakeSES(), []
    store.files["learning/progress.json"] = b'{"paused": true, "sent": {"1": "2026-12-01"}}'   # the old course
    store.files["learning/ai-engineer-100/day-001.json"] = lesson(1).model_dump_json().encode()
    store.files["learning/ai-engineer-100/progress.json"] = b'{"sent": {"1": "2026-12-04"}}'

    class W:
        def write(self, day, previous, feedback=None, today=None, parts=None):
            calls.append((day, previous(1) is not None, previous(3)))
            return lesson(day)

    out = daily.run(store, W(), lambda l, d: b"%PDF-1.7 fake", "me@example.com", date(2026, 12, 5), 100, ses)
    assert out.startswith("sent day 2") and calls == [(2, True, None)]
    raw = ses.sent[0]["Content"]["Raw"]["Data"].decode(errors="replace")
    assert "Subject: Day 2/100: Hash maps and sets" in raw and "Day_002_Hash_maps_and_sets.pdf" in raw
    assert "Two Sum" in raw and "application/pdf" in raw
    assert json.loads(store.files["learning/ai-engineer-100/progress.json"])["sent"]["2"] == "2026-12-05"
    assert store.files["learning/progress.json"] == b'{"paused": true, "sent": {"1": "2026-12-01"}}'  # untouched


def test_a_failed_send_keeps_the_day_and_reuses_the_written_lesson():
    store, written = FakeStore(), []

    class W:
        def write(self, day, previous, feedback=None, today=None, parts=None):
            written.append(day)
            return lesson(day)

    class Broken:
        def send_email(self, **kw):
            raise RuntimeError("SES down")

    with pytest.raises(RuntimeError):
        daily.run(store, W(), lambda l, d: b"%PDF", "me@example.com", date(2026, 12, 4), 100, Broken())
    ses = FakeSES()
    assert daily.run(store, W(), lambda l, d: b"%PDF", "me@example.com", date(2026, 12, 5), 100, ses).startswith("sent day 1")
    assert written == [1] and len(ses.sent) == 1


def test_lessons_in_the_old_format_are_ignored_for_spaced_review():
    store = FakeStore()
    store.files["learning/ai-engineer-100/day-001.json"] = b'{"title": "old format"}'
    assert daily.load_lesson(store, "learning/ai-engineer-100/day-", 1) is None


def test_resume_record_is_read_from_the_archive_without_unpacking_everything():
    from jobagent import cloud

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in (("jobs/x.json", b"{}"), ("master_resume.yaml", b"experience: []")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

    class S3:
        def head_object(self, Bucket, Key):
            return {"ETag": '"e"', "VersionId": "v1"}

        def get_object(self, Bucket, Key, **kw):
            return {"Body": io.BytesIO(buf.getvalue())}

    assert cloud.Store("b", S3()).read_member("master_resume.yaml") == b"experience: []"
    assert cloud.Store("b", S3()).read_member("nope.yaml") is None
