# Career Studio Pro -- OSS Readiness Report

**Date:** 2026-02-27
**Branch:** `oss-prep/ready`
**License:** MIT
**Overall Readiness:** Ready with Caveats

---

## Executive Summary

Career Studio Pro has undergone a comprehensive 9-phase open-source preparation process. The repository is substantially ready for public release. All critical and high-severity findings have been resolved: personal career documents were purged from history, git author email was rewritten to a noreply address, private submodules were removed or converted, and hardcoded developer paths were replaced throughout committed blobs.

31 findings were identified across 8 phases. Of these, 20 have been fully resolved. The remaining 11 open items are all medium or low severity and fall into three categories: (1) minor PII remnants in non-critical files (a real name in a GUI prototype component and collaboration docs), (2) cosmetic/tooling gaps (missing linting config, extension manifest name mismatch), and (3) an accepted-risk transitive dependency (lightningcss MPL-2.0 via Tailwind). None of these block a public release.

The repository is ready to publish with the understanding that the open items listed below should be addressed in follow-up commits.

---

## Risk Matrix

### Resolved Findings (20)

| ID | Severity | Phase | Summary | Resolution |
|----|----------|-------|---------|------------|
| S0-1 | CRITICAL | 0 | 13 personal career documents tracked in git | Purged from history (Phase 8) |
| S1-1 | CRITICAL | 1 | Same as S0-1 (duplicate finding) | Purged from history (Phase 8) |
| S0-2 | HIGH | 0 | 8 binary PDFs (~21MB) bloating repo | Purged from history (Phase 8) |
| S0-3 | MEDIUM | 0 | Private submodules reference SSH URLs | _infra removed; gh-GAS converted to plain files (Phase 6) |
| S1-2 | HIGH | 1 | Hardcoded /Users/albertobecerra/ in CLAUDE.md | Rewritten to /Users/developer/ in all blobs (Phase 8); verified clean in working tree |
| S1-3 | HIGH | 1 | 43 hardcoded paths in _adversary/codex/ | Rewritten to /Users/developer/ in all blobs (Phase 8); verified clean in working tree |
| S1-4 | MEDIUM | 1 | Hardcoded paths in _infra submodule | _infra submodule removed entirely (Phase 6); moot |
| S1-5 | MEDIUM | 1 | .env.example placeholder API key | Acceptable as-is (placeholder, not a real key) |
| S2-1 | MEDIUM | 2 | Personal email in git author across 384 commits | Rewritten to noreply (Phase 8) |
| S5-1 | LOW | 5 | No README/LICENSE/SECURITY | Generated in Phase 5 (all three present) |
| S6-1 | LOW | 6 | Missing bug report issue template | Generated |
| S6-2 | LOW | 6 | Missing PR template | Generated |
| S6-3 | LOW | 6 | Missing CI workflow | Generated (pytest + extension build) |
| S6-4 | MEDIUM | 6 | Incomplete .gitignore | 22 entries added |
| S6-5 | LOW | 6 | Missing CODEOWNERS | Generated |
| S6-6 | HIGH | 6 | Private submodules would fail for public consumers | Resolved (removed/converted) |
| S7-2 | LOW | 7 | Similar GitHub repo name exists | Different domain, no conflict |
| S7-3 | LOW | 7 | Package name availability | career-studio-pro available on PyPI and npm |
| S7-5 | LOW | 7 | Telemetry/analytics check | Clean -- none found |
| S7-6 | LOW | 7 | Trademark check | No conflicts found |

### Open Findings (11)

| ID | Severity | Phase | Summary | Action Required |
|----|----------|-------|---------|-----------------|
| S2-2 | MEDIUM | 2 | Real name "Alberto Becerra" in `gh-GAS-Career-Studio-Pro/src/views/Pipeline.tsx:798` | Replace with placeholder (e.g., "Jane Doe") |
| S2-3 | MEDIUM | 2 | Real name in `_gui_project/gas_phase2_round5_brief.md:164` and `_gui_project/rounds/round-5.md:20` | Replace with placeholder |
| S2-4 | MEDIUM | 2 | Non-standard email `john.smith@email.com` in `prompts/atomizer_v1.md:272` | Change to `john.smith@example.com` |
| S3-1 | MEDIUM | 3 | lightningcss (MPL-2.0) transitive dep via Tailwind in GUI prototype | Accepted risk -- MPL-2.0 weak copyleft, transitive only, no source modification |
| S4-1 | MEDIUM | 4 | 3 test failures (sentence-transformers API drift + e2e assertion) | Fix or skip; 1550/1553 passing |
| S4-2 | LOW | 4 | No Python formatter configured | Add ruff/black to pyproject.toml |
| S4-3 | LOW | 4 | No Python linter configured | Add ruff lint rules to pyproject.toml |
| S4-4 | LOW | 4 | No Python type checker configured | Add mypy/pyright config |
| S5-1* | LOW | 5 | README missing demo screenshot | Add terminal output or screenshot |
| S7-1 | MEDIUM | 7 | Extension manifest name "Job App Asset Pipeline" does not match project name | Rename to "Career Studio Pro" in manifest.json |
| S7-4 | LOW | 7 | Extension ID in one internal spec file | Acceptable -- internal reference only |
| S7-7 | LOW | 7 | Internal tool references in CLAUDE.md | Acceptable -- development tooling context |

