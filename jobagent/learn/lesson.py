"""One day's lesson: Claude writes it in a fixed structure; code checks it before it's rendered.

The structure makes every lesson the same shape: plain words first, then the technical detail; an analogy, a
diagram, code you can run, the day's step on the running project, exercises (solutions at the back), one
interview problem, interview questions and a glossary. Checks: Python code must at least parse, links must be on
the curriculum's list of checked pages, and the lesson must be long enough for 10-15 pages. A lesson that fails is
sent back once with the reasons.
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
MIN_WORDS, MAX_WORDS = 2600, 4800   # about 10-15 pages with the diagrams, code and the career corner


# ---- the curriculum -----------------------------------------------------------------------------------------------


def load_curriculum(path: Path = CURRICULUM) -> dict:
    return yaml.safe_load(path.read_text())


def day_plan(curriculum: dict, day: int) -> dict:
    for d in curriculum["days"]:
        if d["day"] == day:
            return d
    raise KeyError(f"no day {day} in the curriculum (it has {len(curriculum['days'])})")


# ---- the lesson's shape (what Claude fills in) -------------------------------------------------------------------


class Node(BaseModel):
    label: str = Field(description="2-5 words")
    detail: str | None = Field(None, description="optional, under 12 words")


class Message(BaseModel):
    from_actor: int = Field(description="index into actors")
    to_actor: int
    text: str = Field(description="under 8 words")


class Diagram(BaseModel):
    kind: str = Field(
        description="one of steps, layers, sequence, compare. "
                    "steps: a left-to-right process (3-6 nodes); layers: a stack, top calls bottom (3-5 nodes); "
                    "sequence: who sends what to whom (2-4 actors, 3-8 messages); compare: a small table")
    caption: str = Field(description="one sentence saying what the picture shows")
    nodes: list[Node] = Field(default_factory=list, description="for steps and layers")
    actors: list[str] = Field(default_factory=list, description="for sequence")
    messages: list[Message] = Field(default_factory=list, description="for sequence")
    columns: list[str] = Field(default_factory=list, description="for compare: 2-4 headings")
    rows: list[list[str]] = Field(default_factory=list, description="for compare: 3-6 rows, one cell per column")


class Code(BaseModel):
    language: str = Field(description="python, sql, bash, typescript, tsx, yaml, json, dockerfile or text")
    filename: str | None = None
    code: str = Field(description="complete and runnable where possible; under 45 lines")
    walkthrough: list[str] = Field(default_factory=list, description="2-5 short notes explaining the code")


class Section(BaseModel):
    heading: str
    level: str = Field(description="basic, intermediate or advanced")
    text: str = Field(description="the teaching text, Markdown paragraphs and lists; plain words before jargon")
    analogy: str | None = Field(None, description="an everyday comparison, when it helps")
    diagram: Diagram | None = None
    code: Code | None = None
    try_it: str | None = Field(None, description="a 2-minute thing to try right now")


class Exercise(BaseModel):
    level: str = Field(description="basic, intermediate or advanced")
    question: str
    hint: str
    solution: str = Field(description="a worked solution under 120 words; code in Markdown fences if needed")


class Interview(BaseModel):
    pattern: str
    problem: str = Field(description="a classic interview problem for the pattern, stated fully")
    approach: str = Field(description="the idea in plain words, then the trick")
    code: Code
    complexity: str = Field(description="time and space, with one sentence why")


class QA(BaseModel):
    question: str
    answer: str = Field(description="a strong 2-4 sentence answer")


class Term(BaseModel):
    term: str
    meaning: str = Field(description="one plain sentence")


class Link(BaseModel):
    title: str
    url: str


class Career(BaseModel):
    role: str = Field(description="the day's role spotlight")
    day_in_the_role: str = Field(description="under 90 words: a normal day, concretely (who they talk to, what they ship)")
    why_ai_cant_replace_it: str = Field(description="under 90 words, honest: what stays human, what AI will take over")
    how_today_is_used: str = Field(description="under 60 words: how today's skill shows up in this role")
    internship_angle: str = Field(description="under 90 words: how a student gets a summer internship near this role: "
                                              "titles to search, what interviews test, one concrete step this week")
    ask_yourself: str = Field(description="one reflection question to discover whether you'd enjoy this work")


class Lesson(BaseModel):
    title: str
    subtitle: str = Field(description="one sentence: what you'll be able to do after today")
    why_it_matters: str = Field(description="1-2 paragraphs: why AI / FDE teams care, tied to the reader's goal")
    you_already_know: str = Field(description="what from the reader's own record this builds on (only facts given)")
    sections: list[Section] = Field(description="5-8 sections, from basic to advanced")
    project_goal: str = Field(description="today's step on Brightline Support Copilot, one sentence")
    project_steps: list[str] = Field(description="4-8 numbered build steps")
    project_code: list[Code] = Field(description="1-3 files for today's step")
    project_check: str = Field(description="how to tell it works: a command and the expected output")
    exercises: list[Exercise] = Field(description="exactly 4: 2 basic, 1 intermediate, 1 advanced")
    interview: Interview
    interview_questions: list[QA] = Field(description="3 questions an interviewer would ask about today's topic")
    recap: list[str] = Field(description="5-7 one-line takeaways")
    glossary: list[Term] = Field(description="6-10 terms")
    further_reading: list[Link] = Field(description="2-4 links, ONLY from the allowed list")
    tomorrow: str = Field(description="one sentence teasing tomorrow's topic")
    career_corner: Career


# ---- what Claude actually fills in: two smaller parts (one big schema is too complex for strict outputs) --------


class Pic(Diagram):
    section: int = Field(description="number of the section this picture belongs to (1 = first)")


class Snippet(BaseModel):
    section: int = Field(description="number of the section this code belongs to (1 = first)")
    language: str = Field(description="python, sql, bash, typescript, tsx, yaml, json, dockerfile or text")
    filename: str = Field(description="file name, or empty")
    code: str = Field(description="complete and runnable where possible; under 45 lines")
    walkthrough: list[str] = Field(description="2-5 short notes explaining the code")


class Part(BaseModel):
    heading: str
    level: str = Field(description="basic, intermediate or advanced")
    text: str = Field(description="the teaching text, 150-300 words, Markdown paragraphs and lists; plain words first")
    analogy: str = Field(description="an everyday comparison in 1-2 sentences, or empty")
    try_it: str = Field(description="a 2-minute thing to try right now, 1-2 sentences, or empty")


class LearnPart(BaseModel):
    title: str
    subtitle: str = Field(description="one sentence: what you'll be able to do after today")
    why_it_matters: str = Field(description="one paragraph, under 120 words, tied to the reader's two goals")
    you_already_know: str = Field(description="under 90 words: what from the reader's record this builds on (only facts given)")
    sections: list[Part] = Field(description="exactly 5 or 6 sections, from basic to advanced")
    pictures: list[Pic] = Field(description="3-4 diagrams, each attached to a section")
    snippets: list[Snippet] = Field(description="2-3 code examples, each attached to a section, under 30 lines each")
    recap: list[str] = Field(description="5 one-line takeaways")
    glossary: list[Term] = Field(description="6-8 terms")
    further_reading: list[Link] = Field(description="2-4 links, ONLY from the allowed list")
    tomorrow: str = Field(description="one sentence teasing tomorrow's topic")


class PracticePart(BaseModel):
    project_goal: str = Field(description="today's step on Brightline Support Copilot, one sentence")
    project_steps: list[str] = Field(description="4-6 build steps, one sentence each")
    project_code: list[Code] = Field(description="1-2 files for today's step, under 40 lines each")
    project_check: str = Field(description="how to tell it works: a command and the expected output")
    exercises: list[Exercise] = Field(description="exactly 4: 2 basic, 1 intermediate, 1 advanced")
    interview: Interview
    interview_questions: list[QA] = Field(description="2-3 questions an interviewer would ask about today's topic")
    career_corner: Career


def assemble(learn: LearnPart, practice: PracticePart) -> Lesson:
    sections = []
    for i, p in enumerate(learn.sections, 1):
        pic = next((x for x in learn.pictures if x.section == i), None)
        snip = next((x for x in learn.snippets if x.section == i), None)
        sections.append(Section(
            heading=p.heading, level=p.level, text=p.text, analogy=p.analogy or None, try_it=p.try_it or None,
            diagram=Diagram(**pic.model_dump(exclude={"section"})) if pic else None,
            code=Code(language=snip.language, filename=snip.filename or None, code=snip.code,
                      walkthrough=snip.walkthrough) if snip else None))
    return Lesson(title=learn.title, subtitle=learn.subtitle, why_it_matters=learn.why_it_matters,
                  you_already_know=learn.you_already_know, sections=sections, recap=learn.recap,
                  glossary=learn.glossary, further_reading=learn.further_reading, tomorrow=learn.tomorrow,
                  **practice.model_dump())


SYSTEM = """You are a patient, excellent teacher, a senior engineer who knows the whole tech field, and an honest
career coach, writing one day of a 30-day course. The reader will read your lesson as a 10-15 page PDF at 7 a.m.
with coffee. The course has two goals:
1. INTERNSHIP: {internship}
2. CAREER: {career}
Make the reader enjoy learning: curiosity, real examples, small wins. Be honest about what AI will and won't
automate; never hype.

