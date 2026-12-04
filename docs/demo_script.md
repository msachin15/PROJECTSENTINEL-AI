# CEO demonstration script

Aim for five to seven minutes. Use Demo Mode if the room network or the API quota is uncertain. Say that out loud. The banner already says the responses are simulated. If you have a key and quota, leave Demo Mode off and say the classification came back from Groq and was then checked against the file.

Have the app open on Overview before you start. The sample files are bundled, so you do not need to hunt through a folder.

## 1. Introduction — about 30 seconds

“This is ProjectSentinel AI. It is a project-control assistant for the kind of Microsoft work we deliver: SharePoint, Microsoft 365, Power Platform, and Azure. It does not replace the project manager. It makes two decisions explicit before we accept extra work.”

## 2. The business problem — about 45 seconds

“A client asks for one more thing after the statement of work is signed. The request sounds small. It may not be in the contract, and it may sit in front of user acceptance testing. We either absorb unpaid work or we miss a date we already gave. The tool separates those two questions: is it in scope, and what does it do to the schedule?”

Use the fictional names. Contoso Healthcare. SharePoint Online migration. No real client data.

## 3. ScopeGuard — about 90 seconds

Open Project Setup. If the project is not already there, create **SharePoint Online Migration** for **Contoso Healthcare**.

Click **Use bundled Contoso sample**, then **Extract scope**.

Point at the six deliverables: libraries, permissions, metadata, version history, UAT, deployment. Point at the exclusion: Power BI, HR, and attendance are outside the agreement. Click **Approve baseline**.

Open ScopeGuard and paste:

> We also need a custom Power BI dashboard for employee attendance, integrated with our HR data. Please include this in the current SharePoint migration project and complete it before deployment.

Click **Analyse request**.

Say: “This is out of scope because the agreement excludes it, not because the word dashboard failed to appear. The quotation on the screen is from the file, with the page number. If the model had invented a sentence, that sentence would be thrown away.”

Click **Generate Change Request**. Type an effort note yourself, for example “5 working days build and 2 working days test, to be confirmed.” Save it. Say: “Nothing has been emailed. This is a draft for us to review.”

## 4. CascadeGuard — about 2 minutes

Open Project Schedule. Click **Use bundled sample schedule**. Leave the start date on 2 November 2026. Calculate and save.

Say: “Eighteen working days, Monday to Friday, finishing 25 November. Weekends are skipped. Public holidays are not in this version, and the page says so. Every task on this single chain is critical.”

Open CascadeGuard. Select the Change Request. Click **Load suggested Power BI activities**. Click **Set T5 predecessors to T4, CR2** so the audience sees UAT wait for both migration and the new test. Tick the confirmation box. Simulate.

Say: “The same calculator now returns 25 working days, finishing 4 December. The difference is 7 working days. The new critical path runs through dashboard development and dashboard testing before UAT. The original task list was not edited. UAT in the baseline still depends only on document migration.”

Point at one mitigation. Say: “These are options, not a new plan. If we want the dashboard in a later phase, we remove it as a predecessor of UAT and run the calculator again. The write-up is not allowed to invent a saving.”

## 5. The whole workflow — about 30 seconds

Open Change Register. Show the request, the classification, and the impact of +7 working days.

“One database. ScopeGuard wrote the request. CascadeGuard wrote the impact against that request. The overview numbers are counts from those rows.”

## 6. Tools — about 30 seconds

“The interface is Streamlit. The schedule maths is Python and NetworkX, not the model. The model is Groq, using GPT-OSS with strict JSON so we can validate the answer. PDF text is extracted locally. The database is SQLite. There is no paid hosting in this version.”

If Demo Mode is on, add: “What you just saw used the deterministic demo path. The live path uses the same screens and the same checks, with Groq writing the first draft of the extraction and the classification.”

## 7. Benefits — about 30 seconds

“We get a written reason before we say yes. We get a date movement we can explain. We keep the original agreement and the original schedule intact while we try alternatives. That is the difference between a chatbot transcript and a project record.”

## 8. Limitations — about 20 seconds

“It does not know public holidays, it does not know who is actually free unless we type that in, and it does not send the client an email. A scanned PDF with no text is rejected rather than guessed. Effort and price stay with the project manager.”

## 9. What could come next — about 20 seconds

“Holiday calendars, real resource loading, and a connector to the schedule tool the delivery team already uses. The boundary stays the same: the model can read and draft, and the schedule engine remains the source of dates.”

## Questions the CEO may ask

**Is the model deciding the delay?**
No. Python walks the task graph. The model only comments after the dates exist, and a sentence that invents a day saving is removed.

**Could it mark something out of scope just because the contract forgot to mention it?**
Not by policy. An explicit exclusion is one case. A change-control clause that requires a Change Request for unlisted work is a second case. If the request is vague, or the agreement is silent, the result is ambiguous and it asks a question.

**How do we know it did not invent a quote?**
Every quotation has to appear on the page it cites. If it does not, that item is dropped. An in-scope decision with no remaining evidence is downgraded.

**Will this email the client?**
No. The communication box is a draft. Sending it is a human action outside this app.

**What happens if Groq is down or we are over the free limit?**
The page tells you. Saved projects stay in the database. Demo Mode can walk the same story without a call, and it is labelled so we do not mix it up with a live review.

**Can we trust it on a real statement of work?**
Use it as a first reading. A person still approves the baseline and types the effort. The sample on screen is fictional and was written so the exclusion is unambiguous.

**Why not ask the model to build the whole plan?**
Because a fluent plan can hide a broken dependency. The graph either has a cycle or it does not. That check is boring and reliable, which is what we want under a delivery date.

**What did it cost to run?**
The demo can run with no API spend. A live extraction is one Groq request against a short agreement, plus one request to classify and one to draft. The schedule calculation does not call the model at all until you ask for mitigation wording.
