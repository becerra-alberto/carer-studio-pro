---
purpose: Shared career writing principles reference document for composition and enrichment prompts
version: 1
date: 2026-02-24
type: reference
---

# Career Writing Principles

This document is the single source of truth for career bullet quality standards, transformation rules, scoring rubrics, and anti-pattern remediation. Callers load this file via `load_prompt('career_writing_principles_v1.md')`, pass its body as the `career_writing_principles` variable, and include it in prompts that perform enrichment, composition, or quality evaluation.

---

## 1. Bullet Review Checklist

Every career bullet must exhibit all five qualities before it is considered publication-ready.

### business_relevance
**Definition:** The bullet connects the work to revenue, users, or organizational goals — it answers "so what?" for a hiring manager.
- **Pass:** Explicit link to business outcome (revenue, retention, user count, cost, reliability, speed-to-market).
- **Fail:** Pure description of a technical task with no business connection ("maintained CI/CD pipeline", "wrote unit tests").

### technical_substance
**Definition:** The bullet names specific tools, architectures, techniques, or languages rather than generic abstractions.
- **Pass:** Names real tools/stacks ("PostgreSQL", "Kubernetes", "React 18", "transformer fine-tuning", "zero-downtime blue-green deployment").
- **Fail:** Abstract labels without specifics ("modern technologies", "cloud infrastructure", "AI solutions").

### seniority_signal
**Definition:** The bullet demonstrates ownership, scope, influence, or decision-making — not just participation.
- **Pass:** Explicit scope ("across 12 microservices"), ownership ("led", "designed", "owned"), or influence ("mentored 4 engineers", "defined standards adopted by 3 teams").
- **Fail:** Passive contribution with no scope ("assisted with", "helped build", "contributed to").

### evidence
**Definition:** The bullet includes at least one concrete detail — a metric, timeline, team size, volume, or other falsifiable fact.
- **Pass:** Specific numbers ("40% reduction", "3-week delivery", "team of 8"), timelines, user counts, cost savings.
- **Fail:** Unanchored claims ("significantly improved", "much faster", "better performance"). Use `[X]` placeholder when the exact number is unknown but the class of evidence is clear.

### clarity
**Definition:** The bullet is readable by a non-specialist hiring manager in under 5 seconds.
- **Pass:** Single idea per bullet, active voice, subject-verb-object structure, jargon explained or avoided.
- **Fail:** Run-on sentences, nested qualifications, unexplained acronyms, more than two technical terms in a row.

---

## 2. Transformation Rules

These are deterministic rewriting patterns. Apply them whenever the input matches the "before" pattern. Each rule transforms a weak input into a strong output.

### task_to_outcome
Convert task descriptions into outcome statements by surfacing the business or operational result.

| Before | After |
|--------|-------|
| "Managed database migrations" | "Reduced deployment downtime 40% by automating zero-downtime database migrations across 12 microservices" |
| "Wrote automated tests" | "Eliminated 3-hour manual regression cycle by building a 400-test suite that runs in under 8 minutes on every PR" |
| "Maintained monitoring dashboards" | "Reduced mean time to detection from 45 minutes to 4 minutes by rebuilding observability stack with structured logging and real-time alerting" |

**Pattern:** `[verb] [thing]` → `[outcome with metric] by [specific action with scope/tool/scale]`

### technical_to_commercial
Translate technical achievements into terms that resonate with non-technical hiring managers by anchoring to business value.

| Before | After |
|--------|-------|
| "Refactored authentication module" | "Eliminated 2,300 monthly support tickets by rebuilding authentication to support SSO and MFA, reducing IT escalations 68%" |
| "Migrated from monolith to microservices" | "Enabled independent team deployments — cutting release cycle from 2 weeks to same-day — by decomposing a 400k-line Rails monolith into 9 domain services" |
| "Optimized database queries" | "Reduced customer-facing page load time from 4.2s to 0.9s, improving checkout conversion 12%, by rewriting N+1 queries and adding targeted indexes" |

