---
id: "11.1"
epic: 11
title: "GUI Project Scaffolding"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: medium
depends_on: ["6.3"]
---

# Story 11.1 — GUI Project Scaffolding

## User Story
As a developer, I want a fully configured React SPA project at `gui/` with the canonical tech stack, build tooling, and dev server proxy so that all subsequent GUI stories have a working foundation to build upon.

## Technical Context

Create the `gui/` directory at the repo root with a complete Vite + React + TypeScript project. This is PRD Epic 6, Story 6.1.

### Directory Structure

```
gui/
  package.json
  tsconfig.json
  vite.config.ts
  tailwind.config.ts
  postcss.config.js
  index.html
  src/
    main.tsx              -- React 19 root with StrictMode, QueryClientProvider, BrowserRouter
    App.tsx               -- Top-level component rendering routes
    routes.tsx            -- React Router v7 route definitions (Dashboard, Pipeline, Atoms, Quality Lab, Settings)
    styles/
      globals.css         -- Tailwind directives (@tailwind base/components/utilities) + CSS custom properties
    lib/
      api.ts              -- TanStack Query client + fetch wrapper (placeholder, expanded in Story 11.4)
      sse.ts              -- SSE hook placeholder (implemented in Story 11.4)
      stores/             -- Zustand stores directory (populated in Story 11.3+)
    components/
      shared/             -- Reusable component library (populated in Story 11.2)
      layout/             -- Shell, Sidebar (populated in Story 11.3)
      dashboard/          -- Dashboard view components (populated in Story 11.5+)
    types/
      api.ts              -- Response types copied from _gui_project/contracts/api-types.ts
```

### Tech Stack (locked versions)

| Package | Version | Purpose |
|---------|---------|---------|
| Vite | 6.x | Build tool + dev server |
| React | 19.x | UI library |
| TypeScript | 5.x | Type safety |
| TailwindCSS | 4.x | Utility-first CSS |
| tailwind-merge | latest | Conditional class merging |
| clsx | latest | Conditional class joining |
| TanStack Query | v5 | Server state management |
| Zustand | v5 | Client state management |
| Framer Motion | v11 | Animations |
| React Router | v7 | Client-side routing |

### Vite Configuration

```typescript
// vite.config.ts
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api/': {
        target: 'http://localhost:8099',
        changeOrigin: true,
      },
    },
  },
});
```

The proxy routes all `/api/` requests to the FastAPI server during development. In production, the SPA is served by FastAPI at the same origin (Decision 7), so no proxy is needed.

### TypeScript Configuration

- `strict: true` in `tsconfig.json` (non-negotiable)
- `jsx: "react-jsx"` for React 19 JSX transform
- `target: "ES2022"`, `module: "ESNext"`
- Path alias: `@/` maps to `src/`

### Route Definitions

Five routes matching the sidebar navigation:

| Path | View | Component |
|------|------|-----------|
| `/` | Dashboard | `DashboardView` (placeholder until Story 11.5) |
| `/pipeline` | Pipeline | Placeholder |
| `/atoms` | Atoms | Placeholder |
| `/quality-lab` | Quality Lab | Placeholder |
| `/settings` | Settings | Placeholder |

Placeholder views render the view title and "Coming soon" text, matching the view-states.md spec for Phase 1 placeholders.

### Gitignore

Add to the project root `.gitignore`:
- `gui/dist/`
- `gui/node_modules/`

### Response Types

Copy and adapt types from `_gui_project/contracts/api-types.ts` into `gui/src/types/api.ts`. These are the canonical response shapes the GUI consumes. Keep them in sync with the contract file.

## Acceptance Criteria

### AC1: npm install succeeds
- **Given** a fresh clone of the repo
- **When** `cd gui && npm install` is run
- **Then** all dependencies install without errors and `node_modules/` is populated

### AC2: npm run build completes
- **Given** dependencies are installed
- **When** `cd gui && npm run build` is run
- **Then** the build completes without errors, producing `gui/dist/index.html` and JS bundles

### AC3: npm run dev starts Vite server
- **Given** dependencies are installed
- **When** `cd gui && npm run dev` is run
- **Then** Vite starts on port 5173 and serves the SPA

### AC4: TypeScript strict mode passes
- **Given** the project is set up with `strict: true`
- **When** `cd gui && npx tsc --noEmit` is run
- **Then** zero type errors are reported

### AC5: Vite proxy routes /api/ to localhost:8099
- **Given** the Vite dev server is running and the FastAPI server is running on port 8099
- **When** the browser requests `/api/v1/status` through Vite
- **Then** the request is proxied to `http://localhost:8099/api/v1/status` and the JSON response is returned

### AC6: All 5 routes render
- **Given** the dev server is running
- **When** navigating to `/`, `/pipeline`, `/atoms`, `/quality-lab`, `/settings`
- **Then** each route renders its respective view component without errors

### AC7: Tailwind utility classes work
- **Given** a component uses Tailwind classes like `bg-blue-500 text-white p-4`
- **When** the page renders
- **Then** the styles are applied correctly (Tailwind is properly configured with PostCSS)

### AC8: gui/dist/ is gitignored
- **Given** `npm run build` has been run
- **When** `git status` is checked
- **Then** `gui/dist/` does not appear as untracked

## Test Definition

### Unit Tests
- `test_typescript_strict_passes` — Run `npx tsc --noEmit` in `gui/` and verify exit code 0
- `test_vite_build_succeeds` — Run `npm run build` in `gui/` and verify exit code 0 and `gui/dist/index.html` exists
- `test_vite_config_has_proxy` — Parse `vite.config.ts` and verify `/api/` proxy target is `http://localhost:8099`
- `test_routes_defined` — Verify `routes.tsx` exports routes for all 5 paths: `/`, `/pipeline`, `/atoms`, `/quality-lab`, `/settings`
- `test_types_match_contract` — Verify `gui/src/types/api.ts` contains all interfaces from `_gui_project/contracts/api-types.ts`

### Integration/E2E Tests
- Covered by Story 11.5 (Dashboard e2e tests, which require the scaffolding to be in place)

## Files to Create/Modify
- `gui/package.json` — Package manifest with all dependencies (create)
- `gui/tsconfig.json` — TypeScript config with strict mode (create)
- `gui/vite.config.ts` — Vite config with React plugin and API proxy (create)
- `gui/tailwind.config.ts` — Tailwind v4 configuration (create)
- `gui/postcss.config.js` — PostCSS config for Tailwind (create)
- `gui/index.html` — HTML entry point with `<div id="root">` (create)
- `gui/src/main.tsx` — React root with providers (create)
- `gui/src/App.tsx` — Top-level component (create)
- `gui/src/routes.tsx` — Route definitions for all 5 views (create)
- `gui/src/styles/globals.css` — Tailwind directives and CSS custom properties (create)
- `gui/src/lib/api.ts` — Placeholder fetch wrapper (create)
- `gui/src/lib/sse.ts` — Placeholder SSE hook (create)
- `gui/src/lib/stores/.gitkeep` — Empty directory placeholder (create)
- `gui/src/components/shared/.gitkeep` — Empty directory placeholder (create)
- `gui/src/components/layout/.gitkeep` — Empty directory placeholder (create)
- `gui/src/components/dashboard/.gitkeep` — Empty directory placeholder (create)
- `gui/src/types/api.ts` — Response type interfaces from contract (create)
- `.gitignore` — Add `gui/dist/` and `gui/node_modules/` entries (modify)
