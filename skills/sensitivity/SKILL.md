---
name: phenomaton__sensitivity
description: Which experiments see a model, in which regime and how strongly. Covers published model-independent limits applied through their fiducial cuts, screening a signal against HEPTAPOD's experiment descriptions and background libraries (ScreenExperiment), each experiment's reach and class, published analyses for marginal cells (YieldsFromSignature, LimitFromYields), and the sensitivity map.
---

# Sensitivity

An **experiment description** covers one experiment for every final state.
It gives the exposure, the objects with their thresholds, efficiencies and resolutions, the triggers, and the regions (prompt, displaced, far).
Each region is a decay volume with its own response, and a region away from the interaction point has its own background.
Call `ScreenExperiment` with the experiment left empty to list the descriptions.
A **background library** holds Standard Model samples for an experiment's common final states.
The **screen** passes a signal through a description and compares it with the background in the same final state.
The screen is crude by design.
Its marginal factor of 3 is a triage threshold, not a measure of accuracy, so claim accuracy only where a validation supports it.

## The first pass

Start as a phenomenologist would, with an estimate you could defend at a whiteboard, and give it as the first answer.
Before estimating acceptances, get each object's efficiencies and misidentification rates by calling `ScreenExperiment` with the experiment left empty.
A single guessed acceptance hides the detector response that the description already gives.
For every final state the model produces, estimate the signal and the background.
The signal is the production cross section times the branching fractions, the luminosity and an acceptance built from those efficiencies.
The background is the cross section of the leading one or two processes, times their branching fractions, times the fraction that falls in the signal's mass window at the experiment's resolution.
Include the reducible backgrounds, where objects are faked or misidentified (jets as photons, leptons or taus, light jets as b jets), as well as the irreducible ones.
In clean final states the fakes usually dominate.
If a channel's estimate comes out background-free, say which reducible background you ruled out and by what rejection.
The expected limit is then about $2\sqrt{B}$ divided by the selected signal per unit branching fraction.
Rank the final states on it.

Simulation sharpens this estimate where the conclusion needs it.
Keep the estimate in the record beside whatever replaced it.
Every yield record gives the selected signal per unit branching fraction next to its ceiling, which is the cross section times the luminosity times the final state's branching fractions, with the units of each.
A signal above its ceiling, or far from the first pass with no reason, is a unit or normalisation error.
Reject the channel until you find it.

Simulate the signal for the final states that carry the answer, meaning the leading one and any within about a factor of three of it.
A reach or a ranking rests on the selected yield, so these need a real sample.
Take a further step (the screen, a library background, a simulated background, a published analysis) where the first pass leaves the conclusion open, and say in the log which question it settles.
If the first pass leaves a ranking open, settle it by simulating the competing final states.
Don't leave a ranking unresolved when a generator can run them.
Don't simulate a background that the first pass puts below about a tenth of the total.
Write its estimate down instead.
A final state that the first pass puts several times weaker than the leading one keeps its estimate and a line in the note, and gets no further analysis.
A reach covers the final states that carry the published sensitivity.
If it leaves some out, say what fraction of the signal is missing and how far that could move the reach.

## Routes

After the first pass, take these routes in order of cost.

1. If a search publishes a fiducial or model-independent limit for the final state, simulate the signal, apply the search's fiducial cuts and compare. The result is both a constraint entry and that experiment's cell.
2. Otherwise, screen the signal in every experiment and region that the lifetimes reach ($\beta\gamma c\tau$ across the scan).
3. Where a plausible uncertainty or a missing ingredient could change the answer, go further, and only as far as the conclusion needs. First use the published analysis as a signature (its selection, bins, published background and observed counts), apply it with `YieldsFromSignature` and set the limit with `LimitFromYields`. Then use Delphes, and then calibrate against a published benchmark. A description may already carry the signature, and `CheckExperiment` lists them. If it doesn't, write the signature in your own description from the paper, as a declared selection with every cut cited.

Don't screen an experiment that has no description.
Name it in the map and the note as relevant but not evaluated, with what it would reach and the source for that.
Screen every experiment that has a description, whatever the status of its checks.

