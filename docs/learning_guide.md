# Learning guide

This guide explains how ProjectSentinel AI is built. It assumes you can read Python and have called an LLM API before. It does not repeat the installation steps in the README.

The short version: an agent here is a Python workflow that sometimes asks a model for structured text. The model does not own the database, the file system, or the calendar.

## 1. What an AI agent is in this application

A chatbot waits for a message and answers. An agent in this project has a job with inputs, checks, and a stored result.

ScopeGuard’s job is: read an agreement, show what it found, wait for a person to approve it, compare one new request, and optionally store a Change Request.

CascadeGuard’s job is: check a schedule, keep that schedule, build a separate scenario, calculate both calendars, and explain the difference.

The model is one step inside those jobs. If you removed Groq, the screens, the database, and the schedule maths would still run for anything that does not need a draft. That is deliberate. The maths and the audit trail should not disappear when the API is down.

## 2. Why ScopeGuard is more than a chatbot

If you paste a Statement of Work into a chat window, the model can sound sure and still quote a sentence that is not in the file. ScopeGuard puts four gates around the model.

1. PyMuPDF or the TXT reader pulls the text out locally, with page numbers.
2. The model must return a `ProjectScope` object. Pydantic rejects a response that is missing a field or has an extra one.
3. `validate_scope_evidence` keeps a deliverable only when `supporting_quote` is found on `source_page`.
4. Comparison is refused until you approve the baseline. The approved JSON is what later calls use. The original extraction stays on the row so you can see what changed.

The classification step has the same shape. A pretty label is not enough. An in-scope label with no surviving quotation is rewritten to `AMBIGUOUS`.

## 3. Why CascadeGuard is a workflow, not a wrapper

The risky question is “how many days do we slip?” A language model is bad at that because the answer depends on a graph, not on a paragraph. CascadeGuard’s workflow is:

1. Load a table of tasks.
2. Reject duplicate ids, zero durations, missing predecessors, self-links, and cycles.
3. Build a NetworkX graph.
4. Run the forward pass and the backward pass in `calculate_schedule`.
5. Only then send the finished numbers to Groq and ask for options.
6. Delete any sentence that claims a day saving the scheduler did not produce.

You can change a duration and run step 4 again. The model is not asked to “update the plan” in prose.

## 4. How model reasoning and Python tools fit together

Groq’s strict JSON mode and tool calling cannot be used in the same request. This app does not try to. The pattern is:

```text
Python prepares the prompt
    -> Groq returns JSON that matches a schema
    -> Pydantic validates it
    -> Python runs the next function
    -> the repository writes a row
```

“The next function” might be “drop bad quotations” or “insert a change request.” The model can recommend “raise a Change Request.” The insert happens only when you press Save.

There is no loop in which the model chooses arbitrary Python. That is the point of the orchestration. The tool list is the source code you can read.

## 5. How the Groq client works

`services/llm_client.py` reads the key from the environment. `GroqLLMClient` is constructed only when a live call is about to happen. Creating the screens does not spend a request.

A call looks like this in spirit:

```python
response = client.chat.completions.create(
    model=settings.groq_model,
    messages=messages,
    reasoning_effort=settings.reasoning_effort,
    response_format={
        "type": "json_schema",
        "json_schema": {"name": "project_scope", "strict": True, "schema": schema},
    },
)
```

`schema` is not the raw Pydantic export. `strict_json_schema` walks it and forces the strict-mode rules: required properties, closed objects, and nulls represented as a type union when a model uses them. Our response models avoid nulls and use empty strings or empty lists instead, which is easier to validate.

After the call, token usage is copied off `response.usage` and shown as counts. The key never goes into the log line. The log line is the model name, the schema name, and how many characters were sent.

If the SDK on a machine does not accept `reasoning_effort`, the client retries that one request without it. It does not change `GROQ_MODEL` on its own.

## 6. Structured output, in plain terms

Free text is hard to save. “I think this is out of scope because…” cannot be filtered or joined reliably.

Structured output means the model must emit JSON with an agreed set of keys. For a classification those keys include `classification`, `reason`, `supporting_evidence`, and `contradictory_evidence`. The API’s strict mode constrains the tokens so the shape matches. Pydantic then checks types again in our process. Both layers exist because a schema can be accepted by the API and still be the wrong business result. The evidence checker is the business layer.

## 7. What Pydantic does

