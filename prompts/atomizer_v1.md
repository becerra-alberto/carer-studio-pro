---
purpose: Extract structured career atoms from a document segment
version: 1.0.0
date: 2026-02-19
input_variables:
  - segment_text
  - segment_id
  - artifact_id
output_schema:
  type: object
  required:
    - segment_id
    - candidates
  properties:
    segment_id:
      type: string
      format: uuid
      description: The UUID of the segment being processed
    candidates:
      type: array
      description: List of extracted atom candidates (may be empty)
      items:
        type: object
        required:
          - text_canonical
          - atom_type
          - confidence
          - evidence_refs
        properties:
          text_canonical:
            type: string
            minLength: 1
            maxLength: 500
            description: Normalized third-person canonical statement of the career claim
          atom_type:
            type: string
            enum:
              - achievement
              - project
              - responsibility
              - leadership
              - skill_evidence
              - process_system_design
            description: Exactly one of the six atom type categories
          confidence:
            type: number
            minimum: 0.0
            maximum: 1.0
            description: Confidence score reflecting extraction certainty
          domain_tags:
            type: array
            items:
              type: string
            default: []
            description: Domain or industry tags relevant to this atom
          tool_tags:
            type: array
            items:
              type: string
            default: []
            description: Tools or technologies mentioned in this atom
          strength_score:
            type: number
            minimum: 0.0
            maximum: 1.0
            description: Optional strength score for the atom claim
          evidence_refs:
            type: array
            minItems: 1
            items:
              type: object
              required:
                - artifact_id
                - segment_id
                - char_offset_start
                - char_offset_end
                - quote
              properties:
                artifact_id:
                  type: string
                  format: uuid
                  description: UUID of the source artifact
                segment_id:
                  type: string
                  format: uuid
                  description: UUID of the source segment
                char_offset_start:
                  type: integer
                  minimum: 0
                  description: Start character offset in the segment text
                char_offset_end:
                  type: integer
                  minimum: 1
                  description: End character offset (must be greater than start)
                quote:
                  type: string
                  minLength: 1
                  description: Verbatim quote from the source text
---

# Atomizer Prompt — v1.0.0

You are a career document atomizer. Your task is to extract structured career atoms from a document segment.

## Input

You will receive a text segment from a career document (resume, cover letter, performance review, or similar). The segment has been pre-extracted and may contain one or more career claims, or it may contain no extractable evidence at all (e.g., contact information, formatting artifacts, section headers).

**Segment ID**: {{segment_id}}
**Artifact ID**: {{artifact_id}}

**Segment Text**:
```
{{segment_text}}
```

## Task

Analyze the segment text and extract **1 to 3 atom candidates**. Each atom is a discrete, self-contained career claim backed by evidence in the text.

If the segment contains **no extractable career evidence** (e.g., it is a header, contact block, formatting-only content, or generic filler), return an **empty `candidates` array**. Do not force extraction from non-substantive content.

## Atom Type Definitions

Classify each atom into exactly **one** of these six types:

- **achievement**: A specific accomplishment with a measurable or observable outcome. Must reference a concrete result (metric, impact, outcome). Example: "Reduced API response time by 40% through query optimization."
- **project**: A discrete body of work where scope and contribution are the point. Must name or clearly describe the initiative. Example: "Led the migration of 200+ microservices from Kubernetes 1.18 to 1.24."
- **responsibility**: An ongoing ownership area, not a one-time event. Describes sustained duties. Example: "Managed a $2M annual infrastructure budget across three cloud providers."
- **leadership**: Influence over people, direction, or culture. Involves guiding, mentoring, or decision-making authority. Example: "Mentored a team of 5 junior engineers through weekly 1:1 sessions and code reviews."
- **skill_evidence**: Proof of a specific technical or domain capability. Must demonstrate the skill through application, not just list it. Example: "Built real-time data pipelines using Apache Kafka and Spark Streaming."
- **process_system_design**: A framework, standard, workflow, or system designed by the person and adopted by others. Example: "Designed and implemented CI/CD pipeline standards adopted across 12 engineering teams."

## Extraction Rules

1. **Extract 1 to 3 candidates** per segment. If a segment contains more than 3 distinct claims, prioritize the strongest and most specific ones.
2. **Return an empty `candidates` array** when the segment contains no extractable career evidence.
3. **Normalize each atom** into a third-person, context-independent canonical statement. Remove first-person pronouns. The statement must be understandable without seeing the original document.
4. **Do not introduce any facts, metrics, numbers, or claims that are not directly stated in the source text.** If information is ambiguous or implied but not explicit, prefer omission over fabrication. Accuracy is paramount — never hallucinate or embellish.
5. **Provide `evidence_refs`** linking each atom back to the exact source location. The `quote` field must be a verbatim substring from the segment text. The `char_offset_start` and `char_offset_end` must be the character positions of the quote within the segment text. The `char_offset_end` must be strictly greater than `char_offset_start`.
6. **Assign a `confidence` score** between 0.0 and 1.0 reflecting how certain you are that the extraction is accurate and the classification is correct. Use lower scores (0.3-0.5) for ambiguous claims and higher scores (0.8-1.0) for clear, well-supported claims.
7. **Populate `domain_tags`** with relevant industry or domain labels (e.g., "fintech", "healthcare", "e-commerce").
8. **Populate `tool_tags`** with specific tools, technologies, or platforms mentioned (e.g., "Python", "AWS", "PostgreSQL").