**Pattern:** `[technical action]` → `[user/business impact] by [technical action with specifics]`

### implicit_to_explicit_seniority
Surface the ownership, scope, and influence that is implied in the raw text but not stated explicitly.

| Before | After |
|--------|-------|
| "Helped with hiring" | "Designed and led technical interview process for 15-person platform team, improving offer acceptance rate from 60% to 85% over two hiring cycles" |
| "Worked on the on-call rotation" | "Owned incident response for 4-service payment cluster (99.95% SLA), driving blameless post-mortems that reduced P1 frequency 60% over 6 months" |
| "Did code reviews" | "Established code review standards adopted across 3 teams; mentored 6 mid-level engineers through architectural decision-making, 4 subsequently promoted to senior" |

**Pattern:** Implicit contribution → `[active ownership verb] [explicit scope] [measurable influence outcome]`

---

## 3. Strong Verb Inventory

Use these verbs to open bullets. They signal action, ownership, and impact. Do not start bullets with weak verbs ("was", "helped", "assisted", "worked on", "participated in").

### Delivery
shipped, launched, deployed, released, delivered, productionized, rolled out, published, integrated, migrated

### Scale
scaled, optimized, reduced, accelerated, automated, streamlined, consolidated, refactored, simplified, eliminated

### Leadership
led, directed, mentored, championed, established, defined, grew, recruited, coached, sponsored

### Design
architected, designed, built, created, engineered, prototyped, modeled, structured, standardized, formalized

### Impact
increased, decreased, eliminated, improved, transformed, restored, recovered, prevented, unlocked, enabled

---

## 4. Anti-Pattern Catalog

Detect these patterns in any input bullet. For each, apply the specified fix pattern.

### passive_voice
**Detection:** Bullet begins with or contains "was responsible for", "was tasked with", "was involved in", "was part of".
**Fix:** Rewrite with an active verb that names the actor and their specific contribution. Assign ownership explicitly.
- Before: "Was responsible for the API layer"
- After: "Owned and maintained the REST API layer serving 50M requests/day"

### duty_without_outcome
**Detection:** Bullet describes a responsibility or ongoing task but contains no outcome, metric, or result clause.
**Fix:** Add an outcome clause answering "what improved, by how much, for whom?"
- Before: "Managed the CI/CD pipeline for the mobile team"
- After: "Cut mobile release cycle from 10 days to 2 days by redesigning the CI/CD pipeline with parallel test execution and automated rollback"

### vague_quantifiers
**Detection:** Bullet contains "several", "many", "various", "numerous", "a number of", "multiple" without a specific count.
**Fix:** Replace with exact numbers, or use `[X]` placeholder if unknown. Never leave vague quantifiers in a published bullet.
- Before: "Improved performance for several high-traffic endpoints"
- After: "Improved p95 latency for 7 high-traffic endpoints from 800ms to 120ms"

### buzzword_stuffing
**Detection:** Bullet uses high-abstraction terms without specifying the concrete technology or technique: "cutting-edge", "state-of-the-art", "next-generation", "AI-powered", "cloud-native", "leveraged synergies".
**Fix:** Replace with the specific technology, model, architecture, or method used.
- Before: "Leveraged cutting-edge AI to improve customer experience"
- After: "Reduced customer churn 18% by deploying a fine-tuned BERT classifier that flags at-risk accounts 30 days before cancellation"

### missing_actor
**Detection:** Bullet is written in third-person passive or omits the subject entirely ("the system was redesigned", "a new process was introduced").
**Fix:** Rewrite in first-person active with an explicit action verb and scope.
- Before: "The authentication system was redesigned to support OAuth 2.0"
- After: "Redesigned authentication system to support OAuth 2.0, enabling enterprise SSO integrations that unblocked 14 Fortune 500 deals"

---

## 5. Before/After Examples Library

Each example follows this structure:
- **Raw:** the atom as captured from the source document
- **Gaps:** specific quality dimensions that fail the checklist
- **Transform:** which transformation rule(s) were applied
- **Enriched:** the publication-ready result

### Platform Engineering

