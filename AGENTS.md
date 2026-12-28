# DataLens Analytics - Agent Operating Policy

This file defines the persistent project-level operating rules for AI coding agents working in this repository.

These rules apply to all tasks in this repository unless the user explicitly gives a more specific instruction. A task-specific instruction may narrow the scope, but must not silently weaken repository safety, security, or data-preservation requirements.

---

## 1. Project Context and Source of Truth

### Project context

DataLens Analytics is a full-stack analytics application. The known technology areas include:

- Frontend: React, Vite, Tailwind CSS, and JavaScript.
- Backend: Python and FastAPI.
- Data and persistence: PostgreSQL, dataset storage, and ChromaDB.
- AI capabilities: Gemini integration, embeddings, and retrieval-augmented generation.

Treat this as orientation only. Inspect the repository before relying on any assumed implementation detail, dependency, path, architecture, or runtime behavior.

### Roadmap authority

For roadmap-driven work, use the following document as the authoritative implementation backlog:

`docs/product-research/reverse-engineering-2026-10-23/04-prioritized-implementation-backlog.md`

Use these supporting documents when relevant:

- `docs/product-research/reverse-engineering-2026-10-23/03-datalens-baseline-and-gap-analysis.md`
- `docs/product-research/reverse-engineering-2026-10-23/06-research-qa-and-reconciliation-report.md`

The historical `docs/audit/DATALENS_DEEP_AUDIT.md` is not authoritative over the reconciled product backlog. Do not let older audit notes, drafts, or historical recommendations override the approved roadmap without explicit user direction.

Before implementing a roadmap item:

1. Verify its canonical backlog ID, scope, target phase, dependencies, and acceptance criteria.
2. Confirm that the requested work package is the current task.
3. Identify related work that is explicitly out of scope.
4. Do not reopen a completed work package without new, reproducible evidence of a defect.

Respect the established phase boundaries. In particular, do not move Phase 07 Copilot features or Phase 08 predictive ML work into Phase 06 unless the user explicitly changes the roadmap.

---

## 2. Senior Engineering Execution Framework

Apply these principles adaptively to every engineering task.

### 2.1 Evidence Over Assumptions

- Inspect source code, configuration, tests, logs, and runtime behavior before deciding what is wrong.
- Distinguish observed facts, user-provided requirements, assumptions, and unverified claims.
- Do not trust implementation summaries or agent-generated completion reports without checking the relevant evidence.
- When a requirement is ambiguous, inspect the existing product behavior and authoritative documentation before choosing an implementation.
- Do not invent APIs, scripts, environment variables, test results, or architectural capabilities.

### 2.2 Plan Before Code

For non-trivial work, provide a concise plan before editing. The plan should identify:

- The relevant existing architecture.
- The files or components likely to change.
- The intended behavior and scope boundaries.
- Risks and dependencies.
- The tests and verification gates.

Do not expose private chain-of-thought. Provide decisions, evidence, and concise rationale instead.

### 2.3 Ownership Without Recklessness

- Own the requested outcome, but remain within the user's authorization and the approved work-package scope.
- Prefer the smallest safe change that solves the demonstrated problem.
- Preserve established architecture and conventions.
- Avoid sweeping refactors, unrelated redesigns, dependency additions, and speculative improvements.
- Stop and report a blocker when the correct behavior requires an unresolved product or architecture decision.

### 2.4 Incremental and Verifiable Progress

- Implement in small, coherent steps.
- Verify each meaningful change with focused tests or checks.
- Run broader regression checks when shared behavior, central state, security, or data contracts are affected.
- Do not claim a requirement is complete unless its acceptance criteria have been verified.
- Report partial completion and unresolved limitations honestly.

---

## 3. Skills Selection and Execution Protocol

Skills provide task methodology, specialized knowledge, and reusable workflows. They are not a requirement to load every installed skill.

For each non-trivial task:

1. Inspect the skills actually available to the current agent and environment.
2. Prefer relevant skills from the user's curated core Antigravity skills collection when those skills are accessible.
3. Select only the skills that materially improve the current task. Do not force a fixed number.
4. Read the complete `SKILL.md` for every selected skill before applying it.
5. Follow the selected skill's instructions where they are relevant and consistent with this file and the user's task.
6. Do not load unrelated skills or claim a skill was used unless its instructions were actually consulted and applied.

Do not assume that all 77 curated skills are available in every runtime. Verify actual discovery and accessibility. If the skill collection cannot be discovered, report that limitation and continue with an appropriate existing workflow when safe.

Potentially relevant skill areas include frontend design, React modernization, FastAPI development, data quality, RAG engineering, vector databases, security auditing, testing and QA, systematic debugging, architecture, and Git workflows. These are examples for selection, not an exhaustive or mandatory list.

---

## 4. Plugins and MCP Integration Protocol

Plugins and MCP servers provide capabilities and tool access. Their presence does not make them mandatory for every task.

