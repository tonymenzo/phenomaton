---
name: phenomaton__rates-and-scans
description: Widths, branching ratios and cross sections with MadGraph5 through MadGraphFromRunCard, and parameter scans, with the traps that make them silently wrong.
---

# Rates and scans

- Write each command card as a file (`mg5/NN_stage/<name>.mg5`), start it with `set automatic_html_opening False`, and pass it to `MadGraphFromRunCard`.
  A grid of masses or couplings is one card with `scan:`, not one card per point. The `mg5` skill gives the syntax.
- For a partial width, run `generate X > ...` with every generator cut off. The cross section it returns is the width in GeV.
  `ComputeUFODecayTable` also gives two-body widths analytically.
- `compute_widths` is only an estimate, and can drop diagrams above two bodies, so integrate each channel.
  When you use it for propagator widths, run it before `generate`.
- Set the width of a particle that is always off shell in the process to zero, because automatic widths can spoil cancellations.
- Constrain the coupling orders to select the topology, and check the diagram count.
- `scan:` is Cartesian, and `scan1:` pairs parameters.
  Check every scan against its expected scaling law.
  Rerun as its own card any point that breaks the law or repeats its neighbour.
- Send long runs to background jobs (`SubmitJob`, `JobStatus`, `JobResult`), about three MadGraph jobs at a time.
- Verify a nested decay chain with `SummarizeLHE`, checking every event's final state and every intermediate with status 2.
- Report the tool's number, cited by its call, with the order, scale and PDF.

**Citing your results.** Keep with each result the file the tool wrote (`\cite{file:<path>}`), or the call (`\cite{call:<id>}`, the id your tool result ends with).
For a number only your script computed, keep the script (`\cite{script:<path>}`).
The note and the reply cite each result from there.
If you were spawned by a parent, return your results as `phenomaton__delegation` (Working for a parent) asks.
