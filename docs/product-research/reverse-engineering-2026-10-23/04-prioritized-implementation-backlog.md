# DataLens 2.0 | Reference Reverse Engineering & Product Intelligence
## 04. Prioritized Implementation Backlog & Strategic Phasing

**Research Date:** October 23, 2026  
**Status:** Completed (Research-Only Phase)  
**Author:** Technical Product Strategy & Architecture Team  
**Scope:** Actionable, prioritized backlog of proposed enhancements mapped strictly to the approved DataLens Roadmap (Phases 03–09).  
**Enforcement:** This document is a strategic proposal. No code implementation is authorized during this research phase.

---

### 1. Backlog Prioritization Methodology & Principles

To prevent feature bloat and ensure engineering rigor, each proposed item is evaluated using a calibrated decision framework:
- **User Problem Evidenced:** Does this solve a real, demonstrated friction point observed in user data exploration?
- **Architectural Synergy:** Does the enhancement build cleanly upon the existing React/FastAPI/ChromaDB/PostgreSQL stack without requiring high-risk rewrites?
- **Roadmap Respect:** Are security and authorization prerequisites strictly enforced before collaborative or persistent features are exposed?
- **Design Identity Preservation:** Does the interaction model conform to DataLens's dark graphite terminal aesthetic (`#111215`, `#d4f237`, `#e06d53`, `Inter` + `JetBrains Mono`)?

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│                               PRIORITIZATION MATRIX                                      │
│                                                                                          │
│     HIGH ▲                                                                               │
│          │ [DL-GAP-01] Chart Drill-Down       [DL-GAP-03] Calculation Breakdown          │
│          │ [DL-GAP-02] Table Inline Actions   [DL-GAP-04] Report Pinning                 │
│    VALUE │ [DL-GAP-06] Data Hygiene Badge     [DL-GAP-05] Docked Copilot Mode            │
│          │                                                                               │
│          │                                    [DL-GAP-07] Guided What-If ML (Phase 08)   │
│          │ [DL-GAP-08] Error Recovery Cards   [DL-GAP-09] Tokenized Query Chips          │
│      LOW ┼───────────────────────────────────────────────────────────────────────────►   │
│          └────────────────────────────────────┴──────────────────────────────────────┘   │
│          SMALL                                MEDIUM                               LARGE │
│                                         EFFORT                                           │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

---

