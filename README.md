# ProjectSentinel AI

Intelligent scope management and project impact analysis for a Microsoft-focused IT consulting practice.

ProjectSentinel AI helps a project manager answer two questions before accepting extra client work:

1. **ScopeGuard** — was this request already in the Statement of Work?
2. **CascadeGuard** — if we accept it, what happens to the schedule?

The demonstration project is fictional: Contoso Healthcare is migrating document libraries to SharePoint Online, and then asks for a Power BI attendance dashboard.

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

The tests mock or bypass Groq. They do not need an API key. The schedule test checks that the Contoso graph calculates 18 working days originally and 25 after the Power BI tasks are inserted before UAT. That 7-day difference is computed, not stored as a constant.

## Sample scenario

1. Create a project named **SharePoint Online Migration** for **Contoso Healthcare**.
2. On Project Setup, choose **Use bundled Contoso sample**, then **Extract scope**. Review the six deliverables and the Power BI exclusion. Approve the baseline.
3. On ScopeGuard, paste the attendance-dashboard request and choose **Analyse request**. The sample is out of scope because the agreement excludes Power BI and HR attendance work.
4. Generate the Change Request, enter an effort note yourself, and save it. Download the workbook if you want the paper trail.
5. On Project Schedule, choose **Use bundled sample schedule**, keep the start date **2 November 2026**, and calculate. The baseline is 18 working days and finishes on 25 November 2026.
6. On CascadeGuard, select the Change Request, choose **Load suggested Power BI activities**, then **Set T5 predecessors to T4, CR2**. Confirm the scenario and simulate.
7. The proposed duration is 25 working days, finishing on 4 December 2026. The driving critical path runs through the new dashboard tasks into UAT and deployment.
8. Open Change Register to filter the request and download the impact workbook.

For a live audience, follow `docs/demo_script.md`. Make sure `groq.api_key` is set before the walkthrough.

Automated tests still exercise a deterministic offline path (`services/demo_engine.py` with `demo=True` on the agents). That path is not exposed in the Streamlit UI.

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
- Demo classification is a deterministic reading of the baseline, not a substitute for the live model on an unusual document.
- Long schedules are supported by the same CPM code, but the interface is aimed at the demonstration size.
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
| `services/demo_engine.py` | Labelled offline behaviour |
| `database/` | SQLite schema and repository |
| `prompts/` | Instructions sent to the model |
| `ui/` | One module per page |
| `tests/` | Parser, scope, schedule, database, and full workflow |
| `docs/` | Architecture, learning guide, and CEO script |