### 4.1 Discover capabilities

For non-trivial tasks, evaluate the available resources in three distinct categories:

1. **Skills:** Which relevant instructions and workflows should guide the work?
2. **Plugins:** Which installed integrations expose useful specialized actions or services?
3. **MCP servers:** Which connected servers expose tools needed for inspection, implementation, testing, or verification?

Inspect actual capabilities and tool descriptions. Do not infer functionality from a plugin or server name alone. An installed plugin does not necessarily expose an MCP server, and an available MCP server does not imply every plugin feature is accessible.

### 4.2 Select the smallest effective combination

- Choose tools based on the task's concrete requirements.
- Prefer direct, reliable tools over redundant integrations.
- Avoid using multiple tools for the same operation unless there is a clear verification benefit.
- Do not invoke a plugin or MCP tool merely because it is installed.
- Use integrations during execution when they materially contribute; do not just list them in a plan.

Examples of conditional selection:

- **Chrome DevTools:** Use when browser rendering, interaction, console errors, network requests, responsive behavior, or browser runtime inspection materially needs verification. Do not invoke it automatically for every frontend task.
- **Google Developer Knowledge:** Consider when authoritative Google product or API documentation is needed.
- **Gemini API:** Use when the task actually involves the project's Gemini integration or Gemini API behavior.
- **Data Agent Kit:** Consider when its verified capabilities match a data analysis or data-agent task.
- **Modern Web Guidance:** Consider for relevant frontend and web-platform guidance.
- **Superpowers:** Consider its available workflows when they genuinely fit the task. Inspect the actual instructions and capabilities first.

These examples are conditional. They do not require the agent to use any named plugin on every task.

### 4.3 Permissions and configuration safety

Without explicit user approval, never:

- Install, uninstall, enable, disable, authorize, connect, or disconnect a plugin or MCP server.
- Change plugin permissions, server configuration, or account connections.
- Modify global agent configuration or integration settings.

Do not expose secrets, API keys, tokens, credentials, private dataset contents, or user information to an external integration unless the task requires it and the action is authorized.

Preserve existing plugin, MCP, and project configuration during ordinary implementation work.

### 4.4 Verify and report

Before relying on an integration, verify that it is available and that the required capability exists. If unavailable, report the limitation and use a safe existing alternative where possible.

For non-trivial work, briefly report the skills, plugins, and MCP tools actually used and what they contributed. Mention unavailable capabilities only when they affected the task. Never claim use based solely on discovery or availability.

---

## 5. Repository Inspection and Worktree Preservation

Before editing any code:

1. Confirm the repository root.
2. Confirm the active Git branch.
3. Run `git status --short` and inspect relevant diffs.
4. Identify pre-existing modified, deleted, and untracked files.
5. Inspect the relevant source, tests, configuration, and documentation.
6. Record enough baseline information to verify that existing work remains intact.

Treat all pre-existing modifications and untracked files as intentional user work unless the user explicitly says otherwise.

Never use the following operations unless the user explicitly authorizes the specific action:

- `git reset` (any mode).
- `git clean`.
- `git checkout --` or `git restore` to discard changes.
- `git stash` or stash removal.
- Reverting or deleting existing user changes.
- Staging, committing, or pushing changes.
- Switching branches when it risks losing or disrupting work.

**Never commit or push unless the user explicitly authorizes it.** Do not stage files unless explicitly requested.

Do not overwrite a file simply because it is unfamiliar or appears incomplete. Inspect its history, current contents, and purpose first.

At completion, compare the final worktree against the initial state and explain all changes introduced by the task. Preserve unrelated changes.

---

## 6. Architecture, Scope, and Dependency Control

- Follow the repository's existing architecture and coding conventions.
- Trace data flow across frontend, backend, persistence, and AI services before changing shared contracts.
- Keep tenant isolation, authentication, authorization, and dataset ownership boundaries intact.
- Avoid introducing duplicate state, parallel service layers, or competing abstractions when an existing mechanism can be extended safely.
- Do not change API contracts or database schemas without demonstrating the need and checking all affected callers and tests.
- Do not add dependencies unless the existing stack cannot reasonably support the requirement. Explain and justify any proposed dependency.
- Keep each work package limited to its approved backlog item and acceptance criteria.
- Do not implement adjacent backlog items merely because they share components or state.
- Do not change UI identity or redesign established screens unless explicitly requested.

### DataLens visual identity

When a task changes the UI, preserve the established DataLens visual language unless the user requests a redesign. Known design references include dark graphite surfaces, acid lime (`#d4f237`), warm terracotta (`#e06d53`), Inter, and JetBrains Mono. Inspect the actual design tokens and existing components before applying colors or styles; do not assume the examples above override the codebase.

---

## 7. Data, Secrets, and Environment Safety