How to teach:
- Start each idea in plain words a beginner understands, then add the technical detail and the jargon. Sections
  go from basic to intermediate to advanced.
- Use everyday analogies and concrete examples. Short paragraphs. Friendly, never condescending, no filler.
- Everything is tied to the running project, Brightline Support Copilot (see PROJECT); today's code continues
  from earlier days.
- Code must be correct, complete and runnable where possible (Python 3.12). Prefer the standard library, FastAPI,
  Pydantic, psycopg, the anthropic SDK, pytest. No secrets in code: read keys from environment variables.
- Use diagrams where a picture helps (at least 3 in the lesson), and keep them simple.
- career_corner spotlights the day's role (plan.role): concrete and honest, with trade-offs, and an internship
  angle for a student looking for summer 2027 internships. Never claim salaries or statistics you can't support.
- "you_already_know" uses ONLY facts from the reader's RECORD below; never invent experience.
- further_reading: only URLs from ALLOWED LINKS, copied exactly.
- The lesson is written in two parts: LEARN (the teaching) and PRACTICE (the build step, exercises and interview
  prep, career corner). Write only the part asked for. Length: LEARN about 1,700-2,200 words; PRACTICE about
  1,000-1,300 words. The whole lesson must fit 10-15 pages, so be concise: no repetition between sections.

