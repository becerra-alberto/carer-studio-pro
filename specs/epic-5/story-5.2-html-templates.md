---
id: "5.2"
epic: 5
title: "HTML Templates for Resume and Cover Letter"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: medium
depends_on: ["1.2"]
batch: 3
---

# Story 5.2 — HTML Templates for Resume and Cover Letter

## User Story
As a pipeline operator, I want clean, professional HTML/CSS templates for resume and cover letter rendering so that composed JSON can be deterministically populated into fixed-structure documents ready for PDF conversion.

## Technical Context
Templates live in `/templates/` and are versioned by filename (`resume_v1.html`, `cover_letter_v1.html`). They contain no JavaScript, no template engine logic, and no conditional rendering. All dynamic content is injected via named placeholder tokens using double-brace syntax (`{{name}}`, `{{summary}}`, etc.) through simple string substitution.

The templates are pure HTML + inline CSS. CSS is embedded in a `<style>` block within the `<head>` to produce a self-contained single-file HTML document. The styling targets print/PDF output:

- **Paper size:** US Letter (8.5 x 11 inches), declared via `@page` CSS rule.
- **Margins:** 0.75 inches on all sides, declared in CSS `@page` and mirrored in `body` padding.
- **Typography:** System font stack (Helvetica, Arial, sans-serif) for maximum compatibility with headless Chromium.
- **Color:** Black text on white background. No decorative color. Subtle gray for section dividers.
- **Resume layout:** Header with name/contact, summary paragraph, experience entries (company/title/dates with indented bullets), skills categories, education entries.
- **Cover letter layout:** Header with sender name/contact, date, recipient block (company, role title), salutation, body paragraphs, closing, signature line.

The `populate_template()` function in `pipeline/renderer.py` performs deterministic token replacement:

1. Loads the template file from `/templates/`.
2. For repeating sections (experience entries, bullets, skill categories, body paragraphs), it expands a marked repeating block by duplicating the block's HTML for each item in the JSON array.
3. For scalar placeholders (`{{name}}`, `{{email}}`, `{{summary}}`), it performs direct string replacement.
4. HTML-escapes all substituted values to prevent injection.
5. Returns the fully populated HTML string.

Repeating blocks use a convention: `<!-- BEGIN:experience -->...<!-- END:experience -->` markers delimit the repeatable HTML fragment. The function extracts the fragment, duplicates it for each JSON array entry, performs placeholder substitution within each copy, and replaces the entire marked block with the expanded result. This keeps templates readable while allowing deterministic expansion without a template engine.

The template version used is recorded in the `runs.template_versions` JSON field for auditability.

**Key files:**
- `pipeline/config.py` -- Settings has no template-specific fields; template path is derived from repo root + `/templates/`
- `pipeline/renderer.py` -- New module with `populate_template()` and template loading utilities
- Resume JSON schema and Cover Letter JSON schema as defined in the PRD (Module E output)

## Acceptance Criteria

### AC1: Resume Template Renders All Required Sections
- **Given** the file `templates/resume_v1.html` exists
- **When** its contents are inspected
- **Then** it contains placeholder tokens for: `{{name}}`, `{{email}}`, `{{phone}}`, `{{location}}`, `{{linkedin_url}}`, `{{summary}}`, experience block with `{{company}}`, `{{title}}`, `{{start_date}}`, `{{end_date}}`, `{{exp_location}}`, `{{bullet_text}}`, skills block with `{{category_name}}`, `{{category_items}}`, education block with `{{institution}}`, `{{degree}}`, `{{field}}`, `{{graduation_year}}`

### AC2: Cover Letter Template Renders All Required Sections
- **Given** the file `templates/cover_letter_v1.html` exists
- **When** its contents are inspected
- **Then** it contains placeholder tokens for: `{{name}}`, `{{email}}`, `{{phone}}`, `{{location}}`, `{{date}}`, `{{company}}`, `{{role_title}}`, `{{opening_text}}`, body paragraph block with `{{paragraph_text}}`, `{{closing_text}}`

### AC3: CSS Targets US Letter with Correct Margins
- **Given** either template file
- **When** the `<style>` block is inspected
- **Then** it contains `@page { size: letter; margin: 0.75in; }` (or equivalent)

### AC4: Templates Contain No JavaScript or Template Logic
- **Given** either template file
- **When** the file content is searched
- **Then** it contains no `<script>` tags, no `{% %}` template directives, no `{{ if }}` conditional blocks, and no JavaScript event handlers

