# Phase 4 PRD: Job Application Asset Pipeline — Speed, Polish & Application Intelligence

## What This Phase Is About

By the end of Phase 3, the pipeline works and can be trusted. What it cannot yet do is
get out of your way. The HITL gates require deliberate interaction. The generation takes
as long as it takes. The review queue is a chore. There is no way to look at your
applications as a whole and understand where you are in your search.

Phase 4 is about two things: making the pipeline feel fast and effortless, and giving
you intelligence about your job search that you currently have to maintain in a
spreadsheet — or more likely, in your head.

The measure of success for this phase is not a technical benchmark. It is whether using
the system on a real application feels like a tailwind rather than a process. If you
finish a generation run and think "that was fast and the output looks great," Phase 4
worked.

---

## The Problem This Phase Solves

### Problem 1: Friction accumulates

By Phase 3 you have a powerful pipeline, but every application involves:
- Running `analyze_jd` and waiting.
- Reviewing Gate A, confirming.
- Running `generate_assets` and waiting again.
- Reviewing Gate B, possibly swapping atoms.
- Waiting for composition.
- Reviewing Gate C if anything failed lint.
- Waiting for rendering.
- Finally seeing PDFs in Finder.

Each gate is valuable — they prevent bad output from being delivered silently. But the
waiting between gates creates dead time, and the terminal interactions feel rough compared
to the quality of what the system produces. Users stop using tools that feel slow and
clunky even when the output is excellent.

### Problem 2: The search has no memory beyond individual runs

After Phase 3 you can see everything about a single run in exhaustive detail. What you
cannot see is: how many applications have you sent this week? Which companies have you
applied to twice with different roles? Which role archetypes are you getting the most
traction with? Where are you in the pipeline for the application you sent to Company X
two weeks ago? What was the lint score trend across your last 10 runs?

This information exists in the database — it just has no surface. The result is that
the pipeline handles generation beautifully but leaves the coordination of a real job
search entirely to the user's memory and external tools.

### Problem 3: The atom database decays invisibly

Atoms that were strong six months ago may be outdated. Skills that were novel are now
assumed. A promotion or new responsibility has never been ingested because there was no
obvious moment to do it. The database grows stale without any signal that it has.

---

## Module I: Speed & Session Intelligence

### The Core Idea

Most of the waiting in the current pipeline is inherently sequential: you cannot compose
until you have retrieved, you cannot retrieve until you have analysed. But several steps
can run earlier than they currently do, and the most expensive steps can be parallelised.

The user should never be waiting for the pipeline to do something that could have been
done while they were doing something else.

### User Stories

**As a user, I want composition to feel instant after I confirm Gate B**, so that the
pipeline feels responsive rather than making me wait after every decision I make.
Today: user confirms Gate B → waits ~60s for two sequential LLM calls → Gate C appears.
After Phase 4: resume and cover letter are composed in parallel → Gate C appears in half
the time.

**As a user, I want to run `analyze_jd` and immediately move on to other things**, knowing
the analysis will be ready when I come back. Today: `analyze_jd` blocks the terminal until
the LLM call completes. After Phase 4: the command returns immediately with a run ID, and a
notification or status indicator tells me when it's done. I can run `analyze_jd` for three
applications in a row without waiting.

**As a user, I want `generate_assets` to start before I've finished my morning coffee**,
not 45 seconds after I've issued the command. Today: cold startup includes loading the
embedding index, initialising the retriever, and several DB queries before any work
begins. After Phase 4: a persistent session keeps the index warm between runs. The first
generation of the day is fast; subsequent ones are near-instant.

**As a user, when I re-run generation for the same application with minor changes**, I
should not wait for the parts that haven't changed. If the analysis hasn't changed and
I'm just re-composing with a different atom swap, the JD analysis LLM call should be
cached and skipped entirely.

**As a user, I want the HITL gates to feel like decisions, not ceremonies**. Today:
Gate A requires reading a wall of text and typing a confirmation. After Phase 4: the
default action at each gate is a single keypress. Confirming the most common action
requires no typing, only pressing Enter or a labelled hotkey.

### What Changes Architecturally

The pipeline moves from a strictly synchronous model to one where steps that can be
prepared in advance are. `analyze_jd` pre-warms the candidate pool. The embedding index
is kept in memory for the session duration. Resume and cover letter composition run
concurrently. Caching is keyed on content hashes so nothing is ever skipped incorrectly.

None of these changes affect the correctness guarantees from Phases 1–3. The output of
a warmed run must be identical to the output of a cold run given the same inputs.

---

## Module J: Application Tracker & Search Intelligence

### The Core Idea

Every application you generate creates a structured record: the company, the role, the
JD analysis, the atoms selected, the lint score, the PDFs, the run history. After Phase 3
this data exists but is only queryable by someone willing to write SQL. Phase 4 surfaces
it as a first-class feature: a status dashboard, a search history, and a set of insights
that make your job search legible to you.

This is not analytics for its own sake. Every view this module exposes should answer a
question you would otherwise answer by digging through a folder in Finder or trying to
remember.

