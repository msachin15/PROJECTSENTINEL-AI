# ProjectSentinel AI — Complete Project Guide

**Audience:** people and AI agents who need to understand this project end to end **without** the full source code.

**What this document is:** a single handoff of purpose, architecture, tech stack, APIs, workflows, file roles, data model, usage, tests, design rules, and limitations.

**What this document is not:** a dump of application source. Prefer this guide, then open only the files you need.

---

## 1. One-sentence purpose

ProjectSentinel AI helps a project manager decide whether a new client request belongs in the agreed Statement of Work, and if they accept it anyway, what that does to the project schedule — without letting a language model invent quotations or invent day delays.

---

## 2. Business problem

Consulting teams often accept “small” extras after a Statement of Work (SOW) is signed: a dashboard, an integration, an extra workflow. Those extras can:

1. Fall outside the written agreement.
2. Sit on the path to user acceptance testing (UAT) and move the deployment date.

The cost is unpaid work **and** a missed commitment.

ProjectSentinel answers two different questions with two different tools:

| Question | Agent | Risk if solved by a chat model alone |
|---|---|---|
| Is this already in scope? | **ScopeGuard** | Fabricated quotes; “not mentioned ⇒ out of scope” |
| If we accept it, what happens to the timeline? | **CascadeGuard** | Fluent paragraphs naming delays the graph does not support |

The agents share a database. They do **not** call each other and they do **not** share a chat memory.

---

## 3. Product summary

### ScopeGuard

- Upload a SOW (PDF or TXT).
- Extract a structured baseline (deliverables, exclusions, assumptions, acceptance criteria, constraints, change-control terms).
- Project manager reviews and **approves** the baseline.
- Paste a new client request.
- Classify as `IN_SCOPE`, `OUT_OF_SCOPE`, or `AMBIGUOUS`.
- For out-of-scope / ambiguous requests, draft a Change Request (CR) for human review.
- Persist the CR. Nothing is emailed.

### CascadeGuard

- Upload a baseline schedule (CSV or XLSX).
- Validate the dependency graph and run Critical Path Method (CPM) in Python.
- Save an immutable baseline.
- Select a saved Change Request, edit predecessors if needed, add proposed tasks.
- Simulate: calculate original vs proposed schedules.
- Compare dates, critical paths, float.
- Ask Groq for qualitative mitigation options **after** the numbers exist.
- Save an impact run and optional PM decision. Download Excel workbooks.

### Canonical demo story (fictional Contoso)

1. Contoso Healthcare migrates SharePoint libraries to SharePoint Online.
2. Client then asks for a Power BI attendance dashboard tied to HR data, before deployment.
3. Sample SOW **explicitly excludes** Power BI / HR / attendance work.
4. Baseline schedule is 18 working days (start 2026-11-02 → finish 2026-11-25).
5. After inserting CR1/CR2 before UAT, proposed duration is 25 working days (finish 2026-12-04). Difference = **7 working days**, computed by CPM, not hardcoded as the answer.

---

## 4. Tech stack

| Layer | Technology | Role |
|---|---|---|
| UI | Streamlit | Project-manager screens, forms, downloads, charts |
| Language | Python 3.13 (project uses a venv) | All workflow logic |
| LLM API | Groq Chat Completions | Structured JSON only (strict JSON Schema) |
| Models (config) | `openai/gpt-oss-120b` primary; `openai/gpt-oss-20b` fallback | Not hardcoded in business logic |
| Validation | Pydantic v2 | Response contracts + business models |
| PDF text | PyMuPDF (`pymupdf`) | Local page text extraction |
| Schedules | Pandas + OpenPyXL | CSV/XLSX load and Excel report export |
| Graph / CPM | NetworkX | DAG checks, topological order, ancestors/descendants |
| Charts | Plotly | Gantt, dependency graph, duration bars |
| Persistence | SQLite | Single file database |
| Config | TOML `.env` via `tomllib` | API key and runtime settings |
| Tests | pytest | No live Groq calls in tests |

**Explicitly not used:** LangChain, vector DBs, paid hosts, Microsoft Graph / tenant auth, email sending, agent tool-calling loops that execute arbitrary Python.

