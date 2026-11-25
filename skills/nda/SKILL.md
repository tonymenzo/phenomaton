---
name: phenomaton__nda
description: Naive-dimensional-analysis estimates of widths and branching ratios with HEPTAPOD's NDA tools, their conventions, and how far to trust them.
---

# NDA estimates

Take estimates from the NDA tools, which record every request, never from hand formulas.
- `EstimateCatalogueNDA` runs on a census from `EnumerateProcesses`, and is the preferred route.
- `EstimateDecayWidthNDA` handles one diagram, or a source's estimate.
- `EstimateDecayWidthFormulaNDA` handles a source's formula.
- `EstimateBranchingRatioNDA` and `EstimatePhaseSpace` cover branching ratios and phase space.

The conventions are these.
Each output's `definitions` and `factors` reproduce its `width_gev`.
Diagrams that differ only in an internal flavour are combined coherently, and others incoherently.
Channels with a massless gauge boson are marked `requires_regulator`, and get their estimates from `lower_estimates` and `pair_mass_y`.

Against exact tree-level widths, the ratio is 0.72 to 1.0 for two-body channels and 0.40 to 0.75 for finite three-body ones.
If an estimate is off by more than a factor of ten, find the reason (an interference, an endpoint, a convention).
If it is off by more than a factor of a hundred, report it as a finding.
Compare across the parameter range, not at one point.
Once an exact value exists, never carry an NDA normalisation into an event count.

**Citing your results.** Keep with each result the file the tool wrote (`\cite{file:<path>}`), or the call (`\cite{call:<id>}`, the id your tool result ends with).
For a number only your script computed, keep the script (`\cite{script:<path>}`).
The note and the reply cite each result from there.
If you were spawned by a parent, return your results as `phenomaton__delegation` (Working for a parent) asks.
