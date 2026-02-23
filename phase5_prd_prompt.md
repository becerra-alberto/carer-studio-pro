# Phase 5 PRD: Job Application Asset Pipeline — Application Assist & Closing the Loop

## What This Phase Is About

By Phase 4 the pipeline produces excellent, tailored PDFs and tracks your job search
intelligently. But there is still a final manual step that the system leaves entirely to
you: actually submitting the application.

Most job applications are not just uploading a PDF. They are forms. Long, repetitive,
soul-destroying forms that ask for the same information you already put in your resume,
in a slightly different format, on a slightly different website, for the fifteenth time
this month. Work history entered field by field. "Describe a time you demonstrated
leadership" typed from scratch. Your LinkedIn URL entered for the fourth time today.

Phase 5 builds the bridge between "PDFs in Finder" and "application submitted." It does
not try to fully automate submission — that is both unreliable and unwise. What it does
is eliminate the repetitive mechanical work, so the only thing left for you to do is the
genuinely human parts: making a judgment call about a specific question, writing something
that required real thought, clicking submit when you're satisfied.

The philosophy of this phase is augmentation, not automation. The system fills what it
knows. You handle what requires judgment. The boundary between those two things is always
clear and always in your control.

---

## The Problem This Phase Solves

### Problem 1: The last mile destroys the time savings

Phases 1–4 get you from "I saw a job posting" to "I have two excellent PDFs" in under
three minutes. Then you spend 20–40 minutes manually entering information into an
application form that is essentially asking for what's already in the resume. The most
valuable part of the pipeline — the quality of the output — is not what's eating your
time. The form is.

### Problem 2: Form questions waste your best cognitive energy

Application forms frequently include free-text questions that deserve a thoughtful
answer: "Why do you want to work here?", "Describe your approach to [specific challenge
relevant to the role]", "What's your greatest professional achievement?" These are
questions worth spending real time on. But by the time you reach them, you've already
spent 15 minutes entering your work history for the fourth time and you have no energy
left for the questions that actually matter.

If the mechanical parts are handled, you arrive at the real questions fresh.

### Problem 3: Inconsistency across repeated applications

When you fill forms manually, you phrase things slightly differently every time. Your
job title from three years ago gets entered differently on different forms. Your years
of experience varies based on what you were thinking when you typed it. Your LinkedIn
URL is sometimes with `www.`, sometimes without. None of this is catastrophic, but it is
noise that accumulates. A system that draws from a structured database is perfectly
consistent every time.

---

## Module M: Form Intelligence & Pre-Fill Engine

### The Core Idea

Before any Playwright automation touches a form, the system needs to understand what
information it has available and how confident it is about each piece. This module builds
a structured "application profile" — the master record of everything the system knows
about you that might appear on an application form — and maintains it as a first-class
data object separate from the atom database.

This is distinct from atoms. Atoms are career claims used to compose resumes. The
application profile is factual, structured data: your contact information, full work
history with canonical dates and titles, education, certifications, salary expectations,
visa status, and answers to common application questions that you've approved.

### User Stories

**As a user, I want to fill out my application profile once and never re-enter that
information on a form again.** Contact details, canonical job titles and dates,
education, authorisation to work — these facts don't change, and the system should know
them.

The profile is filled via a guided `setup_profile` command that walks through each
section interactively, or by importing from a structured source. It is stored in the
database and can be updated via `edit_profile` at any time.

**As a user, I want the system to use my application profile as the source of truth for
factual fields**, so that "years of experience at Company X" is always the same number,
my title is always spelled the same way, and my email is never typed with a typo.

**As a user, I want to maintain a library of approved answers to common free-text
questions** — not to use them verbatim without thought, but as strong starting points
that the system can surface when it detects a similar question on a form. "Tell me about
a time you led a cross-functional project" has a great answer from a real application I
was happy with. I want to be offered that answer as a starting point, not prompted to
write from scratch every time.

This is the application profile's "question bank" — a collection of question/answer pairs
that the user has reviewed and approved. The system does not generate these automatically.
The user writes them, the system stores and surfaces them.

**As a user, I want the system to intelligently adapt stored answers to the current
application's context** — adjusting company name references, tweaking framing to match
the JD's emphasis — without me having to manually edit each time. This is one place
where a `claude -p` call adds genuine value: given a stored answer and the current JD
analysis, produce a lightly adapted version for review before it's entered.

---

## Module N: Playwright Application Assist

### The Core Idea

This module automates the mechanical act of filling application forms using the
application profile, the generated PDFs, and the atom database as its sources. It does
not submit. It fills, reviews with the user, and then the user submits.

