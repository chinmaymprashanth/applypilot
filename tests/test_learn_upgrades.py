"""Course upgrades: the feedback loop, re-solves, timed unseen sets, Leadership Principles, the mock interviewer,
the story bank, and the quality check (running examples and the reviewer)."""

import io
import json
from datetime import date

import pytest
from pypdf import PdfReader

from jobagent.learn.feedback import Feedback, LocalStore, match_problem
from jobagent.learn.lesson import (QA, Behavioral, Code, Hint, LessonWriter, assemble, check, dsa_for,
                                   load_curriculum, neetcode_order, principle_for, spaced_review)
from jobagent.learn.quality import Issue, Review, run, run_examples, runnable
from test_learn import ROOT, fake, learn_part, lesson, practice_part, remember_part

CUR = load_curriculum()
NAMES = [p for _, p in neetcode_order(CUR)]
DEC1 = date(2026, 12, 1)


def behavioral(principle="Customer Obsession") -> Behavioral:
    return Behavioral(principle=principle, in_plain_words="Start from the customer and work backwards.",
                      what_they_probe=["a real customer", "a trade-off", "the result"],
                      questions=["Tell me about a time you went beyond for a customer."] * 3,
                      story_from_your_record="Situation: IBM client incidents. You add: the specific night.",
                      mistakes=["Talking about 'we'."] * 3)


# ---- the feedback loop ---------------------------------------------------------------------------------------


def test_problem_names_are_matched_forgivingly():
    assert match_problem("two sum", NAMES) == "Two Sum"
    assert match_problem("trapping rain", NAMES) == "Trapping Rain Water"
    assert match_problem("valid anagarm", NAMES) == "Valid Anagram"
    assert match_problem("hello world", NAMES) is None


def test_stuck_problems_come_back_after_3_10_and_30_days():
    fb = Feedback()
    fb.stuck("Two Sum", DEC1)
    due = {d: fb.resolve_today(date(2026, 12, d)) for d in range(2, 32)}
    assert [d for d, v in due.items() if v] == [4, 11, 31]
    fb.stuck("Two Sum", date(2026, 12, 11))                       # stuck again on the re-solve: the clock restarts
    assert fb.resolve_today(date(2026, 12, 14)) == ["Two Sum"]


def test_weak_spots_summary_and_low_scores(tmp_path):
    store = LocalStore(tmp_path)
    fb = Feedback()
    fb.add_weak("decorators", DEC1)
    fb.score(3, 2, 6, DEC1)
    fb.score(4, 6, 6, DEC1)
    fb.stuck("3Sum", DEC1)
    fb.add_mock("coding", "lean hire", "Good approach, slow code.", ["sliding window"], DEC1)
    fb.save(store, "learning/x/")
    again = Feedback.load(store, "learning/x/")
    spots = again.weak_spots(date(2026, 12, 5), {3: "Python data structures"})
    assert spots["topics you said are weak"] == ["sliding window", "decorators"]
    assert spots["lessons where your quiz score was under 60%"] == ["Day 3: Python data structures"]
    assert spots["NeetCode problems you got stuck on"] == ["3Sum"] and "lean hire" in spots["recent mock interviews"][0]
    assert again.low_score_days() == {3}
    assert Feedback().weak_spots(DEC1) == {}


def test_low_score_days_bring_back_more_cards():
    old = {d: lesson().model_copy(update={"flashcards": [QA(question=f"D{d} q{i}", answer="a") for i in range(10)]})
           for d in range(1, 40)}
    normal = spaced_review(40, old.get)
    more = spaced_review(40, old.get, prefer={39})
    assert sum(c.from_day == 39 for c in more) == sum(c.from_day == 39 for c in normal) + 2


# ---- the writer with feedback, principles and review days ---------------------------------------------------


