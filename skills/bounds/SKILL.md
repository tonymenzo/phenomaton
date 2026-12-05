---
name: phenomaton__bounds
description: The existing experimental and indirect constraints on a model, taken from primary sources. Each is written as a constraint entry with the measurement, its source and quote, why it applies, the conversion to the model's parameters and the bound as data, together with the searches that don't apply and the parameter ranges no entry covers.
---

# Bounds

**Sources.** Read every number from its primary source.
That is the experiment's paper, its HEPData record (`HEPDataTable`, cited as `HEPData:ins<id>/v<N>/<table>`), the PDG, or the paper that defines an indirect constraint.
A review can point you to searches, but an entry never cites one.
If a bound is published only as a figure, read it with `DigitizeFigure` from the vector figure in the paper's source (`ArxivSource`), panel by panel with `region`.
Carry the reading uncertainty into the entry.
A raster figure can't be read reliably, so say so.
Search with the research tools so that every query and file is logged.
Keep the files in `external/`, and log the search itself in `external/search.md`.

**Coverage.** Before searching, list what the model itself produces, one row per signature in `external/search.md`.
Cover each production mode, each decay with a fraction that matters, the lifetime regime, the mass range, and the indirect probes its couplings feed.
Include the standard searches for each new state, even where this model's decays differ from theirs.
Every row ends with entries, or with "searched, none found" and the queries you ran for that row.
If part of the search goes to a helper, it can use `agents/bounds-researcher.md` as its brief (`phenomaton__delegation`).

**Applicability.** Compare each search's assumptions with this model, one aspect at a time.
The aspects are production, decay modes and vetoes, lifetime regime, mass range, number of states, quantum numbers and flavour, particle nature, and normalisation.
Particle nature (Majorana or Dirac) changes the width and the final states.
Each candidate becomes an entry that applies, applies after translation, or doesn't apply, with the reason.

**Conversion.**
- A fiducial or model-independent limit applies to any model with that final state. Simulate this model through the search's fiducial cuts and compare. The fiducial definition is the check.
- Before carrying over a limit set in another model's parameters, reproduce it in that model at two points. Until then, it is `pending` in the note.
- Write every step as an equation, from the quantity measured to the model's parameters.

**Entries.** Each entry is `records/constraints/<id>.json`, in the format `phenomaton-constraint/1`.
`CheckConstraints` gives the fields.
- `source` holds the source's versioned `id` (arXiv, DOI or HEPData record), the file in `external/` with its `sha256`, the `quote` the bound is read from (a sentence, a caption or a table row), `where` it is (table, figure or equation) and `cite`.
- `why` says what the search assumed, compared with this model.
- `conversion` is the list of equations. `bound` is one sentence in the model's terms. `domain` is where the bound holds.
- `data` is the bound as numbers in the model's own parameters. Give the observed curve with its excluded side (`above`, `below`, or `inside` for an island), and the expected curve where it is published, or a table. `cl` is its confidence level. The note's figures draw `data`, so it is the bound itself.
- `status` is `published`, `preliminary` or `projected`. Never draw a projection as excluded.

Mark the one or two entries that set the answer with `"leading": true`, and give each a short `name`.
Run `CheckConstraints` until it passes.
Put the gaps, meaning the parameter ranges no entry covers, in the note with the queries you ran.

**Citing your results.** Keep with each result the file the tool wrote (`\cite{file:<path>}`), or the call (`\cite{call:<id>}`, the id your tool result ends with).
For a number only your script computed, keep the script (`\cite{script:<path>}`).
The note and the reply cite each result from there.
If you were spawned by a parent, return your results as `phenomaton__delegation` (Working for a parent) asks.