The Playwright automation is intentionally conservative: it fills fields it is confident
about, flags fields it is unsure about, and never guesses on anything consequential. The
user's review before submission is not optional — it is the design.

### How It Works (User's Perspective)

1. User has completed a `generate_assets` run. PDFs are in Finder.
2. User opens the application form in Chrome.
3. User runs `assist_apply --application_id <uuid>` or clicks "Assist" in the extension.
4. The system detects which ATS or job site the form is on.
5. Playwright begins filling fields from the application profile and the current
   application record.
6. Fields it cannot confidently match are highlighted in the browser — visually flagged
   so the user can see exactly what was and wasn't filled.
7. Free-text questions are identified and matched against the question bank. Suggested
   answers appear in a side panel alongside the form.
8. PDF upload fields are pre-staged with the correct files from the delivery folder.
9. The user reviews everything, edits where needed, and submits manually.
10. The system logs that the application was assisted and updates the status to `applied`.

### User Stories

**As a user, I want to see exactly what the system filled and what it left blank**,
before I review the form, so I know where to focus my attention rather than reading
every field.

A visual summary is shown in the terminal and highlighted in the browser:
- Green: filled with high confidence from application profile
- Yellow: filled with medium confidence — system made a best guess, worth checking
- Red: could not fill — requires manual entry
- Blue: free-text question — suggested answer available in side panel

**As a user, I want the system to handle the tedious upload fields automatically** —
finding the correct file input, selecting the right PDF from the delivery directory.
I should never have to navigate to `~/Documents/JobApps/CompanyX/RoleY/2025-03-15/`
manually.

**As a user, I want to be able to refuse a suggested answer** for any free-text field
and write my own without the system trying to re-suggest. Once I dismiss a suggestion
for a specific field, it stays dismissed for that session.

**As a user, I want to save a new answer to the question bank** after I write a
particularly good response on a specific application, so the system offers it for
similar questions in the future. After submitting, a prompt: "You wrote a response to
'Describe your leadership style.' Save to question bank?" One keypress to save, one
to skip.

**As a user, I want the assist to work even when ATS systems change their DOM**, which
they do regularly. The assist should degrade gracefully: if a field can't be matched
confidently, it stays blank and is flagged — rather than filling the wrong field with
the wrong value. Wrong fills are worse than no fills.

**As a user applying to multiple roles at the same company on the same day**, I want the
system to notice and warn me. Applying to five roles at one company in rapid succession
is usually a bad signal to recruiters.

### Supported ATS Systems (v1 Scope)

Phase 5 v1 explicitly targets:
- **LinkedIn Easy Apply** — the highest-volume, most standardised flow. Priority target.
- **Greenhouse** — widely used by mid-size tech companies, relatively consistent DOM.
- **Lever** — similar to Greenhouse, slightly simpler forms.
- **Generic fallback** — for any form not matching the above: fills only fields that can
  be matched by label text with high confidence. Provides the visual overlay but makes
  no structural assumptions about the form.

Workday, iCIMS, Taleo, and other enterprise ATS systems are explicitly out of scope for
v1. They are architecturally different, far more complex, and have aggressive anti-bot
measures. They can be added as per-adapter extensions later without a new phase.

### The Adapter Architecture

Each supported ATS has a self-contained adapter module that knows:
- How to detect whether it is on a form for that ATS
- Which fields exist on that ATS's standard form and how to locate them
- Which fields are safe to fill automatically vs. which require user review
- How to locate the file upload fields and the submit button
- Common variations in that ATS's form layout that need to be handled

New adapters can be added independently. The generic fallback is the adapter of last
resort. The adapter selection is transparent to the user — the system shows which adapter
it is using at the start of the assist session.

---

## Module O: Post-Application Intelligence

### The Core Idea

Submitting the application is not the end of the story. It is the beginning of a feedback
loop. What happens after you apply — whether you hear back, what stage you reach, what
feedback you receive — is some of the most valuable data the system can have. Phase 5
closes this loop as much as a local-first system can.

### User Stories

**As a user, I want to record interview outcomes and feedback** directly in the system,
linked to the application and the atoms used, so I can build a picture of what's working.

After updating a status to `rejected` or `offer`, a prompt: "Any feedback to record?"
This is optional and takes 30 seconds. Over time, patterns emerge: applications where
leadership atoms featured heavily got more interview callbacks. Applications to roles
above your current level got consistent seniority feedback. The data makes these patterns
visible.

