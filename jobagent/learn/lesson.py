"""One day of the 100-day course: Claude writes it in three parts; code checks it before it's rendered.

LEARN     the teaching: a hook, sections from basic to advanced, diagrams, code, common mistakes
PRACTICE  today's build (by hand), the decision log, the DSA pattern with a worked example, hints for today's
          NeetCode problems and full solutions to yesterday's
REMEMBER  "would you use this here?" scenarios, tricky questions, interview questions, flashcards, recap, glossary

Code decides what Claude can't be trusted to: which NeetCode problems are today's (all 150 in order, 2 a day),
which earlier flashcards come back for spaced repetition, and, on ApplyPilot days, the real source files to teach
from. Checks: Python must parse, links must be on the checked list, each part must be long enough for the
18-25 page lesson, and the required pieces must be there. Only a failing part is written again.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Callable

import yaml
from pydantic import BaseModel, Field

CURRICULUM = Path(__file__).with_name("curriculum.yaml")
ROOT = Path(__file__).resolve().parent.parent.parent
# Words per part (text only): together about 7,000-9,500 words, i.e. 18-25 pages with the diagrams and code.
PART_WORDS = {"LEARN": (2400, 4500), "PRACTICE": (1100, 3000), "REMEMBER": (1000, 2500)}
SOFT = "this part is"   # length problems: worth one rewrite, never worth losing the review
SPACED_GAPS = (1, 3, 7, 14, 30)   # days back that come up again for review
CODE_CHARS = 28000                # how much of ApplyPilot's source a deep-dive lesson may read


# ---- the curriculum and the NeetCode schedule -------------------------------------------------------------------


def load_curriculum(path: Path = CURRICULUM) -> dict:
    return yaml.safe_load(path.read_text())


def day_plan(curriculum: dict, day: int) -> dict:
    for d in curriculum["days"]:
        if d["day"] == day:
            return d
    raise KeyError(f"no day {day} in the curriculum (it has {len(curriculum['days'])})")


def neetcode_order(curriculum: dict) -> list[tuple[str, str]]:
    return [(pattern, p) for pattern, problems in curriculum["neetcode150"].items() for p in problems]


def dsa_schedule(curriculum: dict, per_day: int = 2) -> dict[int, list[tuple[str, str]]]:
    """Day -> its NeetCode problems: 2 a day in NeetCode's order on study days; review days get none (you redo
    the week's instead). All 150 take about 75 study days; after that, study days revisit them from the start,
    solved again from scratch."""
    problems = neetcode_order(curriculum)
    out: dict[int, list[tuple[str, str]]] = {}
    i = 0
    for d in curriculum["days"]:
        if d["type"] == "review":
            out[d["day"]] = []
            continue
        out[d["day"]] = [problems[(i + k) % len(problems)] for k in range(per_day)]
        i += per_day
    return out


def dsa_for(curriculum: dict, day: int) -> dict:
    """Today's problems, yesterday's (whose solutions today explains), and on review days the week's to redo."""
    sched = dsa_schedule(curriculum)
    total = len(neetcode_order(curriculum))
    done_before = sum(len(v) for d, v in sched.items() if d < day)
    week = [p for d in range(max(1, day - 6), day) for p in sched.get(d, [])]
    today = sched.get(day, [])
    return {"today": today, "yesterday": sched.get(day - 1, []), "redo": week if not today else [],
            "revisit": bool(today) and done_before >= total,
            "pattern": today[0][0] if today else (week[-1][0] if week else "Big-O and problem-solving")}


def principle_for(curriculum: dict, day: int) -> str | None:
    """The Leadership Principle of the week, on the first day of each week (1, 8, 15 ...)."""
    lps = curriculum.get("leadership_principles") or []
    if (day - 1) % 7:
        return None
    week = (day - 1) // 7
    return lps[week] if week < len(lps) else None


def source_files(plan: dict, root: Path = ROOT, limit: int = CODE_CHARS) -> str:
    """The real ApplyPilot files a deep-dive day teaches from, trimmed to fit."""
    parts, used = [], 0
    for rel in plan.get("code") or []:
        path = root / rel
        if not path.exists():
            continue
        text = path.read_text(errors="replace")
        room = max(0, limit - used)
        if room < 500:
            break
        chunk = text if len(text) <= room else text[:room] + "\n# ... (trimmed)"
        parts.append(f"===== {rel} =====\n{chunk}")
        used += len(chunk)
    return "\n\n".join(parts)


