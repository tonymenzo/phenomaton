---
name: phenomaton__decay-table
description: A model's complete tree-level decay table, at one point or across a scan. Covers the census (EnumerateProcesses), its independent check (ValidateProcessCatalogue), NDA estimates, exact widths, the infrared review, PDG and literature context, and the typeset table (DecayTableToLaTeX) the note shows, kept in the assay's tables/.
---

# Decay table

The decay table covers the new states' decays and the Standard Model decays that produce them.
Leave each tool's output in the directory it wrote, under `tables/<parent>/`.
Those files are the decay table.

1. **Scope.** Before running anything, write `scope.json`. It names the model and card (never the restricted `sm` alias), the parents and the multiplicities. It records that conjugate channels are kept separate, the condition `M > sum m`, and the regulator for channels that need one.
2. **Census.** Run `EnumerateProcesses` for each multiplicity, then `ValidateProcessCatalogue`, which rebuilds the list with MadGraph. A disagreement is a bug, and is never waived. Read the exclusion account.
3. **Estimates.** Run `EstimateCatalogueNDA` on each catalogue, lower multiplicities first, and pass those on as `lower_estimates` (`phenomaton__nda`).
4. **Widths.** Compute $1 \to 2$ widths analytically with `ComputeUFODecayTable`. Compute higher multiplicities with MadGraph, one process directory per channel and no generator cuts (`phenomaton__rates-and-scans`). Compare each width with its estimate. `DecayTableToLaTeX` reads the widths from the tools' results (`width_results`, each `ComputeUFODecayTable` result file and each MadGraph run directory). `tables/widths.json` holds only widths that no tool computed.
5. **Infrared review.** Mark each channel `finite`, `requires_regulator` with the reason, or `pending`.
6. **Context.** Gather PDG values and standard references for each parent (`PDGProperty`, `InspireSearch`, `QuoteSource`), and say how each maps onto the tree-level width.
7. **The table.** Run `DecayTableToLaTeX` on the catalogues, the NDA outputs and the width results, writing to `tables/decay-table/`. It gives the leading channels with their diagrams for the note's body, and every channel for its appendix. Rerun it as exact widths arrive. Give `labels` for names the default spelling gets wrong (`{"Zp": "Z'"}`).

Below a few GeV, decays to quarks and gluons are hadronic.
Take them from the data-driven tools, not from perturbative widths.
Use `VectorBosonDecaysFromHadronData` for a vector, and `MesonDecaysToLightStates` and `WeakMesonDecays` for decays to and of mesons.

Across a scan, the census and NDA cover the full grid.
Run MadGraph at the benchmarks, the corners, the thresholds and wherever an estimate fails.
When the work is divided among agents, divide it by parent, not by step, so that one agent reconciles each parent's channels and total width.

Watch for these traps.
- A self-conjugate parent counts a channel and its conjugate in its width. Other parents don't.
- `compute_widths` is an estimate, not a width.
- Light quarks are massless in many UFOs.
- The census is per point.

**Citing your results.** Keep with each result the file the tool wrote (`\cite{file:<path>}`), or the call (`\cite{call:<id>}`, the id your tool result ends with).
For a number only your script computed, keep the script (`\cite{script:<path>}`).
The note and the reply cite each result from there.
If you were spawned by a parent, return your results as `phenomaton__delegation` (Working for a parent) asks.
