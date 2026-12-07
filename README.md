# ProjectSentinel AI

Intelligent scope management and project impact analysis for a Microsoft-focused IT consulting practice.

ProjectSentinel AI helps a project manager answer two questions before accepting extra client work:

1. **ScopeGuard** — was this request already in the Statement of Work?
2. **CascadeGuard** — if we accept it, what happens to the schedule?

## The business problem

Consulting teams often accept “small” additions after a project has started. A dashboard, an integration, or an extra workflow can sit on the path to user acceptance testing and move the deployment date. The cost is not only effort. It is a missed commitment.

ScopeGuard separates three situations that are easy to blur together:

- the agreement explicitly excludes the work
- the work is not listed, and change control says unlisted work needs a Change Request
- the request is too vague, or the agreement does not say how unlisted work is handled

CascadeGuard does not ask a model to invent a delay. Python runs the Critical Path Method. The model is asked for practical options only after those dates exist, and it is not allowed to invent a day saving.

## The two agents

| | ScopeGuard | CascadeGuard |
|---|---|---|
| Question | Is this in the agreed scope? | What happens to the timeline if we accept it? |
| Main input | Statement of Work (PDF or TXT) and a client request | Schedule (CSV or XLSX), a Change Request, and proposed tasks |
| Model’s job | Extract scope, classify the request, draft a Change Request | Suggest mitigations from the calculated result |
| Python’s job | Extract text, check quotations, save the baseline | Validate the graph, run CPM, compare schedules |
| Shared store | SQLite | SQLite |

They can be used on their own. The intended workflow is one sequence: approve a baseline, raise a Change Request, then simulate that request against the saved schedule.

## Technology

- Streamlit for the project-manager interface
- Python for the workflow
- Groq Chat Completions with strict JSON Schema (`openai/gpt-oss-120b`, fallback `openai/gpt-oss-20b`)
- Pydantic for validation
- PyMuPDF for PDF text
- NetworkX for the dependency graph
- Pandas for CSV and Excel schedules
- Plotly for Gantt charts and the dependency graph
- OpenPyXL for workbooks
- SQLite for persistence

No LangChain, vector database, paid host, or Microsoft tenant is required.

## Architecture

```text
Project manager
    -> Streamlit pages
        -> ScopeGuardAgent or CascadeGuardAgent
            -> document parser / schedule engine / Groq client
            -> Repository
                -> SQLite
```

ScopeGuard and CascadeGuard do not call each other. A Change Request saved by ScopeGuard is selected later by CascadeGuard because both read the same database.

Two rules keep the agents honest:

- A quotation is kept only when that exact text is on the cited page.
- A project duration is kept only when the scheduler computed it. The original task rows are never overwritten by a simulation.

Read `docs/architecture.md` for the flow and `docs/learning_guide.md` for how each part works.

## Installation

From PowerShell, in this folder:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Edit the TOML `.env` file and set `groq.api_key`. Live ScopeGuard and CascadeGuard analysis require a key.

On **Streamlit Community Cloud**, `.env` is not deployed (it is gitignored). Put the same settings in **App settings → Secrets**. Either nested tables:

```toml
[groq]
api_key = "gsk_..."
model = "openai/gpt-oss-120b"
fallback_model = "openai/gpt-oss-20b"
reasoning_effort = "low"
timeout_seconds = 90.0
max_retries = 2
max_completion_tokens = 4000

[app]
request_char_budget = 6000
max_upload_mb = 10
database_path = "data/projectsentinel.db"
uploads_dir = "data/uploads"
```

or a flat layout with `api_key = "gsk_..."` (and the other keys at the top level). Redeploy or reboot the app after saving secrets.

Model names are configuration, not constants scattered through the code:

```toml
[groq]
model = "openai/gpt-oss-120b"
fallback_model = "openai/gpt-oss-20b"
```

Both models support Groq strict structured output. The app does not switch models by itself. If the primary model is unavailable, enable **Use fallback model** in the sidebar and retry.

Free-tier limits change. When this project was built, Groq’s published free-plan limits for these two models were 30 requests per minute, 1,000 requests per day, 8,000 tokens per minute, and 200,000 tokens per day. Confirm the numbers on your account limits page. `REQUEST_CHAR_BUDGET` defaults to 6,000 characters so one request stays inside a small token budget. Reasoning tokens count as output, so `GROQ_REASONING_EFFORT` defaults to `low`.

## Run the application

```powershell
.\.venv\Scripts\Activate.ps1
streamlit run app.py
```

Open the URL Streamlit prints, usually `http://localhost:8501`.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The tests use a fake Groq client with fixture files in `tests/fixtures/`. They do not need an API key. The schedule tests check that a six-task baseline calculates 18 working days and 25 after two proposed tasks are inserted before UAT. That 7-day difference is computed, not stored as a constant.

## Typical workflow

1. On Project Setup, create a project (name, client, description).
2. Upload the Statement of Work (PDF or TXT) and choose **Extract scope**. Review the deliverables and exclusions, edit anything the model missed, and approve the baseline.
3. On ScopeGuard, paste the client's request and choose **Analyse request**. If it is out of scope or ambiguous, generate a Change Request, enter an effort note yourself, and save it.
4. On Project Schedule, load the project's starter plan or upload a CSV/XLSX, set the start date, and calculate and save the baseline.
5. On CascadeGuard, select the Change Request, review or edit the proposed tasks and dependencies, confirm, and simulate.
6. Review the duration difference, critical paths, and mitigation options. Record your decision and download the impact workbook.
7. Open Change Register to filter requests and download workbooks.

A live run needs `groq.api_key` to be set.

## Troubleshooting

| What you see | What to do |
|---|---|
| No API key | Locally: set `groq.api_key` in `.env`. On Streamlit Cloud: put the key in **Secrets** (`.env` is not uploaded). The key is never shown. |
| HTTP 429 | The account is over its current limit. Wait and press the action again. The app does not keep retrying. |
| Model unavailable | Check `groq.model`. Enable **Use fallback model** only if you want `groq.fallback_model`. |
| Scanned PDF | The file has no text layer. Export a text PDF or use TXT. The app will not pretend it read the scan. |
| Schedule rejected | The message names the duplicate id, missing predecessor, or cycle. Fix the file. Nothing is calculated from an invalid graph. |
| Baseline will not replace | A scenario already exists. The original tasks stay so earlier simulations remain explainable. |
| Empty extraction | The model’s quotations were not on the cited pages, so they were removed. Correct the baseline by hand or retry. |

## Known limitations

- Working days are Monday to Friday. Public holidays are not removed, and the screen says so.
- Task status is displayed. It is not turned into remaining duration.
- The app does not email the client. The project manager reviews the draft.
- The model never writes a price, a budget, or a guaranteed date into the saved commercial position. Effort is typed by the project manager.
- Long schedules are supported by the same CPM code, but the interface is aimed at small and mid-sized plans.
- Groq strict mode and tool calling are not combined. Python runs every tool after the model returns.

## Repository map

| Path | Responsibility |
|---|---|
| `app.py` | Streamlit entry point |
| `agents/` | Workflow coordination for each agent |
| `services/llm_client.py` | The only Groq client |
| `services/schedule_engine.py` | Working days and Critical Path Method |
| `services/document_parser.py` | PDF and TXT extraction |
| `services/evidence.py` | Quotation checks |
| `database/` | SQLite schema and repository |
| `prompts/` | Instructions sent to the model |
| `ui/` | One module per page |
| `tests/` | Parser, scope, schedule, database, and full workflow (fake model, fixtures in `tests/fixtures/`) |
| `docs/` | Architecture, learning guide, and complete project guide |