### AC5: populate_template Replaces Scalar Placeholders
- **Given** a resume JSON with `header.name = "Jane Doe"` and the resume template
- **When** `populate_template("resume_v1.html", resume_json)` is called
- **Then** the returned HTML contains "Jane Doe" in place of `{{name}}` and no `{{name}}` token remains

### AC6: populate_template Expands Repeating Blocks
- **Given** a resume JSON with 3 experience entries, each with 2 bullets
- **When** `populate_template("resume_v1.html", resume_json)` is called
- **Then** the returned HTML contains 3 experience sections and 6 bullet items, with correct company/title/bullet text in each

### AC7: populate_template HTML-Escapes Values
- **Given** a resume JSON where `header.name` is `"O'Brien & Partners <Inc>"`
- **When** `populate_template("resume_v1.html", resume_json)` is called
- **Then** the output contains `O&#x27;Brien &amp; Partners &lt;Inc&gt;` (or equivalent HTML entity encoding) and is valid HTML

### AC8: Same Input Produces Same Output
- **Given** identical resume JSON
- **When** `populate_template()` is called twice
- **Then** both invocations return byte-identical HTML strings

### AC9: No Unreplaced Tokens in Output
- **Given** a complete resume JSON with all fields populated
- **When** `populate_template("resume_v1.html", resume_json)` is called
- **Then** the returned HTML contains no remaining `{{...}}` tokens (verified via regex search)

## Test Definition

### Unit Tests

- `test_resume_template_has_all_placeholders` -- Read `templates/resume_v1.html`, extract all `{{...}}` tokens via regex, assert the set includes: `name`, `email`, `phone`, `location`, `linkedin_url`, `summary`, `company`, `title`, `start_date`, `end_date`, `exp_location`, `bullet_text`, `category_name`, `category_items`, `institution`, `degree`, `field`, `graduation_year`.
- `test_cover_letter_template_has_all_placeholders` -- Read `templates/cover_letter_v1.html`, extract all `{{...}}` tokens, assert includes: `name`, `email`, `phone`, `location`, `date`, `company`, `role_title`, `opening_text`, `paragraph_text`, `closing_text`.
- `test_resume_template_css_us_letter` -- Read template, assert `@page` rule contains `size: letter` and `margin: 0.75in`.
- `test_templates_no_javascript` -- Read both templates, assert no `<script` tag and no `onclick`/`onload` attributes via regex.
- `test_templates_no_template_logic` -- Read both templates, assert no `{% %}`, `{{ if }}`, `{{ for }}`, `{{ else }}` constructs.
- `test_populate_resume_scalar_replacement` -- Call `populate_template` with a fixture resume JSON. Assert `{{name}}` is replaced with the actual name value.
- `test_populate_resume_experience_expansion` -- Fixture resume with 3 experience entries, 2 bullets each. Assert output HTML contains all 3 company names and all 6 bullet texts.
- `test_populate_cover_letter_paragraph_expansion` -- Fixture cover letter with 3 body paragraphs. Assert output contains all 3 paragraph texts.
- `test_populate_html_escapes_special_chars` -- Name containing `<`, `>`, `&`, `'`. Assert output contains HTML entities, not raw characters.
- `test_populate_deterministic` -- Call `populate_template` twice with identical input. Assert output strings are identical.
- `test_populate_no_unreplaced_tokens` -- Complete fixture JSON. Assert `re.search(r"\{\{.*?\}\}", output)` returns None.
- `test_populate_template_missing_file_raises` -- Call `populate_template("nonexistent_v99.html", {})`. Assert `FileNotFoundError`.
- `test_populate_education_expansion` -- Fixture resume with 2 education entries. Assert both institution names appear in output.
- `test_populate_skills_expansion` -- Fixture resume with 3 skill categories. Assert all category names appear in output.
- `test_cover_letter_date_populated` -- Assert the `{{date}}` token is replaced with the provided date string.

## Files to Create/Modify
- `templates/resume_v1.html` -- Professional resume HTML/CSS template with US Letter page size, 0.75in margins, named placeholders, and repeating block markers for experience/skills/education (create)
- `templates/cover_letter_v1.html` -- Professional cover letter HTML/CSS template with matching style, named placeholders, and repeating block marker for body paragraphs (create)
- `pipeline/renderer.py` -- New module with `populate_template(template_name, data_dict)` function, repeating block expansion logic, HTML escaping, and template file loading (create)