# ---- the lesson's shape ---------------------------------------------------------------------------------------


class Node(BaseModel):
    label: str = Field(description="2-5 words")
    detail: str = Field("", description="optional, under 12 words")
    icon: str = Field("", description="optional single emoji that makes the picture friendlier")


class Message(BaseModel):
    from_actor: int = Field(description="index into actors")
    to_actor: int
    text: str = Field(description="under 8 words")


class Edge(BaseModel):
    from_node: int = Field(description="index into nodes")
    to_node: int
    label: str = Field("", description="under 5 words, or empty")


class Diagram(BaseModel):
    kind: str = Field(description="one of: steps (a process, 3-6 nodes), layers (a stack, top calls bottom, 3-5 nodes), "
                                  "sequence (who sends what to whom: actors + messages), graph (an architecture or "
                                  "data-flow picture: nodes + edges, 3-9 nodes; use for system design), compare (a "
                                  "small table: columns + rows)")
    caption: str = Field(description="one sentence saying what the picture shows")
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list, description="for graph")
    actors: list[str] = Field(default_factory=list, description="for sequence")
    messages: list[Message] = Field(default_factory=list, description="for sequence")
    columns: list[str] = Field(default_factory=list, description="for compare: 2-4 headings")
    rows: list[list[str]] = Field(default_factory=list, description="for compare: 3-6 rows, one cell per column")


class Code(BaseModel):
    language: str = Field(description="python, sql, bash, typescript, tsx, yaml, json, dockerfile, hcl or text")
    filename: str = Field("", description="file name, or empty")
    code: str = Field(description="complete and runnable where possible; under 45 lines")
    walkthrough: list[str] = Field(default_factory=list, description="2-5 short notes explaining the code")


class Section(BaseModel):
    heading: str
    level: str
    text: str
    analogy: str | None = None
    diagram: Diagram | None = None
    code: Code | None = None
    try_it: str | None = None


class Gotcha(BaseModel):
    mistake: str = Field(description="a common mistake or misconception, one sentence")
    why: str = Field(description="why it bites, 1-2 sentences")
    fix: str = Field(description="what to do instead, 1-2 sentences")


class Solved(BaseModel):
    problem: str
    approach: str = Field(description="the idea in plain words first, then the trick; 80-160 words")
    code: Code
    complexity: str


class Hint(BaseModel):
    problem: str
    hint: str = Field(description="a nudge towards the pattern, NOT the solution; 1-3 sentences")


class Scenario(BaseModel):
    situation: str = Field(description="a concrete situation, ideally travel or sports tech, 1-3 sentences")
    verdict: str = Field(description="Use it / Don't use it / It depends")
    why: str = Field(description="the reasoning an expert would give, 2-4 sentences")


class QA(BaseModel):
    question: str
    answer: str = Field(description="a strong, specific answer, 2-5 sentences")


class Term(BaseModel):
    term: str
    meaning: str = Field(description="one plain sentence")


class Link(BaseModel):
    title: str
    url: str


class Behavioral(BaseModel):
    principle: str
    in_plain_words: str = Field(description="what the principle means, 60-120 words, with a tech example")
    what_they_probe: list[str] = Field(description="3-4 things interviewers listen for")
    questions: list[str] = Field(description="3 real-style questions for this principle")
    story_from_your_record: str = Field(description="a STAR outline (Situation, Task, Action, Result) built ONLY "
                                                    "from true facts in the reader's record, with the parts only the "
                                                    "reader can fill marked 'you add: ...'; 120-220 words")
    mistakes: list[str] = Field(description="3 common mistakes candidates make with this principle")


class Spaced(BaseModel):
    from_day: int
    question: str
    answer: str


