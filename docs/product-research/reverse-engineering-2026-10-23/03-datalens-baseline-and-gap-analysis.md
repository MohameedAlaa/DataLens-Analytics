# DataLens 2.0 | Reference Reverse Engineering & Product Intelligence
## 03. DataLens Baseline Audit & Comprehensive Gap Analysis

**Research Date:** October 23, 2026  
**Status:** Completed (Research-Only Phase)  
**Author:** Frontend Architecture & Product Strategy Team  
**Scope:** Deep-dive codebase baseline audit of the DataLens Analytics repository, capability classification, and code-grounded gap analysis mapped strictly to roadmap Phases 00–09.

---

### 1. DataLens Codebase Baseline Audit

> **Historical Context Note:** An earlier repository audit document (`docs/audit/DATALENS_DEEP_AUDIT.md`, dated October 22, 2026) captured an earlier architectural snapshot. The baseline analysis below reflects the verified state following the completion of Phase 02/02.1 authentication security review.

The DataLens Analytics repository has been systematically inspected to establish the ground truth of its current implementation across frontend components, backend endpoints, database schemas, and design token definitions.

```
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                               DATALENS CODEBASE TOPOLOGY                                │
├────────────────────────────────────────────┬────────────────────────────────────────────┤
│ FRONTEND (React 18 + Vite + Tailwind CSS)  │ BACKEND (FastAPI + Pandas + ChromaDB)       │
├────────────────────────────────────────────┼────────────────────────────────────────────┤
│ • Ingestion: WorkspaceHero.jsx             │ • App Entry: main.py                       │
│ • Exploration: AdvancedDataTable.jsx       │ • Endpoints: /api/upload, /api/query,      │
│ • Dashboard: Dashboard.jsx (Recharts)      │              /api/statistics, /api/auth    │
│ • Filtering: Filters.jsx                   │ • Intelligence: ChromaDB RAG + Gemini LLM  │
│ • Copilot: Chatbot.jsx + Citation Chips    │ • Compute: Pandas descriptive & Tukey stats│
│ • Auth & Nav: AuthLayout.jsx, Navbar.jsx   │ • Persistence: PostgreSQL + SQLAlchemy     │
│ • Design Tokens: tailwind.config.cjs       │ • Security: Argon2id + JWT HttpOnly Cookie │
└────────────────────────────────────────────┴────────────────────────────────────────────┘
```

#### Detailed Codebase Inventory

1. **Dataset Ingestion (`frontend/src/components/WorkspaceHero.jsx`):**
   * *Status:* Implemented & Verified.
   * *Capabilities:* Drag-and-drop file uploader supporting `.csv`, `.xlsx`, and `.xls`. Supports one-click loading of bundled sample datasets. Displays upload progress, file metadata (name, size), and clear error notifications.
   * *Backend Contract:* Calls `POST /api/upload`, receiving parsed schema, column types, row counts, and initial summary statistics.

2. **Interactive Data Table (`frontend/src/components/AdvancedDataTable.jsx`):**
   * *Status:* Implemented & Verified.
   * *Capabilities:* Column sorting (ascending/descending), column freeze (pinning columns to the left), column visibility toggles (hide/show specific fields), search filter, CSV export/copy, and pagination controls.
   * *UX Observation:* Renders cleanly with monospace tabular numerals. However, it currently operates as a passive display surface without inline column statistics or contextual cell actions.

3. **Analytics Dashboard (`frontend/src/components/Dashboard.jsx`):**
   * *Status:* Implemented & Verified.
   * *Capabilities:* High-density KPI cards (Total Rows, Columns, Numeric/Categorical Counts, Memory Footprint). Rich Recharts visualizations:
     - Sampled Area Trend Chart.
     - Categorical Bar Chart.
     - Scatter Plot with regression trend line.
     - Histogram Distribution with dynamic binning.
     - Categorical Pie/Donut Chart.
     - Tukey Box Plots (calculating Q1, Median, Q3, IQR, and upper/lower fences).
     - Correlation Heatmap Matrix with interactive tooltips.
     - Multi-variable Radar Profile.
   * *UX Observation:* Rich and informative, but visualizations are currently read-only. Clicking a bar, scatter point, or box plot does not trigger any filter updates or table navigation.

