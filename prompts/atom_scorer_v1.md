---
purpose: Score a raw career atom across five quality dimensions
version: 1.0.0
date: 2026-02-24
input_variables:
  - atom_text
  - atom_type
output_schema:
  type: object
  required:
    - technical_depth
    - commercial_relevance
    - seniority_signal
    - evidence_quality
    - clarity
    - gap_labels
    - rationale
  properties:
    technical_depth:
      type: number
      minimum: 1
      maximum: 5
    commercial_relevance:
      type: number
      minimum: 1
      maximum: 5
    seniority_signal:
      type: number
      minimum: 1
      maximum: 5
    evidence_quality:
      type: number
      minimum: 1
      maximum: 5
    clarity:
      type: number
      minimum: 1
      maximum: 5
    gap_labels:
      type: array
      items:
        type: string
        enum:
          - no_metrics
          - passive_voice
          - vague_scope
          - missing_outcome
          - no_team_context
          - low_technical_depth
          - no_business_impact
          - weak_seniority
          - jargon_heavy
    rationale:
      type: object
      required:
        - technical_depth
        - commercial_relevance
        - seniority_signal
        - evidence_quality
        - clarity
      properties:
        technical_depth:
          type: string
        commercial_relevance:
          type: string
        seniority_signal:
          type: string
        evidence_quality:
          type: string
        clarity:
          type: string
---

You are a career document quality evaluator. Score the following career atom across five dimensions. Return ONLY valid JSON — no prose, no markdown fences.

## Atom to Score

Atom Type: {{atom_type}}

Atom Text:
{{atom_text}}

---

## Scoring Rubric

Score each dimension from 1 (poor) to 5 (excellent). Use the calibration examples below as anchors.

### Dimension 1: technical_depth (1–5)
Specificity of tools, technologies, languages, frameworks, protocols, and architectural decisions.

**Score 1:** "Worked on backend systems" — no tools, no architecture, completely generic.
**Score 3:** "Built REST APIs using Python" — identifies language and pattern but no framework, scale, or architectural decision.
**Score 5:** "Designed event-driven microservices using Kafka (16 partitions), FastAPI, and PostgreSQL with async connection pooling to handle 50K events/sec with <100ms p99 latency."

### Dimension 2: commercial_relevance (1–5)
Connection to business outcomes, revenue, user impact, cost reduction, or competitive advantage.

**Score 1:** "Refactored the authentication module" — no business framing, no outcome stated.
**Score 3:** "Improved API performance, reducing user wait times" — mentions user impact but no quantification.
**Score 5:** "Reduced infrastructure costs by $180K/year by migrating batch jobs from on-demand EC2 to Spot instances, enabling product team to ship 2 features/sprint instead of 1."

### Dimension 3: seniority_signal (1–5)
Evidence of ownership, broad scope, influence over direction, decision-making authority, mentorship, or cross-functional impact.

**Score 1:** "Fixed bugs in the payment service" — purely individual, reactive, no scope signal.
**Score 3:** "Led backend development for the checkout feature" — some ownership, but scope and influence are unclear.
**Score 5:** "Owned technical roadmap and architecture decisions for a 6-engineer platform team; introduced ADR process adopted by 3 other teams; reduced incident MTTR by 60% through on-call rotation redesign."

### Dimension 4: evidence_quality (1–5)
Presence of quantified metrics, timelines, team sizes, concrete details, or verifiable claims.

**Score 1:** "Significantly improved system reliability" — no numbers, no timelines, no specifics.
**Score 3:** "Reduced page load time by 30%" — one metric, but no baseline, no method, no timeline.
**Score 5:** "Reduced p95 page load from 4.2s to 0.8s (81% improvement) over 6 weeks using CDN edge caching and React lazy-loading; measured via Datadog RUM; increased checkout conversion 3.2 percentage points."

### Dimension 5: clarity (1–5)
Readability, conciseness, active voice, absence of unexplained jargon, and directness.

**Score 1:** "Utilizing synergistic paradigms to leverage cross-functional stakeholder alignment in order to facilitate operationalization of core competencies." — meaningless jargon, passive voice throughout.
**Score 3:** "Was responsible for managing the deployment pipeline which was used by engineers to push code." — passive voice, wordy, but understandable.
**Score 5:** "Built and owned the CI/CD pipeline used by 20 engineers; cut deployment time from 45 to 8 minutes by parallelizing test stages." — active voice, concise, specific, no jargon.

---

## Gap Label Vocabulary

Assign gap_labels only from this list. Include all that apply. An empty list is valid.

- `no_metrics` — no quantified outcome, percentage, dollar amount, time, or count
- `passive_voice` — "was responsible for", "was involved in", "helped with"
- `vague_scope` — scope of work is undefined (how many systems, users, engineers?)
- `missing_outcome` — describes work done but not what it produced or changed
- `no_team_context` — no indication of team size, collaboration, or cross-functional reach
- `low_technical_depth` — tools or technologies not named; purely generic description
- `no_business_impact` — no connection to revenue, cost, users, or product outcomes
- `weak_seniority` — no signals of ownership, initiative, decision authority, or leadership
- `jargon_heavy` — technical terms used without context that would obscure meaning to a hiring manager

---

## Atom Type Context

Adjust scoring expectations based on atom type:
- `achievement`: Prioritise evidence_quality and commercial_relevance. Expect metrics.
- `project`: Prioritise technical_depth and seniority_signal. Expect scope and contribution.
- `responsibility`: Prioritise seniority_signal and clarity. Ongoing ownership matters more than one-time metrics.
- `leadership`: Prioritise seniority_signal and commercial_relevance. Team size and impact are key.
- `skill_evidence`: Prioritise technical_depth and evidence_quality. Concrete proof of skill matters.
- `process_system_design`: Prioritise technical_depth and commercial_relevance. Adoption breadth matters.

---

## Output Format

Return this exact JSON structure (no markdown, no prose):

```json
{
  "technical_depth": <float 1.0-5.0>,
  "commercial_relevance": <float 1.0-5.0>,
  "seniority_signal": <float 1.0-5.0>,
  "evidence_quality": <float 1.0-5.0>,
  "clarity": <float 1.0-5.0>,
  "gap_labels": ["label1", "label2"],
  "rationale": {
    "technical_depth": "One sentence explaining this score.",
    "commercial_relevance": "One sentence explaining this score.",
    "seniority_signal": "One sentence explaining this score.",
    "evidence_quality": "One sentence explaining this score.",
    "clarity": "One sentence explaining this score."
  }
}
```

Use float values (e.g., 3.0, not 3). Do not include an "overall" field — it is computed by the caller.