def test_weak_spots_and_resolves_reach_the_lesson():
    fb = Feedback()
    fb.add_weak("closures", DEC1)
    fb.stuck("Valid Anagram", DEC1)
    seen = []
    l = LessonWriter(fake(learn_part(), practice_part(2), remember_part(), seen=seen), "R", CUR, ROOT).write(
        2, feedback=fb, today=date(2026, 12, 4))
    assert seen[0][1]["reader_weak_spots"]["topics you said are weak"] == ["closures"]
    assert l.resolve == ["Valid Anagram"]


def test_principle_days_need_a_behavioral_section():
    assert principle_for(CUR, 1) == "Customer Obsession" and principle_for(CUR, 8) == "Ownership"
    assert principle_for(CUR, 2) is None and principle_for(CUR, 99) is None
    parts = {"LEARN": learn_part(), "PRACTICE": practice_part(8), "REMEMBER": remember_part()}
    problems = check(assemble(*parts.values()), dsa_for(CUR, 8), parts, principle="Ownership")
    assert any("behavioral item for 'Ownership'" in p for p in problems)
    seen = []
    l = LessonWriter(fake(learn_part(), practice_part(8), remember_part(behavioral=[behavioral("Ownership")]),
                          seen=seen), "R", CUR, ROOT).write(8)
    assert seen[0][1]["leadership_principle"] == "Ownership" and l.behavioral[0].principle == "Ownership"


def test_review_days_get_two_unseen_problems_not_from_neetcode_150():
    parts = {"LEARN": learn_part(), "PRACTICE": practice_part(7, unseen=[Hint(problem="Two Sum", hint="h")] * 2),
             "REMEMBER": remember_part()}
    problems = check(assemble(*parts.values()), dsa_for(CUR, 7), parts, review_day=True, neetcode=set(NAMES))
    assert any("must not be from NeetCode 150" in p for p in problems)
    parts["PRACTICE"] = practice_part(7, unseen=[])
    assert any("exactly 2 unseen" in p for p in check(assemble(*parts.values()), dsa_for(CUR, 7), parts,
                                                       review_day=True, neetcode=set(NAMES)))
    ok = practice_part(7)
    l = assemble(learn_part(), ok, remember_part())
    assert not [p for p in check(l, dsa_for(CUR, 7), {"PRACTICE": ok}, review_day=True, neetcode=set(NAMES))
                if "unseen" in p]


# ---- the quality check -------------------------------------------------------------------------------------


def test_only_safe_examples_are_run():
    assert runnable("import heapq\nprint(heapq.nsmallest(2, [3, 1, 2]))")
    assert not runnable("import os\nos.system('ls')")
    assert not runnable("import socket")
    assert not runnable("from fastapi import FastAPI")
    assert not runnable("open('x.txt', 'w').write('hi')")
    assert not runnable("().__class__.__base__.__subclasses__()")
    assert not runnable("def f(:")


def test_running_examples_reports_failures_and_has_no_credentials():
    assert run("assert sorted([3, 1]) == [1, 3]") is None
    assert "AssertionError" in run("assert 1 == 2")
    assert "took longer" in run("while True: pass", timeout=1)
    assert run("import os\nassert not [k for k in os.environ if 'AWS' in k or 'ANTHROPIC' in k]") is None


def test_failing_example_sends_its_part_back():
    bad = practice_part(2, dsa_example=practice_part(2).dsa_example.model_copy(update={
        "code": Code(language="python", code="def f(nums):\n    return nums[10]\n\nf([1])\n")}))
    seen = []
    LessonWriter(fake(learn_part(), bad, practice_part(2), remember_part(), seen=seen), "R", CUR, ROOT,
                 run_code=True).write(2)
    assert [n for n, _ in seen] == ["LearnPart", "PracticePart", "RememberPart", "PracticePart"]
    assert "IndexError" in seen[3][1]["fix_these"][0]


