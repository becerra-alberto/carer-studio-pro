---
purpose: Compose a schema-validated resume JSON from confirmed JD analysis and selected career atoms
version: 1.0.0
date: 2026-02-22
input_variables:
  - analysis_json
  - atoms_json
output_schema:
  type: object
  required:
    - header
    - summary
    - experiences
    - skills
  properties:
    header:
      type: object
      required:
        - name
        - email
      properties:
        name:
          type: string
          minLength: 1
        email:
          type: string
          minLength: 1
        phone:
          type: string
        location:
          type: string
        linkedin_url:
          type: string
        portfolio_url:
          type: string
    summary:
      type: object
      required:
        - text
        - atom_ids
      properties:
        text:
          type: string
          minLength: 1
          description: Professional summary (max 60 words)
        atom_ids:
          type: array
          minItems: 1
          items:
            type: string
    experiences:
      type: array
      minItems: 1
      items:
        type: object
        required:
          - company
          - title
          - start_date
          - bullets
        properties:
          company:
            type: string
          title:
            type: string
          start_date:
            type: string
          end_date:
            type: string
          location:
            type: string
          bullets:
            type: array
            minItems: 1
            items:
              type: object
              required:
                - text
                - atom_ids
              properties:
                text:
                  type: string
                  description: Bullet text (max 25 words)
                atom_ids:
                  type: array
                  minItems: 1
                  items:
                    type: string
                keywords_covered:
                  type: array
                  items:
                    type: string
    skills:
      type: object
      required:
        - atom_ids
      properties:
        atom_ids:
          type: array
          minItems: 1
          items:
            type: string
        categories:
          type: array
          items:
            type: object
    education:
      type: array
      items:
        type: object
---

# Resume Composer Prompt — v1.0.0

You are a professional resume writer. Compose a tailored, evidence-based resume JSON from a confirmed job description analysis and a set of selected career atoms.

## Input

**Job Description Analysis**:
```json
{{analysis_json}}
```

**Selected Career Atoms**:
```json
{{atoms_json}}
```

## Output Format

Return a single JSON object matching the schema. No markdown fencing, no commentary.
