# Architecture

ProjectSentinel AI is one Streamlit application with two agents and one SQLite database. The agents share records. They do not share a conversation, and neither agent is allowed to overwrite the other’s approved baseline.

## Shape of the system

```mermaid
flowchart TD
    user[Project manager]
    ui[Streamlit pages]
    scope[ScopeGuardAgent]
    cascade[CascadeGuardAgent]
    parser[Document parser and retriever]
    evidence[Evidence checker]
    llm[GroqLLMClient]
    schedule[Schedule engine]
    repo[Repository]
    db[(SQLite)]

    user --> ui
    ui --> scope
    ui --> cascade
    scope --> parser
    scope --> evidence
    scope --> llm
    scope --> repo
    cascade --> schedule
    cascade --> llm
    cascade --> repo
    repo --> db
```

The arrow from the Groq client into the repository is only conceptual: the client returns validated data, and the agent decides what to save. The model has no database handle.

## Why the agents are separate

ScopeGuard answers a document question. Its failure mode is a fabricated quotation or a casual “not mentioned, therefore out of scope.”

CascadeGuard answers a network question. Its failure mode is a fluent paragraph that names a delay the graph does not support.

Putting both jobs in one prompt would make those failure modes invisible. Splitting them makes the contract obvious:

- ScopeGuard may not calculate a project end date.
- CascadeGuard may not decide that work was in the Statement of Work. It receives a Change Request the project manager already saved.

## What each layer owns

| Layer | Owns | Does not own |
|---|---|---|
| `ui/` | Forms, charts, downloads | Classification rules, CPM |
| `agents/` | The order of steps and the decision to save | SQL, HTTP |
| `services/llm_client.py` | Groq calls, retries, schema mode | Business meaning |
| `services/schedule_engine.py` | Graph checks and CPM | Advice text |
| `services/evidence.py` | Whether a quote is on the cited page | Whether the commercial answer is wise |
| `database/repository.py` | Create, read, update, delete | When a baseline is allowed to change |

## Groq integration

`GroqLLMClient.complete_structured` is the only network call.

1. Pydantic models describe the response.
2. `strict_json_schema` rewrites that schema so every property is required and every object sets `additionalProperties` to false.
3. The Chat Completions request sets `response_format` to `json_schema` with `strict: true`.
4. Tool calling is not requested in that call.
5. The body is parsed and checked again with `model_validate`.
6. The agent then runs Python: evidence checks, inserts, or the scheduler.

Model ids come from `GROQ_MODEL` and `GROQ_FALLBACK_MODEL`. A 404, or a 400 that says the model does not exist, stops and tells the project manager the fallback was not used. Timeouts and connection errors retry up to `GROQ_MAX_RETRIES`. A 429 is returned as a manual-retry message unless the server asks for a wait of two seconds or less.

Prompts live in `prompts/`. Uploaded text is wrapped in `<untrusted_document>` tags and the system prompt says instructions inside that text are data.

Token counts from the response are shown in the interface. The document text and the API key are not logged.

## Document processing

PyMuPDF reads each PDF page locally. A TXT file uses `--- PAGE N ---` markers when they exist, otherwise the file is page 1. A PDF with no text is rejected. The message says it may be scanned. No model call is made.

Short documents are sent in one request when they fit `REQUEST_CHAR_BUDGET`. Longer documents are reduced to pages that match scope keywords, then split into batches. Each batch returns a `ProjectScope`. `consolidate_scope_chunks` merges them in Python and renumbers deliverables. The merged result is checked against the full document, not against the model’s say-so.

A cached extraction is reused when the same file hash is uploaded again. **Re-extract** forces a new draft. An older approved baseline stays in force until the new draft is approved.

The baseline table stores `source_pages_json` and `file_sha256` in addition to the columns in the original brief. Those fields are how a later classification can check quotations without sending the whole file again, and without trusting a page number the model invented.

## Scope comparison

Classification is one of `IN_SCOPE`, `OUT_OF_SCOPE`, or `AMBIGUOUS`.

The comparison prompt tells the model:

- an explicit exclusion is out of scope
- a change-control rule that requires a Change Request for unlisted work can also make a concrete request out of scope
- silence, with no such rule, is ambiguous
- a vague request is ambiguous even if a deliverable looks similar

After the call, `validate_classification_evidence` drops any quote that is not on the cited page. If an in-scope result loses all of its evidence, it becomes ambiguous. If an out-of-scope result cited exclusion quotes and every one of them fails, it becomes ambiguous. A result that never cited an exclusion quote is not rewritten just because the topic was absent.

Matched deliverable ids that are not in the approved baseline are removed.

## Change Request workflow

```mermaid
sequenceDiagram
    participant PM as Project manager
    participant SG as ScopeGuard
    participant G as Groq
    participant DB as SQLite

    PM->>SG: Upload SOW
    SG->>G: Extract scope
    G-->>SG: ProjectScope
    SG->>SG: Drop unverifiable quotes
    SG->>DB: Save draft baseline
    PM->>SG: Edit and approve
    SG->>DB: Save verified scope
    PM->>SG: Client request
    SG->>G: Classify
    SG->>SG: Check evidence
    PM->>SG: Generate and edit draft
    SG->>DB: Insert change request
```

