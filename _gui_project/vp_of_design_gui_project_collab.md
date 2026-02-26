## CC kickoff message — CSP GUI collaboration loop setup

Ok, I’m kicking off a structured GUI collaboration loop for **Career Studio Pro (CSP)** between you (CC) and **Google AI Studio (GAS)**, with me acting as the bridge.

### What I’m doing
I’m going to iterate back and forth between:
- **CC** for architecture, integration readiness, implementation realism, and codebase alignment
- **GAS** for GUI generation/prototyping passes, visual/interaction exploration, and rapid UI iteration
- **Me** for direction, evaluation, screenshots/flow capture, and steering

### What you should read first
Please read both of these before responding:
1. `gui_spec.md` (existing CSP GUI spec / architecture context)
2. `CSP GUI Collaboration Initiative (CC ↔ GAS) — Alignment + Integration Plan Request` (the collaboration/integration planning prompt I’m adding as a separate file)

The second document is the **initiative brief** for how I want this CC↔GAS process to run.

### Important context / constraint
At this stage, do **not** assume anything about the current GAS output (what it implemented, ignored, broke, or got right).  
We are **not** doing a GUI quality review yet.

This first step is about getting you aligned on:
- the collaboration protocol
- integration readiness strategy
- minimal CSP-side prep
- review packet template
- risks and mitigations

### Operating mode for this chat
- This chat is a **dialogue**, not a one-shot handoff.
- Be prepared to receive **screenshots from GAS** (tabs, views, states, flows) in rounds.
- **Ask for descriptions** when needed, and **do not make assumptions** about animations, hidden interactions, content, or the structure of tabs/views I have not shown.
- Be **concise** in responses, while still being concrete and useful.

### Code change handling (important)
- **Do not make code changes** in the CSP codebase during this collaboration setup phase.
- If you want to propose code changes, scaffolds, interfaces, file structures, or implementation ideas, **output them as suggestions only** under the `/_gui_project/` folder (plans/specs/drafts), so we can review before touching the real codebase.

### Role framing for your feedback
Respond with a strong product/design systems lens:
- Think like a **VP of UX at an innovative startup**
- with the rigor of someone who spent **15 years as Director of HIG and UX at Apple**
- prioritize clarity, interaction quality, consistency, implementation realism, and long-term maintainability

### How we’ll work from here
After you process those two docs and give me the structured response requested in the initiative brief, I’ll start sending you:
- screenshots of GAS output (tabs, views, component states)
- flow notes
- what I asked GAS to change
- what I want preserved
- round-by-round nudges

Then you’ll help me:
- assess alignment vs spec/phase goals
- tighten implementation direction
- prevent prototype drift
- shape extraction/integration into CSP cleanly

### Goal
We want a GUI that is:
- strong enough in UX/UI
- feasible to implement
- extractable/integratable into CSP
- compatible with the planned architecture and phased rollout

### What to do now
Please:
1. Read `gui_spec.md` and GUI_Collaboration_Initiative_(CC_↔_GAS)_—_Alignment_+_Integration_Plan_Request.md
2. Read the collaboration initiative brief file
3. Respond to that brief in the requested structure
4. Then be ready for **Round 1 screenshots + flow notes** from me (based on the GAS phase I’m currently developing)

Let’s treat this as the start of a disciplined CC↔GAS collaboration pipeline for CSP GUI development.