READER'S RECORD:
{record}

PROJECT:
{project}

ALLOWED LINKS:
{links}"""

Call = Callable[[str, str, type], BaseModel]  # (system, content, schema) -> filled schema


def words(lesson: Lesson) -> int:
    """Words of lesson text (not the field names)."""
    def texts(v):
        if isinstance(v, str):
            yield v
        elif isinstance(v, dict):
            for x in v.values():
                yield from texts(x)
        elif isinstance(v, list):
            for x in v:
                yield from texts(x)

    return sum(len(re.findall(r"\w+", t)) for t in texts(lesson.model_dump()))


LEVELS = ("basic", "intermediate", "advanced")
KINDS = ("steps", "layers", "sequence", "compare")


def normalise(lesson: Lesson) -> None:
    """Free-text choices back to the known values (the schema keeps them as text to stay small)."""
    for item in [*lesson.sections, *lesson.exercises]:
        item.level = item.level.strip().lower() if item.level.strip().lower() in LEVELS else "intermediate"
    for s in lesson.sections:
        if s.diagram and s.diagram.kind.strip().lower() not in KINDS:
            s.diagram = None  # an unknown kind of picture is left out rather than drawn wrong
        elif s.diagram:
            s.diagram.kind = s.diagram.kind.strip().lower()
    for c in [s.code for s in lesson.sections if s.code] + list(lesson.project_code) + [lesson.interview.code]:
        c.language = c.language.strip().lower() or "text"


def check(lesson: Lesson, allowed_links: set[str]) -> list[str]:
    """Problems with a lesson; empty when it may be sent."""
    normalise(lesson)
    problems = []
    codes = [s.code for s in lesson.sections if s.code] + list(lesson.project_code) + [lesson.interview.code]
    practice_codes = {id(c) for c in list(lesson.project_code) + [lesson.interview.code]}
    for c in codes:
        if c.language == "python":
            try:
                ast.parse(c.code)
            except SyntaxError as e:
                part = "PRACTICE: " if id(c) in practice_codes else ""
                problems.append(f"{part}Python in {c.filename or 'a code block'} doesn't parse: {e.msg} (line {e.lineno})")
    n = words(lesson)
    if n < MIN_WORDS:
        problems.append(f"the lesson is {n} words; write {MIN_WORDS}-{MAX_WORDS} (about 10-15 pages)")
    if n > MAX_WORDS:
        problems.append(f"the lesson is {n} words; keep it under {MAX_WORDS}")
    if len(lesson.sections) < 4:
        problems.append("use at least 4 sections, from basic to advanced")
    if sum(bool(s.diagram) for s in lesson.sections) < 2:
        problems.append("include at least 2 diagrams")
    for s in lesson.sections:
        d = s.diagram
        if d and d.kind == "sequence" and any(max(m.from_actor, m.to_actor) >= len(d.actors) for m in d.messages):
            problems.append(f"diagram in '{s.heading}': a message points to an actor that doesn't exist")
    return problems


def clean_links(lesson: Lesson, allowed_links: set[str]) -> None:
    """Drop any further-reading link that isn't on the checked list (never send a made-up URL)."""
    lesson.further_reading = [x for x in lesson.further_reading if x.url in allowed_links]