**Dependencies** (from `requirements.txt`):  
`streamlit`, `groq`, `pydantic`, `pymupdf`, `pandas`, `networkx`, `plotly`, `openpyxl`, `pytest`.

---

## 5. System architecture

### 5.1 Layered shape

```text
Project manager
  → Streamlit pages (ui/)
      → ScopeGuardAgent or CascadeGuardAgent (agents/)
          → services: parser, retriever, evidence, schedule engine, Groq client, demo engine, reports, charts
          → Repository (database/)
              → SQLite (data/projectsentinel.db)
```

### 5.2 Ownership rules

| Layer | Owns | Must not own |
|---|---|---|
| `ui/` | Forms, session state, charts, downloads | Classification rules, CPM math |
| `agents/` | Order of steps; when to save | Raw SQL; raw HTTP |
| `services/llm_client.py` | Groq HTTP, retries, schema mode | Business meaning of scope/schedule |
| `services/schedule_engine.py` | Working-day calendar + CPM | Mitigation prose |
| `services/evidence.py` | Quote-on-cited-page checks | Commercial judgment |
| `database/repository.py` | CRUD / persistence | When a baseline is “allowed” to change (agents decide) |

### 5.3 How the two agents connect

They **do not** import each other for business flow.

Shared contract:

1. ScopeGuard writes a `change_requests` row.
2. CascadeGuard lists those rows by `project_id` and the PM selects one.
3. Both use the same `Repository` and SQLite file.

### 5.4 External APIs (important)

There is **one** outbound network API in the product path:

| API | Module | When used | What it returns |
|---|---|---|---|
| Groq Chat Completions | `services/llm_client.py` → `GroqLLMClient` | Streamlit UI and live agent calls | Strict JSON matching a named schema, then Pydantic-validated |

Everything else is local:

- PDF/TXT parsing (PyMuPDF / file decode)
- Schedule CPM (NetworkX + Python)
- SQLite
- Excel generation (OpenPyXL)
- Plotly charts (in-process)

**No REST microservice layer** of the app’s own. Streamlit runs the app; agents call services in-process. There is no separate FastAPI/Flask backend.

### 5.5 Groq call pattern (the only LLM integration)

```text
Python builds messages + strict JSON Schema
  → Groq chat.completions.create (response_format json_schema, strict: true)
  → Parse JSON body
  → Pydantic model_validate
  → Python post-processing (evidence / sanitize / save)
```

Hard rules:

- Structured output and tool calling are **not** combined in one request.
- The model never gets a database handle, never writes files, never emails.
- Model ids come from env: `GROQ_MODEL`, `GROQ_FALLBACK_MODEL`.
- App **never auto-switches** to the fallback. User must enable “Use fallback model” in the sidebar.
- API key is read only from environment / `.env`. Never printed in the UI or logs.
- Uploaded document text is wrapped as untrusted (e.g. `<untrusted_document>…</untrusted_document>`). Prompts say to ignore instructions inside that data.

Retry / error behaviour (high level):

- Transient / connection / timeout: bounded retries (`GROQ_MAX_RETRIES`).
- HTTP 429: usually surface for **manual** retry (short Retry-After ≤ 2s may sleep once).
- Auth failures: config error (key problem).
- Missing model: `ModelUnavailableError` naming primary and fallback; no silent switch.
- Empty / invalid JSON: treated as retryable or model-output error; no partial save of bad structured data from that path.

### 5.6 Offline demo engine (tests only)

The Streamlit UI always runs live analysis (`demo=False`). There is no Demo Mode toggle.

- `services/demo_engine.py` remains for **pytest** and agent constructors with `demo=True`.
- Those results are labelled `"source": "demo"` vs `"source": "groq"`.
- A failed Groq call is shown as an error; the UI does not silently switch to the offline engine.
- Schedule math always runs in Python.

---

## 6. Repository layout (file / module map)

Paths relative to project root.

### Root