class Lesson(BaseModel):
    title: str
    subtitle: str
    hook: str
    why_it_matters: str
    you_already_know: str
    sections: list[Section]
    gotchas: list[Gotcha]
    build_goal: str
    build_steps: list[str]
    build_code: list[Code]
    build_check: str
    decision_log: list[str]
    dsa_pattern: str
    dsa_example: Solved
    dsa_hints: list[Hint]
    yesterday: list[Solved]
    would_you_use: list[Scenario]
    tricky: list[QA]
    interview_questions: list[QA]
    flashcards: list[QA]
    recap: list[str]
    glossary: list[Term]
    further_reading: list[Link]
    tomorrow: str
    weak_spots: list[QA] = Field(default_factory=list)
    your_questions: list[QA] = Field(default_factory=list)
    behavioral: list[Behavioral] = Field(default_factory=list)
    unseen: list[Hint] = Field(default_factory=list)
    spaced: list[Spaced] = Field(default_factory=list)   # added by code, not Claude
    resolve: list[str] = Field(default_factory=list)     # stuck problems to re-solve today (code)
    corrections: list[str] = Field(default_factory=list)  # minor fixes from the reviewer (code)


# ---- what Claude fills in: three parts (one schema this size is too complex for strict outputs) ---------------


class Pic(Diagram):
    section: int = Field(description="number of the section this picture belongs to (1 = first)")


class Snippet(Code):
    section: int = Field(description="number of the section this code belongs to (1 = first)")


class Part(BaseModel):
    heading: str
    level: str = Field(description="basic, intermediate or advanced")
    text: str = Field(description="the teaching, 250-380 words, Markdown paragraphs and lists; plain words first, then "
                                  "the precise technical version; concrete travel or sports examples")
    analogy: str = Field(description="an everyday comparison in 1-3 sentences, or empty")
    try_it: str = Field(description="a 2-5 minute thing to try right now, or empty")


class LearnPart(BaseModel):
    title: str
    subtitle: str = Field(description="one sentence: what you'll be able to do after today")
    hook: str = Field(description="80-150 words: a short real-feeling story or puzzle (travel or sports) that makes "
                                  "today's topic matter")
    why_it_matters: str = Field(description="under 140 words: why AI engineers and top companies care; how it's tested")
    you_already_know: str = Field(description="under 100 words: what this builds on (earlier days, the reader's record)")
    sections: list[Part] = Field(description="6-7 sections, from basic to advanced; the last one or two go deep "
                                             "enough for a strong-company interview")
    pictures: list[Pic] = Field(description="5-7 diagrams, each attached to a section; at least 2 different kinds")
    snippets: list[Snippet] = Field(description="3-5 code examples attached to sections, under 35 lines each")
    gotchas: list[Gotcha] = Field(description="5-6 common mistakes and misconceptions")


class PracticePart(BaseModel):
    build_goal: str = Field(description="today's step on the project, one sentence")
    build_steps: list[str] = Field(description="5-8 steps to do BY HAND, one or two sentences each")
    build_code: list[Code] = Field(description="1-3 starter files or key pieces (not the whole answer), under 40 lines")
    build_check: str = Field(description="how to tell it works: a command and the expected output")
    decision_log: list[str] = Field(description="3 'why X and not Y?' questions about today's build for the reader to "
                                                "answer in their decision log")
    dsa_pattern: str = Field(description="250-400 words teaching today's DSA pattern from zero: when to recognise it, "
                                         "the template, common variations")
    dsa_example: Solved = Field(description="a worked example of the pattern that is NOT one of today's problems")
    dsa_hints: list[Hint] = Field(description="one hint for each of today's problems, in order")
    yesterday: list[Solved] = Field(description="a full solution for each of yesterday's problems, in order")
    unseen: list[Hint] = Field(description="ONLY on review days: exactly 2 well-known LeetCode problems that are NOT "
                                           "in NeetCode 150 (exact LeetCode titles), on this week's patterns, for a "
                                           "timed 25-minute unseen practice, each with a hint; otherwise empty")


