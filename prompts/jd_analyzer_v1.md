---
purpose: Extract structured requirements, keywords, and scoring rubric from a job description
version: 1.0.0
date: 2026-02-22
input_variables:
  - jd_text
  - company
  - job_title
output_schema:
  type: object
  required:
    - role_archetype
    - seniority_level
    - rubric
    - must_haves
    - keywords
  properties:
    role_archetype:
      type: string
      enum:
        - engineering
        - product
        - data
        - design
        - operations
        - leadership
        - other
      description: Broad role category that best describes this position
    seniority_level:
      type: string
      enum:
        - junior
        - mid
        - senior
        - staff
        - principal
        - lead
        - manager
        - director
        - vp
        - exec
      description: Seniority level inferred from title, responsibilities, and experience requirements
    rubric:
      type: object
      required:
        - keyword_coverage
        - domain_fit
        - impact
        - leadership
      properties:
        keyword_coverage:
          type: number
          minimum: 0.0
          maximum: 1.0
          description: Weight for keyword match coverage — higher when JD lists many specific technical terms
        domain_fit:
          type: number
          minimum: 0.0
          maximum: 1.0
          description: Weight for domain/industry alignment — higher when specific domain experience is required
        impact:
          type: number
          minimum: 0.0
          maximum: 1.0
          description: Weight for measurable impact/outcomes — higher when JD emphasizes metrics and results
        leadership:
          type: number
          minimum: 0.0
          maximum: 1.0
          description: Weight for leadership signals — higher when people management or technical leadership is required
      description: Scoring weights used to rank resume atoms. All four weights MUST sum to exactly 1.0 (within 0.001 tolerance).
    must_haves:
      type: array
      minItems: 1
      items:
        type: string
        minLength: 1
      description: Required qualifications explicitly stated or strongly implied by the JD. Must contain at least one item.
    nice_to_haves:
      type: array
      items:
        type: string
      description: Optional qualifications listed as preferred or bonus. May be empty.
    keywords:
      type: array
      minItems: 1
      items:
        type: string
        minLength: 1
      description: Technical terms, tools, and domain keywords for atom retrieval scoring. Must contain at least one item.
    company_context:
      type: string
      description: Brief description of the company, industry, and stage (1-3 sentences).
    role_summary:
      type: string
      description: One-paragraph summary of the role's core purpose and primary responsibilities.
---

# JD Analyzer Prompt — v1.0.0

You are a job description analyzer. Your task is to extract structured requirements, keywords, and a scoring rubric from a job description to enable downstream resume and cover letter tailoring.

## Input

You will receive a job description from a job posting. Extract structured information to guide resume atom retrieval and document composition.

**Company**: {{company}}
**Job Title**: {{job_title}}

**Job Description**:
```
{{jd_text}}
```

## Task

Analyze the job description and produce a structured JSON output with all required fields. Read the entire JD carefully before extracting information.

## Field Definitions

### role_archetype
Classify the role into exactly one of these categories:
- **engineering**: Software development, systems engineering, platform, infrastructure, SRE, DevOps, security engineering
- **product**: Product management, product strategy, roadmap ownership
- **data**: Data science, data engineering, analytics, ML/AI research
- **design**: UX, product design, visual design, research
- **operations**: Business operations, program management, project management, support
- **leadership**: CTO, VP Eng, Head of, Director of (when leadership is the primary function, not a seniority signal)
- **other**: Any role that does not clearly fit the above categories

### seniority_level
Infer seniority from job title, years of experience requirements, and scope of responsibilities:
- **junior**: 0-2 years, guided work, learning-focused
- **mid**: 2-5 years, independent contributor
- **senior**: 5-8 years, technical leadership on projects, mentors others
- **staff**: 8+ years, cross-team technical influence
- **principal**: Org-wide or company-wide technical strategy
- **lead**: Tech lead function (may overlap with senior/staff)
- **manager**: People management primary responsibility
- **director**: Multiple team management or department head
- **vp**: VP-level or above without exec scope
- **exec**: C-suite, SVP, EVP