A Pydantic model is a class that describes valid data. `ProjectScope` says a baseline has a name, objectives, deliverables, exclusions, assumptions, acceptance criteria, constraints, and change-control terms. A deliverable has an id, title, description, page, and quote.

`model_validate` turns a dictionary into that class or raises. `model_dump` turns it back into a dictionary for SQLite. `extra="forbid"` means an unexpected key is an error rather than something we quietly ignore.

The same models are used for offline test results from `demo_engine`. That path does not get a free pass on shape.

## 8. How a PDF becomes pages

`parse_upload` checks the extension, the size, and the PDF header. PyMuPDF opens the bytes and `page.get_text("text")` returns the text layer. Page 1 is the first page in the file, even if a cover page is blank and skipped. Blank pages are counted in a warning. If every page is blank, extraction stops.

A TXT upload is decoded as UTF-8. Lines like `--- PAGE 2 ---` start a new page. Without those markers the whole file is page 1. The sample agreement uses the markers so a text upload and the generated PDF agree on page numbers.

The parser returns a `ParsedDocument`: file name, pages, metadata, warnings, and a SHA-256 of the bytes. That hash is the cache key.

## 9. How evidence stays attached to a page

The prompt shows the model this shape:

```text
--- PAGE 2 ---
## Included Deliverables
1. Migrate existing SharePoint document libraries ...
```

The model is told to copy a contiguous excerpt and to use that page number. Python then normalises whitespace and case and asks a simple question: is the quote inside that page’s text? A quote that exists on page 4 but was labelled page 2 is rejected. The page number is part of the claim.

Very short quotes are rejected too. A word such as “migration” would match too many sentences to be evidence.

## 10. How long documents are reduced

`select_pages` returns every page when the character count fits the budget. Above the budget, it scores pages by keyword hits such as “deliverable” and “exclusion,” then keeps matching pages in page order until the budget is full. `batch_pages` splits that selection into several model calls. Consolidation deduplicates titles and renumbers ids to `D1`, `D2`, and `E1`.

This is keyword retrieval. It is not a vector database. It can miss a page that never uses the keywords, which is why a short agreement is sent whole, and why you can edit the draft before approval.

## 11. How the baseline is verified

The setup page shows the original extraction in a collapsed table and an editable copy beside it. You can fix a title, add a row, or delete one. Approve writes `verified_scope_json` and sets `verification_status` to `APPROVED`. `extracted_scope_json` is not updated.

`classify_request` loads the approved row only. A newer unapproved re-extraction does not silently replace the baseline you already signed off.

## 12. How a request is compared

The live call receives three blocks: the approved baseline JSON, the client request, and the relevant pages. The offline test engine does not call the model. It looks for a two-word phrase from the request inside an exclusion or a deliverable.

The Power BI sentence shares the phrase “power bi” with the exclusion on page 3, so the demo result is `OUT_OF_SCOPE` and the contradictory evidence is that exclusion sentence. A request to preserve version history shares “version history” with deliverable D4, so it is `IN_SCOPE`. “Please improve the user experience” names no deliverable, so it is `AMBIGUOUS` and asks a clarification question. A concrete Power Apps form is not excluded by name, but the change-control sentence says unlisted work needs a Change Request, so that result is `OUT_OF_SCOPE` with the change-control quote as supporting evidence and no fake exclusion.

That last distinction matters. “We did not see it” is not the same sentence as “the agreement says unlisted work needs a change request,” and it is not the same as “the agreement forbids this.”

## 13. How a Change Request is stored

`generate_change_request` returns a dictionary. It does not insert a row. You can read the title, the task names, and the client draft. Save is a second step. `save_change_request` looks for the same text on the same project and, if it finds an open row, returns that id instead of creating another.

The row stores the classification, the analysis JSON, your effort text, and a status. The workbook is built from the row, so a download matches what was saved.

## 14. What a dependency graph is

A dependency graph is a picture of “what must finish before this can start.” It is not a list of tasks in the order someone typed them. Two tasks with no predecessor can both start on day 0. A task with two predecessors starts when the later of those predecessors finishes.

## 15. What a directed acyclic graph means

Directed: the edge has an arrow. T4 points at T5, not the other way around.

Acyclic: you cannot follow arrows and return to the same task. If T5 depends on T4 and T4 depends on T5, there is no first day. NetworkX reports the cycle and `calculate_schedule` raises `ScheduleValidationError` before any date is shown.