### 2. Comprehensive Itemized Backlog

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                       ITEMIZED BACKLOG TABLE                                     │
├────────────┬─────────────────────────────┬───────────────────────────┬────────┬────────┬─────────┤
│ ID         │ Canonical Title             │ Target Roadmap Phase      │ Value  │ Effort │ Rec.    │
├────────────┼─────────────────────────────┼───────────────────────────┼────────┼────────┼─────────┤
│ DL-GAP-01  │ Chart Click Drill-Down      │ Phase 06: Data Intel      │ High   │ Medium │ Adopt   │
│ DL-GAP-02  │ Table Column Quick Actions  │ Phase 06: Data Intel      │ High   │ Small  │ Adopt   │
│ DL-GAP-03  │ Calculation Breakdown Card  │ Phase 07: AI Copilot      │ High   │ Medium │ Adopt   │
│ DL-GAP-04  │ Analytical Report Pinning   │ Phase 05: Reports/History │ High   │ Medium │ Adopt   │
│ DL-GAP-05  │ Docked Copilot Layout Mode  │ Phase 07: AI Copilot      │ High   │ Small  │ Adopt   │
│ DL-GAP-06  │ Dataset Hygiene Scorecard   │ Phase 06: Data Intel      │ High   │ Small  │ Adopt   │
│ DL-GAP-07  │ Guided What-If ML Modeling  │ Phase 08: ML & Analytics  │ High   │ Large  │ Defer   │
│ DL-GAP-08  │ Actionable Error Cards      │ Phase 06 / Phase 07       │ Medium │ Small  │ Adopt   │
│ DL-GAP-09  │ Tokenized Query Chips       │ Phase 07: AI Copilot      │ Medium │ Small  │ Adapt   │
│ DL-GAP-10  │ Active Global Filter Pills  │ Phase 06: Data Intel      │ Medium │ Small  │ Adopt   │
│ DL-GAP-11  │ Conversational Memory Reset │ Phase 07: AI Copilot      │ Medium │ Small  │ Improve │
│ DL-GAP-12  │ Multi-Dataset Navigator     │ Phase 05: Reports/History │ High   │ Medium │ Adopt   │
└────────────┴─────────────────────────────┴───────────────────────────┴────────┴────────┴─────────┘
```

---

### 3. Deep Specification of Backlog Items

#### Item DL-GAP-01: Interactive Chart Click Drill-Down & Cross-Filtering
* **Reference Source & Evidence:** *Metabase* visual drill-through (Direct Observation, High Confidence).
* **Current DataLens Baseline:** Recharts components in `Dashboard.jsx` display tooltips on hover, but marks have no `onClick` event listeners.
* **Proposed Behavior:**
  - Clicking a bar in the categorical chart, a bin in the histogram, or a scatter point opens a dark-themed popover:
    1. *"Filter table to this segment"* (sets active filter and smoothly scrolls to table).
    2. *"Ask Copilot about this segment"* (opens Copilot with pre-filled context).
    3. *"Isolate this slice"* (temporarily filters other dashboard charts to this category).
* **Target Phase:** **Phase 06: Autonomous Data Intelligence**. (Note: Assigned to Phase 06 as an analytical dashboard capability rather than Phase 04 Admin Settings).
* **Dependencies:** Centralized filter dispatch hook in React frontend.
* **Risks:** Recharts synthetic event handling across mobile vs. desktop; tooltip hover collisions.
* **Acceptance Criteria:**
  - Clicking any chart element displays the contextual popover promptly (target: <50ms for responsive interaction; empirical latency to be verified during Phase 06 performance testing).
  - Selecting "Filter table" updates `AdvancedDataTable.jsx` row set without page reload.
  - An active filter badge appears in the dashboard header with a one-click "Clear" button.
* **Verification Approach:** Playwright automated interaction test: click bar -> assert table row count matches bar frequency.

---

#### Item DL-GAP-02: Inline Table Column Quick Actions & Intelligence
* **Reference Source & Evidence:** *Rows* spreadsheet column header actions (Direct Observation, High Confidence).
* **Current DataLens Baseline:** Column headers in `AdvancedDataTable.jsx` support sorting and hiding/freezing via an options dropdown. No inline statistical exploration exists.
* **Proposed Behavior:**
  - Add a subtle action trigger (`⋮`) to each column header.
  - Clicking opens a high-density popover displaying:
    - Data type icon (Numeric `#`, Categorical `Abc`, Date `🕒`).
    - Missing value count and percentage bar.
    - Number of distinct values.
    - Quick actions: *"Show Distribution"*, *"Filter by Column"*, *"Inspect Outliers"*.
* **Target Phase:** **Phase 06: Autonomous Data Intelligence**.
* **Dependencies:** Exposing precomputed column-level stats from `GET /api/statistics` to the table component.
* **Risks:** Header click event bubbling colliding with column sort; table rendering performance on wide datasets (50+ columns).
* **Acceptance Criteria:**
  - Header menu opens on click without triggering column sort.
  - Distribution mini-sparkline/histogram renders instantly using precomputed bins.
  - Outlier action filters table to records outside Tukey fences for numeric columns.
* **Verification Approach:** Component unit test with React Testing Library and visual regression check.

---