**Example PE-1**
- **Raw:** "Managed Kubernetes clusters for production services"
- **Gaps:** duty_without_outcome, vague_quantifiers (no cluster count/scale), missing seniority signal
- **Transform:** task_to_outcome + implicit_to_explicit_seniority
- **Enriched:** "Owned Kubernetes infrastructure for 22 production services across 3 regions, reducing cluster incident rate 70% by introducing automated node health checks and PodDisruptionBudget policies"

**Example PE-2**
- **Raw:** "Helped reduce deployment failures"
- **Gaps:** passive_contribution (helped), missing_actor, duty_without_outcome, no technical substance
- **Transform:** implicit_to_explicit_seniority + technical_to_commercial
- **Enriched:** "Led root cause analysis initiative that identified flaky integration tests as source of 85% of deployment failures; rebuilt test isolation strategy, cutting failed deploys from 12/week to 1/week"

**Example PE-3**
- **Raw:** "Worked on improving the observability stack using various tools"
- **Gaps:** vague_quantifiers (various), duty_without_outcome, missing seniority signal
- **Transform:** task_to_outcome + technical_to_commercial
- **Enriched:** "Reduced MTTR from 52 minutes to 7 minutes by replacing ad-hoc logging with structured OpenTelemetry traces and Grafana alerting dashboards across 8 services"

### Product Engineering

**Example PdE-1**
- **Raw:** "Built features for the checkout flow"
- **Gaps:** duty_without_outcome, no scope, no business relevance
- **Transform:** task_to_outcome + technical_to_commercial
- **Enriched:** "Shipped redesigned checkout flow (React 18 + Stripe Elements) that reduced cart abandonment 22% and increased mobile conversion from 1.8% to 3.1%"

**Example PdE-2**
- **Raw:** "Was responsible for the notification system"
- **Gaps:** passive_voice, duty_without_outcome, no technical substance
- **Transform:** passive_voice fix + task_to_outcome
- **Enriched:** "Owned notification delivery service (SNS + SQS fan-out) processing 2M messages/day at 99.98% delivery rate, down from 94.3% before re-architecture"

**Example PdE-3**
- **Raw:** "Helped improve app performance"
- **Gaps:** passive_contribution, missing_actor, no technical substance, no evidence
- **Transform:** implicit_to_explicit_seniority + technical_to_commercial
- **Enriched:** "Profiled and optimized React rendering hot-paths using Chrome DevTools and React Profiler, reducing Time-to-Interactive from 6.4s to 1.9s on mid-range Android devices"

### Data Engineering

**Example DE-1**
- **Raw:** "Managed data pipelines for the analytics team"
- **Gaps:** duty_without_outcome, no technical substance, vague scope
- **Transform:** task_to_outcome
- **Enriched:** "Maintained 14 Airflow DAGs ingesting 800GB/day from 6 source systems into Snowflake; reduced pipeline failure rate from 18% to 2% by adding idempotent retry logic and schema validation gates"

**Example DE-2**
- **Raw:** "Built several ML models to improve recommendations"
- **Gaps:** vague_quantifiers (several), no evidence, no technical substance
- **Transform:** vague_quantifiers fix + technical_to_commercial
- **Enriched:** "Trained and deployed 3 collaborative-filtering models (PyTorch, served via TorchServe) that increased recommendation click-through 34% and contributed $2.1M incremental annual GMV"

**Example DE-3**
- **Raw:** "Worked on data quality improvements"
- **Gaps:** passive_contribution, duty_without_outcome, no technical substance
- **Transform:** task_to_outcome + implicit_to_explicit_seniority
- **Enriched:** "Designed and implemented data quality framework using Great Expectations, catching 97% of schema drift and null-rate anomalies before they reached downstream dashboards; reduced analyst data-correction hours from 40/week to under 3"

### Engineering Leadership