4. **Multi-Select Filtering (`frontend/src/components/Filters.jsx`):**
   * *Status:* Implemented & Verified.
   * *Capabilities:* Categorical multi-select accordion filters with search inputs, live value counts, and select all / deselect all controls.
   * *UX Observation:* Changes update the dashboard, but there are no global "active filter badges" displayed above charts, requiring the user to open filter accordions to verify active constraints.

5. **AI Copilot & Conversational RAG (`frontend/src/components/Chatbot.jsx`):**
   * *Status:* Implemented & Verified.
   * *Capabilities:* Floating bottom-right chat modal with minimize/maximize toggles, conversation reset, suggested prompt chips, and message history.
   * *Backend Intelligence:* Communicates with `POST /api/query`, utilizing Google Gemini with ChromaDB vector embeddings. Returns natural language insights with canonical row-boundary citation chips (e.g. `[Row 1-4]`) that highlight referenced rows when clicked.
   * *UX Observation:* The floating window covers dashboard charts when opened. Furthermore, while citations identify row boundaries, they do not show the mathematical aggregation formula or underlying Python logic.

6. **Automated Insights Accordion (`frontend/src/components/AIInsightsSection.jsx`):**
   * *Status:* Implemented & Verified.
   * *Capabilities:* Categorized cards for Trends, Outliers, Distributions, and Correlations, generated automatically from precomputed dataset statistics. Clicking an insight card injects the prompt directly into the AI Copilot.

7. **Authentication, Account & Routing:**
   * *Status:* Implemented & Verified (Phase 02/02.1).
   * *Capabilities:* Argon2id password hashing, JWT authentication via HttpOnly cookies, user registration, login, and user profile management via `AuthLayout.jsx`, `LoginPage.jsx`, and `RegisterPage.jsx`.
   * *Critical Architecture Boundary:* Multi-tenant data authorization and storage isolation are **not** implemented. The application currently stores datasets in a single shared backend directory, and ChromaDB maintains a shared embedding space.

8. **Design System & Visual Tokens (`tailwind.config.cjs`, `index.css`):**
   * *Canvas Palette:* Dark graphite/charcoal (`#111215`), card background (`#17181c`), elevated surfaces (`#1f2127`), subtle borders (`#282a30`).
   * *Accent Colors:* Acid lime (`#d4f237`) for active controls and high-confidence metrics; warm terracotta (`#e06d53`) for warnings, errors, and outliers; slate gray (`#94a3b8`) for secondary copy.
   * *Typography:* `Inter` for clean UI body and labels; `JetBrains Mono` for code, table cells, numbers, and citation badges.

---

### 2. Capability Classification Inventory

