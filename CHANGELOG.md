# Changelog

## phenomaton 0.10.5

Plain English. The skills, the agents/ briefs, the Delphes reference, the AGENTS.md core and the hylo
blocks are rewritten as direct instructions, one idea per sentence, with the reason as its own sentence
where one is given. No rule, number, tool, argument, field, path or status label changes apart from the
three below. Codex reviewed the rewrite line by line against v0.10.4, and its nine fidelity findings
(a "must" softened to "should", a dropped "pedagogically", an added "only", two scope.json items, and
others) are fixed.

Changed (from a check run on 0.10.4; Codex was asked for its own fix and the two are merged)
- Sensitivity, first pass: before estimating acceptances, list each object's efficiencies and
  misidentification rates with `ScreenExperiment` called with no experiment, since an acceptance
  assumed as a single number hides the detector response the description holds. The check run used placeholder
  acceptances although 0.10.4 named the description.
- Sensitivity: a ranking the first pass leaves open is settled by simulating the competing final states,
  not left unresolved while a generator can run them.
- Delegation, review: a step is closed only once it holds the signal samples and selected yields its skill
  asks for, unless the request narrowed the scope or a blocker prevents them. The check run's root closed
  the sensitivity step with two visible channels unsimulated.
