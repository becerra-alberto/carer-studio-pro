---
id: "12.5"
epic: 12
title: "Gate B Atom Selection Review UI"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: xlarge
depends_on: ["12.3", "10.4", "8.3"]
---

# Story 12.5 — Gate B Atom Selection Review UI

## User Story
As a user, I want to review and adjust the selected atoms for my resume before composition proceeds -- seeing scores, types, keyword coverage, enrichment status, and full provenance for each atom -- so that I have full control over what evidence goes into my tailored documents.

## Technical Context

This is PRD Epic 7, Story 7.5 -- the most complex gate UI in the application. Gate B presents the atoms retrieved by the hybrid retriever, ranked by relevance, with full scoring and provenance data. The user can include/exclude atoms, inspect provenance, and verify keyword coverage before confirming.

### Data Source

Gate state is fetched from `GET /api/v1/runs/{run_id}/pending-gate` (Story 10.4):

```typescript
interface GateBState {
  application_id: string;
  run_id: string;
  ranked_atoms: GateBAtom[];
  recommended_count: number;
  must_have_keywords: string[];         // from analysis
  covered_keywords: Record<string, string[]>;  // keyword -> atom_ids that cover it
}

interface GateBAtom {
  atom_id: string;
  rank: number;
  text: string;                          // truncated preview
  atom_type: AtomType;
  overall_score: number | null;          // 0-5 scale
  enrichment_status: "raw" | "enriched_v1" | "enriched_v2";
  enrichment_version: number | null;
  coverage_tags: string[];               // JD keywords this atom covers
  selected: boolean;                     // initially true for top N atoms
  scores?: {                             // 5-dimension breakdown
    impact: number;
    specificity: number;
    relevance: number;
    uniqueness: number;
    clarity: number;
  };
}
```

Provenance detail for a specific atom is fetched on-demand from `GET /api/v1/atoms/{id}` (Story 8.3):

```typescript
interface AtomDetailResponse {
  atom_id: string;
  text: string;                          // full raw text
  atom_type: AtomType;
  review_status: string;
  scores: AtomScoreDetail[];
  enrichments: AtomEnrichmentDetail[];
  sources: AtomSourceDetail[];           // provenance chain
  selection_history: AtomSelectionHistory[];
}

interface AtomSourceDetail {
  segment_id: string;
  artifact_name: string;                 // source document filename
  verbatim_quote: string;
  provenance_verified: -1 | 0 | 1;      // mismatch, unchecked, verified
  provenance_note: string | null;
}
```

### Component Architecture

```
GateBAtomSelection.tsx (container)
  +-- CoverageIndicator.tsx (keyword coverage bar)
  +-- AtomSelectionTable.tsx (main atom table)
  |    +-- AtomRow (repeated per atom)
  |         +-- TypeBadge (shared, from Story 11.2)
  |         +-- ScoreBar (shared, from Story 11.2)
  |         +-- StatusBadge (shared, for enrichment status)
  +-- ProvenancePopover.tsx (expandable detail per atom)
  +-- AtomSearchModal (for "Add Atom" action)
  +-- GateActions (Confirm Selection, Add Atom)
```

### Atom Selection Table

The core table displays ranked atoms with the following columns:

| Column | Width | Content | Sortable |
|--------|-------|---------|----------|
| Checkbox | 40px | Include/exclude toggle | No |
| Rank | 50px | Numeric rank from retriever | Yes |
| Text | flex | Truncated atom text (2 lines max), expandable on click | No |
| Type | 100px | `TypeBadge` component | Yes |
| Score | 80px | Color-coded overall score | Yes |
| Enrichment | 100px | Status badge: "enriched v2", "enriched v1", or "raw" | Yes |
| Coverage | 150px | Tag pills showing covered JD keywords | No |

**Score color coding:**
- Green (`text-green-600 bg-green-50`): score >= 4.0
- Amber (`text-amber-600 bg-amber-50`): score >= 3.0 and < 4.0
- Red (`text-red-600 bg-red-50`): score < 3.0
- Gray: score is null (unscored)

Initially, the top `recommended_count` atoms are checked (selected). The user can toggle any atom's checkbox.

### Coverage Indicator

A horizontal bar at the top of the gate showing keyword coverage:

```
Must-Have Keyword Coverage: [=============================       ] 85% (17/20)
```

Implementation:
- Numerator: count of `must_have_keywords` where at least one selected atom covers it
- Denominator: total count of `must_have_keywords`
- Bar color: green if >= 80%, amber if >= 60%, red if < 60%
- Updates live as atoms are toggled on/off