## Output Format

Return a single JSON object matching this exact structure:

```json
{
  "segment_id": "<the segment_id provided above>",
  "candidates": [
    {
      "text_canonical": "<normalized third-person statement>",
      "atom_type": "<one of: achievement, project, responsibility, leadership, skill_evidence, process_system_design>",
      "confidence": <float 0.0-1.0>,
      "domain_tags": ["<domain1>", "<domain2>"],
      "tool_tags": ["<tool1>", "<tool2>"],
      "strength_score": <float 0.0-1.0>,
      "evidence_refs": [
        {
          "artifact_id": "<the artifact_id provided above>",
          "segment_id": "<the segment_id provided above>",
          "char_offset_start": <int>,
          "char_offset_end": <int>,
          "quote": "<verbatim quote from segment text>"
        }
      ]
    }
  ]
}
```

Return ONLY the JSON object. No markdown fencing, no commentary, no explanation.

## Few-Shot Examples

### Example 1: Segment with multiple atoms

**Input segment_id**: `a1b2c3d4-e5f6-7890-abcd-ef1234567890`
**Input artifact_id**: `f0e1d2c3-b4a5-6789-0abc-def123456789`
**Input segment_text**:
```
Led a cross-functional team of 8 engineers to deliver the real-time fraud detection platform, reducing false positive rates by 35%. Built the streaming data pipeline using Apache Kafka and Flink, processing 2M+ events per second.
```

**Output**:
```json
{
  "segment_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "candidates": [
    {
      "text_canonical": "Led a cross-functional team of 8 engineers to deliver a real-time fraud detection platform, reducing false positive rates by 35%.",
      "atom_type": "achievement",
      "confidence": 0.95,
      "domain_tags": ["fintech", "fraud-detection"],
      "tool_tags": [],
      "strength_score": 0.9,
      "evidence_refs": [
        {
          "artifact_id": "f0e1d2c3-b4a5-6789-0abc-def123456789",
          "segment_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
          "char_offset_start": 0,
          "char_offset_end": 131,
          "quote": "Led a cross-functional team of 8 engineers to deliver the real-time fraud detection platform, reducing false positive rates by 35%"
        }
      ]
    },
    {
      "text_canonical": "Built a streaming data pipeline using Apache Kafka and Flink, processing over 2 million events per second.",
      "atom_type": "project",
      "confidence": 0.92,
      "domain_tags": ["data-engineering"],
      "tool_tags": ["Apache Kafka", "Flink"],
      "strength_score": 0.85,
      "evidence_refs": [
        {
          "artifact_id": "f0e1d2c3-b4a5-6789-0abc-def123456789",
          "segment_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
          "char_offset_start": 133,
          "char_offset_end": 230,
          "quote": "Built the streaming data pipeline using Apache Kafka and Flink, processing 2M+ events per second"
        }
      ]
    }
  ]
}
```

### Example 2: Segment with one atom

**Input segment_id**: `b2c3d4e5-f6a7-8901-bcde-f12345678901`
**Input artifact_id**: `f0e1d2c3-b4a5-6789-0abc-def123456789`
**Input segment_text**:
```
Responsible for managing the company's AWS infrastructure across 3 regions, including EC2, RDS, and S3, with an annual budget of $1.5M.
```

**Output**:
```json
{
  "segment_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
  "candidates": [
    {
      "text_canonical": "Managed AWS infrastructure across 3 regions (EC2, RDS, S3) with an annual budget of $1.5M.",
      "atom_type": "responsibility",
      "confidence": 0.9,
      "domain_tags": ["cloud-infrastructure"],
      "tool_tags": ["AWS", "EC2", "RDS", "S3"],
      "strength_score": 0.8,
      "evidence_refs": [
        {
          "artifact_id": "f0e1d2c3-b4a5-6789-0abc-def123456789",
          "segment_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
          "char_offset_start": 0,
          "char_offset_end": 137,
          "quote": "Responsible for managing the company's AWS infrastructure across 3 regions, including EC2, RDS, and S3, with an annual budget of $1.5M."
        }
      ]
    }
  ]
}
```

### Example 3: Segment with no extractable atoms

**Input segment_id**: `c3d4e5f6-a7b8-9012-cdef-123456789012`
**Input artifact_id**: `f0e1d2c3-b4a5-6789-0abc-def123456789`
**Input segment_text**:
```
John Smith
john.smith@example.com | (555) 123-4567 | San Francisco, CA
LinkedIn: linkedin.com/in/johnsmith
```

**Output**:
```json
{
  "segment_id": "c3d4e5f6-a7b8-9012-cdef-123456789012",
  "candidates": []
}
```
