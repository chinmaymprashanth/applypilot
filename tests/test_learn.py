"""The daily lesson: curriculum, the lesson checks, the PDF, the morning run and the email."""

import io
import json
import tarfile
from datetime import date

import pytest
from pypdf import PdfReader

from jobagent.learn import daily
from jobagent.learn.lesson import (MIN_WORDS, Career, Code, Diagram, Exercise, Interview, LearnPart, Lesson, LessonWriter,
                                   Link, Message, Node, Part, PracticePart, Pic, QA, Section, Snippet, Term, assemble,
                                   check, load_curriculum, words)
from jobagent.learn.render import diagram_html, md, render_pdf

CUR = load_curriculum()
ALLOWED = set(CUR["allowed_links"])
PARA = ("An embedding turns a piece of text into a list of numbers, so that texts with similar meaning end up "
        "close together. That lets you search by meaning instead of exact words, which is what support staff need "
        "when a customer writes 'my bike wobbles' and the article says 'wheel alignment'. ") * 9


def lesson(**over) -> Lesson:
    sec = lambda i, lvl, diagram=None, code=None: Section(  # noqa: E731
        heading=f"Part {i}", level=lvl, text=PARA, analogy="Like a library shelved by topic.", diagram=diagram,
        code=code, try_it="Embed two sentences and compare them.")
    base = dict(
        title="Embeddings and vector search", subtitle="Search help articles by meaning.",
        why_it_matters=PARA, you_already_know="You've used PostgreSQL and LangChain.",
        sections=[
            sec(1, "basic", Diagram(kind="steps", caption="From text to search", nodes=[
                Node(label="Text", detail="a help article"), Node(label="Embed"), Node(label="Store"),
                Node(label="Search", detail="nearest vectors")])),
            sec(2, "basic", Diagram(kind="sequence", caption="One search", actors=["App", "Model", "Database"],
                                    messages=[Message(from_actor=0, to_actor=1, text="embed question"),
                                              Message(from_actor=0, to_actor=2, text="nearest 5")])),
            sec(3, "intermediate", Diagram(kind="layers", caption="The stack", nodes=[
                Node(label="API"), Node(label="Retriever"), Node(label="pgvector")])),
            sec(4, "advanced", Diagram(kind="compare", caption="Options", columns=["Option", "When"],
                                       rows=[["pgvector", "you already run Postgres"], ["FAISS", "in memory"]]),
                Code(language="python", filename="search.py", code="def cosine(a, b):\n    return sum(x * y for x, y in zip(a, b))\n",
                     walkthrough=["Dot product of two vectors."])),
        ],
        project_goal="Embed Brightline's help articles.", project_steps=["Install pgvector.", "Create the table."],
        project_code=[Code(language="sql", filename="schema.sql", code="create extension vector;")],
        project_check="Run `python search.py` and see three articles.",
        exercises=[Exercise(level="basic", question=PARA[:200], hint="Think distance.", solution=PARA[:300])] * 4,
        interview=Interview(pattern="Heaps", problem="Find the k closest points.", approach=PARA[:300],
                            code=Code(language="python", code="import heapq\n\ndef k_closest(p, k):\n    return heapq.nsmallest(k, p)\n"),
                            complexity="O(n log k)."),
        interview_questions=[QA(question="What is an embedding?", answer=PARA[:300])] * 3,
        recap=["Embeddings map meaning to numbers."] * 5,
        glossary=[Term(term="Vector", meaning="A list of numbers.")] * 6,
        further_reading=[Link(title="pgvector", url="https://github.com/pgvector/pgvector"),
                         Link(title="Made up", url="https://example.com/fake")],
        tomorrow="RAG: answers grounded in documents.",
        career_corner=Career(role="ML engineer (search and retrieval)", day_in_the_role="Tunes search quality.",
                             why_ai_cant_replace_it="Someone owns relevance for real users.",
                             how_today_is_used="Embeddings power search.",
                             internship_angle="Search for 'machine learning intern'.",
                             ask_yourself="Do you enjoy measuring quality?"))
    base.update(over)
    return Lesson(**base)


