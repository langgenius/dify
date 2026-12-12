# Knowledge Quality

## Purpose

Define the Quality page of an Agent Knowledge Base, where the people who maintain a knowledge base keep a set of golden questions with the evidence each should retrieve, review bad cases captured from real retrievals, and run evaluations that replay the golden questions to see whether the expected evidence is still found. It guarantees that the page shows the status, reasons and results the knowledge service reports, that every change needs edit permission and, where it cannot be undone, a confirmation, and that an interrupted action can be repeated without doing it twice. How a golden question's status is derived and kept through source changes, how evidence is matched, how bad cases are captured automatically, and how evaluation runs are admitted, executed and scored is defined by the knowledge service (knowledge-fs: `openspec/specs/quality-evaluation/spec.md`). It does not cover running ad-hoc queries or how a bad case or golden question is first captured from a result ([knowledge-retrieval](../knowledge-retrieval/spec.md)), document lifecycle and publication ([knowledge-documents](../knowledge-documents/spec.md), [knowledge-sources](../knowledge-sources/spec.md)), roles and retrieval settings ([knowledge-spaces](../knowledge-spaces/spec.md)), or content clean-up suggestions ([knowledge-tidy](../knowledge-tidy/spec.md)).

## Requirements

### Requirement: Organise Quality Into Three Linkable Tabs

The Quality page SHALL present three tabs — **Golden questions** (the default), **Bad cases** and **Evaluations** — and SHALL keep the selected tab in the page address so that a link reopens the same tab. Opening an evaluation report SHALL be reflected in the address so that browser back returns to the list of runs. Each tab SHALL load only its own data, and each list SHALL show a loading state, an error state with a retry action, and its own empty state.

#### Scenario: Share a link to the Bad cases tab

- **WHEN** a user opens a Quality link that names the Bad cases tab
- **THEN** the Bad cases tab is selected and golden questions are not loaded

#### Scenario: Return from a report with browser back

- **GIVEN** the user opened an evaluation report from the Evaluations tab, which changed the page address and added a browser history entry
- **WHEN** the user presses browser back
- **THEN** the list of evaluation runs is shown again

#### Scenario: A list fails to load

- **WHEN** the golden questions cannot be loaded
- **THEN** an error message with a retry action is shown instead of the empty state

#### Scenario: Switch between tabs

- **WHEN** a user switches from one tab to another
- **THEN** the page address names the newly selected tab and no browser history entry is added

### Requirement: Create and Edit Golden Questions

An editor SHALL be able to create a golden question with **Add golden** and change one with **Edit**. A golden question SHALL consist of a required question, an optional annotation for reviewer notes, optional tags and optional expected evidence passages, each within a fixed limit. A save in progress SHALL keep the dialog open with its fields locked, a rejected save SHALL keep it open and show the reason, and a successful save SHALL close it and show the saved values in the list.

#### Scenario: Create a question with only the required field

- **WHEN** an editor enters a question, leaves the annotation, tags and evidence empty, and saves
- **THEN** the golden question is created, "Golden question created." is shown, and the question appears in the list with the status **Draft**

#### Scenario: Submit without a question

- **WHEN** an editor saves the dialog with a blank question
- **THEN** nothing is saved and "Question is required." is shown on the question field

#### Scenario: The save is rejected

- **WHEN** an editor saves and the server rejects the golden question, for example because the knowledge base cannot hold more golden questions
- **THEN** the dialog stays open with the entered values and shows the reason given by the server

#### Scenario: Fill in the golden-question dialog

- **WHEN** an editor fills in the golden-question dialog
- **THEN** the question is required and holds at most 4,000 characters, the annotation is optional and holds at most 2,000 characters, and at most 50 expected evidence passages can be bound

#### Scenario: Enter tags

- **WHEN** an editor enters tags as a comma-separated list that repeats a tag
- **THEN** the duplicates are removed and at most 50 tags are accepted

#### Scenario: A save is in progress

- **WHEN** an editor saves the dialog and the save has not finished
- **THEN** the dialog stays open and its fields are locked

#### Scenario: Edit a golden question

- **WHEN** an editor changes a golden question with **Edit** and the save succeeds
- **THEN** the dialog closes, a notification confirms the save, and the list shows the saved values

### Requirement: Bind Expected Evidence by Finding Passages

In the golden-question dialog, **Find evidence** SHALL take a pasted passage or a description and return the best matching document passages, each shown with its text, its location in the document and its similarity. The editor SHALL choose which passages become expected evidence, SHALL be able to remove a selected passage or clear them all, and SHALL choose an evidence match policy when more than one passage is selected.

