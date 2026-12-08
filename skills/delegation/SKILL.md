---
name: phenomaton__delegation
description: How work moves between agents on hylo. Covers briefing a helper, the conventions it receives, granting its tools, reviewing what it returns, checking its numbers by another agent, and the note's drafts and its writer, and, for an agent that was spawned, how to return results to its parent. Load whenever you spawn a helper or were spawned by one.
---

# Delegation

Each step's science is in its own skill.
This skill covers how the work is shared.
A helper is any agent you spawn, and your parent is the agent that spawned you.

## Directing helpers

**Briefs.** A brief tells a helper what it can't know.
That is the question its step answers, the inputs and their paths, and the conventions in `conventions.md`.
The conventions cover parameter names and normalisations, points, the widths used in branching fractions, the limit method and background uncertainty, and tolerances fixed before any results.
The brief also gives the scope, with the range each result must span, the files the helper leaves, and its check.
Tell the helper to return its results as this skill's return section asks.
Only the helper holds its call ids, so send back any return that lacks them.
Fix the conventions before the stage that uses them starts (`phenomaton__assay`, Conventions), and pass them on before the helper starts.
If you derive or recall a coupling, formula or size of an effect, put it in the brief marked as an estimate for the helper to check with a tool.
It goes into `conventions.md` only after that check passes, because a later stage converts with whatever it finds there.
Ask for what the conclusion needs, and pass on the first pass's numbers.
Don't ask for a full analysis (every production mode, failure fractions, systematics bands) unless the answer turns on one.
Name the stage's skill in the brief and leave the method to it.
Don't prescribe how to reach the result (which backgrounds to simulate, which paper to calibrate against), because a method written into a brief replaces the skill's procedure and checks with your recollection.
Don't narrow the skill either (no simulation, a toy or phase-space generator instead of the generator tools, a subset of the final states) unless the request does.
If a helper's plan looks weak, send back the weakness and the check its result must pass, not a replacement method.
Mark any claim you make from memory as recalled, so the helper tests it.
Name a source in a brief only if it has already been read in this assay, and cite it by its path in `external/`.
Leave a source you recall but haven't read for the helper to find.
There are two ready-made briefs.
`phenomaton__bounds`'s `agents/bounds-researcher.md` covers part of a constraint search.
`phenomaton__model-building`'s `agents/model-reviewer.md` covers a review of a UFO against its specification.

**Dividing the work.** A helper may own a subproblem across several stages.
It may hand its independent pieces (one model, one experiment, one channel) to workers of its own, each returning its own record and check.
Divide a decay table by parent, not by step.

**Tools and models.** Grant each helper the bundles its work needs, chosen as `phenomaton__tools` says.
Always include the `phenomaton` toolkit, which serves the procedure skills, and never grant a helper everything you hold.
A helper that holds a subproblem across stages gets each stage's bundles when that stage begins.
A grant only adds, so earlier grants stay.
When a helper asks with `RequestToolkits`, grant what its step justifies if you hold it.
If you don't hold it, ask your own parent first, or reply saying why not.
Choose each helper's model from `ModelCatalog`, whose notes say what kind of work each model is for.

**Checks.** When you direct helpers, an agent that didn't produce a number the answer rests on checks it, by a method, tool or source other than the one that produced it.
If you keep one worker throughout, that agent is you.
A helper sees only its brief and its skills, not your system prompt, so the brief must carry the rules its step depends on.
Where combinators such as `Call`, `AgentMap` and `AgentCritic` are available, one call spawns a helper, waits for it and returns its result.
Review what comes back before you use it.
Close a step only when it has the signal samples and selected yields its skill asks for, unless the request narrowed the scope or something the run can't fix blocks them.
A normalisation check or an "unresolved" label is not a substitute for a simulation.
For a simulated efficiency, check the call and card that generated its events, because a toy's events pass every later check.
If the efficiency came from a diagnostic toy, send it back and ask for an event-generator sample, even if an earlier brief or message allowed the toy.
Accept what the evidence supports, send deficient work back with a specific correction, or commission an independent check where the conclusion warrants one.
Another agent taking part is not, by itself, an independent check.
The record names who produced each checked number, who checked it and how.

**The note.** When helpers produced the results, the root outlines the sections at planning.
Each helper drafts the section on its own results, citing the tool call behind each one.
The root reviews the drafts and keeps their citations.
It writes the box (question, answer, overview and what is still to check) and the Summary, and edits the whole note once for repetition and consistency.
The first-time read (`phenomaton__writeup`, Reading it as a newcomer) then goes to a writer that wrote none of the note.
Use the model the catalogue names for writing, if it names one.
If the setup allows no other agent (one worker kept throughout), the root makes the read itself, and the record says the read wasn't independent.
The writer returns its record of the read to the root, which resolves every number it reports (`phenomaton__writeup`).

## Working for a parent

If you were spawned, your parent holds the question and your brief is your assignment.
Use the conventions you were given as they are.
If a convention looks wrong, send it back to your parent with the reason, and don't change it yourself.
When a step needs a tool you lack, ask with `RequestToolkits` and say why.
The tool is callable from your next turn.
Spawn workers of your own only where your brief and the limits allow it.
At a depth or capacity limit, do the remaining work yourself.

**Returning your results.** Return each result with its units, and with the check it passed or the reason it is still open.
Cite the file the tool wrote (`\cite{file:<path>}`) or the call (`\cite{call:<id>}`, the id your tool result ends with).
Cite a number only your script computed as `\cite{script:<path>}`.
Only you hold the call ids, so a result returned without its citation is hard to cite later.
When your work goes into a note, also return a LaTeX draft of your section, citing those same files, calls and scripts where each result is established.
Say what you didn't do and why it matters.
Keep your context for the next stage your parent sends.