class RememberPart(BaseModel):
    would_you_use: list[Scenario] = Field(description="5 scenarios: would you use today's idea here, or not?")
    tricky: list[QA] = Field(description="6 tricky questions that catch shallow understanding")
    interview_questions: list[QA] = Field(description="5 questions as a strong company would ask them, with answers")
    flashcards: list[QA] = Field(description="10 short flashcards (one fact each) for spaced repetition")
    recap: list[str] = Field(description="6 one-line takeaways")
    glossary: list[Term] = Field(description="8-12 terms")
    further_reading: list[Link] = Field(description="3-5 links, ONLY from the allowed list")
    tomorrow: str = Field(description="one sentence teasing tomorrow's topic")
    weak_spots: list[QA] = Field(description="2-4 short re-teach items (question + clear explanation) for the "
                                             "reader's weak spots given in reader_weak_spots; empty when none")
    behavioral: list[Behavioral] = Field(description="exactly one item when leadership_principle is given, "
                                                     "otherwise empty")
    your_questions: list[QA] = Field(description="a clear, complete answer (with a small example where it helps) to "
                                                 "each question in reader_questions, in order; empty when none")


SYSTEM = """You are a world-class teacher and a senior AI engineer who has hired engineers at top companies. You are
writing one day of a 100-day course that takes the reader from rusty fundamentals to the level of an Applied /
Agentic AI Engineer or Forward Deployed Engineer at a strong company. The reader reads your lesson as an 18-25 page
PDF at 7 a.m., then spends about 3 hours practising (DSA by hand, building by hand).

GOALS: {internship} {career}
READER: {reader}

How to teach:
- Start every idea in plain words a beginner understands, then make it precise and technical, then go deep enough
  for a strong-company interview. Never stop at the basics.
- Make it stick: concrete travel and sports-tech examples, analogies, surprising facts, "why does this work?",
  common mistakes, and contrasts ("X vs Y: when each wins").
- Make it engaging and visual: varied diagrams (steps, layers, sequence, graph for architectures, compare tables),
  short paragraphs, emoji icons on diagram nodes where they help. Never boring, never condescending, no filler.
- Code must be correct and runnable (Python 3.12 unless the topic needs another language), clean, typed, and
  idiomatic. No secrets in code: read keys from environment variables.
- The reader builds the projects BY HAND, so give steps, starter code and checks, not the finished project.
- Be honest about trade-offs and about what AI tools do well and badly.
- "you_already_know" uses only facts from the reader's RECORD or earlier days; never invent experience.
- further_reading: only URLs from ALLOWED LINKS, copied exactly.
- The lesson is written in three parts: LEARN, PRACTICE and REMEMBER. Write only the part asked for.

PROJECTS:
{projects}

READER'S RECORD:
{record}

ALLOWED LINKS:
{links}"""

Call = Callable[[str, str, type], BaseModel]  # (system, content, schema) -> filled schema
SCHEMAS = {"LEARN": LearnPart, "PRACTICE": PracticePart, "REMEMBER": RememberPart}
# Which model writes each part: the cheapest model for flashcards and quizzes (the reviewer still checks them).
PART_MODELS = {"LEARN": "claude-sonnet-5-5", "PRACTICE": "claude-sonnet-5-5", "REMEMBER": "claude-haiku-5-5"}


def text_words(value) -> int:
    """Words of text in any model or structure (not the field names)."""
    if isinstance(value, BaseModel):
        value = value.model_dump()
    if isinstance(value, str):
        return len(re.findall(r"\w+", value))
    if isinstance(value, dict):
        return sum(text_words(v) for v in value.values())
    if isinstance(value, list):
        return sum(text_words(v) for v in value)
    return 0


words = text_words


def assemble(learn: LearnPart, practice: PracticePart, remember: RememberPart) -> Lesson:
    sections = []
    for i, p in enumerate(learn.sections, 1):
        pic = next((x for x in learn.pictures if x.section == i), None)
        snip = next((x for x in learn.snippets if x.section == i), None)
        sections.append(Section(
            heading=p.heading, level=p.level, text=p.text, analogy=p.analogy or None, try_it=p.try_it or None,
            diagram=Diagram(**pic.model_dump(exclude={"section"})) if pic else None,
            code=Code(**snip.model_dump(exclude={"section"})) if snip else None))
    return Lesson(title=learn.title, subtitle=learn.subtitle, hook=learn.hook, why_it_matters=learn.why_it_matters,
                  you_already_know=learn.you_already_know, sections=sections, gotchas=learn.gotchas,
                  **practice.model_dump(), **remember.model_dump())


