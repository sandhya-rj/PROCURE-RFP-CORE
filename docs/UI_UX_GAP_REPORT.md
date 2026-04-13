# UI/UX Gap Report

## Executive UX Verdict
Current UX is functional but not enterprise-demo ready. It behaves like a developer console, not a procurement decision workspace. The biggest UX failures are workflow ambiguity, weak stage separation, synthetic transparency, and poor artifact readability.

## High-Impact UX Gaps

### 1) Core Journey Violates Expected Mental Model
- Expected user flow is explicit: `Top 10 -> Top 2 -> user selects one -> generate artifacts`.
- Current flow allows direct deep analysis from any opportunity card (`Run Deep RFP Analysis`) before top-2 recommendation review (`frontend/src/components/intelligence/IntelligenceConsole.tsx:859-863`).
- Top-2 recommendations are shown after execution (`:942-955`), which inverts decision sequence.

Redesign
- Split UX into explicit stepper:
1. `Discovery` (Top 10)
2. `Recommendation` (Top 2)
3. `Selection Confirmation`
4. `Generation`
5. `Validation`
6. `Export`
- Disable downstream actions until upstream step is complete.

### 2) "Live Transparency" Is Simulated
- Events are synthesized after API return (`IntelligenceConsole.tsx:388-393`).
- Running state is static copy and not stage-accurate (`:905-916`).

Redesign
- Replace simulated events with real-time stage feed via SSE/WebSocket.
- Show stage status chips: `queued`, `running`, `retrying`, `failed`, `completed`.
- Add per-stage durations, logs, and retry reason.

### 3) Artifact Inspection Is Raw, Not Executive-Readable
- Core deliverables (PRD/Architecture/Solution/Validation/Traceability) are raw JSON in `<pre>` blocks (`IntelligenceConsole.tsx:990-1010`).

Redesign
- Introduce structured viewers:
- PRD: sections + acceptance criteria + risk badges.
- Architecture: component graph + interfaces + NFR coverage table.
- Validation: pass/fail matrix with evidence links.
- Traceability: requirement-to-artifact map with filter/search.
- Add `Copy section`, `Export section`, `Open source evidence` actions.

### 4) Information Hierarchy Is Overloaded
- Single component is 1018 lines (`wc -l .../IntelligenceConsole.tsx`), mixing auth, discovery, decisions, analytics, execution, transparency, and artifact rendering.
- User attention is split across sidebars, cards, and JSON panes without clear primary path.

Redesign
- Decompose into route-level pages:
- `/workspace/discovery`
- `/workspace/selection`
- `/workspace/execution/{job_id}`
- `/workspace/artifacts/{job_id}`
- Use a persistent top progress header and contextual side panel.

### 5) Top-10 Ranking Table Hides Essential Meaning
- Table uses opportunity ID instead of title (`IntelligenceConsole.tsx:973`).
- Users cannot quickly understand what each row represents.

Redesign
- Primary column should be title + short summary + agency + deadline.
- Secondary detail drawer for IDs and raw metadata.
- Add explainability tooltip: semantic/domain/keyword contribution.

### 6) Error/Empty States Are Under-Specified
- Generic states like `No results` and generic failure text (`IntelligenceConsole.tsx:683-690`, `:920`) provide little recovery guidance.

Redesign
- Error cards with actionable remediation:
- `No software matches` -> offer broaden search toggle.
- `Pipeline timed out` -> resume/retry options.
- `Auth expired` -> one-click re-auth.

### 7) Enterprise Trust Cues Are Missing
- No visible audit trail, provenance stamp, approver identity, or policy status in artifact UI.

Redesign
- Add "Trust Panel" on all generated artifacts:
- source provenance
- generation timestamp
- model/version
- approval status
- tamper hash

## Recommended UX Architecture

## A) Primary Layout
- Header: mission context, environment, tenant, run status.
- Left rail: stepper and navigation.
- Main canvas: current step content.
- Right rail: evidence, logs, and compliance checks.

## B) Component Blueprint
- `DiscoveryTable` with explainable ranking chips.
- `RecommendationCompare` for top-2 side-by-side diff.
- `SelectionGate` (mandatory confirmation).
- `PipelineLiveTimeline` (streaming events).
- `ArtifactViewer` (typed views, not raw JSON).
- `ValidationWorkbench` (test outcomes + blockers).
- `ExportCenter` (manifest, signatures, downloadable bundle).

## C) Workflow Simplification
1. User enters domain intent.
2. System returns top-10 with explainability.
3. System highlights top-2 and asks for explicit selection.
4. System starts job and streams stages.
5. System presents structured artifacts.
6. Validation gate blocks export until critical issues are resolved.
7. Export bundle shows signed manifest and review log.

## Visual/Interaction Recommendations
- Use stage-specific visual language (distinct color tokens per stage).
- Replace long card stacks with tabbed or split-pane workbench.
- Keep key KPIs sticky at top: confidence, coverage, unresolved blockers, export readiness.
- Add keyboard-friendly navigation and strong focus states for accessibility.

## UX Acceptance Criteria
- First-time user completes full flow without verbal guidance in <= 10 minutes.
- User can explain why selected RFP ranked #1 using on-screen evidence only.
- No critical action is available out of sequence.
- Artifact review does not require reading raw JSON.
- All stage progress and failures are visible in real time.