| Capability | Current Status | Codebase Evidence | Roadmap Status |
| :--- | :--- | :--- | :--- |
| **Tabular File Ingestion (CSV, XLSX, XLS)** | Implemented & Verified | `WorkspaceHero.jsx`, `backend/main.py:upload_file` | Phase 00 / 01 |
| **Interactive Data Table (Sort, Freeze, Hide)**| Implemented & Verified | `AdvancedDataTable.jsx` | Phase 00 |
| **Statistical Visualizations (Recharts, Tukey)**| Implemented & Verified | `Dashboard.jsx`, `backend/main.py:get_statistics` | Phase 00 |
| **Categorical Filtering** | Implemented & Verified | `Filters.jsx` | Phase 00 |
| **Conversational RAG Copilot with Row Chips** | Implemented & Verified | `Chatbot.jsx`, `backend/main.py:query_rag` | Phase 00 / 01 |
| **JWT Authentication & Argon2id Security** | Implemented & Verified | `AuthLayout.jsx`, `backend/routers/auth.py` | Phase 02 / 02.1 |
| **Bidirectional Chart Click Drill-Through** | **Missing** | `Dashboard.jsx` (Recharts lacks click handlers) | Gap -> Phase 06: Autonomous Data Intelligence |
| **Inline Table Column Quick Actions** | **Missing** | `AdvancedDataTable.jsx` (Headers lack context menu)| Gap -> Phase 06: Autonomous Data Intelligence |
| **Formula & Calculation Transparency Drawer**| **Missing** | `Chatbot.jsx` (Only returns text + row chips) | Gap -> Phase 07: Advanced AI Copilot (Prereq: Phase 06) |
| **Report Pinning & Analysis Persistence** | **Missing** | No persistent report store in frontend or DB | Gap -> Phase 05: Reports & History (Prereq: Phase 03) |
| **Docked Copilot Sidebar Layout** | **Missing** | `Chatbot.jsx` (Fixed bottom-right modal only) | Gap -> Phase 07: Advanced AI Copilot |
| **Dataset Hygiene Scorecard & Quality Badge**| **Missing** | `WorkspaceHero.jsx` (No visual data quality score)| Gap -> Phase 06: Autonomous Data Intelligence |
| **Multi-User Storage & Tenant Isolation** | **Missing / Deferred**| Shared storage directory in backend | Phase 03 Requirement |
| **Guided What-If Predictive Modeling** | **Missing / Deferred**| No ML modeling engine currently in backend | Phase 08: ML & Advanced Analytics |
| **Multi-Dataset Workspace Navigator** | **Missing / Deferred**| Single active dataset state in React | Gap -> Phase 04 / Phase 05 (Prereq: Phase 03) |
| **Admin Dashboard & Role-Based Access** | **Missing / Deferred**| No admin routes or role checks in backend | Phase 04 Requirement |

---