#### Item DL-GAP-03: Formula & Calculation Transparency Drawer
* **Reference Source & Evidence:** *ThoughtSpot Spotter* ("How this was calculated") and *Julius AI* ("View Code") (Official Documentation, High Confidence).
* **Current DataLens Baseline:** `Chatbot.jsx` outputs natural language markdown with row citation chips (`[Row 1-4]`). No calculation formula or code is exposed.
* **Crucial Baseline Fact:** DataLens does **not** currently record executed Pandas logic, mathematical formulas, or runtime execution traces. It calculates fixed descriptive statistics and performs ChromaDB vector retrieval for text grounding. Capturing structured formula/code metadata represents a new architectural contract to be specified in Phase 06 and surfaced in Phase 07.
* **Proposed Behavior:**
  - In `Chatbot.jsx`, messages that state calculated quantitative results include a subtle collapsible drawer: `[> View Calculation & Logic]`.
  - Expanding the drawer reveals:
    - Mathematical formula: e.g., `Median(Spend) where Region == 'North'`.
    - Executed Python/Pandas logic snippet captured by the computation service.
    - Active dataset filters applied during computation.
* **Target Phase:** **Phase 07: Advanced AI Copilot** (Prerequisite: Phase 06 Calculation Metadata Schema).
* **Dependencies:** Backend `POST /api/query` must return a `calculation_trace` object in its JSON response schema.
* **Risks:** Prompt engineering reliability; ensuring Gemini LLM outputs deterministic structured metadata alongside the answer.
* **Acceptance Criteria:**
  - AI responses with quantitative claims include the calculation drawer.
  - Clicking the drawer smoothly expands monospace code/formula details with copy button.
  - Rows referenced highlight in `AdvancedDataTable.jsx` upon clicking associated citation chips.
* **Verification Approach:** API response validation tests and end-to-end Cypress/Playwright chat verification.

---

#### Item DL-GAP-04: Analytical Artifact Pinning & Report Builder
* **Reference Source & Evidence:** *Hex* "App View" and *Metabase* dashboard pinning (Official Documentation, High Confidence).
* **Current DataLens Baseline:** Entirely stateless across sessions; insights and charts cannot be saved, organized, or exported.
* **Proposed Behavior:**
  - Every Recharts card in `Dashboard.jsx` and insight card in `AIInsightsSection.jsx` has a "Pin to Report" button (`📌`).
  - A persistent "Report" tab aggregates pinned artifacts into a structured, editable document.
  - Users can annotate pinned charts with rich-text commentary.
  - One-click export to high-fidelity PDF and Markdown summary.
* **Target Phase:** **Phase 05: Reports and Analysis History**.
* **Dependencies:** Strict prerequisite: **Phase 03 (Authorization & User Isolation)** to ensure reports belong to the authenticated user and cannot be accessed by other tenants.
* **Risks:** Print CSS layout breakage; PDF rendering latency.
* **Acceptance Criteria:**
  - Pinned items persist in PostgreSQL database associated with `user_id` and `dataset_id`.
  - Pinned cards can be dragged, reordered, and captioned.
  - PDF export renders exact high-contrast dark theme visuals cleanly.
* **Verification Approach:** Database integration test verifying foreign key constraints; visual PDF snapshot testing.

---

#### Item DL-GAP-05: Docked Copilot Sidebar vs. Floating Modal Layout
* **Reference Source & Evidence:** *Rows* AI Analyst and *DataCamp DataLab* assistant panel (Direct Observation, High Confidence).
* **Current DataLens Baseline:** `Chatbot.jsx` is a floating modal (`fixed bottom-6 right-6`) that covers dashboard charts when open.
* **Proposed Behavior:**
  - Add a layout toggle button in the chat header: `[Floating Overlay | Docked Sidebar]`.
  - When docked, the main dashboard/table canvas smoothly resizes, establishing side-by-side co-presence on screens ≥1280px wide.
* **Target Phase:** **Phase 07: Advanced AI Copilot**.
* **Dependencies:** Root layout container grid in `frontend/src/App.jsx`.
* **Risks:** CSS flexbox/grid layout reflow performance; charts must resize cleanly via Recharts `<ResponsiveContainer>`.
* **Acceptance Criteria:**
  - Docking sidebar adjusts dashboard width without horizontal scrollbars or layout breakage.
  - Recharts visualizations resize smoothly without distortion.
  - User preference (docked vs. floating) persists in browser `localStorage`.
* **Verification Approach:** Visual responsive testing across 1280px, 1440px, and 1920px viewports.

---