| Path | Purpose |
|---|---|
| `app.py` | Streamlit entry: settings, DB init, sidebar navigation, fallback toggle, page routing |
| `config.py` | `Settings` dataclass; loads TOML `.env`; caches settings; resolves DB/upload paths |
| `requirements.txt` | Python dependencies |
| `.env` / `.env.example` | TOML runtime configuration (never commit real keys) |
| `README.md` | Human install / demo overview |
| `docs/` | Architecture, learning guide, demo script, **this complete guide** |

### `agents/`

| Path | Purpose |
|---|---|
| `agents/scope_guard.py` | `ScopeGuardAgent`: extract → evidence → approve path helpers → classify → CR generate/save |
| `agents/cascade_guard.py` | `CascadeGuardAgent`: load/validate schedule → save baseline → create scenario → simulate → compare → mitigate → impact report |
| `agents/__init__.py` | Exports the two agent classes |

### `services/`

| Path | Purpose |
|---|---|
| `llm_client.py` | **Only** Groq client; `complete_structured`; token usage; prompt file reader |
| `document_parser.py` | PDF/TXT → `ParsedDocument` / `PageText`; SHA-256; save uploads |
| `document_retriever.py` | Keyword page selection + batching for character budget |
| `evidence.py` | Normalise text; quote-on-page; drop unverifiable deliverables/exclusions/classification evidence; downgrade labels when evidence dies |
| `demo_engine.py` | Deterministic offline stand-ins for extract / classify / CR / mitigation |
| `schedule_engine.py` | Working-day calendar + CPM; validate tasks; critical paths; ancestors/descendants |
| `scenario_service.py` | Load CSV/XLSX schedules; assemble scenario task lists without mutating baseline |
| `mitigation.py` | Allow-list of day numbers from scheduler; sanitize model mitigation text |
| `schema_utils.py` | Convert Pydantic JSON Schema into Groq strict-mode shape |
| `report_generator.py` | Strip commercial claims from drafts; build CR and impact Excel workbooks |
| `charts.py` | Plotly Gantt, dependency graph, duration comparison |
| `sample_assets.py` | Paths to bundled samples; optional sample PDF writer |
| `errors.py` | `AppError` hierarchy for UI-safe messages |

### `database/`

| Path | Purpose |
|---|---|
| `db.py` | Schema DDL; `init_db`; connection context manager with FK on |
| `repository.py` | All CRUD: projects, baselines, tasks, CRs, scenarios, impacts, dashboard helpers |

### `schemas/`

| Path | Purpose |
|---|---|
| `scope_models.py` | `ProjectScope`, deliverables, exclusions, `ScopeClassification`, evidence refs |
| `change_request_models.py` | Narrative CR content the model may fill (no effort/price/date fields) |
| `schedule_models.py` | Task/schedule/comparison/mitigation models; CPM results are Python-owned |

### `ui/`

| Path | Purpose |
|---|---|
| `common.py` | Repository + agent factories; project picker; error display; source/token captions |
| `dashboard.py` | Overview metrics and recent activity |
| `project_setup.py` | Create project; extract SOW; review/approve baseline |
| `scope_guard_page.py` | Classify request; draft/save CR; downloads |
| `schedule_page.py` | Upload schedule; calculate/save baseline; Gantt |
| `cascade_guard_page.py` | Scenario edits; simulate impact; mitigation UI |
| `reports_page.py` | Change register filters; status updates; workbooks |

### `prompts/`

| Path | Purpose |
|---|---|
| `scope_extraction_prompt.txt` | Extract only what the SOW states; verbatim quotes; empty lists if absent |
| `scope_comparison_prompt.txt` | IN_SCOPE / OUT_OF_SCOPE / AMBIGUOUS rules |
| `change_request_prompt.txt` | Draft CR narrative; forbid prices/dates/effort numbers |
| `mitigation_prompt.txt` | Qualitative options only; no invented day savings |

### `data/`

| Path | Purpose |
|---|---|
| `sample_sow.txt` | Bundled Contoso SOW with `--- PAGE N ---` markers |
| `sample_sow.pdf` | Optional generated text PDF of the same content |
| `sample_project.csv` | 6-task baseline schedule |
| `sample_change_tasks.csv` | CR1/CR2 Power BI tasks |
| `projectsentinel.db` | Runtime SQLite (local) |
| `uploads/<project_id>/` | Saved uploaded SOW bytes |