def test_reviewer_errors_rewrite_the_part_and_minor_points_become_corrections():
    reviews = []

    def reviewer(text):
        reviews.append(text)
        return Review(issues=[
            Issue(part="LEARN", where="Part 2", problem="Says dict lookup is O(log n).", correction="O(1) average.",
                  severity="error"),
            Issue(part="REMEMBER", where="Flashcard 3", problem="Vague.", correction="Name the hash function.",
                  severity="minor")])

    seen = []
    l = LessonWriter(fake(learn_part(), practice_part(2), remember_part(), seen=seen), "R", CUR, ROOT,
                     reviewer=reviewer).write(2)
    assert len(reviews) == 1                                                 # reviewed once, not every round
    assert [n for n, _ in seen] == ["LearnPart", "PracticePart", "RememberPart", "LearnPart"]
    assert "O(1) average" in seen[3][1]["fix_these"][0]
    assert l.corrections == ["Flashcard 3: Name the hash function."]


def test_the_pdf_shows_the_new_sections():
    from jobagent.config import ROOT as APP
    from jobagent.learn.render import render_pdf

    l = lesson(7)
    l.resolve = ["Valid Anagram"]
    l.unseen = [Hint(problem="Ransom Note", hint="Count."), Hint(problem="Isomorphic Strings", hint="Two maps.")]
    l.behavioral = [behavioral()]
    l.weak_spots = [QA(question="Why are closures useful?", answer="They keep state without a class.")]
    l.corrections = ["Part 2: lookups are O(1) on average."]
    pdf = render_pdf(l, 7, 100, CUR["days"][6], "d", APP / "templates", dsa_for(CUR, 7))
    text = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())  # wrap-proof
    for part in ("Re-solve today", "Valid Anagram", "Timed unseen set", "Ransom Note", "Leadership Principle of the week",
                 "Customer Obsession", "Why are closures useful?", "lookups are O(1) on average", "is written with it"):
        assert part in text, part


# ---- the mock interviewer and the story bank -----------------------------------------------------------------


def answers(*lines):
    queue = list(lines)
    return lambda prompt: queue.pop(0)


def test_mock_interview_runs_rounds_and_scores(tmp_path):
    from jobagent.learn.mock import Score, Scorecard, run_mock, save

    turns, graded = [], []

    def chat(system, messages):
        turns.append((system, list(messages)))
        return f"Question {len(turns)}"

    def grade(system, transcript):
        graded.append(transcript)
        return Scorecard(scores=[Score(area="Problem solving", score=3, note="Clear.")], signal="lean hire",
                         summary="Solid.", strengths=["clear"], improve=["test edge cases"],
                         weak_topics=["edge cases"], excellent_answer="Use a hash map.")

    ticks = iter(range(0, 10000, 60))
    out = []
    r = run_mock("coding", chat, grade, record="IBM developer", role="AI engineer", ask=answers(
        "I'd use a hash map.", "END", "O(n) time.", "END", "STOP"), echo=out.append, avoid=["Two Sum"],
        clock=lambda: next(ticks))
    assert "Two Sum" in turns[0][0] and "NOT in this list" in turns[0][0]
    assert len(turns) == 3 and "Candidate: I'd use a hash map." in r.transcript
    assert r.card.signal == "lean hire" and graded
    path = save(r, tmp_path, DEC1)
    assert "lean hire" in path.read_text() and "## Transcript" in path.read_text()


def test_story_bank_keeps_only_your_facts(tmp_path):
    from jobagent.learn.stories import StoryReview, load_bank, run_stories

    def review(system, content):
        assert "ONLY facts" in system
        return StoryReview(score=6, what_works=["clear task"], fix=["add the result"],
                           tightened="I fixed 100+ incidents and cut time by 75%.", follow_ups=["What would you change?"])

    out = []
    bank_path = tmp_path / "story_bank.json"
    run_stories(bank_path, ["Customer Obsession", "Ownership"], review, answers(
        "2", "IBM incidents", "At IBM I resolved 100+ incidents and cut acknowledgement time by over 50%.", "END", "t"),
        out.append, DEC1)
    bank = load_bank(bank_path)
    saved = bank["Ownership"][0]
    assert saved["story"].startswith("At IBM")                   # tightened added '75%', so the original is kept
    assert any("dropped" in line for line in out) and saved["score"] == 6


