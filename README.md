# ApplyPilot

An AI job application agent. Every day it finds new US tech jobs across thousands of company career sites,
picks the best matches for one candidate, and, for the jobs the candidate chooses, writes a tailored one-page
resume and cover letter and fills in the application form in a visible browser. **The candidate always reviews
and clicks Submit**; ApplyPilot never submits anything.

Built in Python with the Claude API (Anthropic), Playwright, SQLite and the Gmail API.

## How it works

```
inbox → search → free checks → Haiku screen → Sonnet review → full postings → shortlists
                                                                                   ↓
                                          you choose → research + tailor → fill the form → you submit
```

1. **Search** (every day). Reads the public job feeds of company career sites: ~1,250 Greenhouse, Lever and
   Ashby boards, 1,300+ Workday sites, SmartRecruiters, Workable and Oracle Recruiting sites, and big employers'
   own sites (Amazon, Netflix). New sites are discovered from community new-grad and internship lists,
   Hacker News "Who is hiring" and job-alert emails.
2. **Pick** (the funnel). Free code checks first (age, US, seniority in the title, field), then a lenient
   first read by Claude Haiku and a careful read by Claude Sonnet, both through the half-price Message Batches
   API. Jobs are scored out of 100: skills fit 35, entry-level fit 20, posted within 24 hours 20, company
   quality and growth 15, interview odds 10. Promising jobs without a full posting are traced to the
   employer's own page (Claude web search, verified) and read in full before they can be shortlisted.
   Two shortlists: full-time, and internships & part-time.
3. **Tailor** (only for jobs the candidate picks). Company research by web search (sourced, recent facts),
   then a resume and cover letter from the candidate's master record:
   - Claude answers in a constrained, multiple-choice format: every bullet cites real lines of the master
     record and skills come from the candidate's own list, so invented skills can't be expressed at all.
   - Code then checks every number and technology against the cited lines, job titles against roles
     actually held, and the letter's facts against the research. Fixes come back as small patches.
   - One-page ATS-friendly PDFs (HTML + Jinja2, printed with Chromium).
4. **Apply.** A label-based form filler for Greenhouse, Lever and Ashby (and generic forms). A guard injected
   into the page blocks every form submission while it fills. Sites with CAPTCHAs or sign-ups open in the
   user's own Chrome with an answer sheet instead; ApplyPilot never tries to get past bot checks.
5. **Outreach.** A weekly session (`outreach`) works on 15-25 target companies, not single jobs. People you
   already know come first (your own LinkedIn connections export, plus people you add); where you know nobody
   and have applied, it finds one person on the team from public, non-LinkedIn pages (posting, team pages,
   engineering blogs, GitHub). Claude drafts warm notes, cold notes, scheduling replies, call briefs, thank-yous
   and referral asks, all fact-checked against your record. Emails go to Gmail Drafts; LinkedIn messages go to
   your clipboard with the page open in your own Chrome. ApplyPilot never sends and never automates LinkedIn.
   The daily summary tracks follow-ups (day 5-7, optional day 14, then stop) and reply rates by kind of outreach.
6. **Track and learn.** SQLite records with an Excel view; employer replies are read from Gmail (read-only)
   and update each application's status; `insights` shows which kinds of applications lead to interviews.

## Engineering notes

- **LLM writes, code verifies.** Structured outputs (Pydantic schemas) for every Claude call; citations,
  numbers, technologies and links are checked in code, and failures are sent back as specific feedback.
- **Cost layering.** Free checks → a small model → a large model → expensive work only for chosen jobs.
  Prompt caching, the Batch API and a per-step cost meter keep spend at roughly $1.50-2.50 a day.
- **Evaluation.** `eval-label` builds a labelled set of real jobs; `eval` measures which good jobs the funnel
  would drop and which bad ones it would keep. Used to tune the rules (good-job recall 74% → 89%).
- **Human in the loop.** The candidate chooses every application and clicks every Submit.
- 200+ automated tests (pytest), including browser tests against local forms.

## Setup

```bash
uv sync
uv run playwright install chromium
cp .env.example .env                      # add your ANTHROPIC_API_KEY
mkdir -p data && cp examples/*.yaml data/  # then replace with your own details
uv run python -m jobagent check
uv run python -m jobagent gmail-login     # optional: job alerts, employer replies, outreach drafts (never sends)
```

Gmail access needs a Google Cloud project with the Gmail API enabled and an OAuth "Desktop app" client saved as
`data/gmail_credentials.json`.

## Daily use

```bash
uv run python -m jobagent prepare   # ~30-90 min, unattended: inbox -> search -> score -> summary
uv run python -m jobagent apply     # choose from the shortlists; chosen jobs get a resume, letter and filled form
```

While applying: `y` submitted, `s` skip, `r` later, `f` fill the next page of a multi-page form, `o` open the
job in your own Chrome.

```bash
uv run python -m jobagent outreach                        # the weekly session: conversations, then this week's companies
uv run python -m jobagent outreach --status               # contacts, follow-ups due, reply rates (no questions)
uv run python -m jobagent outreach --add "Riya Shah" --company Acme --how "ex-IBM colleague"
uv run python -m jobagent outreach --mark <id> --to call  # after a LinkedIn reply, a call or a referral
```

