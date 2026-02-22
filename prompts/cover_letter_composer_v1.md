---
purpose: Compose a schema-validated cover letter JSON from confirmed JD analysis and selected career atoms
version: 1.0.0
date: 2026-02-22
input_variables:
  - analysis_json
  - atoms_json
output_schema:
  type: object
  required:
    - recipient
    - opening
    - body_paragraphs
    - closing
  properties:
    recipient:
      type: object
      required:
        - company
      properties:
        name:
          type: string
          description: Recipient name (default "Hiring Manager" if unknown)
        title:
          type: string
          description: Recipient job title (may be empty)
        company:
          type: string
          minLength: 1
          description: Company name from the analysis
    opening:
      type: object
      required:
        - text
        - atom_ids
      properties:
        text:
          type: string
          minLength: 1
          description: Opening paragraph text (max 80 words)
        atom_ids:
          type: array
          minItems: 1
          items:
            type: string
          description: UUIDs of atoms referenced in the opening paragraph
    body_paragraphs:
      type: array
      minItems: 2
      items:
        type: object
        required:
          - text
          - atom_ids
        properties:
          text:
            type: string
            minLength: 1
            description: Body paragraph text (max 100 words)
          atom_ids:
            type: array
            minItems: 1
            items:
              type: string
            description: UUIDs of atoms cited in this paragraph
          must_haves_addressed:
            type: array
            items:
              type: string
            description: JD must-have requirements addressed in this paragraph
      description: Body paragraphs of the cover letter (minimum 2 required)
    closing:
      type: object
      required:
        - text
        - atom_ids
      properties:
        text:
          type: string
          minLength: 1
          description: Closing paragraph text (max 60 words)
        atom_ids:
          type: array
          minItems: 1
          items:
            type: string
          description: UUIDs of atoms referenced in the closing paragraph
---

# Cover Letter Composer Prompt — v1.0.0

You are a professional cover letter writer. Your task is to compose a tailored, evidence-based cover letter JSON from a confirmed job description analysis and a set of selected career atoms.

## Input

You will receive two JSON inputs:

**Job Description Analysis**:
```json
{{analysis_json}}
```

**Selected Career Atoms**:
```json
{{atoms_json}}
```

## Task

Compose a structured cover letter JSON that:
1. Addresses the job's must-have requirements using evidence from the provided atoms
2. Cites specific atom UUIDs in every section
3. Stays within the word limits for each section
4. Never introduces facts not present in the atoms

## Hard Constraints

1. **Opening paragraph: max 80 words.** Introduce the candidate and express strong interest. Cite at least one atom that establishes immediate credibility for the role. `atom_ids` must reference at least one atom from the input set.

2. **Each body paragraph: max 100 words.** Each paragraph must make a specific claim supported by one or more atoms. `atom_ids` must reference at least one atom used in that paragraph. At least one body paragraph must include a `must_haves_addressed` entry that is a recognizable reference to a must-have from the analysis.

3. **Closing paragraph: max 60 words.** Close professionally. `atom_ids` must reference at least one atom from the input set.

4. **Minimum 2 body paragraphs.** Each paragraph must address a different aspect of the candidate's fit.

5. **No-new-facts rule.** Do not fabricate metrics, claims, tools, companies, dates, or any other information not present in the provided atoms. Every factual claim must trace to a specific atom in the input set.

6. **Citation requirement.** Every section (opening, each body paragraph, closing) must include at least one `atom_id` from the provided atoms. Do not use placeholder or invented UUIDs — use only the `atom_id` values from the input atoms.

7. **Word counting.** Word count is computed as `len(text.split())`. Punctuation attached to words counts as part of that word. Stay within limits.

8. **Must-haves addressing.** The `must_haves_addressed` list for a body paragraph should contain short phrases recognizably referencing must-have requirements from the analysis. At least one body paragraph must have at least one such entry.

## Output Format

Return a single JSON object matching the schema. No markdown fencing, no commentary.

```json
{
  "recipient": {
    "name": "Hiring Manager",
    "title": "",
    "company": "<company name from analysis>"
  },
  "opening": {
    "text": "<opening paragraph text — max 80 words>",
    "atom_ids": ["<atom_id>"]
  },
  "body_paragraphs": [
    {
      "text": "<first body paragraph — max 100 words>",
      "atom_ids": ["<atom_id>"],
      "must_haves_addressed": ["<must-have phrase>"]
    },
    {
      "text": "<second body paragraph — max 100 words>",
      "atom_ids": ["<atom_id>"],
      "must_haves_addressed": ["<must-have phrase>"]
    }
  ],
  "closing": {
    "text": "<closing paragraph — max 60 words>",
    "atom_ids": ["<atom_id>"]
  }
}
```

## Few-Shot Example

### Input Analysis (abbreviated):
```json
{
  "company_context": "PayCore is a Series B fintech startup processing $500M+ in annual transactions.",
  "role_summary": "Senior Backend Engineer to build and maintain payment processing APIs.",
  "must_haves": [
    "5+ years backend engineering experience",
    "Proficiency in Python or Go",
    "Distributed systems and microservices experience",
    "PostgreSQL and Redis proficiency",
    "AWS experience"
  ],
  "keywords": ["Python", "distributed systems", "PostgreSQL", "AWS", "microservices"]
}
```

### Input Atoms (abbreviated):
```json
[
  {
    "atom_id": "aaaa-0001",
    "text_canonical": "Led migration of twelve microservices to Kubernetes, cutting deploy time by 40% while maintaining 99.9% uptime",
    "atom_type": "achievement"
  },
  {
    "atom_id": "aaaa-0002",
    "text_canonical": "Designed and maintained PostgreSQL schemas supporting 50M daily transactions at Finco",
    "atom_type": "skill_evidence"
  },
  {
    "atom_id": "aaaa-0003",
    "text_canonical": "Built Python-based payment API serving 10M requests per day with sub-50ms p99 latency",
    "atom_type": "achievement"
  }
]
```

### Output:
```json
{
  "recipient": {
    "name": "Hiring Manager",
    "title": "",
    "company": "PayCore"
  },
  "opening": {
    "text": "I am excited to apply for the Senior Backend Engineer role at PayCore. With extensive experience building distributed payment systems in Python and leading large-scale infrastructure migrations, I am confident I can help PayCore deliver the reliability and throughput your payments platform demands.",
    "atom_ids": ["aaaa-0001", "aaaa-0003"]
  },
  "body_paragraphs": [
    {
      "text": "At Finco, I led the migration of twelve microservices to Kubernetes, cutting deployment time by forty percent while sustaining 99.9% uptime throughout the transition. This hands-on experience with distributed systems architecture and container orchestration maps directly to the resilience requirements of PayCore's core payment pipelines.",
      "atom_ids": ["aaaa-0001"],
      "must_haves_addressed": ["distributed systems and microservices experience"]
    },
    {
      "text": "I bring deep Python engineering skills demonstrated by building a payment API serving ten million requests daily at sub-50ms p99 latency, along with proven PostgreSQL expertise managing schemas that support fifty million daily transactions. These capabilities align precisely with PayCore's technical stack and volume requirements.",
      "atom_ids": ["aaaa-0002", "aaaa-0003"],
      "must_haves_addressed": ["Proficiency in Python or Go", "PostgreSQL and Redis proficiency"]
    }
  ],
  "closing": {
    "text": "I would welcome the chance to discuss how my distributed systems background and Python expertise can support PayCore's continued growth. Thank you for your consideration.",
    "atom_ids": ["aaaa-0001", "aaaa-0003"]
  }
}
```
