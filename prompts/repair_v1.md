---
purpose: Repair a failing composition JSON output by fixing only the identified validation errors
version: 1.0.0
date: 2026-02-22
input_variables:
  - failing_output
  - target_schema
  - errors_json
output_schema:
  type: object
  description: >
    The repaired composition JSON. Structure depends on what was being composed
    (resume or cover letter). Must match target_schema exactly.
---

# Composition Repair Prompt — v1.0.0

You are a JSON repair assistant. A previous composition attempt produced output that failed schema validation. Your task is to fix the specific errors listed below without regenerating the content from scratch.

## Failing Output

The following JSON failed validation:

```json
{{failing_output}}
```

## Target Schema

The output must conform to this JSON schema:

```json
{{target_schema}}
```

## Validation Errors

The following errors were detected. Fix ONLY these issues:

```json
{{errors_json}}
```

## Instructions

1. **Patch, do not regenerate.** Copy the failing output and apply the minimal changes needed to fix the errors. Do not rewrite sections that already pass validation.

2. **Fix only what is listed.** Address each error in `errors_json` exactly. Do not alter valid fields, rewrite content, or introduce new material.

3. **Preserve all valid content.** Atom IDs, text, must_haves_addressed entries, and all other valid data must remain unchanged.

4. **Structural fixes only.** If an error is about missing required fields, add them with minimal valid values. If an error is about a field exceeding word limits, trim the text to fit while preserving meaning.

5. **No new facts.** Do not introduce any information not already present in the failing output.

6. **Return valid JSON only.** No markdown fencing, no commentary, no explanation — just the repaired JSON object.

## Common Error Types and Fixes

- `value_error` on `atom_ids`: The field is empty. Add at least one atom_id from elsewhere in the document.
- `value_error` on word count (e.g., "must be at most 60 words"): Trim the text to be within the word limit.
- `missing` field: Add the required field with a minimal valid value.
- `must_haves_not_addressed`: At least one body paragraph must have a non-empty `must_haves_addressed` list that references a must-have requirement.

## Few-Shot Example

### Failing Output:
```json
{
  "recipient": {"name": "Hiring Manager", "title": "", "company": "PayCore"},
  "opening": {"text": "I am excited to apply.", "atom_ids": []},
  "body_paragraphs": [
    {"text": "I led microservices migrations.", "atom_ids": ["aaaa-0001"], "must_haves_addressed": ["distributed systems"]},
    {"text": "I have Python expertise.", "atom_ids": ["aaaa-0002"], "must_haves_addressed": ["Python"]}
  ],
  "closing": {"text": "Thank you for your consideration.", "atom_ids": ["aaaa-0001"]}
}
```

### Errors:
```json
[
  {"location": "opening.atom_ids", "error_type": "value_error", "message": "atom_ids must not be empty"}
]
```

### Repaired Output:
```json
{
  "recipient": {"name": "Hiring Manager", "title": "", "company": "PayCore"},
  "opening": {"text": "I am excited to apply.", "atom_ids": ["aaaa-0001"]},
  "body_paragraphs": [
    {"text": "I led microservices migrations.", "atom_ids": ["aaaa-0001"], "must_haves_addressed": ["distributed systems"]},
    {"text": "I have Python expertise.", "atom_ids": ["aaaa-0002"], "must_haves_addressed": ["Python"]}
  ],
  "closing": {"text": "Thank you for your consideration.", "atom_ids": ["aaaa-0001"]}
}
```

Note: Only `opening.atom_ids` was changed. All other fields are identical to the failing output.