### User Stories

**As a user, I want to run `status` and immediately see where I am in my job search**,
so I don't have to reconstruct it from memory or from a spreadsheet I'm probably not
keeping up to date.

The status view shows:
- Applications by status (captured / drafted / applied / interviewing / rejected / offer)
- Time since last application
- Applications sent this week / this month
- Average lint score across recent runs (a proxy for output quality)
- Any applications in an intermediate state (captured but not yet drafted, drafted but
  not yet sent)

**As a user, I want to update the status of an application** — from `drafted` to
`applied`, from `applied` to `interviewing`, from `interviewing` to `rejected` — with
a single command, so the tracker stays accurate without overhead.

```
update_status --application_id <uuid> --status interviewing
update_status --application_id <uuid> --status rejected --note "no feedback given"
```

**As a user, I want to see which companies I've applied to before**, so I don't
accidentally apply to the same role twice, or so I can reference my previous application
when a recruiter reaches out about a different role at the same company.

**As a user, I want to see which atoms I use most and least across all my applications**,
so I can understand which parts of my career are doing the most work in my applications
and which atoms are never getting selected despite existing in the database.

This is a meaningful signal: an atom that is never selected is either too niche to match
any JD you apply to, not strong enough to beat competing atoms, or badly tagged. Surfacing
the bottom-ranked atoms by selection frequency lets you improve them or retire them.

**As a user, I want to see which role archetypes and seniority levels I'm targeting**,
so I can notice if I'm spreading too thin across job types or if I'm consistently applying
above or below my intended level.

**As a user, I want to see my lint score trend across recent runs**, so I can tell if the
quality of my output is improving as I tune prompts and add better atoms, or drifting in
the wrong direction.

**As a user, I want to search my application history** by company, role title, status,
date range, or atom used, so I can quickly find a past application to reference or
understand patterns in my search.

**As a user, I want a pre-application checklist** that runs automatically before I
generate assets, flagging if: the atom database hasn't been updated in 60+ days, there
are more than 10 atoms in the review queue I haven't processed, the JD was captured more
than 14 days ago (it may have closed), or the application analysis contains dealbreakers
I haven't acknowledged.

These are not hard blocks — they're prompts. But surfacing them at the right moment
prevents the silent quality problems that accumulate when the database is stale or when
you're applying to a role with a dealbreaker you didn't notice.

### Insights That Compound Over Time

The tracker's value compounds as you use the pipeline more. After 5 applications you have
a baseline. After 20 you have patterns. After 50 you have a legible picture of your job
search that no spreadsheet would give you because the underlying data is structured and
linked.

Some insights that become available with a larger history:

- **Response rate by role archetype**: are engineering applications getting more responses
  than product applications? This might mean your atom database is stronger in one domain.
- **Lint score by company type**: are applications to large enterprises scoring better than
  startups? This might mean your templates are better suited to one context.
- **Atom freshness**: what fraction of your accepted atoms are from the last 2 years?
  A database heavy on older atoms is a signal to ingest newer material.
- **Coverage trends**: is your must-have coverage improving over time as you add atoms?
  Or plateauing, suggesting you need new experiences rather than better retrieval?

These insights are surfaced as part of the `status` view and as a periodic `insights`
command, not pushed at the user constantly. They are available when asked for.

---

## Module K: Atom Database Health & Incremental Capture

### The Core Idea

The atom database is the heart of the system. Everything downstream depends on it. But
after the initial ingestion sprint in Phase 1, the database tends to grow stale — new
work happens, new skills are used, new responsibilities are taken on, but none of it is
captured because there is no obvious moment to do it.

Phase 4 addresses this with two additions: a health system that tells you when the
database needs attention, and a lightweight capture mechanism that makes adding new atoms
as easy as capturing a job description.

### User Stories

**As a user, I want to know when my atom database is getting stale**, without having to
audit it manually. The database health check reports:
- Date of last ingestion
- Number of atoms by recency bucket (< 6 months, 6–18 months, 18–36 months, 3+ years)
- Number of atoms still in `pending` review status
- Number of atoms with no `metrics` (unquantified — potentially weakest atoms)
- Number of atoms that have never been selected in any run (dead weight or niche)
- Any role in the `roles` table with no accepted atoms (gap in coverage)

This report is available via `atom_health` and is also surfaced as a warning in the
pre-application checklist when thresholds are exceeded.

**As a user, I want to add a new atom directly from the terminal without running a full
ingestion cycle**, so I can capture something I just remembered or just accomplished
without the overhead of dropping a document into the inbox folder and running the full
pipeline.

```
add_atom --type achievement --text "Led migration of 3 legacy services to Kubernetes,
reducing deployment incidents by 60%" --role <role_id> --tags infrastructure,kubernetes
```

This creates an atom directly in the review queue with `review_status = pending`. The
user reviews and accepts it via `review_atoms` as normal. The atom gets an
`evidence_refs` entry pointing to a synthetic `manual_entry` source rather than a
document artifact — it is flagged as manually entered but treated identically to
ingested atoms in retrieval.