def split(l: Lesson) -> tuple[LearnPart, PracticePart]:
    """The two parts Claude writes, from a whole lesson (the inverse of assemble)."""
    learn = LearnPart(
        title=l.title, subtitle=l.subtitle, why_it_matters=l.why_it_matters, you_already_know=l.you_already_know,
        sections=[Part(heading=s.heading, level=s.level, text=s.text, analogy=s.analogy or "", try_it=s.try_it or "")
                  for s in l.sections],
        pictures=[Pic(section=i, **s.diagram.model_dump()) for i, s in enumerate(l.sections, 1) if s.diagram],
        snippets=[Snippet(section=i, language=s.code.language, filename=s.code.filename or "", code=s.code.code,
                          walkthrough=s.code.walkthrough) for i, s in enumerate(l.sections, 1) if s.code],
        recap=l.recap, glossary=l.glossary, further_reading=l.further_reading, tomorrow=l.tomorrow)
    practice = PracticePart(**l.model_dump(include={"project_goal", "project_steps", "project_code", "project_check",
                                                     "exercises", "interview", "interview_questions", "career_corner"}))
    return learn, practice


def fake(*lessons, seen=None):
    """A stand-in for Claude: answers each part from the given lessons in turn."""
    queue = {LearnPart: [split(x)[0] for x in lessons], PracticePart: [split(x)[1] for x in lessons]}

    def call(system, content, schema):
        if seen is not None:
            seen.append((schema.__name__, json.loads(content)))
        q = queue[schema]
        return q.pop(0) if len(q) > 1 else q[0]

    return call


# ---- the curriculum -----------------------------------------------------------------------------------------------


def test_curriculum_has_30_ordered_days_with_checked_links():
    days = CUR["days"]
    assert [d["day"] for d in days] == list(range(1, 31))
    for d in days:
        assert d["kind"] in ("revise", "new") and d["title"] and d["concepts"] and d["project"] and d["dsa"]
        assert set(d["resources"]) <= ALLOWED, d["day"]
    titles = " ".join(d["title"].lower() for d in days)
    assert all(d.get("role") for d in days) and len({d["role"] for d in days}) >= 20  # many roles to compare
    assert {"internship", "career"} <= set(CUR["goals"])
    for topic in ("internship", "rag", "evaluat", "tool use", "mcp", "kubernetes", "pytorch", "react",
                  "typescript", "security", "sql", "python"):
        assert topic in titles, topic


# ---- the lesson checks --------------------------------------------------------------------------------------------


def test_a_good_lesson_passes():
    l = lesson()
    assert words(l) >= MIN_WORDS and check(l, ALLOWED) == []


@pytest.mark.parametrize("over,problem", [
    ({"sections": lesson().sections[:3]}, "at least 4 sections"),
    ({"why_it_matters": "x", "sections": [s.model_copy(update={"text": "short"}) for s in lesson().sections]},
     "words"),
])
def test_lesson_rules(over, problem):
    assert any(problem in p for p in check(lesson(**over), ALLOWED))


def test_split_and_assemble_round_trip():
    assert assemble(*split(lesson())) == lesson()


def test_python_that_does_not_parse_rewrites_only_that_part_and_links_stay_on_the_checked_list():
    bad = lesson(project_code=[Code(language="python", filename="broken.py", code="def f(:\n    pass")])
    seen = []
    l = LessonWriter(fake(bad, lesson(), seen=seen), "RECORD", CUR).write(11)
    assert [name for name, _ in seen] == ["LearnPart", "PracticePart", "PracticePart"]  # LEARN not paid for twice
    assert "doesn't parse" in seen[2][1]["fix_these"][0] and seen[0][1]["plan"]["day"] == 11
    assert seen[1][1]["today_sections"] == ["Part 1", "Part 2", "Part 3", "Part 4"]
    assert l.project_code[0].language == "sql"
    assert [x.url for x in l.further_reading] == ["https://github.com/pgvector/pgvector"]  # the made-up URL dropped
    w = LessonWriter(fake(lesson()), "RECORD", CUR)
    assert "Brightline" in w.system and "RECORD" in w.system
    assert "summer 2027 internship" in w.system and "AI is unlikely to replace" in w.system


def test_unknown_levels_and_diagram_kinds_are_tidied_not_crashed():
    odd = lesson()
    odd.sections[0].level = "Beginner"
    odd.sections[1].diagram.kind = "mindmap"
    check(odd, ALLOWED)
    assert odd.sections[0].level == "intermediate" and odd.sections[1].diagram is None


def test_a_lesson_still_failing_is_sent_with_a_note_not_lost():
    bad = lesson(project_code=[Code(language="python", code="def f(:")])
    l = LessonWriter(fake(bad), "R", CUR).write(2)
    assert "Note from ApplyPilot's checks" in l.recap[-1]