#### Scenario: Select a matched passage

- **GIVEN** an editor is creating a golden question
- **WHEN** the editor searches for a passage and selects one of the returned candidates
- **THEN** the dialog reports "1 evidence passages selected" and saving stores that passage as expected evidence

#### Scenario: Nothing matches

- **WHEN** the editor searches for text that matches no document passage, or matching is unavailable
- **THEN** the dialog shows "No matching document paragraph was found. You can still save this question as a draft."

#### Scenario: Bound passages cannot be looked up while editing

- **WHEN** an editor opens **Edit** and the saved passages cannot be loaded
- **THEN** the failure is reported, the dialog stays open, and the bound passages are listed by their identifiers

#### Scenario: Search for evidence

- **WHEN** an editor runs **Find evidence** with a pasted passage or a description of at most 8,000 characters
- **THEN** the console asks the knowledge service for up to 5 matching document passages whose similarity is at least 70%, and the dialog shows each returned passage with its text, its location in the document and its similarity

#### Scenario: Select more than one passage

- **WHEN** an editor selects a second passage
- **THEN** the dialog asks for an evidence match policy, **Require all** (the default) or **Require any**

#### Scenario: Open a question that already has evidence

- **WHEN** an editor opens **Edit** on a golden question with bound passages
- **THEN** the passages already bound are shown with their current text

### Requirement: Show Each Golden Question's Status and Its Reason

The list SHALL show one status for every golden question, taken from what the knowledge service reports: **Active**, **Draft**, **Stale** when the service marks the question stale, and **Paused** when the service reports an active question whose source document is disabled. **Stale** and **Paused** SHALL explain the reason next to the status, and the golden-question dialog SHALL warn before saving a question without evidence.

#### Scenario: Evidence is cleared

- **GIVEN** an **Active** golden question
- **WHEN** an editor removes all of its passages in the dialog
- **THEN** the dialog warns "No evidence selected; this question will be saved as a draft." before saving, and after the save the list shows the status the service returned

#### Scenario: A stale question shows its reason

- **GIVEN** the knowledge service reports a golden question as stale because its source was deleted
- **WHEN** a user opens the Golden questions tab
- **THEN** the question is listed with its question, annotation and tags, the status **Stale** and the reason "Source deleted. Rebind the evidence."

#### Scenario: A paused question shows its reason

- **GIVEN** the knowledge service reports an active golden question whose source document is disabled
- **WHEN** a user opens the Golden questions tab
- **THEN** the question is listed with the status **Paused** and the reason "Document disabled. Re-enable it to resume evaluation."

#### Scenario: A question without a recorded status

- **GIVEN** the knowledge service returns a golden question without a recorded lifecycle status
- **WHEN** the console reads it
- **THEN** it is shown as **Active** when it has expected evidence and as **Draft** when it has none

### Requirement: Import Golden Questions From CSV

An editor SHALL be able to import golden questions with **Import CSV** from a file of bounded size, columns and row count. The dialog SHALL preview the file before anything is saved, SHALL name the problem when a file is refused, and SHALL report the outcome of the import as the numbers of active and draft golden questions the knowledge service created.

#### Scenario: Import a mixed file

- **GIVEN** a CSV with 3 valid rows
- **WHEN** an editor imports it and the knowledge service creates 2 of them as active and 1 as a draft
- **THEN** all rows were sent in one import request and the dialog reports "Import complete" with 2 active and 1 draft golden questions created

#### Scenario: The file has too many rows

- **WHEN** an editor chooses a CSV with 501 data rows
- **THEN** nothing is imported, "A CSV can contain at most 500 rows." is shown, and **Import CSV** stays disabled

#### Scenario: A row lacks evidence

- **WHEN** an editor chooses a CSV in which one row has a question but an empty evidence cell
- **THEN** nothing is imported and "Every row must include a question and evidence." is shown

#### Scenario: The import is rejected

- **WHEN** the import request fails
- **THEN** the dialog stays open and shows the reason, and the chosen rows can be submitted again

#### Scenario: Choose a valid file

- **WHEN** an editor chooses a CSV of at most 1 MB that has exactly the three columns `question`, `evidence` and `tags`, in any order, and between 1 and 500 data rows, each with a question and evidence
- **THEN** the dialog previews the first 5 rows with the total row count, and nothing is saved yet