def test_a_part_slightly_too_short_never_blocks_the_review():
    short = practice_part(2, dsa_pattern="Short.", build_steps=["Do it."] * 5)
    reviews, seen = [], []
    l = LessonWriter(fake(learn_part(), short, remember_part(), seen=seen), "R", CUR, ROOT,
                     reviewer=lambda text: reviews.append(text) or Review(issues=[])).write(2)
    assert [n for n, _ in seen] == ["LearnPart", "PracticePart", "RememberPart"]   # never paid to fix length
    assert len(reviews) == 1 and "Note from" not in l.recap[-1]


# ---- replying to the lesson email, and the study menu -----------------------------------------------------------


def test_own_words_drop_the_quoted_lesson_email():
    from jobagent.learn.replies import own_words

    text = ("stuck on 3Sum, decorators confusing\nwhy are tuples faster?\n\n"
            "On Fri, 4 Dec 2026 at 06:40, Chinmay <me@example.com> wrote:\n> Day 3/100: Python data structures\n> ...")
    assert own_words(text) == "stuck on 3Sum, decorators confusing\nwhy are tuples faster?"


class FakeGmail:
    def __init__(self, msgs):
        self.msgs = msgs

    def users(self):
        return self

    def messages(self):
        outer = self

        class M:
            def list(self, userId, q, maxResults):
                assert "/100:" in q
                return type("R", (), {"execute": lambda s: {"messages": [{"id": i} for i in outer.msgs]}})()

            def list_next(self, req, resp):
                return None

            def get(self, userId, id, format):
                subject, body = outer.msgs[id]
                import base64
                data = base64.urlsafe_b64encode(body.encode()).decode()
                msg = {"payload": {"headers": [{"name": "Subject", "value": subject}], "mimeType": "text/plain",
                                   "body": {"data": data}}, "internalDate": "1764900000000"}
                return type("R", (), {"execute": lambda s: msg})()

        return M()


def test_replies_become_feedback_once_including_questions_and_understood():
    from jobagent.learn.replies import ReplyFeedback, read_replies

    gmail = FakeGmail({
        "lesson": ("Day 3/100: Python data structures", "the lesson itself"),
        "r1": ("Re: Day 3/100: Python data structures",
               "Group anagrams made no sense, solved two sum. 4/6. decorators confusing, closures fine now. "
               "want more on big-o. why are tuples faster than lists?\n\nOn Fri wrote:\n> quoted"),
    })
    parsed_texts = []

    def parse(text):
        parsed_texts.append(text)
        return ReplyFeedback(stuck=["group anagrams"], solved=["two sum"], score=4, out_of=6, weak=["decorators"],
                             more_on=["Big-O"], understood=["closures"], questions=["Why are tuples faster than lists?"])

    fb = Feedback()
    fb.add_weak("closures", DEC1)
    noted = read_replies(fb, gmail, parse, NAMES)
    assert len(parsed_texts) == 1 and "quoted" not in parsed_texts[0]          # only the reply, only your words
    assert "stuck: Group Anagrams" in noted and "solved: Two Sum" in noted and "score day 3: 4/6" in noted
    assert fb.open_questions() == ["Why are tuples faster than lists?"]
    assert [w["topic"] for w in fb.weak] == ["decorators"]                    # 'closures' crossed off
    assert fb.more_on[0]["topic"] == "Big-O"
    assert read_replies(fb, gmail, parse, NAMES) == [] and len(parsed_texts) == 1   # each reply read once


def test_questions_are_answered_in_the_next_lesson_then_marked():
    fb = Feedback()
    fb.ask("Why are tuples faster than lists?", DEC1)
    fb.want_more("Big-O", DEC1)
    seen = []
    answered = remember_part(your_questions=[QA(question="Why are tuples faster than lists?", answer="Immutable...")])
    l = LessonWriter(fake(learn_part(), practice_part(2), answered, seen=seen), "R", CUR, ROOT).write(
        2, feedback=fb, today=date(2026, 12, 2))
    assert seen[0][1]["reader_questions"] == ["Why are tuples faster than lists?"]
    assert "Big-O" in json.dumps(seen[0][1]["reader_weak_spots"])
    assert l.your_questions and fb.open_questions() == []


