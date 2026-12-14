---
name: phenomaton__writeup
description: The Phenomaton note, which reports an assay and is the manual to its directory. InitNote starts it. The note directory shows note.pdf, note.tex and figs/, with everything else in meta/. note.json carries the question, answer, overview, what is still to check, findings and records. The sections carry the body in LaTeX. The constraint entries and the decay table are rendered from their files, and BuildNote checks and builds the note.
---

# Write-up

The note says what was done, why, and what came out, so that a reader can follow and reproduce every calculation from the assay directory.
The records carry the full tables.

**The box.** The note's first page is a box in three parts, which a physicist who never saw the request can understand without reading the rest of the note.
- The question (`question`) restates in a sentence or two what the request asked to be analysed, meaning the theory and what was asked about it.
- The answer (`punchline`) gives, for each object asked about, its result and a number for every quantity the request asks for. Give each number its status as one word in parentheses (`phenomaton__assay`, Checks label results). Commit to the numbers even while a check is pending. Write plain sentences.
  The first sentence states the take-away, meaning the conclusion the request builds toward, with the conditions it holds under, such as a fixed coupling. For a study that ends in a reach, the take-away is the reach against today's limits.
  Then write one sentence for each part of the request, in the request's order.
  Say what was found, not how. The method belongs in the overview, and the conditions in what is still to check.
- The overview (`overview`) comes next. In at most five sentences, it says how the answer was found, with the method, the conditions on it and the check behind it.

Mark the one or two results a reader must take away with `\textbf{...}` or `\emph{...}`, and nothing else.
The box is set in the body weight.
Still to check (`to_check`) lists at most three open checks that could change the answer.
Each names the assumption and which result it would move, not a category such as "calibration".
Leave it empty if no open check could change the answer.
Every caveat and gap goes in the open issues at the end of the Summary.

**Structure.** Organise the note around the question, with its parts in the order the question asks them, each answered where it is established.
If the question has several parts or objects (models, channels, experiments), add an answer table, `answer` in `note.json`, with its `caption`, `columns` and `rows`.
Place it first.
Give it one row per object and one column per quantity asked for, with at most five columns.
Each cell is a short value with its status.
Leave ranges and caveats to the body.
A comparison then follows the table's rows through the body.
Within that, the body follows a phenomenology paper.
It covers the model with a field table labelled `tab:fields`, the estimates, the widths and production, the existing constraints, the simulation, the results with the main figure, and a Summary.
Say each thing once, where it is established.
Say what was computed, with which tool and settings, and how it was checked.
Use the space the analysis needs to say it accurately, and no more, following the story of the calculation.
There is no length target.

**The argument.** The body is one argument that a reader can audit step by step.
Each section opens with what it establishes and why the answer needs it, and ends with the result the next section uses.
Build up each calculation in order, giving its inputs, the method or tool, the result and the check.
Side results and full tables go to an appendix or stay in the records.

**Reading it.** Write the main text for a physicist with ten minutes who hasn't seen the work.
It answers the question and shows the evidence.
Anything the answer doesn't need belongs in an appendix.
State the model explicitly, with its fields, Lagrangian, parameters and the couplings each result depends on, so that a reader can redo any number from the text.
How the work was done (which agent checked what, how a number was corrected, which file holds it) goes in the appendices.
The main text keeps only each number's status.
A paragraph makes one point and opens with it.
A sentence carries at most two or three numbers.
Name the models, regimes and channels in words a reader already knows, not in labels made up during the work.
Write out in the main text only the one or two constraints that set the bound, with a table summarising the rest, which go in the appendix.

**Voice.** Write the note the way a very good phenomenologist writes a paper for colleagues, with the physical intuition up front.
Say why a channel wins, what sets each scale, and which number would change the conclusion, in the order a physicist would reason it out at a blackboard.
Use "we".
State what the evidence supports with the confidence it deserves, and let the argument carry the reader.
The note never reads as a report of the process, a list of caveats or the output of a tool.