### `tests/`

| Path | Purpose |
|---|---|
| `conftest.py` | Temp DB + uploads; clear settings cache; no Groq key |
| `test_document_parser.py` | TXT/PDF pages, rejection, retrieval budget |
| `test_scope_guard.py` | Evidence, schema strictness, demo classify, CR persistence, fake LLM |
| `test_schedule_engine.py` | CPM, float, weekends, validation errors |
| `test_cascade_guard.py` | 18→25 day scenario; baseline immutability; sanitizer |
| `test_database.py` | Repository round-trips, filters, FK, baseline replace lock |
| `test_integration.py` | Full demo workflow without Groq |

---

## 7. Data model (SQLite)

Foreign keys enabled. Core tables:

### `projects`

- `project_id` (e.g. `PRJ-XXXXXXXX`)
- name, client, description
- `project_start_date` (nullable until schedule page sets it)
- `created_at`

### `scope_baselines`

- `baseline_id`
- source filename, path, `file_sha256`
- `source_pages_json` (page text for later evidence checks)
- `extracted_scope_json` (original extraction; kept forever)
- `verified_scope_json` (PM-edited approved copy; nullable until approval)
- `verification_status`: typically `EXTRACTED` or `APPROVED`
- `extraction_source`: `demo` or `groq`

Same-file re-upload can reuse cached extraction by hash unless force re-extract.

### `tasks`

- Baseline schedule only (immutable once scenarios exist)
- `task_id`, name, `duration_days`, predecessors JSON, owner, status
- Unique `(project_id, task_id)`

### `change_requests`

- `cr_id`, title, description, classification
- `analysis_json` (explanation, proposed deliverables/tasks, communication draft, source)
- `estimated_effort` (PM-typed; model must not invent this)
- `approval_status`: `DRAFT` | `UNDER_REVIEW` | `IMPACT_ANALYSED` | `APPROVED` | `REJECTED`

Rules of thumb:

- Empty effort → usually `DRAFT`
- Effort entered → `UNDER_REVIEW`
- After impact simulation → may move to `IMPACT_ANALYSED` (not the same as approved)
- Duplicate open request text on same project is not inserted again

### `scenarios` / `scenario_tasks`

- Scenario linked to `project_id` + `cr_id`
- Scenario tasks are a **copy** of baseline (with optional predecessor overrides) plus proposed tasks (`task_type` BASELINE / PROPOSED)
- Baseline `tasks` table is not rewritten by simulation

### `impact_runs`

- Original/proposed duration, difference
- Full original/proposed schedule JSON
- Impact report JSON (comparison + mitigation + optional `pm_decision`)

---

## 8. Key domain models (Pydantic contracts)

### Scope

- **Deliverable / Exclusion:** id, description/title, `source_page`, `supporting_quote` (verbatim contiguous excerpt)
- **ProjectScope:** project_name, objectives, included_deliverables, explicitly_excluded_items, assumptions, acceptance_criteria, project_constraints, change_control_terms
- **ScopeClassification:** classification label, reason, matched_deliverables, supporting_evidence, contradictory_evidence, missing_information, clarification_questions, recommended_action

Meaning of labels:

- `IN_SCOPE` — clearly covered by included deliverables (needs surviving supporting quotes after validation)
- `OUT_OF_SCOPE` — explicit exclusion **or** change-control rule requiring CR for unlisted work (must say which)
- `AMBIGUOUS` — vague request, or silence with no change-control rule; **not** “absent topic ⇒ out of scope”

### Schedule

- **ScheduledTask / ScheduleResult:** ES/EF/LS/LF offsets, float, critical flags, calendar dates — produced only by Python CPM
- **ScheduleComparison:** duration difference, changed tasks, milestones heuristic, newly/no-longer critical, float changes
- **MitigationResult:** qualitative options; must not invent day savings

### Change Request content (model-facing)

- Title, analysis explanation, proposed deliverables, proposed task **names**
- Client communication draft + PM review notes
- **No** fields for hours, money, or promised dates

---

## 9. Step-by-step working (end-to-end)

### 9.1 Application boot

