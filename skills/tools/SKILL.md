---
name: phenomaton__tools
description: The loadouts (phenomaton, phenomaton-solo), how to choose bundles from the descriptions in your prompt, and the rules for granting them to yourself or a helper.
---

# Choosing tools

There are two loadouts.
- `phenomaton` is the default. It holds every HEPTAPOD bundle. One that needs a program this installation lacks (Mathematica, QGRAF, the background libraries) is not listed in your prompt and cannot be granted here.
- `phenomaton-solo` is the default without the delegation skill, for an agent that works alone.

Your prompt lists the bundles you hold, each with a line on what it is for.
That list is how you choose, and `ToolCatalog(toolkit="heptapod")` gives each tool in a bundle.
You can grant only the bundles you hold, to yourself or to a helper.
Never grant all of them at once.

`GrantToolkits` adds to your own grant with `child="self"`, or to a live helper's.
`Spawn` with `toolkits` grants a new helper its tools.
A helper that lacks a tool asks for it with `RequestToolkits`.
Every grant, whether to a helper or to yourself, includes the `phenomaton` toolkit, which alone serves the procedure skills.
The skills of a newly granted toolkit reach the helper at its next turn.

Before doing a calculation by hand or writing a script, check the descriptions of the bundles you hold for tools that cover it.
Grant yourself the bundles containing the tools you need for the current request or step.
A narrow request takes a few bundles.
Combine bundles for different kinds of work only when that work is under way at the same time.
Grant bundles for later work when that work begins.
A grant only adds, so earlier grants stay.
A grant made during a turn is callable from the next turn.
Wait until then to use the tool rather than replacing it with a calculation by hand.

Add the loop bundles to the grant of whoever computes a loop-induced width or an indirect observable.
Add `diagrams` to the grant of whoever draws Feynman diagrams for a reply or a note.
`DrawDiagrams` given a MadGraph process draws that run's own diagrams, with MadGraph's numbering.
`CheckConstraints` and the note's tools (`InitNote`, `BuildNote`) make up the `phenomaton` writeup bundle.
`BuildFigures`, which executes the note's figures notebook, is its figures bundle.