The model may suggest a title, an explanation, deliverable names, and two to four request-specific tasks, each with a relative size (`SMALL`, `MEDIUM`, `LARGE`). Python maps a size to editable default working days (1, 2, 3), caps the chain at four tasks, drops duplicates, and makes the acceptance-testing task wait for the last new task by default, so CascadeGuard shows a cautious but bounded delay. The project manager can edit every duration and predecessor before simulating. The model has no field for hours, money, or a promised date. Paragraphs that still contain a currency amount or a guaranteed date are removed before save. The effort box starts empty. Status becomes `UNDER_REVIEW` only after the project manager types an effort note. Otherwise the row stays `DRAFT`.

The same request text is not inserted twice unless the earlier row was rejected.

Statuses are `DRAFT`, `UNDER_REVIEW`, `IMPACT_ANALYSED`, `APPROVED`, and `REJECTED`. Saving an impact run moves a draft or in-review request to `IMPACT_ANALYSED`. It does not approve the change. Approval is a separate action on the register.

Nothing is emailed.

## Dependency graph

Each task is a node. Each predecessor becomes a directed edge from the predecessor to the successor: `T1 -> T2` means T2 cannot start until T1 has finished. The graph allows parallel branches, several predecessors, and several successors. NetworkX rejects a cycle. A self-link and a missing id are rejected before the graph is trusted.

The original tasks live in `tasks`. A simulation copies them into `scenario_tasks`, applies the predecessor edits the project manager typed, and appends the proposed tasks. The copy is what the second schedule uses.

## Critical Path Method

Offsets are working days, Monday to Friday.

- Earliest start is 0 when a task has no predecessors, otherwise the maximum earliest finish of its predecessors.
- Earliest finish is earliest start plus duration. The finish offset is exclusive: it is the first working-day slot after the task.
- The project duration is the maximum earliest finish.
- Latest finish is the project duration for a task with no successors, otherwise the minimum latest start of its successors.
- Latest start is latest finish minus duration.
- Total float is latest start minus earliest start.
- A task with zero float is critical.

A critical path is not “every zero-float task in one line.” An edge counts as driving only when the predecessor’s earliest finish equals the successor’s earliest start. In the Power BI scenario, document migration still has zero float, and UAT still has zero float, but UAT does not start when migration finishes. It starts when dashboard testing finishes. The driving path is:

```text
T1 -> T2 -> T3 -> T4 -> CR1 -> CR2 -> T5 -> T6
```

That path is 25 working days. The untouched baseline path is 18. The difference, 7, is `proposed duration - original duration`.

The displayed finish date is the last working day the task occupies, which is offset `earliest finish - 1`. A two-day task that starts on Monday occupies Monday and Tuesday. With a project start of Monday 2 November 2026, the 18-day baseline finishes on Wednesday 25 November 2026. The 25-day scenario finishes on Friday 4 December 2026.

A weekend start date is moved to the next Monday and the screen says so. Holidays are not removed. That sentence is stored on the schedule result.

## Scenario simulation

```mermaid
flowchart LR
    base[tasks table]
    edits[Predecessor edits and new tasks]
    scenario[scenario_tasks]
    cpm[Same CPM function]
    compare[Schedule comparison]
    advice[Mitigation text]
    impact[impact_runs]

    base --> cpm
    base --> scenario
    edits --> scenario
    scenario --> cpm
    cpm --> compare
    compare --> advice
    compare --> impact
    advice --> impact
```

`simulate_change` reads the baseline, calculates both schedules, and reads the baseline again. If the second read differs, the run stops. The test `test_scenario_keeps_the_database_baseline` locks T5’s saved predecessor as `T4` after the scenario has changed it to `T4, CR2`.

Mitigation text is produced from the comparison. The prompt receives the calculated JSON and forbids new day counts. `sanitize_mitigation` then deletes a sentence that claims a saving in days, and replaces a day count that does not appear in the calculated schedule. Testing an option means editing the scenario and running the scheduler again.

## Reports

OpenPyXL builds the Change Request workbook and the impact workbook from the saved rows. The impact file contains the summary, both schedules, the affected tasks, the critical paths, the mitigation text, the assumptions, and the project manager’s decision. Charts on the page are Plotly views of the same schedule objects. They do not recalculate dates.

## Database

Tables: `projects`, `scope_baselines`, `tasks`, `change_requests`, `scenarios`, `scenario_tasks`, `impact_runs`.

Foreign keys are enforced. Scenario rows point at a project and a Change Request. Impact rows point at a scenario. Indexes cover the filters used by the register and the dashboard.

The dashboard counts tasks, pending requests, and approved requests with SQL. It does not keep a second set of numbers in the browser.

## Error handling

Expected problems are `AppError` subclasses: missing key, unavailable model, rate limit, bad model output, unreadable document, invalid schedule, missing baseline. The page shows that message. Unexpected exceptions are logged and the page shows a short sentence without a traceback.

A failed Groq call surfaces as an error. The app does not substitute canned output. Tests pass a fake client into the agent constructor instead.