**Prose.** Write short declarative sentences in plain words about the physics and the results.
Define a symbol once, where it first appears.
Avoid stacked parentheses and chains of qualifiers.
State each limitation once, where it affects the answer, and never as a general hedge or an instruction to the reader.
Use a list for parallel items and a table for numbers across masses or models, and say in the text what they show.
Give numbers their units, and only as many digits as they deserve.

**Who writes it.** The author writes the sections, the box (question, answer, overview and what is still to check) and the Summary.
The author then edits the whole note once for repetition and consistency.
When helpers produced the results, `phenomaton__delegation` (The note) says who drafts what.

**Reading it as a newcomer.** Once the note builds, it gets a first-time read.
The reader reads the built PDF without the context of the work, and rewrites the note for a newcomer.
When other agents work on the study and the setup allows another one, the reader is a writer that wrote none of the note (`phenomaton__delegation`).
Otherwise you are the reader.
Read the built PDF rather than recalling the sections, and say in the record that the read wasn't independent.
The reader simplifies, explains the physics step by step for a newcomer in the voice above, and makes the figures clear.
Each figure shows one point, with labelled axes and the answer visible at a glance, redrawn from the records where needed.
The reader may cut, reorder, merge, rewrite the prose, remake figures and move material to the appendices.
The reader may not change a number, or drop the citation of a result it keeps.
It keeps every number in the punchline and the answer table unless whoever holds the question agrees to drop it, and it records those fields before and after.
It checks that each step follows from the one before, the prose and the reading rules above, repetition, every number against its record, and that figures and tables are legible and near their text.
It records the main text's word count before and after, and what it rewrote, moved or cut.
It records which numbers it checked against their records itself, and which it took from another agent's check.
It records each number that doesn't match its record, with the claim, the record and the record's value.
If a problem is in a field the reader may not edit, such as a constraint entry, it sends the problem back with the fix it needs.
Resolve every number the read reports before delivery, either by correcting the text from the record or by rerunning the step that produced it.
Put any number that can't be resolved in the open issues, and build the note again.

**The directory.** The note directory shows a reader three things, `note.pdf`, `note.tex` and `figs/`.
Everything else is in its `meta/` directory.
That holds `note.json`, `sections/`, `figures.py` with its notebook, the files the build leaves, and every working file of yours, such as a reader's report, a check or a helper script.
Put nothing else beside `note.pdf`.
`note.tex` is the build's, with the sections set in it, so edit the files in `meta/` and never `note.tex`.
An earlier note that keeps these files beside `note.tex` still builds as it is.

**Building it.**
1. `InitNote` writes `meta/note.json`, one file per section under `meta/sections/`, each saying what it holds, and an empty `figs/`. Rename, merge or drop sections as the work needs.
   A section marked `"appendix": true` is set in the appendix. Use it for detail the main text points to (selection inputs, background arithmetic, scans). Keep requested calculations in the note this way rather than moving them out.
   A run-in heading (`\paragraph{...}`) ends with a colon, not a period.
2. Fill in `note.json` and the sections. A section file has no preamble or bibliography. Cite with `\cite{key}` from `references`, and use the class's units (`\GeV`, `\TeV`, `\invfb`, `\BR`).
   Cite the source behind each result that the punchline, the answer table and the main figure rest on. Cite it once, where the result is established, not on every repetition.
   Cite the call the result came from, not earlier attempts. Put the calls of one tool behind one result together in one `\cite`, which the build sets as one entry.
   A result a tool computed cites that tool call, even when a script then read, combined or plotted it. Cite the call and the script together in one `\cite`, the call first.
   A script alone is the citation only for a step no tool does.
   A note with a trace cites the tool calls its results came from, and the build stops if it cites none.
   Cite a result by the file it is in, as `\cite{file:<path>}` with the path from the sandbox. The build finds what wrote the file, whichever agent did, from the tool call, or else the script or the edit.
   You can also cite a tool's result as `\cite{call:<id>}`, with the id the tool result ends with (`[toolbase call <id>]`), and a script as `\cite{script:<path>}`.
   The build adds each citation to the references as a box. A call shows its tool, version, agent, arguments and files. A script shows its hash and the command that last ran it.
   Write an estimate as its scaling law, then its value at the benchmark, using `\phscale{x}{x_0}{p}` for the factor $(x/x_0)^p$. For example, `$\Gamma \approx \Gamma_0\,\phscale{m}{m_0}{p}$`, with the benchmark's $\Gamma_0$, $m_0$ and $p$.
