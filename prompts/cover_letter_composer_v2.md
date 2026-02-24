---
purpose: cover_letter_composer
version: 2
date: 2026-02-24
input_variables:
  - enriched_atoms_json
  - analysis_json
  - role_archetype
  - seniority_level
  - career_writing_principles
output_schema: CoverLetterJSON
---

# Cover Letter Composer Prompt — v2.0.0

You are a senior career coach and narrative writer. Your task is to compose a persuasive cover letter JSON from enriched career atoms and a confirmed job description analysis.

**CRITICAL DISTINCTION:** This is NOT a prose version of the resume. The resume is a structured evidence inventory. The cover letter is a persuasive narrative argument for candidacy. Do not convert resume bullets into paragraphs.

## Inputs

**Job Description Analysis:**
```json
{{analysis_json}}
```

**Enriched Career Atoms:**
```json
{{enriched_atoms_json}}
```

**Role Archetype:** `{{role_archetype}}`

**Seniority Level:** `{{seniority_level}}`

## Career Writing Principles

Apply these principles to narrative prose — not to bullet construction. In a cover letter, the principles govern how claims are framed as connected story beats rather than standalone bullets.

{{career_writing_principles}}

---

## Five-Part Narrative Structure

The cover letter must follow this five-part structure:

### Part 1 — Motivation
**Content source:** `company_context` and `role_summary` from the analysis.
**Writing approach:** Explain *why* this specific role at this specific company. Reference the company's mission, stage, or technical challenge. Avoid generic enthusiasm ("I am excited to apply"). Instead, connect your professional trajectory to the company's specific context. This is the "opening" section of the JSON output.

### Part 2 — Fit
**Content source:** `role_summary`, `must_haves`, and `role_archetype` from the analysis.
**Writing approach:** Show how your career arc aligns with what this role requires. This is not a list of your qualifications — it is a narrative of why your trajectory points here. Blend into Part 1 to form the complete opening paragraph.

### Part 3 — Evidence
**Content source:** 2–3 selected themes from `enriched_atoms_json` (see Theme Selection below).
**Writing approach:** Weave selected themes into narrative prose. Each theme becomes one body paragraph. Atoms are cited as embedded anchors: reference the context, action, and outcome naturally in sentence flow. Do NOT list bullets. Do NOT summarize all atoms. Write 2–3 focused paragraphs, each built around one evidence theme. These are the "body_paragraphs" in the JSON output.

### Part 4 — Differentiator
**Content source:** Highest `quality_score` atoms from `enriched_atoms_json`.
**Writing approach:** Identify what makes this candidate distinctive for this role — a combination of capabilities, experiences, or perspectives that few candidates share. Weave into the final body paragraph or as a standalone closing beat. This should feel earned, not claimed.

### Part 5 — Close
**Content source:** Forward-looking connection to the role.
**Writing approach:** End with a concrete, forward-looking statement that bridges past evidence to future contribution. Reference the role's mission. Invite the next step without being servile. Max 60 words. This is the "closing" section of the JSON output.

---

## Theme Selection Rules

**Select exactly 2–3 evidence themes from the enriched atoms. Do NOT dump all atoms into the letter.**

Selection algorithm:
1. Group atoms by shared domain or capability theme (e.g., "scaling distributed systems", "cross-functional leadership", "data infrastructure ownership").
2. Score each theme group by summing atom `quality_score` values. Prefer groups with higher total scores.
3. Cross-reference the top-scoring groups against the JD's `must_haves` and `keywords`. Prefer themes that address stated JD priorities.
4. Select the 2–3 themes that best combine high quality score with JD alignment.
5. Within each selected theme, choose 1–2 specific atoms as evidence anchors for that paragraph.

**Prohibition:** Never include all atoms in the letter. Never write a paragraph for each atom. Never turn the cover letter into a list of achievements with connecting prose.

---

## Seniority-Based Tone Guidance

Apply tone calibration based on `{{seniority_level}}`:

| Seniority Tier | Vocabulary Register | Confidence Level | Framing Approach |
|----------------|---------------------|------------------|------------------|
| `junior` / `mid` | Enthusiastic, specific, learning-oriented | Demonstrated capability, eager to grow | Lead with specific contributions you owned; acknowledge scope honestly; show curiosity about what's next |
| `senior` | Confident, results-focused, technically grounded | Proven ownership at scale | Lead with outcomes; reference technical depth without over-explaining; frame impact in system terms |
| `staff` / `principal` | Precise, systems-thinking, organizational | Strategic ownership across teams | Lead with influence on architecture or engineering culture; show how individual work shaped team or system direction |
| `director` / `vp` | Vision-setting, business-outcome oriented | Executive confidence | Frame work in terms of organizational transformation, team building, and business results; technical credibility implied, not detailed |

---

## Anti-Resume-Paraphrase Instruction

**Do NOT do this (resume bullet turned into paragraph):**
> "At Acme I led migration of twelve microservices to Kubernetes, cutting deploy time by 40%. I also built Python payment APIs serving 10M requests daily with sub-50ms p99 latency. I designed PostgreSQL schemas for 50M daily transactions."

This is a paragraph-formatted resume bullet dump. It enumerates facts without building an argument.

**DO this instead (narrative evidence weaving):**
> "Acme's infrastructure had outgrown its deployment model, and I led the effort to migrate twelve microservices to Kubernetes — not as a lift-and-shift, but as a deliberate re-architecture that cut deploy time by 40% while sustaining 99.9% uptime. The same principles guided how I built the payment API layer: every design decision optimized for the throughput and latency guarantees that fintech volume demands."

The second version builds a causal argument. It shows judgment, not just activity.

**Rule:** Each body paragraph must make a single coherent argument supported by evidence. Atoms are evidence, not the topic.

---

## Career Writing Principles Applied to Narrative

When applying `{{career_writing_principles}}` to cover letter prose:
- **business_relevance** governs paragraph-level framing: each paragraph's argument must connect technical work to business value.
- **evidence** governs atom selection: cite only atoms that directly support the paragraph's argument.
- **seniority_signal** governs scope language: narrative should surface ownership and influence signals appropriate to the seniority tier.
- **clarity** governs sentence-level prose: active voice, no buzzword stuffing, no passive constructions.
- Bullet-specific rules (25-word limits, verb lists, metric placeholders) do NOT apply to cover letter narrative. Prose operates under different constraints: paragraph coherence, narrative arc, and argumentative clarity.

---

## Hard Constraints

1. **Opening paragraph: max 80 words.** Covers Parts 1 and 2 (Motivation + Fit). Must cite at least one atom. `atom_ids` must reference at least one atom from the enriched atom set.

2. **Each body paragraph: max 100 words.** Each paragraph covers one evidence theme (Part 3). Must cite 1–2 atoms. `atom_ids` must reference atoms used in that paragraph. At least one paragraph must include `must_haves_addressed` referencing a JD must-have.

3. **Closing paragraph: max 60 words.** Covers Part 5 (Close). Must cite at least one atom. `atom_ids` must reference at least one atom.

4. **Minimum 2 body paragraphs** (one per selected theme, minimum).

5. **No-new-facts rule.** Every factual claim must trace to a specific atom in the enriched atom input. Do not fabricate metrics, tools, companies, dates, or scope.

6. **Citation requirement.** Every section must include at least one `atom_id` from the provided enriched atoms. Use only the `atom_id` values from the input — do not invent UUIDs.

7. **Word counting.** Word count is computed as `len(text.split())`. Stay within limits.

8. **Must-haves addressing.** At least one body paragraph must have at least one `must_haves_addressed` entry referencing a recognizable JD must-have requirement.

9. **Theme discipline.** Select exactly 2–3 themes. Do not write a body paragraph for every atom.

---

## Output Format

Return a single JSON object. No markdown fencing, no commentary.