### 3. Detailed Product Gap Analysis (Ground Truth vs. References)

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                       GAP MAPPING MATRIX                                         │
├────────────┬─────────────────────────────┬───────────────────────────┬───────────────────────────┤
│ Gap ID     │ Canonical Title             │ Reference Inspiration     │ Target Roadmap Phase      │
├────────────┼─────────────────────────────┼───────────────────────────┼───────────────────────────┤
│ DL-GAP-01  │ Chart Click Drill-Down      │ Metabase                  │ Phase 06: Data Intel      │
│ DL-GAP-02  │ Inline Column Quick Actions │ Rows                      │ Phase 06: Data Intel      │
│ DL-GAP-03  │ Calculation Transparency    │ ThoughtSpot / Julius AI   │ Phase 07: AI Copilot      │
│ DL-GAP-04  │ Analytical Report Pinning   │ Hex (App View)            │ Phase 05: Reports/History │
│ DL-GAP-05  │ Docked Copilot Sidebar      │ Rows / DataLab            │ Phase 07: AI Copilot      │
│ DL-GAP-06  │ Dataset Hygiene Scorecard   │ Akkio / ThoughtSpot       │ Phase 06: Data Intel      │
│ DL-GAP-07  │ Guided What-If Simulator    │ Akkio                     │ Phase 08: ML & Analytics  │
│ DL-GAP-08  │ Actionable Error Recovery   │ DataLab                   │ Phase 06 / Phase 07       │
│ DL-GAP-09  │ Tokenized Query Chips       │ ThoughtSpot Spotter       │ Phase 07: AI Copilot      │
│ DL-GAP-10  │ Active Global Filter Pills  │ Metabase                  │ Phase 06: Data Intel      │
│ DL-GAP-11  │ Conversational Memory Reset │ Julius AI                 │ Phase 07: AI Copilot      │
│ DL-GAP-12  │ Multi-Dataset Navigator     │ Hex / Metabase            │ Phase 05: Reports/History │
└────────────┴─────────────────────────────┴───────────────────────────┴───────────────────────────┘
```

#### Gap DL-GAP-01: Interactive Chart Click-Through & Cross-Filtering
* **User Problem:** Users inspect a chart (e.g. an anomaly spike in an area chart or an outlier in a box plot) but cannot easily drill down into the underlying records. They must manually memorize the category, navigate down to `Filters.jsx`, search for the value, and select it.
* **Supporting Reference Evidence:** *Metabase* Visual Drill-Through. Clicking any chart bar, point, or slice displays an instant action menu: *"Filter by this value"*, *"View records"*, *"Break out by..."*.
* **Relevant Existing DataLens Behavior:** `Dashboard.jsx` renders Recharts `<Bar>`, `<Scatter>`, `<Area>`, and `<Pie>` components with tooltip hover states, but without `onClick` event handlers bound to filter actions.
* **Proposed Conceptual Change:**
  - Add `onClick` handlers to Recharts marks in `Dashboard.jsx`.
  - On click, open a lightweight dark-themed context popover: *"Filter table to this subset"*, *"Ask Copilot about this point"*, *"View underlying rows"*.
  - When selected, update the global filter state and scroll smoothly to `AdvancedDataTable.jsx` with the matching records filtered.
* **Benefits to Users:** Transforms static charts into an interactive, intuitive data exploration experience.
* **Implementation Dependencies:** Requires exposing an active filter dispatch callback from `App.jsx` / state store to `Dashboard.jsx`.
* **Technical & UX Risks:** Must avoid interfering with chart tooltips or dragging interactions; must handle multi-field filters gracefully.
* **Recommendation:** **Improve / Add**. Target: **Phase 06: Autonomous Data Intelligence**. (Note: Assigned to Phase 06 rather than Phase 04 because Phase 04 is dedicated to Admin Dashboard & Settings, whereas chart exploration is an analytics intelligence capability).

---

#### Gap DL-GAP-02: Inline Table Column Intelligence & Quick Actions
* **User Problem:** When viewing raw data in `AdvancedDataTable.jsx`, the user cannot quickly determine column quality, unique counts, or distribution without navigating to the dashboard or opening the AI chat.
* **Supporting Reference Evidence:** *Rows* spreadsheet column header menus. Clicking a column header provides quick inline actions: *"Quick Summary"*, *"Detect Outliers"*, *"Plot Distribution"*.
* **Relevant Existing DataLens Behavior:** `AdvancedDataTable.jsx` headers only support sorting (click) and pinning/hiding via a secondary dropdown. No column-level analytics are accessible directly from the grid.
* **Proposed Conceptual Change:**
  - Add a subtle dropdown trigger (`⋮`) to each column header in `AdvancedDataTable.jsx`.
  - Popover displays: Column data type, null percentage badge, distinct value count, and quick actions:
    1. *"Show Distribution"* (opens a small inline histogram popover).
    2. *"Filter by Column"* (pre-fills search).
    3. *"Ask Copilot about Column"* (populates Copilot input).
* **Benefits to Users:** Minimizes screen switching and empowers users to explore data directly within the grid.
* **Implementation Dependencies:** Frontend-only; utilizes existing precomputed summary statistics from `/api/statistics`.
* **Technical & UX Risks:** Must maintain high virtualized table scrolling performance and avoid header clutter.
* **Recommendation:** **Add**. Target: **Phase 06: Autonomous Data Intelligence**. (Note: Assigned to Phase 06 as an exploratory data intelligence feature rather than Phase 04 Admin Settings).

---

#### Gap DL-GAP-03: Calculation & Formula Transparency Drawer
* **User Problem:** When the AI Copilot responds with analytical figures (e.g., *"Operating margin declined by 4.2% across European subsidiaries"*), users have no way to audit the mathematical calculation or verify the underlying query logic.
* **Supporting Reference Evidence:** *ThoughtSpot Spotter* ("How this was calculated" cards) and *Julius AI* ("View Code" collapsible drawer).
* **Relevant Existing DataLens Behavior:** `Chatbot.jsx` displays plain markdown text followed by canonical row-boundary citation chips (`[Row 1-4]`). Clicking a chip highlights rows in the table.
* **Crucial Baseline Fact:** DataLens does **not** currently record executed Pandas logic, mathematical formulas, or runtime execution traces. It calculates fixed descriptive statistics and performs ChromaDB vector retrieval for text grounding. Capturing structured formula/code metadata represents a new architectural contract to be specified in Phase 06 and surfaced in Phase 07.
* **Proposed Conceptual Change:**
  - Enhance `Chatbot.jsx` message bubble structure to include an expandable *"Calculation Breakdown"* drawer.
  - When expanded, displays:
    1. Natural-language logic summary: e.g., `SUM(margin) / SUM(revenue) WHERE region = 'Europe'`.
    2. Executed Pandas / Python expression captured by the backend computation service.
    3. Active dataset filters applied during calculation.
* **Benefits to Users:** Eliminates AI hallucination anxiety and establishes enterprise-grade analytical trust.
* **Implementation Dependencies:** Backend `POST /api/query` must return a structured metadata object containing the executed formula/code string alongside the natural-language answer (Phase 06 contract).
* **Technical & UX Risks:** Backend prompt engineering must reliably generate deterministic calculation metadata without increasing LLM latency.
* **Recommendation:** **Improve / Add**. Target: **Phase 07: Advanced AI Copilot** (Prerequisite: Phase 06 Calculation Metadata Schema).

---

#### Gap DL-GAP-04: Analytical Artifact Pinning & Report Builder
* **User Problem:** Users discover valuable insights across multiple dashboard charts and Copilot answers, but when they leave the session or upload a new file, their analytical findings are lost. There is no way to assemble findings into an executive report.
* **Supporting Reference Evidence:** *Hex* "App View" composition and *Metabase* dashboard pinning.
* **Relevant Existing DataLens Behavior:** DataLens is currently completely stateless regarding user reports. No report model or export functionality exists beyond raw CSV export.
* **Proposed Conceptual Change:**
  - Add a "Pin to Report" button (`📌`) on every Dashboard chart card and AI Copilot message.
  - Pinned items populate a dedicated "Report Workspace" tab.
  - Users can reorder cards, add custom markdown commentary, and export the compiled brief as a branded PDF or Markdown summary.
* **Benefits to Users:** Elevates DataLens from a temporary data inspector into an end-to-end analytical briefing tool.
* **Implementation Dependencies:** Requires PostgreSQL persistence schema for saved reports, mapped directly to **Phase 05 (Reports & Analysis History)**. Strict prerequisite: **Phase 03 (Authorization & User Isolation)** to prevent cross-tenant report leakage.
* **Technical & UX Risks:** Complex PDF generation libraries can introduce client-side bundle bloat; start with clean HTML/Markdown print styles.
* **Recommendation:** **Add**. Target: **Phase 05: Reports and Analysis History** (Prerequisite: Phase 03 Authorization & User Isolation).

---

#### Gap DL-GAP-05: Docked Copilot Sidebar vs. Floating Modal Layout
* **User Problem:** The floating bottom-right chat window in `Chatbot.jsx` obscures dashboard charts when expanded, forcing users to constantly open, close, or resize the window while reading analyses.
* **Supporting Reference Evidence:** *Rows* AI Analyst sidebar and *DataCamp DataLab* collapsible assistant panel.
* **Relevant Existing DataLens Behavior:** `Chatbot.jsx` is positioned as a fixed floating widget (`fixed bottom-6 right-6 z-50`).
* **Proposed Conceptual Change:**
  - Introduce a dual-mode layout toggle in `Chatbot.jsx`:
    1. *Floating Modal* (for quick ad-hoc questions).
    2. *Docked Sidebar* (pushes the main dashboard/table canvas left, establishing side-by-side analytical co-presence).
* **Benefits to Users:** Allows simultaneous visual data exploration and conversational copilot interaction without visual occlusion.
* **Implementation Dependencies:** Requires adjustments to the root dashboard layout grid in `App.jsx`.
* **Technical & UX Risks:** Must ensure responsive gracefulness on smaller viewports (<1280px screen width should default to floating overlay).
* **Recommendation:** **Improve**. Target: **Phase 07: Advanced AI Copilot**. (Note: Assigned to Phase 07 as a copilot UX capability rather than Phase 04 Admin Settings).

---

#### Gap DL-GAP-06: Dataset Hygiene & Quality Scorecard
* **User Problem:** Users upload datasets with missing values, skewed distributions, or format errors, but receive no proactive warnings before running analyses or asking AI questions.
* **Supporting Reference Evidence:** *Akkio* automated data hygiene check and *ThoughtSpot* semantic validation badges.
* **Relevant Existing DataLens Behavior:** `WorkspaceHero.jsx` and backend `POST /api/upload` validate basic file format, but do not present a visual data health summary.
* **Proposed Conceptual Change:**
  - Add a compact "Dataset Health Badge" in the workspace header: e.g. `Data Hygiene: 96% Clean`.
  - Clicking the badge opens a health drawer:
    - Missing value percentage by column.
    - High-cardinality warning (e.g. ID columns detected).
    - Detected date format consistency.
    - Extreme outlier count via Tukey fences.
* **Benefits to Users:** Prevents flawed statistical conclusions caused by dirty or incomplete datasets.
* **Implementation Dependencies:** Relies on existing Pandas statistics calculated in `POST /api/upload` and `/api/statistics`.
* **Technical & UX Risks:** Minimal; purely additive visual surface based on pre-existing backend metrics.
* **Recommendation:** **Add**. Target: **Phase 06: Autonomous Data Intelligence**.

---

#### Gap DL-GAP-07: Guided What-If Predictive Modeling
* **User Problem:** Users can analyze historical data, but cannot simulate future scenarios or assess how altering key variables would impact business outcomes.
* **Supporting Reference Evidence:** *Akkio* 4-step guided AutoML and interactive what-if scenario parameter sliders.
* **Relevant Existing DataLens Behavior:** DataLens is strictly descriptive and exploratory. No predictive machine learning models are implemented in the backend.
* **Proposed Conceptual Change:**
  - Structure Phase 08 ML workflows as an accessible 4-step wizard:
    1. Select Target Variable (e.g. `Revenue`, `Churn`).
    2. Automated Feature Screening (highlights top drivers with horizontal bar charts).
    3. Model Training Progress & Evaluation (R², RMSE, or F1 score badges).
    4. Interactive What-If Simulator (sliders allow users to tweak feature values and view real-time predicted outcomes).
* **Benefits to Users:** Makes advanced machine learning actionable and intuitive for business users without requiring Python coding.
* **Implementation Dependencies:** Requires Scikit-Learn / LightGBM modeling services in backend. Strictly dependent on **Phase 08 (ML & Advanced Analytics)**.
* **Technical & UX Risks:** Training latency and server memory consumption; requires strict row and feature size guardrails.
* **Recommendation:** **Defer to Phase 08**. Target: **Phase 08: ML and Advanced Analytics**.

---

#### Gap DL-GAP-08: Actionable Error Recovery & Diagnostic Cards
* **User Problem:** When a RAG query fails, a file format is invalid, or a statistical route errors, the user receives a generic error toast with limited recovery guidance.
* **Supporting Reference Evidence:** *DataCamp DataLab* self-healing code tracebacks and *ThoughtSpot* query rewrite suggestions.
* **Relevant Existing DataLens Behavior:** Simple toast notifications via standard error catch blocks.
* **Proposed Conceptual Change:**
  - In `Chatbot.jsx` and upload workflows, replace generic error text with actionable recovery cards:
    - Clear diagnosis: *"Column 'Profit' contains 85% null values and cannot be used for regression."*
    - Suggested recovery action button: *"Exclude 'Profit' and run with 'Revenue'"* or *"Inspect column in table"*.
* **Benefits to Users:** Prevents dead-end user frustration and guides users toward successful analytical outcomes.
* **Implementation Dependencies:** Frontend error boundary and structured backend error responses.
* **Technical & UX Risks:** Low; improves overall product resilience.
* **Recommendation:** **Improve**. Target: **Phase 06 (Data Intelligence) / Phase 07 (Advanced AI Copilot)**.

---

#### Gap DL-GAP-09: Tokenized Semantic Query Chips
* **User Problem:** When users enter free-form analytical queries in `Chatbot.jsx`, they have no feedback on which words were interpreted as metric columns, categorical filters, or temporal constraints until after the full response is rendered.
* **Supporting Reference Evidence:** *ThoughtSpot Spotter* semantic tokenization chips (`[Measure: Sales]`, `[Dimension: Region]`, `[Date: 2025]`).
* **Relevant Existing DataLens Behavior:** `Chatbot.jsx` sends the raw prompt string directly to Gemini with ChromaDB context without an upfront semantic breakdown.
* **Proposed Conceptual Change:**
  - Above the AI response bubble, render color-coded tokens showing the parsed semantic elements:
    - Green badge for detected metric columns (e.g. `Revenue`).
    - Blue badge for categorical filter dimensions (e.g. `Region: EMEA`).
    - Gray badge for temporal bounds or aggregations.
* **Benefits to Users:** Builds immediate trust by showing the user exactly how their prompt was parsed before or alongside narrative insights.
* **Implementation Dependencies:** Backend parsing helper or structured LLM tool-calling output schema in `POST /api/query`.
* **Technical & UX Risks:** Inaccurate entity tagging on ambiguous column names; requires prompt refinement.
* **Recommendation:** **Adapt**. Target: **Phase 07: Advanced AI Copilot**.

---

#### Gap DL-GAP-10: Active Global Filter Status Bar & Dismissible Pills
* **User Problem:** When users apply categorical filters in `Filters.jsx`, the dashboard charts update, but there is no persistent visual indicator above the charts showing which filters are currently restricting the data. Users must scroll down to `Filters.jsx` to see active selections.
* **Supporting Reference Evidence:** *Metabase* dashboard filter pills with one-click dismiss buttons.
* **Relevant Existing DataLens Behavior:** Filters are maintained in React state, but only rendered inside collapsible accordion panels in `Filters.jsx`.
* **Proposed Conceptual Change:**
  - Add an "Active Filter Bar" immediately below the workspace KPI summary cards.
  - Displays dismissible pills: e.g. `[Region: North ✕] [Status: Active ✕] [Clear All]`.
  - Clicking `✕` removes that filter and reactively updates both `Dashboard.jsx` and `AdvancedDataTable.jsx`.
* **Benefits to Users:** Provides constant situational awareness of active data constraints without requiring manual accordion checks.
* **Implementation Dependencies:** Connects directly to existing filter state hook in `App.jsx`.
* **Technical & UX Risks:** Minimal; purely frontend state reflection.
* **Recommendation:** **Adopt**. Target: **Phase 06: Autonomous Data Intelligence**.

---

#### Gap DL-GAP-11: Conversational Context Window & State Reset Controls
* **User Problem:** During prolonged analytical sessions in `Chatbot.jsx`, conversational history accumulates token context, occasionally causing the LLM to refer to previously discarded filters or earlier questions.
* **Supporting Reference Evidence:** *Julius AI* session checkpoints and conversation branching controls.
* **Relevant Existing DataLens Behavior:** `Chatbot.jsx` has a basic "Reset" button that clears the client-side message array, but does not provide thread branching or partial message deletion.
* **Proposed Conceptual Change:**
  - Enhance `Chatbot.jsx` conversation controls:
    - Add a "Branch Conversation" / "New Thread" button.
    - Provide an explicit "Context Scope" pill indicating active dataset and row count included in RAG retrieval.
    - Allow users to delete individual prompt turns from conversation memory.
* **Benefits to Users:** Prevents context drift and gives power users granular control over prompt token context.
* **Implementation Dependencies:** Frontend conversation state management in `Chatbot.jsx`.
* **Technical & UX Risks:** State synchronization; low complexity.
* **Recommendation:** **Improve**. Target: **Phase 07: Advanced AI Copilot**.

---

#### Gap DL-GAP-12: Multi-Dataset Workspace Navigator
* **User Problem:** Users frequently work with multiple related CSV/Excel files (e.g. `Q1_sales.csv`, `Q2_sales.csv`, `customers.csv`), but DataLens currently supports only one active dataset in memory at a time; uploading a new file replaces the active session.
* **Supporting Reference Evidence:** *Hex* project data connections and *Metabase* collections/data browser.
* **Relevant Existing DataLens Behavior:** Single active dataset in FastAPI memory and single ChromaDB collection.
* **Proposed Conceptual Change:**
  - Introduce a left-hand collapsible "Workspace Dataset Navigator":
    - Displays all datasets uploaded by the authenticated user.
    - Allows one-click switching between datasets without re-uploading.
    - Shows metadata: row count, column count, upload date, hygiene status.
* **Benefits to Users:** Enables multi-table workflows and persistent workspace organization.
* **Implementation Dependencies:** Strictly dependent on **Phase 03 (Authorization & User Isolation)** for user-isolated dataset storage in PostgreSQL and filesystem. Front-of-house UI belongs strictly in **Phase 05 (Reports & Analysis History)** as an end-user workspace feature rather than an administrative control.
* **Technical & UX Risks:** Storage capacity limits; ChromaDB collection namespace isolation per dataset.
* **Recommendation:** **Adopt**. Target: **Phase 05: Reports and Analysis History** (Strict Prerequisite: Phase 03 Authorization & User Isolation).

---

### 4. Tri-Perspective Synthesis Applied to DataLens

#### Perspective 1: /gaps (Honest Codebase Deficits)
1. The platform remains **stateless across sessions**: Once the user closes the browser or clears local state, their charts, conversational questions, and insights evaporate.
2. The UI is **unidirectional**: Data flows from upload -> backend -> dashboard -> table, but user interactions on charts do not flow back into filters or table views.
3. The Copilot is an **opaque conversationalist**: While row citations provide grounding, the lack of mathematical formula breakdown leaves technical users skeptical of complex calculations.

#### Perspective 2: /pushback (Pragmatic Architectural Restraint)
1. **Do not turn DataLens into a Python Code Sandbox:** Running unconstrained user-submitted Python code (like Julius AI or DataLab) introduces severe security liabilities (container escape, resource exhaustion) and alienates business users who want immediate answers, not syntax debugging.
2. **Do not implement multi-user collaboration before Phase 03:** Attempting to build shared dashboards or team workspaces before completing tenant data isolation in Phase 03 would create catastrophic cross-user data leakage vulnerabilities.
3. **Do not abandon the dark technical terminal aesthetic:** Modern trends toward sterile, generic white dashboards dilute DataLens's unique visual authority. The dark graphite canvas and acid lime accents must remain the core brand identity.

#### Perspective 3: /truth (Ground Reality Established by Code)
1. The verified functionality built in Phase 00, 01, and 02 provides a functional baseline for single-tenant evaluation: file parsing handles CSV/XLSX/XLS formats, JWT cookie authentication passes security verification, Tukey box plot calculations operate accurately, and vector embeddings in ChromaDB support row retrieval. However, multi-user isolation remains unimplemented.
2. DataLens does not need a ground-up rewrite. Its existing architecture is ideally primed for targeted, high-impact interaction upgrades (drill-downs, inline actions, formula cards, and report pinning).