#### Scenario: Several tags in one cell

- **WHEN** a row's `tags` cell holds several tags separated by a comma, semicolon or vertical bar
- **THEN** each of them is read as a separate tag

#### Scenario: The file is outside the bounds

- **WHEN** an editor chooses a file that is larger than 1 MB, that does not have exactly the columns `question`, `evidence` and `tags`, or that has no data row
- **THEN** the file is refused and the dialog names the problem

#### Scenario: An import is running

- **WHEN** an import has been started and has not finished
- **THEN** the dialog stays open and the file cannot be changed

### Requirement: Delete Golden Questions Only After Confirmation

An editor SHALL be able to delete one golden question from its row menu, or several at once by selecting rows and choosing **Delete…**. Every deletion SHALL require confirmation in a dialog, and deletion SHALL NOT be undoable. When some of the selected questions cannot be deleted, the ones that were deleted SHALL disappear, the ones that failed SHALL stay selected so that the deletion can be confirmed again, and the reason SHALL be shown.

#### Scenario: Confirm a bulk deletion

- **GIVEN** an editor has selected 3 golden questions
- **WHEN** the editor chooses **Delete…** and confirms
- **THEN** the 3 questions are removed and "3 golden questions deleted." is shown

#### Scenario: Cancel the confirmation

- **WHEN** the editor chooses **Delete…** and then cancels the confirmation dialog
- **THEN** no golden question is deleted

#### Scenario: One deletion fails

- **GIVEN** an editor confirmed deleting 3 golden questions
- **WHEN** one of the three deletions fails
- **THEN** two questions are removed, the failed one stays selected with the confirmation still open, and an error explains the failure

### Requirement: Collect Bad Cases From Retrieval Records

The **Bad cases** tab SHALL list retrievals that were judged poor, each referring to one saved retrieval record and carrying a reason: those an editor flagged on the Retrieval Test page ([knowledge-retrieval](../knowledge-retrieval/spec.md)) and those the knowledge service captured automatically. Ignored bad cases SHALL NOT be listed. After a workflow retrieval that returned no evidence, Dify SHALL ask the knowledge service in the background to classify it, without affecting the workflow.

#### Scenario: A flagged retrieval appears in the list

- **GIVEN** an editor flagged a retrieval record as a **Retrieval miss** on the Retrieval Test page
- **WHEN** a user opens the Bad cases tab
- **THEN** the record's question is listed with the status **Open** and the reason "Retrieval miss"

#### Scenario: Flag the same record twice

- **GIVEN** a retrieval record already has an unresolved bad case
- **WHEN** an editor flags the same record again and the knowledge service refuses it as a conflict
- **THEN** the page treats the record as already being an open bad case and no duplicate appears in the list

#### Scenario: An empty workflow retrieval is reported for classification

- **WHEN** a knowledge retrieval step of a workflow returns no evidence
- **THEN** the step still succeeds, and Dify asks the knowledge service in the background to classify it, under one event identifier that is reused when the request is retried, so that a retrieval miss appears as a bad case
- **AND** a failure to queue or deliver that request never changes the outcome of the workflow

#### Scenario: Read a bad case row

- **WHEN** a user looks at a row of the Bad cases tab
- **THEN** it shows the question, a status (**Open**, **Replaying** or **Fixed**), the reason, and when it was last updated

#### Scenario: Nothing to review

- **WHEN** a user opens the Bad cases tab and there is no bad case to review
- **THEN** the tab says "No bad cases recorded"

### Requirement: Investigate a Bad Case in the Retrieval Test

Every user who can see a bad case SHALL be offered **Open trace**, which opens the Retrieval Test page on the retrieval record the bad case refers to. An editor SHALL also be offered **Replay**, which opens the same record and runs its query again once, without by itself changing the bad case's status. When the record can no longer be resolved, the user SHALL stay on the Quality page and see an error.

#### Scenario: Replay a bad case

- **WHEN** an editor chooses **Replay** on an **Open** bad case
- **THEN** the Retrieval Test page opens on the original record and its query runs again exactly once

#### Scenario: The original record is gone

- **WHEN** a user chooses **Open trace** and the retrieval record can no longer be resolved
- **THEN** an error message is shown and the user stays on the Bad cases tab

#### Scenario: Replay depends on the status

- **WHEN** an editor looks at bad cases with the statuses **Replaying** and **Fixed**
- **THEN** **Replay** is unavailable on the **Replaying** bad case and is not offered on the **Fixed** one