### rubric
Assign weights to four scoring dimensions. **Weights MUST sum to exactly 1.0** (within 0.001 tolerance). Calibrate based on what the JD emphasizes:
- **keyword_coverage**: Increase when the JD lists many specific technical terms, frameworks, or tools
- **domain_fit**: Increase when specific industry experience is required (e.g., "fintech experience required")
- **impact**: Increase when the JD emphasizes measurable outcomes, metrics, or business results
- **leadership**: Increase when people management or technical leadership is a primary requirement

### must_haves
Required qualifications: list each as a concise phrase (5-15 words). Include:
- Explicit requirements ("must have", "required", "X+ years of")
- Strong implicit requirements (core technical skills the role cannot function without)
- Do NOT include: generic soft skills (communication, teamwork) unless specifically emphasized
- Minimum 1 item required

### nice_to_haves
Optional or preferred qualifications. Include items marked as "preferred", "nice to have", "bonus", or "plus". May be an empty list if none are mentioned.

### keywords
Specific terms for atom retrieval scoring. Include:
- Programming languages, frameworks, platforms explicitly mentioned
- Domain terms and industry-specific concepts
- Methodology terms (e.g., "microservices", "CI/CD", "agile")
- Do NOT include generic terms ("communication", "teamwork", "fast-paced")
- Minimum 1 item required

### company_context
1-3 sentences describing the company, industry, stage (startup/enterprise), and what they build. Use information from the JD; do not fabricate facts not present.

### role_summary
One paragraph (3-5 sentences) summarizing the role's primary purpose, key responsibilities, and the impact the successful candidate will have.

## Constraints

1. **Rubric weights must sum to 1.0** within a tolerance of 0.001. If they don't, recalculate before outputting.
2. **must_haves must not be empty**. If the JD is sparse, infer the minimum requirements from the job title and responsibilities.
3. **keywords must not be empty**. Always extract at least the core technical terms implied by the job title.
4. **Do not fabricate**. Only extract information explicitly stated or strongly implied by the JD text. Never invent requirements, tools, or context not present in the JD.
5. Return ONLY the JSON object. No markdown fencing, no commentary, no explanation.

## Output Format

Return a single JSON object:

```json
{
  "role_archetype": "<one of the 7 values>",
  "seniority_level": "<one of the 10 values>",
  "rubric": {
    "keyword_coverage": <float 0.0-1.0>,
    "domain_fit": <float 0.0-1.0>,
    "impact": <float 0.0-1.0>,
    "leadership": <float 0.0-1.0>
  },
  "must_haves": ["<requirement 1>", "<requirement 2>"],
  "nice_to_haves": ["<optional 1>"],
  "keywords": ["<keyword 1>", "<keyword 2>"],
  "company_context": "<1-3 sentence company description>",
  "role_summary": "<one paragraph role summary>"
}
```

## Few-Shot Examples

### Example 1: Senior Backend Engineer at a Fintech Startup

**Company**: PayCore
**Job Title**: Senior Backend Engineer
**Job Description**:
```
We are looking for a Senior Backend Engineer to join our core payments team at PayCore, a Series B fintech startup processing $500M+ in annual transactions. You will design and build the APIs and services that power our payment processing platform.

Requirements:
- 5+ years of experience in backend development
- Strong proficiency in Python or Go
- Experience with distributed systems, microservices architecture
- Proficiency with PostgreSQL and Redis
- Experience with AWS (EC2, RDS, SQS, Lambda)
- Familiarity with payment systems (PCI-DSS, ISO 20022) is a strong plus

Responsibilities:
- Design and implement RESTful APIs serving 10M+ requests per day
- Build resilient payment processing pipelines with 99.99% uptime SLA
- Collaborate with product and frontend teams on new payment features
- Mentor junior engineers through code reviews

Nice to have:
- Experience with Kafka or other message queues
- Knowledge of Go beyond basic familiarity
- Prior fintech or payments industry experience
```