LEVELS = ("basic", "intermediate", "advanced")
KINDS = ("steps", "layers", "sequence", "graph", "compare")


def _codes(lesson: Lesson) -> list[tuple[str, Code]]:
    """Every code block, tagged with the part that wrote it."""
    return ([("LEARN", s.code) for s in lesson.sections if s.code]
            + [("PRACTICE", c) for c in lesson.build_code]
            + [("PRACTICE", lesson.dsa_example.code)] + [("PRACTICE", y.code) for y in lesson.yesterday])


def check(lesson: Lesson, dsa: dict, parts: dict[str, BaseModel] | None = None, *, review_day: bool = False,
          principle: str | None = None, neetcode: set[str] | None = None) -> list[str]:
    """Problems with a lesson, each tagged with the part that must be rewritten; empty when it may be sent."""
    for s in lesson.sections:
        s.level = s.level.strip().lower() if s.level.strip().lower() in LEVELS else "intermediate"
        if s.diagram and s.diagram.kind.strip().lower() not in KINDS:
            s.diagram = None
        elif s.diagram:
            s.diagram.kind = s.diagram.kind.strip().lower()
    problems = []
    for part, c in _codes(lesson):
        c.language = (c.language or "text").strip().lower()
        if c.language == "python":
            try:
                ast.parse(c.code)
            except SyntaxError as e:
                problems.append(f"{part}: Python in {c.filename or 'a code block'} doesn't parse: {e.msg} "
                                f"(line {e.lineno})")
    for name, part in (parts or {}).items():
        lo, hi = PART_WORDS[name]
        n = text_words(part)
        if n < lo:
            problems.append(f"{name}: this part is {n} words; write {lo}-{hi} (the lesson must be 18-25 pages)")
        elif n > hi:
            problems.append(f"{name}: this part is {n} words; keep it under {hi}")
    if len(lesson.sections) < 6:
        problems.append("LEARN: use at least 6 sections, from basic to advanced")
    if sum(bool(s.diagram) for s in lesson.sections) < 4:
        problems.append("LEARN: include at least 4 diagrams, attached to sections")
    for s in lesson.sections:
        d = s.diagram
        if d and d.kind == "sequence" and any(max(m.from_actor, m.to_actor) >= len(d.actors) for m in d.messages):
            problems.append(f"LEARN: diagram in '{s.heading}' points to an actor that doesn't exist")
        if d and d.kind == "graph" and any(max(e.from_node, e.to_node) >= len(d.nodes) for e in d.edges):
            problems.append(f"LEARN: diagram in '{s.heading}' has an edge to a node that doesn't exist")
    if len(lesson.yesterday) != len(dsa["yesterday"]):
        problems.append(f"PRACTICE: give exactly {len(dsa['yesterday'])} solutions for yesterday's problems")
    if len(lesson.dsa_hints) != len(dsa["today"]):
        problems.append(f"PRACTICE: give exactly {len(dsa['today'])} hints for today's problems")
    if len(lesson.flashcards) < 8:
        problems.append("REMEMBER: write at least 8 flashcards")
    if len(lesson.would_you_use) < 3 or len(lesson.tricky) < 4:
        problems.append("REMEMBER: at least 3 'would you use it' scenarios and 4 tricky questions")
    if review_day and len(lesson.unseen) != 2:
        problems.append("PRACTICE: a review day needs exactly 2 unseen problems")
    in_150 = [u.problem for u in lesson.unseen if u.problem.strip().lower() in {n.lower() for n in neetcode or set()}]
    if in_150:
        problems.append(f"PRACTICE: unseen problems must not be from NeetCode 150: {', '.join(in_150)}")
    if not review_day and lesson.unseen:
        lesson.unseen = []  # only review days get a timed unseen set
    if principle and len(lesson.behavioral) != 1:
        problems.append(f"REMEMBER: give exactly one behavioral item for '{principle}'")
    if not principle and lesson.behavioral:
        lesson.behavioral = []
    return problems