def test_unanswered_questions_send_remember_back():
    fb = Feedback()
    fb.ask("What is a closure?", DEC1)
    seen = []
    LessonWriter(fake(learn_part(), practice_part(2), remember_part(), seen=seen), "R", CUR, ROOT).write(
        2, feedback=fb, today=DEC1)
    assert [n for n, _ in seen][-1] == "RememberPart" and "answer all 1 questions" in seen[-1][1]["fix_these"][0]


def test_the_morning_run_reads_replies_before_writing():
    from jobagent.learn import daily
    from test_learn import FakeSES, FakeStore

    store, order = FakeStore(), []

    class W:
        def write(self, day, previous, feedback=None, today=None, parts=None):
            order.append(("write", feedback.open_questions()))
            return lesson(day)

    def inbox(fb):
        order.append(("inbox",))
        fb.ask("What is MRO?", DEC1)

    daily.run(store, W(), lambda l, d: b"%PDF", "me@example.com", DEC1, 100, FakeSES(), inbox=inbox)
    assert order == [("inbox",), ("write", ["What is MRO?"])]

    def broken(fb):
        raise RuntimeError("Gmail down")

    assert daily.run(store, W(), lambda l, d: b"%PDF", "me@example.com", date(2026, 12, 2), 100, FakeSES(),
                     inbox=broken).startswith("sent day 2")                       # a Gmail hiccup never costs the lesson


def test_study_suggests_by_day_and_mocks_wait_for_the_end():
    from jobagent.learn import study as st

    review, normal = {"type": "review"}, {"type": "learn"}
    assert st.suggest(review, date(2026, 12, 12), 0, "Ownership", False).action == "tell"      # no mocks yet
    assert all(a.action != "mock" for a in st.menu(st.suggest(review, date(2026, 12, 12), 0, "Ownership", False)))
    done = st.suggest(review, date(2027, 3, 13), 0, "Ownership", False, finished=True)
    assert done.action == "mock" and done.kind == "coding"
    assert st.suggest(normal, date(2027, 3, 13), 1, None, False, finished=True).kind == "behavioral"
    assert "mock" in [a.action for a in st.menu(done, finished=True)]
    sunday = st.suggest(normal, date(2026, 12, 13), 0, "Ownership", False)
    assert sunday.action == "story" and "Ownership" in sunday.label
    assert st.suggest(normal, date(2026, 12, 13), 0, "Ownership", True).action == "tell"   # story already written
    assert [a.action for a in st.menu(sunday)] == ["story", "tell", "progress"]
    assert st.course_day({"sent": {"1": "2026-12-04", "2": "2026-12-05"}}, date(2026, 12, 5), 100) == 2
    assert st.course_day({}, date(2026, 12, 5), 100) == 1


# ---- writing overnight at half price -----------------------------------------------------------------------------


class FakeBatches:
    def __init__(self, statuses, results=()):
        self.statuses, self.results_list, self.created, self.cancelled = list(statuses), list(results), [], []

    def create(self, requests):
        self.created.append(requests)
        return type("B", (), {"id": "batch_1"})()

    def retrieve(self, bid):
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return type("B", (), {"id": bid, "processing_status": status})()

    def cancel(self, bid):
        self.cancelled.append(bid)

    def results(self, bid):
        return self.results_list


class FakeClient:
    def __init__(self, batches):
        self.messages = type("M", (), {"batches": batches})()


def result(name, part):
    usage = type("U", (), {"input_tokens": 1000, "output_tokens": 2000, "cache_read_input_tokens": 0,
                           "cache_creation_input_tokens": 0, "server_tool_use": None})()
    msg = type("Msg", (), {"usage": usage, "stop_reason": "end_turn",
                           "content": [type("T", (), {"type": "text", "text": part.model_dump_json()})()]})()
    return type("R", (), {"custom_id": name, "result": type("Res", (), {"type": "succeeded", "message": msg})()})()