## 16. How NetworkX is used

`build_dependency_graph` adds a node per task id and an edge for each predecessor. The rest of the engine asks NetworkX for three things:

- `is_directed_acyclic_graph`, so a cycle becomes an error
- `topological_sort`, so every task is calculated after its predecessors
- `ancestors` and `descendants`, so the CascadeGuard page can explain what sits upstream or downstream

The coordinates on the dependency chart come from `topological_generations`: tasks in the same column have no order between them. That is the parallel structure, drawn without a physics simulation.

## 17. How tasks and edges are created

A CSV row:

```text
T4,Document Migration,5,T3,Priya,In Progress
```

becomes a task dict. `predecessors` is the list `["T3"]`. The edge is `T3 -> T4`. Several predecessors are a comma-separated cell: `T4, CR2` becomes `["T4", "CR2"]` and two edges.

Status and owner are copied onto the result for the table. They do not change earliest start. A task marked Completed still uses its planned duration in this version. The screen does not pretend otherwise.

## 18. How the Critical Path Method works

CPM answers two questions. What is the earliest the project can finish if every task takes its planned duration? Which tasks have no spare time?

It needs a duration for every task and a graph with no cycles. It does not need a model.

The sample baseline is one chain:

```text
2 + 3 + 4 + 5 + 3 + 1 = 18
```

Every task has zero float, so there is one critical path. Add a five-day dashboard task after T4 and a two-day test after that, and make UAT wait for both migration and the new test. UAT’s earliest start becomes the later of those two branches. The test branch is longer, so the project earliest finish becomes 25. The code in `calculate_schedule` does that with `max` over predecessor finishes. There is no line that returns 7.

## 19. The forward pass

Walk tasks in topological order.

```text
ES = 0 if there are no predecessors else max(EF of predecessors)
EF = ES + duration
```

For the sample chain, T1 is 0 to 2, T2 is 2 to 5, T3 is 5 to 9, T4 is 9 to 14, T5 is 14 to 17, T6 is 17 to 18.

After the Power BI edit, CR1 is 14 to 19, CR2 is 19 to 21, and T5 is `max(14, 21)` to 24. T6 is 24 to 25.

## 20. The backward pass

Walk the same order backwards.

```text
LF = project duration if there are no successors else min(LS of successors)
LS = LF - duration
```

On the baseline, T6’s latest finish is 18 and its latest start is 17, which equals its earliest start. Float is zero. The same identity holds all the way back, so the whole chain is critical.

On the proposed graph, T4 has two successors. Its latest finish is the smaller of their latest starts. The dashboard branch pins T4, so T4 stays critical even though UAT no longer starts immediately after it.

## 21. What total float means

Total float is how many working days a task can slip without moving the project finish, given the durations you entered. Zero means it is on a driving path. The short parallel task in the unit test has float 2: it finishes two working days before the join needs it.

Float is not a probability, and it is not a promise that people are free.

## 22. How a scenario is created

`assemble_scenario_tasks` copies each baseline task into a new dictionary. If you typed a new predecessor list for T5, the copy uses that list. Proposed tasks are appended with `task_type` `PROPOSED`. The function does not write to SQLite and does not edit the list you passed in.

`create_scenario` validates the assembled graph, inserts a `scenarios` row tied to the Change Request, and stores the copies in `scenario_tasks`. You can create another scenario later for a mitigation. Each one is a new row.

## 23. How the comparison is built

`compare_schedules` lines tasks up by id.

- same id, different start, finish, or predecessors: `rescheduled`
- id only on the proposed side: `added`
- id only on the baseline: `removed`

Newly critical tasks are ids that are critical now and were not critical on the baseline. In the sample, CR1 and CR2 are new critical tasks. T5 was already critical. It moves later, which is a reschedule, not a newly critical task.

Affected milestones are changed tasks whose names look like UAT, deployment, or a milestone, plus changed tasks with no successor. That rule is visible in `_MILESTONE_WORDS`. It is a labelling rule for the report, not part of the float maths.

## 24. Why Python calculates and the model advises

If the model says “this adds about a week,” you cannot show the working. If Python says the earliest finish moved from 18 to 25, you can point at T5’s predecessors. The CEO can disagree with a duration you typed. They should not have to disagree with a hidden arithmetic error.