def clean_links(lesson: Lesson, allowed: set[str]) -> None:
    """Drop any link that isn't on the checked list (never send a made-up URL)."""
    lesson.further_reading = [x for x in lesson.further_reading if x.url in allowed]


def spaced_review(day: int, previous: Callable[[int], Lesson | None], per_day: int = 2,
                  prefer: set[int] | None = None) -> list[Spaced]:
    """Flashcards from 1, 3, 7, 14 and 30 days ago, so each idea comes back just as it's being forgotten. Days
    whose quiz you scored low on (prefer) come back with more cards."""
    out = []
    for gap in SPACED_GAPS:
        earlier = day - gap
        per_day_here = per_day + 2 if earlier in (prefer or set()) else per_day
        if earlier < 1:
            continue
        lesson = previous(earlier)
        if lesson is None or not lesson.flashcards:
            continue
        cards = lesson.flashcards
        for k in range(min(per_day_here, len(cards))):
            card = cards[(day * 3 + k) % len(cards)]  # consecutive cards from a start that moves each day
            if card.question not in {s.question for s in out}:
                out.append(Spaced(from_day=earlier, question=card.question, answer=card.answer))
    return out


class LessonWriter:
    def __init__(self, call: Call, record: str, curriculum: dict | None = None, root: Path = ROOT,
                 reviewer=None, run_code: bool = False):
        self.call, self.root, self.reviewer, self.run_code = call, root, reviewer, run_code
        self.curriculum = curriculum or load_curriculum()
        self.allowed = set(self.curriculum.get("allowed_links") or [])
        goals = self.curriculum.get("goals") or {}
        projects = "\n".join(f"- {v}" for v in (self.curriculum.get("projects") or {}).values())
        self.system = SYSTEM.format(record=record, projects=projects, links="\n".join(sorted(self.allowed)),
                                    internship=goals.get("internship", ""), career=goals.get("career", ""),
                                    reader=self.curriculum.get("reader", ""))

    def content(self, day: int, weak: dict | None = None, questions: list[str] | None = None) -> dict:
        plan = day_plan(self.curriculum, day)
        dsa = dsa_for(self.curriculum, day)
        days = self.curriculum["days"]
        content = {
            "day": day, "of": len(days), "plan": plan,
            "earlier_days": [f"Day {d['day']}: {d['title']}" for d in days if d["day"] < day][-20:],
            "next_day": next((d["title"] for d in days if d["day"] == day + 1), "the end of the course"),
            "dsa_today": [f"{p} ({pat})" for pat, p in dsa["today"]],
            "dsa_today_is_revisit": dsa["revisit"],
            "dsa_yesterday": [f"{p} ({pat})" for pat, p in dsa["yesterday"]],
            "dsa_redo_this_week": [p for _, p in dsa["redo"]],
            "dsa_pattern": dsa["pattern"],
            "today_is_review_day": plan["type"] == "review",
        }
        if weak:
            content["reader_weak_spots"] = weak
        if questions:
            content["reader_questions"] = questions
        principle = principle_for(self.curriculum, day)
        if principle:
            content["leadership_principle"] = principle
        if principle or weak:
            content["length_note"] = ("This lesson also carries a Leadership Principle section and/or a weak-spot "
                                      "re-teach, so keep LEARN to 6 sections to stay within 25 pages.")
        if plan["type"] == "review":
            content["note"] = ("A review day: re-teach this week's ideas from a new angle, connect them, and quiz hard. "
                               "No new NeetCode problems today: the reader redoes this week's from memory.")
        code = source_files(plan, self.root)
        if code:
            content["applypilot_source"] = code
            content["note"] = ("An 'own your ApplyPilot' day: teach from the real source below. Explain what each part "
                               "does, why it was designed that way, the alternatives and their trade-offs, and the "
                               "questions an interviewer would ask about it. Quote short pieces of the real code.")
        return content

    def first_requests(self, day: int, feedback=None, today=None) -> dict[str, str]:
        """The three parts' requests, for sending together (the overnight batch). Without LEARN's headings yet,
        PRACTICE and REMEMBER follow the day's planned concepts."""
        from datetime import date as _date

        base = self._base(day, feedback, today or _date.today())
        return {name: json.dumps({**base, "write": name}, ensure_ascii=False) for name in SCHEMAS}

    def _base(self, day: int, feedback, today) -> dict:
        titles = {d["day"]: d["title"] for d in self.curriculum["days"]}
        weak = feedback.weak_spots(today, titles) if feedback else {}
        asked = feedback.open_questions() if feedback else []
        return self.content(day, weak, asked)

    def write(self, day: int, previous: Callable[[int], Lesson | None] = lambda d: None, feedback=None,
              today=None, parts: dict[str, BaseModel] | None = None) -> Lesson:
        """Write, check, run the examples, review, and rewrite only what fails (at most 3 rounds in all).
        parts: already-written parts (from the overnight batch); only missing or failing ones are written here."""
        from datetime import date as _date

        today = today or _date.today()
        dsa = dsa_for(self.curriculum, day)
        plan = day_plan(self.curriculum, day)
        principle = principle_for(self.curriculum, day)
        asked = feedback.open_questions() if feedback else []
        base = self._base(day, feedback, today)
        neetcode = {p for _, p in neetcode_order(self.curriculum)}
        schemas = SCHEMAS
        parts = dict(parts or {})
        problems: list[str] = []
        corrections: list[str] = []
        reviewed = False
        for attempt in range(3):
            redo = {p.split(":", 1)[0] for p in problems} & set(schemas)
            for name, schema in schemas.items():
                if name in parts and name not in redo:
                    continue
                content = {**base, "write": name}
                if name != "LEARN" and "LEARN" in parts:
                    content["today_sections"] = [s.heading for s in parts["LEARN"].sections]
                mine = [p for p in problems if p.startswith(name)]
                if mine:
                    content["fix_these"] = mine
                parts[name] = self.call(self.system, json.dumps(content, ensure_ascii=False), schema)
            lesson = assemble(parts["LEARN"], parts["PRACTICE"], parts["REMEMBER"])
            clean_links(lesson, self.allowed)
            problems = check(lesson, dsa, parts, review_day=plan["type"] == "review", principle=principle,
                             neetcode=neetcode)
            if asked and len(lesson.your_questions) < len(asked):
                problems.append(f"REMEMBER: answer all {len(asked)} questions in reader_questions")
            problems = [p for p in problems if SOFT not in p]  # length is guided by the prompt, never paid to fix
            hard = [p for p in problems if SOFT not in p]
            if not hard and self.run_code:
                from .quality import run_examples

                hard = run_examples(lesson)
            if not hard and self.reviewer is not None and not reviewed:
                from .quality import review_text

                reviewed = True
                from .quality import real

                issues = real(self.reviewer(review_text(lesson)).issues)
                hard = [f"{i.part}: the reviewer found an error in {i.where}: {i.problem} Correct: {i.correction}"
                        for i in issues if i.severity == "error"]
                corrections = [f"{i.where}: {i.correction}" for i in issues if i.severity == "minor"]
            problems = hard + [p for p in problems if SOFT in p]
            if not problems:
                break
        else:
            # A lesson with a small flaw still teaches; the flaws are listed at its end rather than losing the day.
            lesson.recap.append("(Note from ApplyPilot's checks: " + "; ".join(problems) + ".)")
        lesson.corrections = corrections
        lesson.spaced = spaced_review(day, previous, prefer=feedback.low_score_days() if feedback else set())
        lesson.resolve = feedback.resolve_today(today) if feedback else []
        if feedback and lesson.your_questions:
            feedback.mark_answered(asked, day)
        return lesson


def claude_call(client, model: str | None = None, models: dict[str, str] | None = None) -> Call:
    """Claude for each part: models maps part names to models (PART_MODELS by default); model overrides all."""
    from ..llm import parse

    by_schema = {SCHEMAS[k]: v for k, v in (models or PART_MODELS).items()}

    def call(system: str, content: str, schema: type) -> BaseModel:
        return parse(client, model=model or by_schema.get(schema, "claude-sonnet-5-5"), schema=schema, system=system,
                     content=content, max_tokens=16000, effort="medium", cache_system=True, step="daily lesson")

    return call