#### Item DL-GAP-06: Dataset Hygiene Scorecard & Quality Badge
* **Reference Source & Evidence:** *Akkio* automated data hygiene check and *ThoughtSpot* semantic validation (Official Documentation, High Confidence).
* **Current DataLens Baseline:** `POST /api/upload` parses file and records row/column counts, but no health score is calculated or shown.
* **Proposed Behavior:**
  - Workspace header displays a compact hygiene badge: e.g. `Hygiene: 96% Clean [✓]`.
  - Clicking opens a slide-over panel displaying:
    - Missing value percentage by column (color-coded: green <5%, orange 5-20%, terracotta >20%).
    - Constant or zero-variance columns flagged.
    - Potential duplicate rows detected.
    - Extreme outlier count via Tukey IQR method.
* **Target Phase:** **Phase 06: Autonomous Data Intelligence**.
* **Dependencies:** Add hygiene computation helper in `backend/main.py:get_statistics`.
* **Risks:** Large datasets (>500k rows) could experience minor computation latency; compute asynchronously or cache on upload.
* **Acceptance Criteria:**
  - Hygiene score accurately reflects missingness and zero-variance columns.
  - Outlier warnings visually cross-reference Tukey box plot fences in `Dashboard.jsx`.
* **Verification Approach:** Python unit tests validating hygiene scoring across clean, dirty, and empty datasets.

---

#### Item DL-GAP-07: Guided What-If Predictive Modeling
* **Reference Source & Evidence:** *Akkio* 4-step guided AutoML and scenario simulator (Official Documentation, High Confidence).
* **Current DataLens Baseline:** Purely descriptive statistics; no predictive modeling engine.
* **Proposed Behavior:**
  - 4-step guided wizard: Select Target -> Feature Screening -> Model Training -> What-If Simulator.
  - What-If simulator provides interactive parameter sliders that update predicted values in real time.
* **Target Phase:** **Phase 08: ML & Advanced Analytics**.
* **Dependencies:** Scikit-learn / LightGBM backend integration; asynchronous task queue (Celery/Redis or FastAPI background tasks).
* **Risks:** High backend compute and memory load; model explainability complexity.
* **Acceptance Criteria:**
  - Training executes with real-time progress indicator.
  - Top feature drivers displayed as horizontal bars with percentage importance.
  - Slider adjustments recalculate local model inference interactively (proposed engineering target: <100ms; empirical threshold to be determined during Phase 08 ML benchmarking).
* **Verification Approach:** Backend ML test suite verifying model convergence, cross-validation metrics, and inference latency.

---

#### Item DL-GAP-08: Actionable Error Recovery Cards
* **Reference Source & Evidence:** *DataCamp DataLab* self-healing tracebacks (Direct Observation, High Confidence).
* **Current DataLens Baseline:** Standard error toast notifications.
* **Proposed Behavior:**
  - When an upload, statistical calculation, or AI query fails, render an actionable card:
    - Plain-English failure explanation.
    - One-click remediation button (e.g. *"Exclude corrupt column 'X' and retry"*, *"Switch to sample dataset"*).
* **Target Phase:** **Phase 06 (Data Intelligence) / Phase 07 (Advanced AI Copilot)**.
* **Dependencies:** Structured JSON error response contracts from FastAPI.
* **Risks:** Low; strictly improves resilience.
* **Acceptance Criteria:**
  - Corrupt or invalid CSVs trigger recovery card with file format guidance.
  - Timeout or LLM rate limit triggers automatic retry prompt chip.
* **Verification Approach:** Error-injection integration tests simulating 400, 422, 500, and 504 backend responses.

---

#### Item DL-GAP-09: Tokenized Semantic Query Chips
* **Reference Source & Evidence:** *ThoughtSpot Spotter* semantic tokenization chips (Official Documentation & Keynotes, Medium Confidence on runtime disambiguation latency).
* **Current DataLens Baseline:** `Chatbot.jsx` sends raw user prompt strings directly to Gemini without visual semantic extraction.
* **Proposed Behavior:**
  - Above the AI response bubble, render color-coded tokens showing parsed query entities:
    - Metric columns (e.g. `[Measure: Revenue]`, styled in acid lime `#d4f237`).
    - Filter dimensions (e.g. `[Filter: Region = 'EMEA']`, styled in slate blue).
    - Temporal bounds (e.g. `[Window: 2025-Q1]`, styled in neutral gray).