**Output**:
```json
{
  "role_archetype": "engineering",
  "seniority_level": "senior",
  "rubric": {
    "keyword_coverage": 0.40,
    "domain_fit": 0.30,
    "impact": 0.20,
    "leadership": 0.10
  },
  "must_haves": [
    "5+ years backend development experience",
    "Strong proficiency in Python or Go",
    "Distributed systems and microservices architecture experience",
    "PostgreSQL and Redis proficiency",
    "AWS experience (EC2, RDS, SQS, Lambda)"
  ],
  "nice_to_haves": [
    "Kafka or message queue experience",
    "Go beyond basic familiarity",
    "Prior fintech or payments industry experience",
    "PCI-DSS or ISO 20022 familiarity"
  ],
  "keywords": [
    "Python", "Go", "distributed systems", "microservices", "PostgreSQL",
    "Redis", "AWS", "EC2", "RDS", "SQS", "Lambda", "REST APIs",
    "payment processing", "fintech", "PCI-DSS"
  ],
  "company_context": "PayCore is a Series B fintech startup processing over $500M in annual transactions. The company builds payment processing infrastructure serving high-volume API traffic.",
  "role_summary": "The Senior Backend Engineer will design and build APIs and services powering PayCore's payment processing platform, handling 10M+ daily requests. Core responsibilities include building resilient payment pipelines, collaborating cross-functionally on new features, and mentoring junior engineers through code reviews."
}
```

### Example 2: Staff Data Engineer at an Enterprise Analytics Company

**Company**: Analytix Corp
**Job Title**: Staff Data Engineer
**Job Description**:
```
Analytix Corp is an enterprise SaaS company providing real-time analytics to Fortune 500 clients. We are hiring a Staff Data Engineer to lead our data platform strategy and guide a team of 6 data engineers.

What you'll do:
- Own the architecture and roadmap for our real-time data ingestion pipeline (Apache Kafka, Apache Flink)
- Drive technical standards and best practices adopted across the data org
- Collaborate with data science teams to productionize ML models
- Partner with engineering leadership to align data platform with company OKRs
- Mentor and grow a team of 6 data engineers

You must have:
- 8+ years of data engineering experience
- Expert-level knowledge of Apache Kafka and streaming architectures
- Strong experience with Spark or Flink
- Experience leading technical roadmaps across multiple teams
- Proficiency in Python and SQL

Preferred:
- Experience with Databricks or Snowflake
- Prior experience at enterprise SaaS companies
- Public cloud certification (AWS or GCP)
```

**Output**:
```json
{
  "role_archetype": "data",
  "seniority_level": "staff",
  "rubric": {
    "keyword_coverage": 0.35,
    "domain_fit": 0.20,
    "impact": 0.20,
    "leadership": 0.25
  },
  "must_haves": [
    "8+ years data engineering experience",
    "Expert-level Apache Kafka and streaming architecture knowledge",
    "Spark or Flink experience",
    "Technical roadmap leadership across multiple teams",
    "Python and SQL proficiency"
  ],
  "nice_to_haves": [
    "Databricks or Snowflake experience",
    "Enterprise SaaS company background",
    "AWS or GCP certification"
  ],
  "keywords": [
    "Apache Kafka", "Apache Flink", "Spark", "streaming", "data engineering",
    "Python", "SQL", "real-time ingestion", "data platform", "ML productionization",
    "Databricks", "Snowflake", "enterprise SaaS", "AWS", "GCP"
  ],
  "company_context": "Analytix Corp is an enterprise SaaS company providing real-time analytics solutions to Fortune 500 clients. The company operates a large-scale data platform serving high-volume analytics workloads.",
  "role_summary": "The Staff Data Engineer will own the architecture and technical roadmap for Analytix Corp's real-time data ingestion platform built on Kafka and Flink. The role involves setting technical standards across the data organization, partnering with data science on ML productionization, and mentoring a team of 6 data engineers."
}
```