The mitigation prompt is allowed to discuss the figures it was given. It is not allowed to announce a new finish date. The sanitiser is the backstop for a sentence such as “this saves 4 days” or “reduce the project by 9 days.” Those sentences are removed even when 5 happens to be a real task duration, because the verb is a saving claim. The summary may still say the calculated difference is 7 working days, because 7 is the comparison result and the sentence does not claim a saving.

## 25. How Streamlit runs the Python

`streamlit run app.py` executes `app.py` on every interaction. `main` opens the database, draws the sidebar, and calls the selected page. Widgets disappear between runs unless their values are in `st.session_state` or in SQLite.

That is why the approved baseline, the Change Request, and the impact run are in SQLite. Refreshing the browser does not remove them. The in-memory charts from the last simulation live in session state until you run the simulation again or restart the app. The workbook can still be downloaded from the register because the numbers were saved.

The UI always passes `demo=False`. Tests pass `demo=True` into the agent constructor. That flag is not a hidden global that the repository checks.

## 26. How SQLite is shared

`Repository` is the only module that contains SQL. Pages ask it for projects, baselines, tasks, requests, and impacts. A foreign key means a scenario cannot point at a Change Request that does not exist. The test suite uses a temporary database file so it does not touch `data/projectsentinel.db`.

`replace_tasks` refuses to run after a scenario exists. That is the database version of “do not move the baseline under an old simulation.”

## 27. How the agents share a record

ScopeGuard inserts into `change_requests`. CascadeGuard lists that table for the selected project and stores `cr_id` on the scenario. The impact row points at the scenario, and the register joins back to the request. There is no message queue and no shared Python object between the two pages.

The analysis JSON includes `"source": "demo"` or `"source": "groq"`. The impact report includes `mitigation_source` the same way. A workbook prints the source so a simulated draft is not presented as a live model review.

## 28. How errors are handled

`AppError` is for messages a project manager can act on: missing key, rate limit, unreadable PDF, cycle in the schedule, baseline not approved. The page calls `show_error`. Other exceptions are logged with `logger.exception` and the page shows one calm sentence. The log is for you. It is not rendered as a traceback in the browser.

A rate-limit error does not delete the baseline you already saved. The next successful action continues from the database.

## 29. How the tests work

`pytest` collects `tests/`. `conftest.py` points uploads and the database at a temporary folder and clears the settings cache.

- Parser tests build a PDF with PyMuPDF and also reject an empty one.
- Scope tests use `FakeLLM`, which returns a dictionary and counts calls. A second extract of the same bytes must not increment the count.
- A fake quotation is removed. A wrong page number is removed. An in-scope label with only a fake quote becomes ambiguous.
- Schedule tests check earliest and latest dates, float, parallel paths, cycles, and the Monday-to-Friday offset.
- Cascade tests load the sample CSV and the same rows from XLSX, build the Power BI scenario, and expect 18, 25, and 7.
- The integration test walks extract, approve, classify, save, schedule, simulate, and both workbooks. The workbook bytes start with `PK`, which is the Excel zip header.

None of these tests call Groq. A green run means the workflow and the arithmetic hold. It does not mean your API key has quota today. Try one live extraction when you are ready to spend a request, with the sample agreement, and compare it with the demo result. If the live model paraphrases a quote, the evidence gate will drop that item rather than show a sentence the file does not contain.

## 30. A path through the Contoso numbers

Start date Monday 2 November 2026, offset 0.

Baseline earliest finishes: 2, 5, 9, 14, 17, 18. Last occupied day is offset 17, Wednesday 25 November 2026.

Proposed earliest finishes for the driving chain: T4 still 14, CR1 19, CR2 21, T5 24, T6 25. Last occupied day is offset 24, Friday 4 December 2026.

T5’s saved predecessor in `tasks` is still `T4`. The scenario row is the one that says `T4, CR2`. If those two ever match after a simulation, the isolation test has failed and the baseline has been corrupted.

## 31. What to read when you change something

| If you want to change… | Open |
|---|---|
| The wording the model sees | `prompts/` |
| The JSON the model must return | `schemas/` |
| The quotation rule | `services/evidence.py` |
| The calendar or float | `services/schedule_engine.py` |
| What gets stored | `database/db.py` and `database/repository.py` |
| A screen | the matching file in `ui/` |

Change the schema and the prompt together. A new field that is not required in the strict schema will be rejected by Groq. A new field that the evidence checker does not understand can become a decorative sentence. Keep the calculation in the schedule engine even if a screen wants to show a friendlier label.