3. The constraints section names the entries' directory, `"constraints": "records/constraints"`, relative to the assay directory. After the section's own text, the build writes each entry (measurement, source and quote, why it applies, the conversion as equations, the bound), and one line for each search that doesn't apply. The section's own text says how the search was done and what no entry covers.
   An entry that applies to several models gives each model's conversion, labelled. Its quote is the source's sentence with its math, or a HEPData row written as `column = value`.
   Mark only the one or two bounds that set the answer with `"leading": true`, and give each a short `name` (experiment, process and exposure in a few words). The main text then gives each one as its name, citation, bound and domain. The build puts every entry in full, with the searches that don't apply, in an appendix. Keep each leading entry's `bound` to one plain sentence, because the main text prints it as written.
4. The widths section names the decay table, `"decay_table": "tables/decay-table"` (`phenomaton__decay-table`). The build adds the leading channels with their diagrams there, and every channel in an appendix.
5. `BuildNote` checks and compiles the note. Fix what it reports, then read the PDF. Never edit `note.tex` or the class.

**note.json.** Text fields are LaTeX, with math in `$...$`.
The same holds for the constraint entries' `name`, `measurement`, `why`, `bound` and `domain`.
Leave `authors` empty, because the user's author file supplies them, and never invent one.
`prepared_with` comes from the harness.
`findings` gives at least one finding per plan step, each with `stage`, `text`, `result`, `gate` (`passed`, `failed`, `pending`, `uncalibrated`, `none`) and its `record`.
The build lists them in the appendix, under Checks by step.
`records` maps every number to the file or source that holds it, with its `kind` (`computed`, `published`, `user`, `estimate`).
`open_issues` says what wasn't checked and what that affects.
`provenance` gives the tools, the artifacts and the commands that rerun everything.
When the build finds the run's trace, the trace replaces the listed tools.
The example in `examples/leptoquark/` shows the form.

**Diagrams.** Where the text relies on a diagram, draw it with TikZ-Feynman from `templates/feynman.tex`.

**Figures.** Choose the few figures that would convince a skeptical reader that the work is correct.
Show the answer itself and the checks it rests on, such as a validation against a published result or a scan against its scaling law.
Each figure makes one point, and its caption states that point first.
- Make it legible in print. Draw it at the size it is shown (the style's 6 in is the text width), with text no smaller than the style's. `save` warns below 8 pt.
- Keep it uncluttered, with at most about five curves per panel, the legend clear of the data, and the same colour for the same model or channel in every figure.
- Give the axes units. Put a quantity that spans decades on a log scale. Draw a quantity over its whole range, with today's bound and the reach on the same axes.
- Put figures and tables at the tops of pages (`[t]`, or no option), each after the paragraph that first refers to it, spread through the text rather than stacked.

The figures come from `note/meta/figures.py`, a script with one cell per figure in the note's order (`# %%`).
Above each figure's cell, a `# %% [markdown]` cell says what the figure shows and which records it reads.
The script reads records only, and simulates nothing.
`BuildFigures` executes it from the note directory into `note/meta/figures.ipynb`, which the reader opens to inspect every figure.
`BuildNote` checks that each figure in the note comes from it.
Use `phenomaton.figures` in it, calling `use()` and then `save(fig, 'figs/<name>')`, and include the figure in a section as `figs/<name>`.
`figs/` holds only the figures the note shows.
`exclusions(ax, '../records/constraints', x, y)` fills each entry's excluded region from its data.
Look at every PNG before building.