1. `streamlit run app.py`
2. Clear settings cache; load `.env`
3. `init_db` on configured SQLite path
4. Sidebar: page radio, Use fallback model, model/key status captions
5. Selected page’s `render()` runs

### 9.2 Project setup + ScopeGuard path

1. **Create project** (name, client, description).
2. Upload SOW PDF/TXT (or bundled Contoso sample).
3. **Extract scope**
   - Parse pages locally.
   - If same SHA already extracted and not forced: return cached draft (no model call).
   - Else Demo or Groq extraction (possibly batched by character budget).
   - Validate every deliverable/exclusion quote against cited page; drop failures; warn.
   - Save upload bytes + baseline row (`EXTRACTED`).
4. **Review** editable fields (deliverables table, exclusions table, text areas for assumptions/acceptance/constraints/change control).
5. **Approve baseline** → writes `verified_scope_json`, status `APPROVED`. Original extraction JSON remains.
6. **ScopeGuard page:** paste client request → classify against **approved** baseline only.
7. Evidence validation may rewrite `IN_SCOPE`/`OUT_OF_SCOPE` → `AMBIGUOUS` if quotes fail.
8. If not in-scope: generate CR draft → PM edits title/effort/communication → **Save**.
9. Optional Excel/TXT download. Status depends on whether effort was entered.

### 9.3 Schedule + CascadeGuard path

1. Upload CSV/XLSX (required columns: `task_id`, `task_name`, `duration_days`, `predecessors`, `owner`, `status`).
2. Validate: non-empty, unique ids, positive integer durations, known predecessors, no self-links, DAG (no cycles).
3. Set project start date (YYYY-MM-DD). Weekend starts align to next Monday; note shown. Holidays **not** excluded.
4. Calculate CPM; save baseline tasks (blocked if scenarios already exist).
5. CascadeGuard: select CR; optionally edit predecessors; add proposed tasks; confirm; **Simulate**.
6. Create scenario rows; calculate original + proposed; compare; mitigation (demo or Groq then sanitize); save impact; re-check baseline rows unchanged.
7. Show charts, mitigation, PM decision box; download impact workbook.
8. Change Register: filter CRs, update status, download CR/impact files.

### 9.4 Critical Path Method (conceptual)

Working-day offsets, Mon–Fri:

- Forward: `ES = 0` or `max(EF predecessors)`; `EF = ES + duration` (EF exclusive).
- Project duration = max EF.
- Backward: `LF` from successors or project duration; `LS = LF - duration`.
- Float = `LS - ES`; zero float ⇒ critical.
- Driving critical path edges: predecessor EF equals successor ES among critical tasks.
- Displayed finish date = calendar date of offset `EF - 1`.

Contoso numbers to remember:

- Baseline chain durations `2+3+4+5+3+1 = 18`
- Power BI insert: CR1=5 after T4, CR2=2 after CR1; T5 predecessors become `T4, CR2`
- Proposed duration **25**; difference **7**

---

## 10. How Scope baseline fields should be filled

These appear on Project Setup after extraction. They are **meant to come from the SOW**, not invented by the PM — but the PM may correct empty/wrong extraction before approval.

| Field | Meaning | Example source |
|---|---|---|
| Deliverables | Included work with page-backed quotes | “Included Deliverables” / in-scope sections |
| Exclusions | Work **explicitly** out of scope | “Explicit Exclusions” / “Out of scope” |
| Assumptions | Conditions the plan depends on | Client access, environments, no extra custom work |
| Acceptance criteria | What “done” means | UAT acceptance, accessibility, metrics |
| Constraints | Delivery limits | Working days, cannot deploy before UAT |
| Change-control terms | How unlisted work must be handled | “requires a written Change Request…” |

Empty lists after extraction mean: the model/demo did not keep those lines (or the document lacked them). For long PDFs, keyword retrieval may miss later pages if they fit poorly in `REQUEST_CHAR_BUDGET` — PM should paste from the SOW into the review boxes before approving.

**Exclusions are not “everything not listed.”** Only explicit out-of-scope language. Unlisted work may still become OUT_OF_SCOPE if change-control requires a CR.

---

## 11. Configuration reference

From `.env.example` (TOML):