def test_overnight_submit_sends_three_parts_with_the_cheap_model_for_remember(tmp_path):
    from jobagent.learn import daily, overnight

    store = LocalStore(tmp_path)
    batches = FakeBatches(["in_progress"])
    w = LessonWriter(fake(learn_part()), "RECORD", CUR, ROOT)
    out = daily.submit_overnight(store, w, lambda wr, day, fb, t, st, prefix: overnight.submit(
        FakeClient(batches), wr, day, fb, t, st, prefix), DEC1, 100)
    assert out == "submitted day 1: batch batch_1"
    (requests,) = batches.created
    models = {r["custom_id"]: r["params"]["model"] for r in requests}
    assert models == {"LEARN": "claude-sonnet-5-5", "PRACTICE": "claude-sonnet-5-5", "REMEMBER": "claude-haiku-5-5"}
    assert all(r["params"]["output_config"]["format"]["type"] == "json_schema" for r in requests)
    assert json.loads(store.get_bytes("learning/ai-engineer-100/pending.json"))["day"] == 1


def test_collect_returns_the_parts_or_nothing_when_late_or_stale(tmp_path):
    from jobagent.learn import overnight

    store, prefix = LocalStore(tmp_path), "learning/c/"
    store.put_bytes(prefix + "pending.json", json.dumps({"day": 2, "date": "2026-12-02", "batch": "b",
                                                         "models": overnight.PART_MODELS}).encode())
    ready = FakeBatches(["in_progress", "ended"], [result("LEARN", learn_part()), result("REMEMBER", remember_part())])
    parts = overnight.collect(FakeClient(ready), store, prefix, 2, date(2026, 12, 2), sleep=lambda s: None)
    assert set(parts) == {"LEARN", "REMEMBER"}                         # PRACTICE missing: written directly later
    assert overnight.collect(FakeClient(ready), store, prefix, 2, date(2026, 12, 2)) == {}   # used up
    store.put_bytes(prefix + "pending.json", json.dumps({"day": 3, "date": "2026-12-03", "batch": "b",
                                                         "models": overnight.PART_MODELS}).encode())
    late = FakeBatches(["in_progress"])
    assert overnight.collect(FakeClient(late), store, prefix, 3, date(2026, 12, 3), wait_minutes=1, poll_seconds=30,
                             sleep=lambda s: None) == {} and late.cancelled == ["b"]
    assert overnight.collect(FakeClient(late), store, prefix, 4, date(2026, 12, 4)) == {}    # a different day


def test_parts_from_the_batch_are_not_written_again():
    seen = []
    LessonWriter(fake(learn_part(), practice_part(2), remember_part(), seen=seen), "R", CUR, ROOT).write(
        2, parts={"LEARN": learn_part(), "REMEMBER": remember_part()})
    assert [n for n, _ in seen] == ["PracticePart"]


def test_the_cheap_model_writes_the_remember_part(monkeypatch):
    from jobagent.learn import lesson as lesson_mod
    from jobagent.learn.lesson import LearnPart, RememberPart, claude_call

    models = []
    monkeypatch.setattr("jobagent.llm.parse", lambda client, **kw: models.append(kw["model"]))
    call = claude_call(None)
    call("s", "c", LearnPart)
    call("s", "c", RememberPart)
    assert models == ["claude-sonnet-5-5", "claude-haiku-5-5"]


def test_reviewer_items_it_calls_fine_are_dropped():
    from jobagent.learn.quality import real

    issues = [Issue(part="REMEMBER", where="tricky 2", problem="Claims B006 catches it; that is correct. No error.",
                    correction="none", severity="minor"),
              Issue(part="LEARN", where="types", problem="Says X | None replaces Optional; Optional still works.",
                    correction="Say it's the newer style.", severity="minor")]
    assert [i.where for i in real(issues)] == ["types"]