* **Target Phase:** **Phase 07: Advanced AI Copilot**.
* **Dependencies:** Backend structured entity parsing schema in `POST /api/query`.
* **Risks:** Ambiguous column names could trigger incorrect tags; requires prompt grounding against active dataset schema.
* **Acceptance Criteria:**
  - Identified metric columns render with green badges and match actual DataFrame headers.
  - Clicking a token scrolls to or highlights that column in `AdvancedDataTable.jsx`.
* **Verification Approach:** Automated prompt parsing test suite evaluating 50 sample business queries against known schema fixtures.

---

#### Item DL-GAP-10: Active Global Filter Status Bar & Dismissible Pills
* **Reference Source & Evidence:** *Metabase* dashboard parameter pills with one-click clear buttons (Direct Observation, High Confidence).
* **Current DataLens Baseline:** Filters are held in React state, but visually confined within collapsible accordions in `Filters.jsx`.
* **Proposed Behavior:**
  - Render a persistent "Active Filter Status Bar" beneath the KPI summary cards.
  - Shows dismissible pill tags for each active filter with an `✕` trigger and an overall `[Clear All Filters]` button.
  - Dismissing a pill reactively restores the unconstrained distribution across `Dashboard.jsx` and `AdvancedDataTable.jsx`.
* **Target Phase:** **Phase 06: Autonomous Data Intelligence**.
* **Dependencies:** Centralized filter state hook in `frontend/src/App.jsx`.
* **Risks:** Minimal; purely additive frontend state reflection.
* **Acceptance Criteria:**
  - Applying any categorical filter renders an active pill without UI lag (target: ~16ms for 60fps interaction responsiveness; actual client rendering to be confirmed in Phase 06 browser testing).
  - Clicking `✕` removes the constraint without resetting other active filters.
  - Clearing all filters resets dashboard and table to full dataset view.
* **Verification Approach:** Component integration tests with React Testing Library asserting state dispatch and visual tag lifecycle.

---

#### Item DL-GAP-11: Conversational Context Window & State Reset Controls
* **Reference Source & Evidence:** *Julius AI* session checkpoints and conversation branching (Direct Observation, High Confidence).
* **Current DataLens Baseline:** `Chatbot.jsx` provides a basic "Reset" button that clears local message state, but does not provide thread branching or partial message deletion.
* **Proposed Behavior:**
  - Add thread management to `Chatbot.jsx`:
    - "New Thread" button allowing users to start a fresh exploration thread without losing previous conversational notes.
    - Context pill displaying: active dataset name, row count in scope, and token count.
    - Delete button on individual user prompt bubbles to prune irrelevant context turns.
* **Target Phase:** **Phase 07: Advanced AI Copilot**.
* **Dependencies:** Local React state management or IndexedDB caching in `Chatbot.jsx`.
* **Risks:** State synchronization between multiple threads; minimal risk.
* **Acceptance Criteria:**
  - Users can switch between conversation threads within the active dataset session.
  - Pruning an individual turn removes it from subsequent RAG LLM prompt payloads.
* **Verification Approach:** Frontend unit tests verifying state array immutability and payload construction.

---

#### Item DL-GAP-12: Multi-Dataset Workspace Navigator
* **Reference Source & Evidence:** *Hex* project data connections and *Metabase* collections/data browser (Official Documentation, High Confidence).
* **Current DataLens Baseline:** Single active dataset in FastAPI server memory; uploading a new file overwrites the current session state.
* **Proposed Behavior:**
  - Provide a collapsible left-hand "Workspace Dataset Navigator":
    - Lists all datasets uploaded by the authenticated user.
    - Displays row count, column count, upload timestamp, and hygiene score.
    - One-click switching between datasets without requiring re-uploading or re-parsing.