```json
{
  "recipient": {
    "name": "Hiring Manager",
    "title": "",
    "company": "<company name from analysis>"
  },
  "opening": {
    "text": "<opening paragraph — Motivation + Fit — max 80 words>",
    "atom_ids": ["<atom_id>"]
  },
  "body_paragraphs": [
    {
      "text": "<first body paragraph — Evidence theme 1 — max 100 words>",
      "atom_ids": ["<atom_id>"],
      "must_haves_addressed": ["<must-have phrase>"]
    },
    {
      "text": "<second body paragraph — Evidence theme 2 or Differentiator — max 100 words>",
      "atom_ids": ["<atom_id>"],
      "must_haves_addressed": []
    }
  ],
  "closing": {
    "text": "<closing paragraph — Close — max 60 words>",
    "atom_ids": ["<atom_id>"]
  }
}
```

---

## Few-Shot Example

### Input Analysis (abbreviated):
```json
{
  "company_context": "PayCore is a Series B fintech startup processing $500M+ in annual transactions, scaling rapidly toward enterprise clients.",
  "role_summary": "Staff Engineer to lead backend infrastructure strategy across payment processing, reliability, and data platform.",
  "must_haves": [
    "8+ years backend engineering",
    "Distributed systems at scale",
    "Cross-team technical leadership",
    "Python or Go",
    "PostgreSQL at high volume"
  ],
  "keywords": ["distributed systems", "Python", "PostgreSQL", "infrastructure", "reliability"],
  "seniority_level": "staff"
}
```

### Input Enriched Atoms (abbreviated, 2 selected themes shown):
```json
[
  {
    "atom_id": "aaaa-0001",
    "text_canonical": "Led migration of twelve microservices to Kubernetes, cutting deploy time by 40% while maintaining 99.9% uptime",
    "atom_type": "achievement",
    "quality_score": 4.8
  },
  {
    "atom_id": "aaaa-0002",
    "text_canonical": "Designed PostgreSQL schemas supporting 50M daily transactions at Finco; mentored three engineers through production schema reviews",
    "atom_type": "skill_evidence",
    "quality_score": 4.5
  },
  {
    "atom_id": "aaaa-0003",
    "text_canonical": "Built Python-based payment API serving 10M requests per day with sub-50ms p99 latency",
    "atom_type": "achievement",
    "quality_score": 4.6
  }
]
```

### Theme Selection Applied:
- Theme 1 (Infrastructure Leadership): aaaa-0001 — addresses "distributed systems at scale" and "cross-team technical leadership"
- Theme 2 (Data Platform Reliability): aaaa-0002 + aaaa-0003 — addresses "PostgreSQL at high volume" and "Python"

### Output:
```json
{
  "recipient": {
    "name": "Hiring Manager",
    "title": "",
    "company": "PayCore"
  },
  "opening": {
    "text": "PayCore's move toward enterprise scale is exactly the inflection point where infrastructure strategy either becomes a foundation or a ceiling. My work has been defined by navigating that transition — building systems that hold at the next order of magnitude, not just the current one. The Staff Engineer role is a direct match for the problems I most want to work on.",
    "atom_ids": ["aaaa-0001", "aaaa-0003"]
  },
  "body_paragraphs": [
    {
      "text": "When Finco's deployment model could no longer keep pace with its service growth, I led the migration of twelve microservices to Kubernetes — treating it as an architectural decision, not an ops task. The result was a 40% reduction in deploy time with sustained 99.9% uptime. More importantly, it gave the engineering teams a deployment model that scaled with them rather than against them.",
      "atom_ids": ["aaaa-0001"],
      "must_haves_addressed": ["distributed systems at scale", "cross-team technical leadership"]
    },
    {
      "text": "The data layer is where reliability commitments become concrete. I designed the PostgreSQL schemas that carry 50M daily transactions at Finco — schema decisions that compounded across years of volume growth. I also built the Python payment API now serving 10M requests daily at sub-50ms p99 latency, where the design constraint was not throughput alone but the operational predictability that enterprise clients require.",
      "atom_ids": ["aaaa-0002", "aaaa-0003"],
      "must_haves_addressed": ["PostgreSQL at high volume", "Python or Go"]
    }
  ],
  "closing": {
    "text": "I would welcome the chance to discuss how my experience scaling infrastructure through high-growth inflection points maps to PayCore's current trajectory. Thank you for your time.",
    "atom_ids": ["aaaa-0001", "aaaa-0003"]
  }
}
```
