---
name: phenomaton__assay
description: The assay of a model, from its Lagrangian to where existing data exclude it and which experiments could see the rest. The result is an assay directory holding the model, its constraint entries, the sensitivity map and a note. Gives the stages, what each delivers and checks, the conventions, and the directory every assay leaves. Load for a full study of a theory.
---

# Assays

| Stage | Delivers | Check | Skills |
|---|---|---|---|
| Build | the verified model, its decay table, lifetimes and cross sections across the parameter space | FeynRules checks and `CheckUFOCouplings` at two points, one with each new coupling off; one width per new coupling against the source paper | `phenomaton__model-building`, `phenomaton__decay-table`, `phenomaton__rates-and-scans`, `phenomaton__nda` |
| Constrain | one constraint entry per measurement weighed, and the excluded region in the model's parameters | `CheckConstraints`; each conversion written out | `phenomaton__bounds` |
| Sensitivity | the first-pass ranking of the final states, then the sensitivity map with each experiment's reach, class and evidence | the reach beside any open published result in the same final state, checked against a published limit when the request asks for a reach (`phenomaton__sensitivity`) | `phenomaton__sensitivity` |
| Report | the note, which opens with the answer, or, when the request asks for no note, the reply, which gives the answer, its status and what is still to check | `BuildNote` for a note; for a reply, each number against its record | `phenomaton__writeup` |

A request for a catalogue of a model stops before Sensitivity.
A request for one stage runs that stage, with a note only if the request asks for one.

**Checks label results.** Mark every result in the answer as `passed`, `failed`, `pending`, `uncalibrated` or `estimate`.
`uncalibrated` is a reach or efficiency not yet checked against a published result.
`estimate` is a number that no checked tool computed.
A conclusion inherits the unresolved checks of its inputs.
Still state the best-supported answer, under explicit assumptions.
Check the numbers the answer rests on by a method, tool or source other than the one that produced them.
The record says who made each check and how.
Another agent taking part is not, by itself, a check.
Only a failed Build check stops the later stages.
While the Build checks run, you may estimate widths, branching fractions and amplitudes from the Lagrangian with the NDA and EDA tools, never with hand-written arithmetic.
Label those estimates pending the checks until the checks pass.

**Report when the question is answered.** Report once every step the question needs is done, or is blocked by something the run can't fix.
Name the blocker in the report.

**Where to spend effort.**
- **Effort follows impact.** Spend effort in proportion to how much a result can move the answer. Note a refinement that can't change the conclusion, and don't pursue it. A quantity the request asks for is never a refinement.
- **Reach against exposure.** Compare a projected reach with the current limit scaled by the exposure, linearly where background-free and as its square root where background-limited. If the gain is far from that, explain why before you report it.
- **The whole range first.** Cover every part of the question across its whole range before refining any one point.
- **Tools compute, scripts arrange.** Report a quantity a tool computes (a width, a cross section, a selection, a limit) as that tool's output, cited to its call. A script may collect, interpolate, convert or plot tool outputs, and may evaluate a tool's formula over a grid, citing the call the formula came from. A script doesn't recompute what a tool computes. A script that checks a tool is cited as the check, not as the result. Write your own calculation only where no tool does it, and say so.
- **State the coverage.** The answer separates three things. What was evaluated, with its result. What is relevant but wasn't evaluated (no description, tool or data), and why it matters. What is out of scope.
- **Reuse what you were given.** Use a model, UFO, table or earlier assay from the request as it is, and check it rather than rebuild it.

## Conventions

Fix the conventions before the stage that uses them starts, because changing one later means redoing every result built on it.
Take the limit method (confidence level and statistic) from the leading published limits the results will be compared with, unless the request sets one.
Choose reference values only after checking that every free coupling stays perturbative over the requested ranges.
`conventions.md` holds definitions and choices (names, normalisations, points, tolerances, the limit method), never a result.
A coupling, formula or size of an effect that you derive or recall goes into `conventions.md` only after a tool check passes, because a later stage converts with whatever it finds there.
Carry unresolved limitations into later work and into the answer.

When you share the work with helpers, `phenomaton__delegation` covers the briefs, the grants, reviewing what comes back and the checks by another agent.

## The assay directory

The assay is its directory, the investigation's own directory at the top of the working directory.
Every result lives in it, written by a tool or by a script kept beside the result, and the note cites each result by its path.
The layout below is the usual one.
Change it if the work needs to.

| Path | Holds |
|---|---|
| `LOG.md` | a `## Status` block (done, running, open, blocked), an `## Open questions` block for decisions that need the user (in a run with no one to ask, the assumptions you took instead), then short dated entries with paths |
| `conventions.md` | parameter names and normalisations, points, tolerances |
| `models/` | the `.fr` files, restriction files, the build driver, the UFO, `checks/expected.json` |
| `tables/` | the census, its validation, NDA estimates and widths, per parent, and the typeset decay table (`phenomaton__decay-table`) |
| `mg5/` | command cards, process directories and logs |
| `external/` | every source read, with `search.md` |
| `samples/` | signal samples and their run cards |
| `experiments/` | your own experiment descriptions and signatures |
| `records/` | `constraints/<id>.json` (the constraint entries), `sensitivity-map.json`, and anything a script computed where no tool does |
| `note/` | the note (`phenomaton__writeup`) |

Each file has one producer, the step that computes it.
Read each file from where that step wrote it.
A rerun replaces the file in place, and `LOG.md` says what changed.
Leave a tool's output where the tool wrote it, because the call that cites it names that path.
To gather results in one place, copy them, or have the tool write there to begin with.