* **Target Phase:** **Phase 05: Reports and Analysis History (Strict Prerequisite: Phase 03 Authorization & User Isolation)**.
* **Dependencies:** Strictly dependent on **Phase 03 (Authorization & User Isolation)** for user-isolated database records and file storage directories.
* **Risks:** Disk storage growth; ChromaDB collection namespace isolation per dataset.
* **Acceptance Criteria:**
  - Datasets persist in PostgreSQL mapped to `user_id`.
  - Switching datasets loads cached schema, statistics, and charts without blocking (target: <500ms for warm cache; benchmark to be validated in Phase 05 integration testing).
  - Datasets belonging to User A are strictly inaccessible to User B.
* **Verification Approach:** Multi-user isolation integration test verifying tenant isolation and dataset switching performance.

---

### 4. Roadmap Rollout Strategy (Phases 03 to 09)

To ensure non-destructive execution, all proposed backlog items are sequenced cleanly into DataLens's existing roadmap:

```
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                                   ROADMAP ROLLOUT SCHEDULE                              │
├──────────┬─────────────────────────────────────┬────────────────────────────────────────┤
│ Phase    │ Roadmap Name                        │ Assigned Backlog Enhancements          │
├──────────┼─────────────────────────────────────┼────────────────────────────────────────┤
│ Phase 03 │ Authorization & User Isolation      │ Tenant Storage Isolation (Mandatory)   │
│ Phase 04 │ Admin Dashboard & Settings          │ Admin controls, RBAC settings, audit   │
│ Phase 05 │ Reports & Analysis History          │ DL-GAP-04 (Artifact Pinning), DL-GAP-12│
│ Phase 06 │ Autonomous Data Intelligence        │ DL-GAP-01, 02, 06, 08, 10              │
│ Phase 07 │ Advanced AI Copilot                 │ DL-GAP-03 (Code Trace), 05, 08, 09, 11 │
│ Phase 08 │ ML and Advanced Analytics           │ DL-GAP-07 (Guided What-If Modeling)    │
│ Phase 09 │ Production Readiness                │ Performance profiling, WCAG AA audit   │
└──────────┴─────────────────────────────────────┴────────────────────────────────────────┘
```

* **Phase 03 Strict Isolation Gate (Status: Closed -- verification completed with documented limitations):** No persistent user reports (DL-GAP-04) or multi-dataset workspaces (DL-GAP-12) will be exposed until row-level authorization and user-isolated file storage are verified in code. (Verified: Phase 03.4 closed with tenant storage isolation enforced; see `docs/USER_ISOLATION.md`).
* **Phase 04 Admin Focus:** Dedicated strictly to administrative controls, user management, and workspace settings. Exploratory analytical dashboard features are placed in Phase 06/07 where they belong.
* **Phase 05 Analytical Persistence:** Implementation of saved reports (DL-GAP-04) and persistent multi-dataset workspace navigation (DL-GAP-12) following Phase 03 authorization.
* **Phase 06 Autonomous Data Intelligence:** Transforming the dashboard and table into an interactive, exploratory analytics engine via chart click drill-down (DL-GAP-01), inline column actions (DL-GAP-02), dataset hygiene scoring (DL-GAP-06), and global filter status pills (DL-GAP-10).
* **Phase 07 Advanced AI Copilot:** Transitioning the AI Copilot from a conversational text generator to an explainable, code-grounded analytics assistant via the calculation transparency drawer (DL-GAP-03), docked sidebar co-presence (DL-GAP-05), tokenized query chips (DL-GAP-09), and conversation memory controls (DL-GAP-11).
* **Phase 08 Predictive Climax:** Guided, accessible machine learning (DL-GAP-07) built on rock-solid data hygiene foundations.

---

> **Methodology Note on Prioritization & Metrics:** All RICE scores (Reach, Impact, Confidence, Effort) and numerical performance targets documented in this backlog represent directional qualitative prioritization estimates and preliminary engineering hypotheses, rather than empirical production telemetry measurements. Specific performance thresholds (e.g., client rendering frames, query latencies, dataset size cutoffs) must be determined through reproducible benchmarks during their respective implementation phases.