**Example EL-1**
- **Raw:** "Managed a team of engineers"
- **Gaps:** duty_without_outcome, no scope, no seniority signal (ironic for leadership), no evidence
- **Transform:** implicit_to_explicit_seniority + task_to_outcome
- **Enriched:** "Led 9-person platform engineering team through 18-month modernization program, growing 3 engineers to senior, maintaining 95% retention, and delivering all 4 quarterly objectives on schedule"

**Example EL-2**
- **Raw:** "Was involved in the hiring process"
- **Gaps:** passive_voice, missing_actor, vague scope
- **Transform:** passive_voice fix + implicit_to_explicit_seniority
- **Enriched:** "Owned full-cycle hiring for senior and staff backend roles; sourced and interviewed 80+ candidates, filled 6 positions in 11 weeks average (vs. 22-week company median), and introduced structured rubrics adopted org-wide"

**Example EL-3**
- **Raw:** "Helped with technical strategy"
- **Gaps:** passive_contribution, duty_without_outcome, no scope
- **Transform:** implicit_to_explicit_seniority + technical_to_commercial
- **Enriched:** "Co-authored 3-year infrastructure roadmap (presented to CTO and Board) that reallocated $4M from legacy maintenance to platform investment, enabling 2× engineering velocity without headcount growth"

---

## 6. Scoring Rubric Definitions

These are the canonical score level definitions for all five quality dimensions. Both the atom scorer and the enrichment reviewer use this rubric. Do not redefine scores in other prompt files — reference this section.

Scores are integers 1–5. A score of 3 is the minimum acceptable for a polished resume bullet. Scores of 1–2 require enrichment. Scores of 4–5 are publish-ready.

### technical_depth

| Score | Definition |
|-------|-----------|
| 1 | No technical content. Could describe any non-technical role. |
| 2 | Generic technical reference (e.g., "cloud", "databases") without naming specific tools. |
| 3 | Names at least one specific technology, language, framework, or architecture pattern. |
| 4 | Names 2+ specific technologies with context about how they interact or why they were chosen. |
| 5 | Articulates a technical decision, trade-off, or architecture with enough specificity that a peer engineer could reproduce or evaluate the approach. |

### commercial_relevance

| Score | Definition |
|-------|-----------|
| 1 | No connection to business outcomes. Pure technical description. |
| 2 | Implies a business benefit but does not state it explicitly. |
| 3 | States a business outcome (revenue, cost, users, reliability) but without quantification. |
| 4 | States a quantified business outcome (e.g., "reduced churn 15%", "saved $200K/year"). |
| 5 | Quantified business outcome with causal chain — explains mechanism linking technical action to business result. |

### seniority_signal

| Score | Definition |
|-------|-----------|
| 1 | No ownership or scope signal. Could be an intern or contractor task. |
| 2 | Implied participation. Uses "helped", "assisted", "contributed to". |
| 3 | Clear individual ownership of a bounded deliverable, or explicit scope of responsibility. |
| 4 | Organizational influence: cross-team scope, defined standards, or mentorship of named individuals. |
| 5 | Strategic influence: shaped direction, built function from scratch, led through ambiguity at org level. |

### evidence_quality

| Score | Definition |
|-------|-----------|
| 1 | No evidence. Entirely assertion-based ("significantly improved", "greatly reduced"). |
| 2 | Relative claim without baseline ("cut latency in half") or vague quantifier ("several", "many"). |
| 3 | Single concrete metric or fact (a number, timeline, team size, or named milestone). |
| 4 | Two or more concrete facts that together tell a complete story (before + after, scope + outcome). |
| 5 | Full evidential chain: baseline, action, outcome, and at least one secondary effect or context anchor. |

### clarity

| Score | Definition |
|-------|-----------|
| 1 | Incomprehensible to a non-specialist. Dense jargon, run-on sentence, or unclear subject. |
| 2 | Requires domain knowledge to parse. More than one re-read needed. |
| 3 | Readable on first pass by a technical hiring manager. Subject-verb-object structure present. |
| 4 | Readable by any hiring manager (technical or not). Single idea, active voice, no unexplained jargon. |
| 5 | Instantly compelling. First clause delivers the outcome, second clause explains how. Under 25 words. |