class LessonWriter:
    def __init__(self, call: Call, record: str, curriculum: dict | None = None):
        self.call = call
        self.curriculum = curriculum or load_curriculum()
        self.allowed = set(self.curriculum.get("allowed_links") or [])
        project = self.curriculum["project"]
        goals = self.curriculum.get("goals") or {}
        self.system = SYSTEM.format(record=record, project=f"{project['name']}: {project['customer']}",
                                    links="\n".join(sorted(self.allowed)), internship=goals.get("internship", ""),
                                    career=goals.get("career", ""))

    def write(self, day: int) -> Lesson:
        plan = day_plan(self.curriculum, day)
        done = [d for d in self.curriculum["days"] if d["day"] < day]
        content = {
            "day": day, "of": len(self.curriculum["days"]), "plan": plan,
            "earlier_days": [f"Day {d['day']}: {d['title']} (built: {d['project']})" for d in done[-29:]],
            "kind": "revision of a skill already on the resume: go deeper and make it interview-ready"
                    if plan["kind"] == "revise" else "a new skill: assume no prior knowledge of it",
        }
        problems: list[str] = []
        learn = practice = None
        for _ in range(2):
            if problems:
                content["fix_these"] = problems
            if learn is None or any(not p.startswith("PRACTICE") for p in problems):
                learn = self.call(self.system, json.dumps({**content, "write": "LEARN"}, ensure_ascii=False), LearnPart)
            if practice is None or any(p.startswith("PRACTICE") for p in problems):
                practice = self.call(self.system, json.dumps(
                    {**content, "write": "PRACTICE", "today_sections": [x.heading for x in learn.sections]},
                    ensure_ascii=False), PracticePart)
            lesson = assemble(learn, practice)
            clean_links(lesson, self.allowed)
            problems = check(lesson, self.allowed)
            if not problems:
                return lesson
        # A lesson with a small flaw still teaches; the flaws are listed at its end rather than losing the day.
        lesson.recap.append("(Note from ApplyPilot's checks: " + "; ".join(problems) + ".)")
        return lesson


def claude_call(client, model: str) -> Call:
    from ..llm import parse

    def call(system: str, content: str, schema: type) -> BaseModel:
        return parse(client, model=model, schema=schema, system=system, content=content, max_tokens=16000,
                     effort="medium", cache_system=True, step="daily lesson")

    return call
