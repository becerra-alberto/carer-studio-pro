# CSP GUI Collaboration Initiative (CC ↔ GAS) — Alignment + Integration Plan Request

I’m starting a structured collaboration loop for the **Career Studio Pro (CSP)** GUI between **Claude Code (CC)** and **Google AI Studio (GAS)**.

## Context (important)
- CC already has access to `gui_spec.md` and the overall CSP architecture context.
- I have already sent a **first-phase GUI pass** to GAS.
- I will now be iterating **back and forth** between CC and GAS using:
  - prompts/instructions
  - screenshots (tabs, flows, states)
  - design nudges/direction changes
  - implementation feedback
- The goal is to converge on a **solid GUI** that is both:
  1) good enough from a UX/UI perspective, and  
  2) **extractable / integratable** into the CSP system (including my TUI workflow where relevant)

## Critical constraint for this task
Do **not** assume anything yet about:
- how GAS executed the instructions
- what GAS implemented correctly
- what it ignored
- what is broken
- what works
- what architectural choices it made internally

Treat this as an **initial alignment + preparation task** so we can build a clean collaboration bridge before we evaluate the GAS output.

## What I need from you right now
I want you to help me establish a durable process and code-facing integration strategy so I can use CC and GAS together intentionally, not ad hoc.

Please produce the following:

### 1) Collaboration Protocol (CC ↔ GAS via me)
Design a practical workflow for how I should run the loop between CC and GAS, including:
- what kinds of artifacts I should send each side (screenshots, specs, diffs, flow notes, interaction clips, component lists, etc.)
- how to frame prompts so each side contributes complementary value
- how to avoid ambiguity and drift across iterations
- how to keep a stable source of truth while still experimenting
- how to track “requested vs implemented vs pending” UI changes over multiple passes

I want this protocol to be optimized for:
- UI/UX quality
- implementation realism
- extractability into CSP
- minimizing rework

### 2) Integration Readiness Plan (so GAS output can be plugged into CSP)
Given the CSP GUI direction in `gui_spec.md`, propose a concrete strategy for how we should structure the GUI work so that a GAS-produced GUI can later be integrated into the CSP codebase with minimal pain.

Focus on:
- boundaries/interfaces (design system, component contracts, API contracts, data shapes, view states)
- what should be treated as “presentation only” vs “behavioral logic” vs “backend-coupled”
- how to avoid GAS-generated code becoming a dead-end prototype
- how to preserve compatibility with the planned CSP GUI architecture (React SPA served by FastAPI, phased rollout, HITL gates, etc.)
- what integration seams CC should prepare now (adapters, placeholder services, typed models, mock data layer, API client interfaces, route shells, state contracts, etc.)

### 3) CC-side Preparatory Code Arrangements (initial, non-destructive)
Recommend and (where appropriate) implement or scaffold the **minimum non-destructive code changes** in CSP that prepare for this collaboration loop, without assuming the final GUI output yet.

Examples of the kind of prep I mean (use your judgment):
- a GUI integration workspace/folder strategy
- interface/type definitions for key entities used by GUI views
- mock fixtures reflecting CSP entities and states
- a UI contract document or schema definitions
- import/export conventions for external prototype assets
- a “staging” path for trial GUI integration
- a diff/review process for incorporating external GUI artifacts safely

Do **not** overbuild. I want a thin but smart foundation.

### 4) Review Packet Template I can reuse with GAS and CC
Create a reusable template I can fill in each round that captures:
- objective of this round
- screenshots / flows provided
- what to preserve
- what to change
- constraints
- open questions
- acceptance criteria
- extraction/integration notes

This should help me act as the bridge without losing context.

### 5) Risk Register (specific to this collaboration setup)
List the highest-risk failure modes in a CC↔GAS GUI collaboration for CSP and how to mitigate them, especially around:
- visual polish vs implementation feasibility mismatch
- hidden state/logic assumptions in prototype code
- divergence from `gui_spec.md`
- hard-to-extract generated code
- inconsistent component patterns across passes
- regression in flows when iterating visuals
- backend/API mismatch once integration starts

## Output format
Please respond in a structured way with:
1. **Recommended collaboration approach (practical and opinionated)**
2. **Integration readiness architecture**
3. **CC prep tasks (now)**
4. **Reusable review packet template**
5. **Risks + mitigations**
6. **Immediate next step checklist (what I should do in the very next round)**

## Additional guidance
- Be concrete and operational, not generic.
- Optimize for iterative reality (screenshots, partial prototypes, changing direction).
- Assume I will be manually orchestrating between both systems.
- Where useful, anchor recommendations to the CSP GUI plan/spec and phased architecture already defined in `gui_spec.md`.

Reference context: `gui_spec.md` (CSP GUI specification and architecture plan).  [oai_citation:0‡gui_spec.md](sediment://file_00000000c21871fd9b88ebb33cae2262)