def test_revise_days_say_so():
    seen = []
    LessonWriter(fake(lesson(), seen=seen), "R", CUR).write(3)
    assert seen[0][1]["kind"].startswith("revision of a skill already on the resume")


# ---- the PDF --------------------------------------------------------------------------------------------------------


def test_every_diagram_kind_draws_and_bad_arrows_are_ignored():
    for s in lesson().sections:
        html = str(diagram_html(s.diagram))
        assert "<figure" in html and s.diagram.caption in html
    weird = Diagram(kind="sequence", caption="c", actors=["A"], messages=[Message(from_actor=0, to_actor=5, text="x")])
    assert "<svg" in str(diagram_html(weird))
    assert str(diagram_html(None)) == ""


def test_footer_text_is_safe_in_css():
    from jobagent.learn.render import css_text

    assert str(css_text("Why AI Can't \"Replace\" It </style>")) == "Why AI Can\u2019t Replace It /style"


def test_lesson_text_cannot_inject_html():
    assert "<script>" not in str(md("hello <script>alert(1)</script>"))


def test_the_pdf_renders_with_everything_in_it(tmp_path):
    from jobagent.config import ROOT

    pdf = render_pdf(lesson(), 11, 30, CUR["days"][10], "Monday 1 December 2026", ROOT / "templates")
    reader = PdfReader(io.BytesIO(pdf))
    text = "\n".join(p.extract_text() for p in reader.pages)
    assert len(reader.pages) >= 8
    for part in ("11 of 30 days", "Embeddings and vector search", "Build: Brightline Support Copilot", "Practice",
                 "Solutions", "Glossary", "def cosine", "Career corner: ML engineer", "machine learning intern"):
        assert part in text, part


# ---- the morning run and the email ----------------------------------------------------------------------------------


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
    today = date(2026, 12, 2)
    assert daily.next_day({}, today, 30) == 1
    assert daily.next_day({"sent": {"1": "2026-12-01"}}, today, 30) == 2
    assert daily.next_day({"sent": {"1": "2026-12-02"}}, today, 30) is None           # already sent today
    assert daily.next_day({"sent": {"1": "2026-12-01"}, "paused": True}, today, 30) is None
    assert daily.next_day({"sent": {str(d): "2026-11-01" for d in range(1, 31)}}, today, 30) is None  # finished


def test_morning_run_writes_renders_emails_and_records_the_day():
    store, ses, written = FakeStore(), FakeSES(), []

    class W:
        def write(self, day):
            written.append(day)
            return lesson()

    out = daily.run(store, W(), lambda l, d: b"%PDF-1.7 fake", "me@example.com", date(2026, 12, 1), 30, ses)
    assert out.startswith("sent day 1") and written == [1]
    (mail,) = ses.sent
    assert mail["FromEmailAddress"] == "me@example.com" and mail["Destination"] == {"ToAddresses": ["me@example.com"]}
    raw = mail["Content"]["Raw"]["Data"].decode(errors="replace")
    assert "Subject: Day 1/30: Embeddings and vector search" in raw and "application/pdf" in raw
    assert "Day_01_Embeddings_and_vector_search.pdf" in raw
    assert json.loads(store.files["learning/progress.json"])["sent"] == {"1": "2026-12-01"}
    assert store.files["learning/day-01.pdf"].startswith(b"%PDF")
    # Same morning again: nothing more is sent.
    assert daily.run(store, W(), lambda l, d: b"%PDF", "me@example.com", date(2026, 12, 1), 30, ses).startswith("nothing")
    assert len(ses.sent) == 1


def test_a_failed_send_keeps_the_day_and_reuses_the_written_lesson():
    store, written = FakeStore(), []

    class W:
        def write(self, day):
            written.append(day)
            return lesson()

    class Broken:
        def send_email(self, **kw):
            raise RuntimeError("SES down")

    with pytest.raises(RuntimeError):
        daily.run(store, W(), lambda l, d: b"%PDF", "me@example.com", date(2026, 12, 1), 30, Broken())
    assert "learning/progress.json" not in store.files                                  # day 1 not marked sent
    ses = FakeSES()
    assert daily.run(store, W(), lambda l, d: b"%PDF", "me@example.com", date(2026, 12, 2), 30, ses).startswith("sent day 1")
    assert written == [1] and len(ses.sent) == 1                                         # Claude not paid twice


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
