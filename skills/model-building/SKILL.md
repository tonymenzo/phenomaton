---
name: phenomaton__model-building
description: Build a BSM model as a FeynRules add-on to SM.fr, compile it to a UFO, and verify with the coupling check that it is the intended model. Lists the silent failures of this toolchain.
---

# Model building

Run `ValidateLagrangian` (unitary gauge, `mass_spectrum` on) until every check passes.
Then compile with `FeynRulesToUFO`, with `vertex_inventory="new_physics"`.
Read the inventory, and import the UFO into MadGraph once before any run.

**Coupling check.** Write `checks/expected.json`.
It gives the expected coefficient of every interaction the physics depends on, in UFO parameter names, with factors of i and symmetry factors included.
Run `CheckUFOCouplings` at the benchmark, and at a point with each new coupling switched off.
Every ratio must be 1 to numerical precision.
The check catches implementation errors.
It doesn't catch a convention misread the same way in both the model and the expectations, so also compare one width per new coupling with the source paper.
An independent reviewer that sees only the specification and the UFO (`agents/model-reviewer.md`) is optional.

These failures are silent.
- A new class index or a name that matches one in SM.fr or MadGraph, ignoring case (`Phi`, `MH`, `a`), replaces the base field. Use indices from 100 and distinctive names.
- A rotation rule that never matches leaves the gauge-basis field, whose terms vanish when vertices are extracted. Match every stored form (`Phi[2]` and `Phi[Index[SU2D,2]]`).
- A Lagrangian assigned with `=` is evaluated while the `.fr` file is read, before the classes exist. A replacement on `LSM` then matches nothing, and the fields stay mixed. Define every Lagrangian with `:=`. `ValidateLagrangian` reports the `=` form as `delayed_definitions`.
- Fermion masses and Yukawas are separate inputs in SM.fr. Change both.
- You can't redeclare a base-model parameter. Change it through an added term, and check that the vacuum and the masses stay where the model puts them.
- Every new coupling needs an interaction order, or MadGraph rejects order `'1'`.
- Exported Python may contain Mathematica-only functions, such as two-argument `ArcTan`.
- MadGraph rewrites a UFO in place when it imports it. Keep the FeynRules output untouched.

**Citing your results.** Keep with each result the file the tool wrote (`\cite{file:<path>}`), or the call (`\cite{call:<id>}`, the id your tool result ends with).
For a number only your script computed, keep the script (`\cite{script:<path>}`).
The note and the reply cite each result from there.
If you were spawned by a parent, return your results as `phenomaton__delegation` (Working for a parent) asks.