The coverage computation uses the `covered_keywords` map from the gate state. When an atom is toggled off, all keywords it covers are recounted to see if any other selected atom still covers them.

### Provenance Popover

Clicking an atom row (not the checkbox) expands an inline detail section below the row showing full provenance:

- **Raw atom text** (full, untruncated)
- **Enriched text** (if enriched -- fetched from atom detail)
- **Score breakdown:** 5-dimension radar or bar chart (impact, specificity, relevance, uniqueness, clarity)
- **Source document:** artifact filename + verbatim quote in a blockquote
- **Provenance verification status:**
  - Green checkmark + "Verified" if `provenance_verified === 1`
  - Amber warning + "Unchecked" if `provenance_verified === 0`
  - Red warning + "Mismatch" if `provenance_verified === -1`

The provenance detail is fetched lazily from `GET /api/v1/atoms/{id}` (Story 8.3) when the row is first expanded, then cached via TanStack Query.

### Add Atom Action

The "Add Atom" button opens a modal with:
- Search input for filtering the full atom list (`GET /api/v1/atoms?limit=50`)
- Type filter dropdown
- Results table showing atoms not currently in the gate's ranked list
- "Add" button per row that adds the atom to the selection table

When an atom is added:
- It appears at the bottom of the table with rank = N+1
- Its checkbox is checked by default
- Coverage indicator recalculates

### Gate Actions

**"Confirm Selection" (primary):**
1. Collects the current selection state: which atoms are checked, their order
2. If selection matches the original state: `POST /approve-gate` with `action: "approve"`, `modifications: null`
3. If selection differs: `POST /approve-gate` with `action: "modify"`, `modifications: { ranked_atoms: [...], recommended_count: N }`
4. On success: pipeline resumes, progress view transitions to composition stages

**"Add Atom" (secondary):**
- Opens the atom search modal described above

### data-testid Attributes

| Element | data-testid |
|---------|-------------|
| Gate B container | `gate-b-atom-selection` |
| Coverage indicator | `coverage-indicator` |
| Coverage bar fill | `coverage-bar-fill` |
| Coverage percentage | `coverage-percentage` |
| Atom table | `atom-selection-table` |
| Atom row | `atom-row-{atom_id}` |
| Atom checkbox | `atom-checkbox-{atom_id}` |
| Atom score | `atom-score-{atom_id}` |
| Atom type badge | `atom-type-{atom_id}` |
| Atom enrichment badge | `atom-enrichment-{atom_id}` |
| Provenance popover | `provenance-popover-{atom_id}` |
| Provenance verified status | `provenance-status-{atom_id}` |
| Confirm button | `gate-b-confirm` |
| Add atom button | `gate-b-add-atom` |
| Add atom modal | `add-atom-modal` |

## Acceptance Criteria

### AC1: Atom table renders with all columns
- **Given** Gate B is reached with 18 ranked atoms
- **When** the gate state is fetched and rendered
- **Then** all 18 atoms appear in the table with rank, text preview, type badge, score, enrichment status, and coverage tags

### AC2: Score color coding applies correctly
- **Given** atoms with scores 4.5, 3.2, and 2.1
- **When** the table renders
- **Then** the first atom score is green, the second is amber, the third is red

### AC3: Top N atoms pre-selected
- **Given** Gate B state with `recommended_count: 12` and 18 atoms
- **When** the gate renders
- **Then** the top 12 atoms have their checkboxes checked; the remaining 6 are unchecked

### AC4: Coverage indicator updates on toggle
- **Given** coverage is at 85% with 18 atoms selected
- **When** the user unchecks an atom that uniquely covers 2 keywords
- **Then** the coverage percentage decreases and the bar updates

### AC5: Provenance popover shows on row click
- **Given** the atom table is rendered
- **When** the user clicks an atom row (not the checkbox)
- **Then** the provenance popover expands below the row showing raw text, enriched text, score breakdown, source document, and verbatim quote

### AC6: Provenance verification status displayed
- **Given** an atom with `provenance_verified: 1`
- **When** the provenance popover is expanded
- **Then** a green checkmark with "Verified" is shown

### AC7: Provenance mismatch warning displayed
- **Given** an atom with `provenance_verified: -1`
- **When** the provenance popover is expanded
- **Then** a red warning icon with "Mismatch" is shown