**As a user, I want to quickly update an existing atom** when I remember a better metric
or a more precise framing, without having to find it in the TUI, navigate to it, and
edit it character by character.

```
edit_atom --atom_id <uuid>
```

Opens the atom's fields in `$EDITOR`, same as editing a JD analysis at Gate A. On save,
the atom's `updated_at` is refreshed and its embedding is flagged as stale for the next
`build_embeddings` run.

**As a user, I want the system to prompt me to add atoms when I complete an application**,
not just when I'm setting up the database. After a generation run, the system can notice
if the coverage checklist showed uncovered must-haves — which means the database is
missing something real. A post-run prompt: "3 must-haves were uncovered. Would you like
to add atoms for them now, or skip?" This creates a feedback loop where every application
improves the database for the next one.

**As a user, I want to retire atoms that are no longer relevant** — old technologies I
no longer use, responsibilities from roles I've moved well past — without deleting them
(they're still auditable history) but marking them so they are excluded from retrieval.

```
retire_atom --atom_id <uuid> --reason "outdated technology, no longer relevant"
```

Sets `confidentiality = retired` (new enum value) and removes it from retrieval without
deleting provenance.

---

## Module L: Resume & Cover Letter Quality Feedback Loop

### The Core Idea

After Phase 3 the linter tells you if the output meets a quality threshold before it
leaves the system. What it cannot tell you is whether the output worked in the real world.
Phase 4 closes that loop — not with magic, but with a simple feedback mechanism that lets
you record what happened to each application and surface patterns over time.

### User Stories

**As a user, I want to record what happened to each application**, beyond the technical
run status. `update_status` (from Module J) handles the pipeline status, but there is
also qualitative feedback worth capturing: recruiter screen booked, hiring manager
interview scheduled, rejected after first round with no feedback, rejected with explicit
feedback about fit.

**As a user, when I get explicit rejection feedback**, I want to be able to record it
against the application so the system can surface it as context when I apply to similar
roles in the future. This is not automated — I type the feedback myself. But having it
linked to the application record and to the atoms used means I can later ask: "which
atoms did I use in applications that got rejected with feedback about seniority level?"

**As a user, I want the system to flag when I'm repeatedly applying to similar roles with
low traction**, based on role archetype and seniority level patterns in my rejection
history. This is not a judgment — it's a signal. It might mean my atom database is weak
in that domain, or that my targeting is off, or simply that the market is tight. But
knowing it exists lets me make a deliberate choice.

**As a user, I want to compare two versions of my resume for the same application** — for
example, a first draft and a re-run after I added new atoms — and see what changed in the
selection, the coverage, and the lint scores. `diff_runs` already exists conceptually for
the regression harness; making it available for real applications lets me understand
whether my pipeline improvements are translating into better output for real jobs.

---

## Cross-Module Connections in Phase 4

Phase 4 is more interconnected than previous phases because its value comes from surfaces
that draw on data from everything before it.

The **status dashboard** (Module J) draws on `applications`, `runs`, `run_selection`,
`run_outputs`, and `atoms` — reading across every table in the system to produce a single
coherent view.

The **pre-application checklist** (Module J) connects to `atom_health` (Module K) — the
checklist cannot warn about a stale database if the health module doesn't define what
stale means.

The **post-run feedback prompt** (Module L) connects to the coverage checklist output
from Module D/I — it needs to know which must-haves were missed to ask the right question.

The **atom retirement** mechanism (Module K) connects to the retriever (Module D/I) —
retired atoms must be excluded from candidate pools in the same way private atoms are,
and the `atom_health` report must account for them in its statistics.

The **caching layer** (Module I) connects to the analysis record (Module C) and the
embedding index (Module G) — it reads content hashes from both to determine what can be
skipped, and it must invalidate the cache correctly when either changes.

These connections mean Phase 4 cannot be built in complete isolation from the earlier
phases — it is a layer that sits across the whole system rather than extending it in one
direction.

---

## What Success Looks Like

A Phase 4 pipeline in daily use should feel like this:

You see a job posting. You click capture. You switch to the terminal and run `analyze_jd`
— it returns in a few seconds. You glance at the status summary, confirm it looks right,
and run `generate_assets`. While composition runs (faster now because it's parallel and
the index is warm), you check `status` and see you've sent four applications this week.
Gate B appears with the selection. You confirm without any swaps because the retriever is
good now. Gate C shows a clean lint pass. You accept. PDFs appear in Finder.

That whole interaction, from `analyze_jd` to PDFs in Finder, takes under three minutes
and required four keystrokes at the gates.

That evening you run `atom_health` and see a prompt: two must-haves from today's
application were uncovered. You use `add_atom` to capture a recent project that addresses
one of them. The database is better for tomorrow.

---

## Out of Scope for Phase 4

- Playwright form-filling — Phase 5.
- A web or GUI interface for any part of the pipeline.
- Automated email or calendar integration.
- Multi-user or shared database.
- Export to formats other than PDF (Word, Google Docs) — possible future addition.
- Integration with LinkedIn's API or any external recruiter platform.