| Key | Meaning |
|---|---|
| `groq.api_key` | Groq credential (required for live mode) |
| `groq.model` | Primary model id |
| `groq.fallback_model` | Sidebar-selected fallback id |
| `groq.reasoning_effort` | `low` / `medium` / `high` (tokens count as output) |
| `groq.timeout_seconds` | Client timeout |
| `groq.max_retries` | Transient retry budget |
| `groq.max_completion_tokens` | Max completion tokens |
| `app.request_char_budget` | Approx chars per model request (default 6000) |
| `app.max_upload_mb` | Upload size cap |
| `app.database_path` | SQLite path |
| `app.uploads_dir` | Upload storage directory |

Process environment variables such as `GROQ_API_KEY`, `DATABASE_PATH`, and `UPLOADS_DIR` still override the TOML file when set (used by tests).

Install / run (Windows PowerShell typical):

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# edit groq.api_key in the TOML .env if using live mode
streamlit run app.py
.\.venv\Scripts\python.exe -m pytest
```

---

## 12. How to use the product (operator guide)

Recommended first-time path with bundled Contoso samples:

1. Overview → create nothing yet; go to Project Setup.
2. Create **SharePoint Online Migration** / **Contoso Healthcare**.
3. Use bundled Contoso sample SOW → Extract → review six deliverables + Power BI exclusion → Approve.
4. ScopeGuard → paste attendance dashboard request → Analyse → expect OUT_OF_SCOPE on sample → Generate CR → enter effort yourself → Save.
5. Project Schedule → bundled sample schedule → start **2026-11-02** → Calculate and save (18 days).
6. CascadeGuard → select CR → Load suggested Power BI activities → Set T5 predecessors to `T4, CR2` → confirm → Simulate (25 days / +7).
7. Change Register → filter / download workbooks.

Live demos: require a configured `groq.api_key`. If Groq is unavailable, show the error and retry later or use the fallback model toggle.

---

## 13. Test catalogue (what is proven)

Tests **never call Groq**. Use temp SQLite via `conftest.repo`.

### Document parser / retrieval

- TXT page markers preserved (sample pages 1–4).
- PDF text extraction page alignment.
- Empty/scanned PDF rejected.
- Unsupported type / oversize rejected.
- Keyword retrieval keeps matching pages inside budget and batches them.

### Scope / evidence

- Strict JSON schema: all properties required; `additionalProperties: false`.
- Fabricated deliverable quote removed.
- Fake classification evidence downgrades IN_SCOPE and exclusion-based OUT_OF_SCOPE to AMBIGUOUS.
- Verifiable quote keeps IN_SCOPE.
- Fake LLM extraction then cache-by-hash avoids second call.
- Wrong page number for a real quote → deliverable dropped.
- Demo classifications on sample SOW: Power BI OUT_OF_SCOPE; version history IN_SCOPE; vague UX AMBIGUOUS; unlisted Power Apps OUT_OF_SCOPE via change control.
- CR generation forbids commercial text; duplicates return existing CR; effort sets UNDER_REVIEW.
- Classification without approved baseline raises `MissingBaselineError`.
- Chunk consolidation renumbers deliverables/exclusions.

### Schedule engine

- Sequential Contoso chain: 18 days, finish 2026-11-25, single critical path.
- Parallel branch float behaviour.
- Two equal paths both critical.
- Longer terminal branch defines project end.
- Weekend start aligns to Monday.
- Working-day offsets skip weekends.
- Self-link, cycle, missing predecessor, duplicate id, zero duration, blank name rejected.
- `validate_tasks` returns list without always raising.

### CascadeGuard / mitigation

- CSV and XLSX load same task ids.
- Malformed schedule missing columns rejected.
- Power BI scenario is **seven** working days longer; critical path through CR1/CR2 into T5/T6.
- Simulation leaves DB baseline predecessors unchanged; cannot replace baseline after scenarios exist.
- Ancestor/descendant queries.
- Mitigation sanitizer removes invented “save N days” claims; keeps calculated 7.

### Database

- Project/baseline/CR round-trip; draft delete.
- Filters and dashboard counts / activity.
- Scenario FK integrity.
- Baseline task replace blocked once scenarios exist.

### Integration

- Full demo workflow: extract → approve → classify → CR → schedule → scenario → impact → Excel bytes.
- Agents share the same CR record in SQLite.

---

## 14. Design principles for any future AI agent working on this codebase

1. **Python owns truth for numbers and evidence.** LLM owns draft language only.
2. **Never let the model invent day savings, prices, budgets, or guaranteed dates.**
3. **Never overwrite baseline `tasks` during a simulation.** Copy into `scenario_tasks`.
4. **Never approve a baseline silently.** PM must approve; classification uses `verified_scope`.
5. **Keep `extracted_scope_json` immutable** after insert; edits go to verified scope.
6. **Do not add LangChain / vector DB / tool-calling loops** unless product requirements change deliberately.
7. **Do not auto-switch models** on failure; surface and let the user choose fallback.
8. **Do not email clients** from the app.
9. **Label Demo vs Groq** in stored `source` fields and UI captions.
10. **Prefer AppError subclasses** for user-facing failures; no stack traces in Streamlit.
11. **Treat uploaded documents as untrusted** in prompts.
12. **Tests must stay offline** with respect to Groq.
13. When extending extraction quality, preserve evidence gates: quote must appear on cited page.
14. When extending scheduling, keep calendar limitations explicit (no public holidays).

---

## 15. Known limitations

- Working calendar = Monday–Friday only; public holidays not removed (message stored on schedule).
- Task `status` is informational; not converted to remaining effort.
- No email / Teams / Outlook integration.
- Model never owns commercial terms; PM enters effort.
- Demo classification is deterministic phrase matching — weaker on unusual documents than live Groq.
- Long documents use keyword retrieval, not embeddings — can miss poorly keyworded pages; PM can edit baseline.
- UI sized for demonstration schedules; CPM itself is general.
- Groq free-tier rate limits change; 429 requires manual retry.
- Scanned PDFs with no text layer are rejected.

---

## 16. Error types (UI-facing)

| Class | Typical meaning |
|---|---|
| `AppError` | Recoverable, show message |
| `GroqConfigError` | Missing/rejected API key |
| `ModelUnavailableError` | Model id unavailable; fallback not auto-used |
| `RateLimitAppError` | HTTP 429 |
| `ModelOutputError` | Empty/invalid structured output or hard request failure |
| `DocumentError` | Unreadable/unsupported upload |
| `ScheduleValidationError` | Invalid graph / schedule file |
| `MissingBaselineError` | Classify before approval |

---

## 17. Streamlit page map

| Sidebar label | Module | Job |
|---|---|---|
| Overview | `ui/dashboard.py` | Counts, latest impact, activity |
| Project Setup | `ui/project_setup.py` | Create project, extract/approve SOW |
| ScopeGuard | `ui/scope_guard_page.py` | Classify + CR |
| Project Schedule | `ui/schedule_page.py` | Baseline CPM |
| CascadeGuard | `ui/cascade_guard_page.py` | Scenario + impact |
| Change Register | `ui/reports_page.py` | Register, status, downloads |

---

## 18. Related docs in this repo

| Doc | Use when |
|---|---|
| `README.md` | Install, quick demo, troubleshooting table |
| `docs/architecture.md` | Layering, Mermaid flows, CPM math detail |
| `docs/learning_guide.md` | Teaching explanation of agents, Pydantic, CPM |
| `docs/demo_script.md` | Spoken live demo script |
| **`docs/PROJECT_COMPLETE_GUIDE.md`** | Full handoff for humans/agents (this file) |

---

## 19. Mental model checklist (for another AI agent)

If you remember only this:

1. Two agents, one SQLite, no agent-to-agent RPC.
2. One external API: Groq structured chat completions.
3. Scope honesty = quote must be on the cited page.
4. Schedule honesty = CPM in Python; model only comments afterward; sanitize day claims.
5. Baseline tasks are immutable after scenarios exist.
6. Offline `demo=True` exists for tests only; the UI is always live.
7. PM owns approval, effort, and any client communication.
8. Contoso golden numbers: **18 → 25 working days (+7)** when Power BI tasks gate UAT.

---

*End of complete project guide.*