### Requirement: Resolve a Bad Case by Promoting or Ignoring It

An editor SHALL be able to resolve a bad case in two ways: **To golden question** SHALL create a golden question linked to that bad case and remove the bad case from the list as one outcome, and **Ignore** SHALL remove the bad case from the list without creating a golden question. If a bad case was already resolved by someone else when the editor acts, the action SHALL be treated as done and the list SHALL refresh.

#### Scenario: Promote a bad case

- **WHEN** an editor chooses **To golden question** on a bad case, gets the golden-question dialog pre-filled with the bad case's question and tags, and confirms it
- **THEN** a golden question with that question exists and is linked to that bad case, the bad case is no longer listed, and "Golden question created from bad case." is shown

#### Scenario: Promotion is interrupted and retried

- **GIVEN** the golden question was created but closing the bad case failed, and withdrawing the golden question also failed
- **WHEN** the editor confirms the dialog again
- **THEN** the bad case is closed using the golden question already created, and no second golden question is created

#### Scenario: Ignore a bad case

- **WHEN** an editor chooses **Ignore** on a bad case
- **THEN** the bad case disappears from the list immediately, without a confirmation step, no golden question is created, and the console offers no way to bring the ignored bad case back

#### Scenario: The bad case cannot be closed after promotion

- **GIVEN** an editor confirmed **To golden question** and the golden question was created
- **WHEN** closing the bad case fails
- **THEN** the new golden question is withdrawn and the failure is shown

#### Scenario: Someone else already resolved the bad case

- **GIVEN** a bad case was resolved by another editor
- **WHEN** an editor promotes or ignores it
- **THEN** the action is treated as done and the list refreshes

### Requirement: Run an Evaluation Over the Active Golden Questions

An editor SHALL be able to start an evaluation with **Run evaluation** in a chosen retrieval mode. Starting SHALL ask the knowledge service for one run over all active golden questions and SHALL open the run's report. When the service refuses the run, the dialog SHALL show the refusal and no report SHALL open. Repeating a start whose outcome is unknown SHALL carry the same idempotency key, so that it cannot create a second run.

#### Scenario: Start an evaluation

- **GIVEN** the knowledge base has 12 active golden questions and 3 drafts
- **WHEN** an editor opens **Run evaluation**, keeps **Fast** and selects **Start evaluation**
- **THEN** the dialog announced 12 questions, one run is queued for 12 questions, its report opens, and "Evaluation run created." is shown

#### Scenario: No active golden question exists

- **GIVEN** every golden question is a draft
- **WHEN** an editor starts an evaluation and the knowledge service refuses it
- **THEN** no report opens and the refusal is shown as an error

#### Scenario: The start request times out and is retried

- **GIVEN** an editor started an evaluation and the response was lost
- **WHEN** the editor selects **Start evaluation** again with the same mode
- **THEN** the second request carries the same idempotency key as the first, so at most one run exists for the two attempts
- **AND** a start after a definitive refusal, or in another mode, carries a new key

#### Scenario: Open the evaluation dialog

- **WHEN** an editor opens **Run evaluation**
- **THEN** the dialog states how many active golden questions will be replayed, counted across the whole set and not only the rows currently loaded, states that drafts and stale questions are skipped, and offers the retrieval modes **Fast**, **Deep** and **Research** with **Fast** selected each time the dialog opens

### Requirement: List Evaluation Runs

The **Evaluations** tab SHALL list runs with their creation time, status, retrieval mode, evidence hit rate, and progress as completed over total questions, and SHALL load older runs on demand. While a run is queued or running, the list SHALL refresh on its own. With no runs, the tab SHALL explain what an evaluation does.

#### Scenario: Read the list of runs

- **WHEN** a user opens the Evaluations tab
- **THEN** each run shows its creation time, a status (**Queued**, **Running**, **Passed**, **Failed** or **Canceled**), its retrieval mode, its evidence hit rate, and its progress as completed over total questions

#### Scenario: A listed run is still in progress

- **GIVEN** a listed run is queued or running
- **WHEN** a user keeps the Evaluations tab open
- **THEN** the list refreshes every second

#### Scenario: Load older runs

- **GIVEN** more runs exist than the list has loaded
- **WHEN** the user asks for more
- **THEN** older runs are added to the list

#### Scenario: No evaluation has been run

- **WHEN** a user opens the Evaluations tab and there is no run
- **THEN** the tab explains what an evaluation does