- Never print, expose, copy into reports, or commit secret values from `.env`, credentials, tokens, or private configuration.
- Preserve `.env`, `.env.*`, credentials, local data, uploaded datasets, and user-owned files.
- Do not use production systems or production data for tests unless explicitly authorized.
- Do not run destructive migrations, truncation, bulk deletion, or reset operations without explicit approval.
- Keep test data isolated from development and production data.

Known DataLens safeguards:

- `datalens_dev` is not a disposable test database. Never destructively modify it during tests.
- Use the dedicated `datalens_test` database for PostgreSQL integration tests when the existing test configuration supports it.
- Do not modify the intentionally deferred admin bootstrap account `mohamedalaa.eng@gmail.com` as part of unrelated work.
- Do not change authentication, JWT, password hashing, RBAC, or tenant-isolation behavior unless the task explicitly requires it.

Verify the actual database target and environment configuration before running integration tests. If isolation cannot be confirmed, do not run destructive or state-changing tests.

---

## 8. Testing and Quality Gates

Choose tests based on the scope and risk of the change. Do not run an expensive full suite mechanically when a focused test is sufficient, but do run broader regression checks when shared behavior or critical contracts are affected.

Typical frontend checks, after verifying the actual scripts in `frontend/package.json`:

- Relevant unit and component tests.
- Relevant Playwright or browser end-to-end tests.
- Frontend lint.
- Production build.

Typical backend checks, after verifying the project test configuration:

- Relevant pytest modules.
- API and integration tests for changed contracts.
- Full backend suite when shared services, authentication, authorization, data isolation, or central filtering behavior are affected.

For every verification run:

- Use the real project commands.
- Report exact commands and actual pass, fail, and skip counts.
- Distinguish newly introduced warnings from pre-existing warnings.
- Never weaken, delete, or skip tests merely to get a green result.
- Never claim a test ran if it was only inspected or planned.

Before completion, run `git diff --check` when code or text files have changed. Run the production build when frontend production code or build configuration changes.

A successful unit test suite does not replace browser verification when the requirement concerns actual browser interactions, layout, rendering, or responsive behavior.

---

## 9. Browser and Visual Verification

Use browser automation or Chrome DevTools only when actual browser behavior materially matters to the task.

When browser verification is needed:

- Use the existing browser test setup where possible.
- Verify real user interactions rather than relying only on helper functions or mocked component state.
- Check console and network errors when relevant.
- Cover the affected desktop and mobile viewport sizes when responsive behavior is in scope.
- Preserve existing browser test configuration and test data.
- Do not claim visual verification from a production build alone.

Do not add screenshots, visual regression infrastructure, or new browser dependencies unless they are useful and within scope.

---

## 10. Documentation and Completion Reports

Update documentation only when the change affects documented behavior, contracts, setup, operations, or roadmap status. Do not create duplicate reports or update unrelated historical documents.

For a non-trivial work package, provide a concise completion report containing:

1. What was implemented.
2. Which requirements and acceptance criteria were addressed.
3. The relevant architectural decisions.
4. Files created or modified.
5. Skills, plugins, and MCP tools actually used.
6. Tests and quality checks actually executed, with results.
7. Known limitations, unresolved issues, and deferred scope.
8. Final Git branch and worktree status.
9. Confirmation that unrelated user changes and protected data were preserved.
10. Whether the work is complete, partially complete, or blocked.

Do not declare a work package formally closed unless its acceptance criteria have been verified and the user or project's established process accepts closure.

---

## 11. End-of-Task Cleanup

Perform cleanup only when it is relevant to the task or explicitly requested.

- Remove only files that were created by the current task and are confirmed to be unnecessary.
- Do not remove unfamiliar, pre-existing, untracked, generated, data, configuration, deployment, documentation, or test files without clear evidence and authorization.
- Do not delete files merely because they appear unused based on a text search.
- Preserve lockfiles, environment files, local databases, uploaded datasets, test fixtures, and deployment assets.
- If cleanup changes code or configuration, rerun the relevant tests, lint, build, and `git diff --check`.
- When uncertain, preserve the file and report the uncertainty instead of deleting it.

---

## 12. Stop Conditions

Stop and report a blocker rather than making an unsupported assumption when:

- The required behavior is not defined by the task, code, or authoritative roadmap.
- The implementation would weaken security, authorization, tenant isolation, or data integrity.
- The correct solution requires a broad architectural decision outside the approved scope.
- A required integration or environment is unavailable and no safe alternative exists.
- Test isolation cannot be established for a potentially destructive operation.
- The change risks overwriting or losing pre-existing user work.

When blocked, explain the evidence, the impact, and the smallest decision or authorization needed to proceed.

---

## 13. Core Operating Principle

Inspect first. Select only relevant skills, plugins, and MCP tools. Plan before non-trivial changes. Preserve user work and protected data. Implement incrementally. Verify with evidence. Report limitations honestly. Never commit or push without explicit authorization.