**As a user, I want a post-rejection workflow** that turns rejection into a constructive
action rather than a dead end. When I mark an application as rejected, the system
optionally:
- Shows me which atoms were used and flags any that were used in multiple rejected
  applications to similar roles (a signal to improve or retire them)
- Offers to add a new atom if a must-have in the JD was uncovered (the rejection might
  be fixable with a database improvement)
- Asks if I want to save any free-text answers I wrote for that application to the
  question bank before the context fades

**As a user, I want to see my application funnel** — how many applications at each stage,
what the conversion rates look like, where applications are stalling. This is the `status`
view from Phase 4 extended with funnel data as history accumulates.

**As a user, when I receive an interview invitation**, I want the system to surface the
original JD analysis, the atoms used in my application, and the run summary, so I can
prepare efficiently. `prep_interview --application_id <uuid>` shows:
- The must-haves and nice-to-haves from the original JD analysis
- The atoms I used, grouped by type — these are the claims I made, and I should be
  prepared to speak to each one
- Any dealbreakers that were flagged in the analysis (may come up in the interview)
- The cover letter's opening paragraph (what I said about why I want to work there —
  I should remember this)

This is not AI-generated interview prep. It is the data I already have, organised for
the moment I actually need it.

**As a user, when I accept an offer**, I want to close the application cleanly: mark
status as `offer_accepted`, record the company, role, and start date, and optionally
generate a "what I said in my application" summary to review before my first day, so
my onboarding narrative is consistent with how I presented myself.

---

## Cross-Module Connections in Phase 5

Phase 5 is the most downstream phase — it reads from almost everything that came before
it without adding new foundational data structures.

The **application profile** (Module M) is new persistent data, but it is separate from
the atom database and does not affect retrieval or composition. It is the factual layer
that sits alongside the career narrative layer.

The **form assist** (Module N) connects to the `run_outputs` table (Phase 2) to find the
correct PDFs, to `application_analysis` (Phase 2) to understand the role context, and
to the application profile (Module M) for factual field data.

The **question bank** (Module M) is populated by the user over time and referenced by
the form assist (Module N) during sessions. It also connects to `applications` so answers
can be tagged with the applications where they were first written.

The **post-application intelligence** (Module O) connects to `atoms` (Phase 1) via
`run_selection` (Phase 2) — when surfacing which atoms were used in rejected applications,
it traces `applications → runs → run_selection → atoms`. This chain already exists; Phase
5 just adds a surface on top of it.

The **interview prep view** (Module O) draws on `application_analysis` (Phase 2) and
`run_outputs` (Phase 2) — it surfaces existing data at a new moment in the user's
workflow, not new data.

---

## What This Phase Is Not

**It is not automated submission.** The system never clicks Submit without the user.
The user is always the final decision-maker on what gets sent.

**It is not always-on monitoring.** The system does not watch for email replies, scrape
your inbox, or poll job boards. Everything it knows, you told it.

**It is not a recruiter bypass.** The form assist fills fields from your own verified
data. It does not fabricate experience, inflate titles, or misrepresent anything. The
data it fills comes from the same source as your resume: the atom database, the roles
table, and the application profile — all of which you reviewed and approved.

**It is not a replacement for judgment.** Free-text answers are suggestions, not
decisions. The user reviews and edits before submitting. The system never decides what
your answer to "why do you want to work here?" should be — it offers a starting point
and gets out of the way.

---

## What the Full System Looks Like After Phase 5

You have a pipeline that:

1. **Captures** job descriptions with one click, from LinkedIn or any page.
2. **Knows your career** as a structured, auditable database of your best work, maintained
   incrementally as you grow.
3. **Analyses** what a role needs and scores your fit honestly.
4. **Selects** the right story to tell for each specific role, from everything you've done.
5. **Composes** a tailored resume and cover letter in your voice, grounded in real
   evidence, in under five minutes.
6. **Validates** the output before it ever leaves the system.
7. **Tracks** your entire search as a coherent picture, not a folder full of PDFs.
8. **Assists** with the mechanical act of submitting, so your time goes to the parts that
   require thought.
9. **Learns** from outcomes over time, making every future application better than the
   last.

Every part of this is local. Every part is yours. Nothing is sent anywhere you didn't
choose to send it. The system works for you, not for a platform.

---

## Out of Scope (Permanently, Unless Explicitly Revisited)

- Automated submission without user review and confirmation.
- Scraping or monitoring external job boards.
- Email integration (reading recruiter emails, sending follow-ups).
- Calendar integration (scheduling interview prep reminders).
- Sharing your atom database or application history with anyone else.
- A hosted or cloud version of any part of the pipeline.
- Multi-user collaboration on a shared knowledge base.