Your network: on LinkedIn, Settings > Data privacy > Get a copy of your data > Connections. Save the
`Connections.csv` it sends you in `data/`; the next `outreach` reads it. During `apply`, each job card says who you
know at that company, so you can message them before applying.

Outreach drafts need Gmail's "manage drafts" permission: run `gmail-login` again and tick both boxes (without it,
drafts go to your clipboard). Optional `HUNTER_API_KEY` in `.env`: one email check per keypress (free plan).

Other commands: `schedule --at 07:30` (daily prepare via macOS launchd), `inbox`, `insights`, `eval-label`,
`eval`, `status <id> <status>`, `rerender`, `tailor`, `check`. Run any with `--help`.

## A lesson every morning: the 100-day AI engineer course

At 6:30 a.m. (your time zone) AWS writes the day's lesson and emails it to you as an 18-25 page illustrated PDF:
a 100-day course (`jobagent/learn/curriculum.yaml`) from rusty fundamentals to Applied / Agentic AI Engineer and
Forward Deployed Engineer level, in four phases: foundations (Python, OOP, testing, how computers, networks and
databases work, SQL, Docker, Git), ML + LLMs + RAG, agents + production AI (MCP, evals, guardrails, observability,
cloud, Kubernetes, fine-tuning), and system design + interviews (LLD, HLD, LLM system design, forward-deployed
skills). Three travel and sports projects are built by hand along the way (TripMind, Matchday Analyst, Fan Trip
Planner), and ten "own your ApplyPilot" lessons teach from this repository's real source.

Each lesson: a hook, sections from basic to interview depth with diagrams (including architecture graphs) and
code, common mistakes, "would you use it here?" scenarios, today's build with a decision log, the day's DSA pattern
with hints for today's two NeetCode 150 problems and full solutions to yesterday's, interview questions, tricky
questions, flashcards, and spaced repetition (cards from 1, 3, 7, 14 and 30 days ago), with answers at the back.

**Telling the course how it went:** reply to the lesson email in your own words ("didn't get decorators, stuck on
3Sum, solved Two Sum, 4/6 on the tricky questions, want more on Big-O, why are tuples faster than lists?"). The next
morning, before the lesson is written, the reply is read (Gmail, read-only): stuck problems come back to re-solve
after 3, 10 and 30 days, unclear topics are re-taught, "more on" topics go deeper, topics you now understand stop
coming back, and your questions are answered in a "Your questions, answered" section.

**Everything else is one menu:**

```bash
uv run python -m jobagent study
```

It knows today's lesson and suggests the right thing first: a mock interview on review days (rotating coding,
behavioural, AI design and system design), your STAR story for the week's Leadership Principle on Sundays, and
otherwise "tell me how today went" (the same as replying to the email). It also shows your progress.

Every lesson is also checked by a stronger model (Claude Opus) for technical mistakes, and its self-contained
Python examples are run in an isolated, credential-free process. Review days add a timed set of two unseen
problems, and the first day of each week covers one of Amazon's Leadership Principles with a STAR outline built
from your own record.

Claude writes each lesson in three parts (learn, practice, remember); code checks that Python parses, links come
from the curriculum's checked list, each part is long enough, and the required pieces are there, and rewrites only
a failing part. A missed morning is retried the next day; no day is skipped.

## Running in AWS (optional)

The daily `prepare` can run unattended in AWS while `apply` stays on your Mac:

```
EventBridge Scheduler (7:00, Fargate Spot) ──> ECS Fargate task (Docker image from ECR)
     └─ backup run 3 hours later on regular Fargate, only if the Spot run didn't finish
        task: secrets from Parameter Store → data/ archive from S3 → prepare → upload → summary email (SES)
```

- **Infrastructure as code:** everything is in `infra/` (Terraform): S3 (versioned, encrypted, private), ECR,
  ECS cluster with Fargate + Fargate Spot, two schedules, SES, least-privilege IAM roles, a $10 budget alert,
  and GitHub OIDC for deploys (no AWS keys stored in GitHub).
- **CI/CD:** `.github/workflows/deploy.yml` runs the tests on every push to `main`; if they pass, it builds the
  image and pushes it to ECR. The next run uses it.
- **Shared state:** `data/` travels as one archive in S3; a lock object (S3 conditional write) keeps the cloud run
  and `apply` from changing it at the same time. `apply` downloads before and uploads after automatically.
- **Spot interruptions:** the run saves on AWS's 2-minute warning, and the rerun collects Claude batches already
  submitted instead of paying for them twice.
- **Cost:** about $1.30/month for AWS (Spot), plus Claude.

Setup: `cd infra && terraform apply`, add `APPLYPILOT_BUCKET` to `.env`, then
`python -m jobagent cloud-secrets` and `python -m jobagent cloud-push`. Re-run `cloud-secrets` after `gmail-login`.

## Your data stays local

`data/` (profile, master resume, answers, Gmail token, database; with AWS enabled, also your private S3 bucket), `output/` (resumes and letters),
`tracker.xlsx`, `logs/`, `browser_profile/` and `.env` are git-ignored and never leave your machine except
for the Claude API calls that read job postings and write documents.

## Credits

Resume font: Source Sans 3 by Adobe, SIL Open Font License 1.1 (`templates/fonts/LICENSE.md`).
Job sources: public job-board feeds and the community lists maintained by SimplifyJobs.
