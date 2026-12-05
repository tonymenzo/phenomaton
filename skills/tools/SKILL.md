---
name: phenomaton__tools
description: The loadouts (phenomaton, phenomaton-oneloop, phenomaton-solo), the bundles each kind of work needs, and the rules for granting them to yourself or a helper.
---

# Choosing tools

There are three loadouts.
- `phenomaton` is the default.
- `phenomaton-oneloop` is the default plus `oneloop`, `oneloop_martin`, `looptools`, `packagex`, `martin` and `martin_run`. Use it for a request that needs loop-induced decays, indirect observables or running couplings.
- `phenomaton-solo` is the default without the delegation skill, for an agent that works alone.

On hylo, the root's loadout is the ceiling for every grant.

`ToolCatalog` lists the toolkits you hold and their bundles.
`Spawn` with `toolkits` grants a new helper its tools.
`GrantToolkits` adds to a live helper's grant, or to your own with `child="self"`.
The skills of a newly granted toolkit reach the helper at its next turn.
A helper that lacks a tool asks for it with `RequestToolkits`.
Every grant, whether to a helper or to yourself, includes the `phenomaton` toolkit, which alone serves the procedure skills.
No grant is ever the whole ceiling.
A grant follows the work its holder is doing now.
At the start of each stage, grant the bundles that stage needs.
Combine the profiles below only for kinds of work that are under way at the same time.
Grant a later stage's bundles when that stage begins, never earlier.
A grant only adds, so earlier grants stay.
A grant made during a turn is callable from the next turn.

| Work | HEPTAPOD bundles |
|---|---|
| Build | `feynrules`, `ufo`, `processes`, `process_validation`, `nda`, `ufoform`, `form`, `algebra`, `eda`, `wolfram`, `mg5`, `jobs`, `pdg`, `logging` |
| Decay table | `ufo`, `processes`, `process_validation`, `nda`, `hadrons`, `ufoform`, `mg5`, `jobs`, `pdg`, `literature`, `inspire`, `logging` |
| Constrain | `hadrons`, `literature`, `inspire`, `hepdata`, `pdg`, `logging` |
| Sensitivity | `mg5`, `jobs`, `event_gen`, `events`, `pythia`, `pythia_cpp`, `analysis`, `truth`, `selection`, `experiment`, `screen`, `delphes`, `rivet`, `pdg`, `inspire`, `hepdata`, `logging` |

Add the loop bundles to the grant of whoever computes a loop-induced width or an indirect observable.
`CheckConstraints` and the note's tools (`InitNote`, `BuildNote`) make up the `phenomaton` writeup bundle.
`BuildFigures`, which executes the note's figures notebook, is its figures bundle.