### AC8: Add Atom modal works
- **Given** Gate B is rendered
- **When** the user clicks "Add Atom", searches for an atom, and clicks "Add"
- **Then** the atom appears in the table, checked, and coverage recalculates

### AC9: Confirm with no changes sends approve
- **Given** the user has not toggled any atoms
- **When** the user clicks "Confirm Selection"
- **Then** `POST /approve-gate` is called with `action: "approve"` and `modifications: null`

### AC10: Confirm with changes sends modify
- **Given** the user has unchecked 2 atoms and added 1 new atom
- **When** the user clicks "Confirm Selection"
- **Then** `POST /approve-gate` is called with `action: "modify"` and `modifications` containing the updated atom list

### AC11: Enrichment status badge displays correctly
- **Given** atoms with enrichment statuses "raw", "enriched_v1", and "enriched_v2"
- **When** the table renders
- **Then** each atom shows the correct enrichment badge

## Test Definition

### Unit Tests (Vitest + React Testing Library)
- `test_atom_table_renders_all_atoms` -- Render with 18 mock atoms, verify 18 rows present
- `test_atom_table_columns` -- Verify checkbox, rank, text, type, score, enrichment, coverage columns all render
- `test_score_color_green` -- Render atom with score 4.5, verify green color class
- `test_score_color_amber` -- Render atom with score 3.2, verify amber color class
- `test_score_color_red` -- Render atom with score 2.1, verify red color class
- `test_score_color_null` -- Render atom with null score, verify gray styling
- `test_preselected_atoms` -- Render with recommended_count=12 and 18 atoms, verify first 12 checked
- `test_toggle_atom_checkbox` -- Click checkbox, verify atom selection state toggles
- `test_coverage_indicator_initial` -- Render with mock data, verify correct percentage displayed
- `test_coverage_indicator_updates` -- Toggle an atom off, verify coverage recalculates
- `test_coverage_bar_color_green` -- Coverage >= 80%, verify green bar
- `test_coverage_bar_color_amber` -- Coverage >= 60% and < 80%, verify amber bar
- `test_coverage_bar_color_red` -- Coverage < 60%, verify red bar
- `test_provenance_popover_expand` -- Click atom row, verify popover expands with raw text and source
- `test_provenance_popover_lazy_fetch` -- Expand atom, verify `GET /atoms/{id}` called (mocked)
- `test_provenance_verified_checkmark` -- Render popover with `provenance_verified: 1`, verify green checkmark
- `test_provenance_mismatch_warning` -- Render popover with `provenance_verified: -1`, verify red warning
- `test_provenance_unchecked` -- Render popover with `provenance_verified: 0`, verify amber "Unchecked"
- `test_add_atom_modal_opens` -- Click "Add Atom", verify modal appears
- `test_confirm_no_changes` -- Click confirm without changes, verify approve action with null modifications
- `test_confirm_with_changes` -- Toggle atoms, click confirm, verify modify action with updated atom list
- `test_enrichment_badge_raw` -- Render atom with enrichment_status "raw", verify correct badge text
- `test_enrichment_badge_v2` -- Render atom with enrichment_status "enriched_v2", verify correct badge text
- `test_gate_b_testid_attributes` -- Verify all data-testid attributes present

### Integration/E2E Tests
- Covered by Story 12.9 (GUI E2E Integration Tests), test scenarios 9-10.

## Files to Create/Modify
- `gui/src/components/pipeline/gates/GateBAtomSelection.tsx` -- Gate B container with coverage indicator, atom table, and actions (create)
- `gui/src/components/pipeline/gates/AtomSelectionTable.tsx` -- Ranked atom table with checkbox, score, type, enrichment, coverage columns (create)
- `gui/src/components/pipeline/gates/CoverageIndicator.tsx` -- Horizontal keyword coverage bar with live updates (create)
- `gui/src/components/pipeline/gates/ProvenancePopover.tsx` -- Expandable provenance detail: raw/enriched text, scores, source, verification status (create)
- `gui/src/components/pipeline/gates/AtomSearchModal.tsx` -- Modal for searching and adding atoms not in the current selection (create)
- `gui/src/hooks/useAtomDetail.ts` -- TanStack Query hook wrapping GET /atoms/{id} for lazy provenance fetch (create)
- `gui/src/hooks/useAtomSelection.ts` -- Local state hook managing atom selection, coverage computation, and modification tracking (create)
- `tests/gui/components/pipeline/gates/GateBAtomSelection.test.tsx` -- Unit tests for atom table, coverage, provenance, and gate actions (create)