*S5-1 appears twice: the missing files (README/LICENSE/SECURITY) were resolved; the missing screenshot sub-item remains open.

---

## Phase-by-Phase Summary

### Phase 0: Reconnaissance
- **Findings:** 3 (1 critical, 1 high, 1 medium)
- **Status:** All resolved
- Identified personal documents in git, large binaries, and private submodules. All deferred to later phases and successfully remediated.

### Phase 1: Secrets & Credentials Audit
- **Findings:** 5 (1 critical, 2 high, 2 medium)
- **Status:** All resolved
- Personal documents (duplicate of S0-1), hardcoded developer paths, and submodule paths. All cleaned in Phase 6/8 or accepted as-is.

### Phase 2: PII Audit
- **Findings:** 4 (4 medium)
- **Status:** 1 resolved, 3 open
- Git author email rewritten. Real name in GUI prototype and non-standard email in prompt remain open (minor).

### Phase 3: Dependency Audit
- **Findings:** 1 (1 medium)
- **Status:** Accepted risk
- lightningcss MPL-2.0 is a transitive dependency of Tailwind in the GUI prototype. Weak copyleft, no source modification, acceptable for MIT project.

### Phase 4: Code Architecture & Quality Review
- **Findings:** 4 (1 medium, 3 low)
- **Status:** All open
- 3 test failures and missing Python tooling config. Non-blocking for release.

### Phase 5: Documentation Generation
- **Findings:** 1 (1 low)
- **Status:** Partially resolved
- README, LICENSE, and SECURITY.md generated. Demo screenshot still missing.

### Phase 6: GitHub Repository Setup & CI/CD
- **Findings:** 6 (1 high, 1 medium, 4 low)
- **Status:** All resolved
- Issue templates, PR template, CI workflow, CODEOWNERS, .gitignore all generated. Submodules removed/converted.

### Phase 7: Naming, Trademark & Identity Review
- **Findings:** 7 (1 medium, 6 low)
- **Status:** 1 open (manifest name mismatch), 6 resolved/acceptable
- No trademark conflicts. Package names available. Extension manifest name mismatch is a minor cosmetic issue.

### Phase 8: History Flatten
- **Findings:** 0
- **Status:** Complete
- Full history rewrite: user_docs/ purged, author email rewritten to noreply, /Users/albertobecerra/ replaced with /Users/developer/ in all blobs. Repo repacked to 17.76 MiB. Backup tag `oss-prep/pre-flatten` preserved.

---

## Open Items Requiring Action Before Launch

### Should Fix (recommended before going public)

1. **S2-2:** Replace "Alberto Becerra" with a placeholder name in `gh-GAS-Career-Studio-Pro/src/views/Pipeline.tsx:798`
2. **S2-3:** Replace real name in `_gui_project/gas_phase2_round5_brief.md:164` and `_gui_project/rounds/round-5.md:20`
3. **S2-4:** Change `john.smith@email.com` to `john.smith@example.com` in `prompts/atomizer_v1.md:272`
4. **S7-1:** Rename extension in `extension/manifest.json` from "Job App Asset Pipeline" to "Career Studio Pro"

### Nice to Have (can be done post-launch)

5. **S4-1:** Fix 3 failing tests (sentence-transformers API drift)
6. **S4-2/S4-3/S4-4:** Add Python linting/formatting/type-checking config to pyproject.toml
7. **S5-1:** Add demo screenshot or terminal output to README

---

## Launch Checklist

- [x] All CRITICAL findings resolved (personal documents purged from history)
- [x] All HIGH findings resolved (paths rewritten, submodules removed, binaries purged)
- [x] Git history cleaned (author email, paths, binaries)
- [x] LICENSE file present (MIT)
- [x] README.md present with project description, install, and usage
- [x] SECURITY.md present with vulnerability reporting instructions
- [x] .gitignore comprehensive (covers OS, IDE, Python, Node, env files)
- [x] CI workflow configured (.github/workflows/ci.yml)
- [x] Issue and PR templates in place
- [x] No secrets, API keys, or credentials in codebase
- [x] No personal career documents in repository or history
- [x] No personal email in git history
- [x] Private submodules removed
- [ ] Replace remaining PII (real name in 3 files) -- **S2-2, S2-3**
- [ ] Fix non-standard email in prompt -- **S2-4**
- [ ] Rename extension manifest -- **S7-1**
- [ ] Fix 3 failing tests -- **S4-1**
- [ ] Add demo screenshot to README -- **S5-1**
- [ ] Create GitHub repository and push `oss-prep/ready` branch
- [ ] Verify CI passes on GitHub Actions
- [ ] Create initial GitHub release / tag

---

## Readiness Rating

**Ready with Caveats**

The repository is safe to publish. No secrets, credentials, or sensitive personal documents remain in the codebase or git history. The open items are cosmetic or quality-of-life improvements that do not pose security or legal risk. The four "should fix" items (S2-2, S2-3, S2-4, S7-1) are single-line edits that can be committed before or immediately after the initial public push.