Run the screen before you make any background sample of your own, whatever the brief or request says.
A brief or request that asks for simulated backgrounds, or for a calibration against a named paper, adds to these routes and doesn't replace them.
If a screen fails (the description or its library can't be read, or the background store isn't set), report it as a blocked step with the tool's error to whoever asked, your parent or the user.
Don't work around it by simulating the library's samples yourself.

## Screening

- Simulate each topology with the event-generator tools.
  Force its decays, generate at unit rate and keep the complete record as HepMC3.
  Use a coarse grid of three to five masses (and $c\tau$ values for a long-lived state) with a few thousand events each, and add points only where the curve needs them.
  Built-in particles with forced decays can stand in for the new states when they reproduce the topology's production and decay kinematics, spin and lifetime.
  The model then supplies the rate.
  A script that draws events from distributions it assumes, instead of a generator, is a diagnostic toy, because those assumptions set the acceptance.
  A toy never provides the signal efficiency of a reach, however its events are stored, screened or labelled.
- `ScreenExperiment(experiment="<id>", ...)` takes the description and its library's samples for the final state, and records the version and every file's hash.
  It returns the efficiency, the background and its composition, and the rate limit.
  Give `resonance` for a decaying state, and `llp` with the PDG ids and $c\tau$ values for a long-lived one.
  Give `signal_rate` only for a real rate.
- Read the background composition.
  A sample with no selected event counts at its 68% CL bound.
  A final state that the library doesn't cover has no background, so its class is optimistic.
  Say so wherever it matters.

## Backgrounds the library lacks

If the answer depends on a background the library doesn't cover, estimate it rather than leave it out, to the precision the conclusion needs.
The screen's background composition shows what the library covers for the final state.
Don't generate a process that is already in it.
Build the estimate yourself, as if no analysis of the final state existed, and label it with its basis.
Do it in two steps.

1. Take the main backgrounds' cross sections from MadGraph, or from a measurement read in this assay, and multiply by an acceptance from a small parton-level run with `ApplySelection`. Make the run large enough to rank channels by signal over background within a factor of a few. Label a cross section you recalled, rather than computed or read, as an estimate, with the factor it could be off by.
2. Run a detector-level simulation only where the conclusion turns on it, such as a ranking that flips within the estimate's uncertainty.

If a published search or measurement in the same final state is available, put its numbers beside your estimate as a check of its size.
It is a check, not the starting point.
Calibrating the estimate against a published analysis, by reproducing its limit with the same pipeline, shows the estimate is sound.
When the request asks for a reach, the reach is the conclusion, so attempt the calibration before you report the reach.
If the calibration doesn't close, still report the reach, mark it `uncalibrated` and give the disagreement you found.
When the request doesn't ask for a reach, name the calibration as the next step.
Keep each simulated sample's cards, seeds, cross section and source.
Validate it against an open measurement where one exists.
If a sample isn't specific to one selection, mark it as a library candidate in its manifest.

## Reach and classes

The rate limit doesn't depend on the couplings.
Each experiment's **reach** is the smallest coupling it sees at each mass.
Compute it without a constraint entry, and always record it and draw it, with its status.
The status is `uncalibrated` until the calibration above closes.
Each experiment's **class** at a point is visible above the marginal factor times the limit, invisible below its inverse, and marginal in between.
Judge it at the largest coupling the constraint entries allow.

## The map

Write `records/sensitivity-map.json` with a script, from the results.
For each description `<id>@<version>` and region, it holds the regime, final state, background source and reach.
It also holds the points, each with its efficiency, rate limit, ratio, class, evidence (`published limit`, `screen`, `published analysis`, `delphes`, `calibrated`), check status and source path.
It lists the experiments not evaluated, the benchmark checks, and the constraint entries the map is drawn over.
The note's main figure draws the exclusions filled (`phenomaton.figures.exclusions`) and each experiment's reach as a line, with the background assumption written on the plot.

Watch for these traps.
- The stock Delphes card drops boosted and non-isolated objects (`references/delphes.md`).
- Never reimplement a published selection from memory.
- A projection scales the background, and says what it assumed.

**Citing your results.** Keep with each result the file the tool wrote (`\cite{file:<path>}`), or the call (`\cite{call:<id>}`, the id your tool result ends with).
For a number only your script computed, keep the script (`\cite{script:<path>}`).
The note and the reply cite each result from there.
If you were spawned by a parent, return your results as `phenomaton__delegation` (Working for a parent) asks.