### Requirement: Report Evaluation Progress and Results

A run's report SHALL show, as the knowledge service reports them, the evidence hit rate, the number of questions hit and missed, the progress, and one row per question with its status, the expected passages found out of those expected, and how long its retrieval took. While a run is queued or running, the report SHALL refresh on its own and say that the run continues in the background. A run that could not be executed SHALL say so and advise checking the retrieval configuration.

#### Scenario: Follow a running evaluation

- **GIVEN** a run over 20 questions is running
- **WHEN** a user keeps its report open
- **THEN** the report refreshes every second, the progress advances toward 20 / 20 without reloading the page, and a note says the run is continuing in the background

#### Scenario: The run cannot be executed

- **WHEN** a run stops because retrieval could not be performed
- **THEN** its report shows "The run could not be completed. Check the knowledge retrieval configuration and run it again."

#### Scenario: A report fails to load

- **WHEN** a report cannot be loaded
- **THEN** an error is shown with actions to go back to the runs and to reload

#### Scenario: One question misses its evidence

- **GIVEN** the knowledge service reports a finished run over 10 questions in which 9 were hit and 1 found one of its two expected passages
- **WHEN** a user opens the run's report
- **THEN** the report shows a 90% evidence hit rate, 9 hit and 1 missed, that question shows 1 / 2 passages found, and the run's status is **Failed**

### Requirement: Show Which Expected Passages Were Hit or Missed

From a report row, the user SHALL be able to open "Evidence hit details", which lists every expected passage of that question in two groups, **Hit** and **Missed**, each with its count. A passage that the knowledge service reports as no longer available SHALL be listed in its group with a notice instead of its text. If the details cannot be loaded, the dialog SHALL say so and offer **Reload**.

#### Scenario: Inspect a missed question

- **GIVEN** a report row showing 1 / 2 passages found
- **WHEN** the user opens its evidence details
- **THEN** one passage is listed under **Hit** and one under **Missed**, each group with its count and each passage with its document name, its location in the document, its page when known, and its text

#### Scenario: An expected passage is no longer available

- **GIVEN** a report whose question expected a passage that the knowledge service reports as no longer available, because it no longer exists or the viewer is no longer allowed to see it
- **WHEN** the user opens the evidence details
- **THEN** that passage is listed in its group with the notice that the historical passage is no longer available, and no text is shown for it

#### Scenario: A group has no passages

- **WHEN** the user opens the evidence details of a question whose expected passages were all hit
- **THEN** the **Missed** group says that it has no passages

#### Scenario: The details cannot be loaded

- **WHEN** the evidence details cannot be loaded
- **THEN** the dialog says so and offers **Reload**

### Requirement: Restrict Quality Changes to Editors

Viewing golden questions, bad cases, evaluation runs and reports SHALL require read permission on the knowledge base. Changing golden questions or bad cases, finding evidence and starting evaluations SHALL require edit permission: a user without it SHALL NOT be offered these actions, and the console API SHALL refuse them regardless of what the page shows. Roles are defined in [knowledge-spaces](../knowledge-spaces/spec.md).

#### Scenario: A viewer opens the Quality page

- **GIVEN** a user with read permission and without edit permission
- **WHEN** the user opens the Golden questions and Bad cases tabs
- **THEN** the lists are shown, none of **Add golden**, **Import CSV**, row selection, **Edit**, **Delete**, **Replay**, **To golden question** or **Ignore** is offered, and **Open trace** remains available on bad cases

#### Scenario: A viewer calls the API directly

- **WHEN** a user without edit permission sends a request to create, import, edit or delete a golden question, find evidence, promote or ignore a bad case, or start an evaluation
- **THEN** the request is refused and nothing is changed

#### Scenario: The workspace is rate limited

- **GIVEN** a Dify Cloud workspace that is over its knowledge request rate limit
- **WHEN** an editor makes a quality change, for example starts an evaluation
- **THEN** the change is refused, no run is created, and the rate-limit message is shown once

#### Scenario: A viewer opens an evaluation report

- **GIVEN** a user with read permission and without edit permission
- **WHEN** the user opens the Evaluations tab and a report
- **THEN** runs and reports are shown with **View report**, **Run evaluation** is not offered, and the evaluation dialog cannot be opened from the report

## Verification References

- [coverage-gaps.md](./coverage-gaps.md) lists the scenarios that no test fully verifies; every other scenario is referenced by the test that verifies it (`python scripts/check_openspec_coverage.py --report`).
