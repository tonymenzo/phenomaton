---
name: phenomaton__scripted-tools
description: Calling the tools from a script you run in your shell, for scans, chains of tools and large outputs. When to do it, how, and the checks that keep a script's numbers as sound as a direct call's.
---

# Calling tools from a script

A script you run in your shell can call the tools you hold.
The call goes through the same path as your own, so it is checked and traced the same way and gets a call id.
Only what the script prints comes back to you.

## When

The aim is not to make as many decisions as possible, or as few.
It is to spend your reasoning on the decisions where it matters.
Most work mixes the two kinds of call.
Call a tool directly when what you do next depends on what it returns.
Script the stretch between two decisions, where each result only feeds the next step.

A script fits these.
- The same tool at many points, such as a width or a cross section over a range of a mass or a coupling.
- A chain where each result only feeds the next call.
- An output too large to read, from which you need a few numbers.
- A search that picks its next point from the last result, such as a bisection for the coupling at which a limit is crossed.
- The same quantity from two tools, compared channel by channel.

A direct call fits these.
- One call, such as a lookup, a search of a generator's settings or a check of one card.
- A tool that scans by itself, as MadGraph does with `scan:` in a command card.
- A step whose result you must read before choosing the next one.

Choosing a model, deciding whether a constraint applies and judging whether a result looks right stay with you.

## How

Never do in a script what you have already done directly, and never do directly what the script is about to do.
Each step runs once.

For a scan, call the tool directly at one point and read the result.
That shows the argument names it takes and the fields its result holds.
Then script the scan, which repeats that one point as a check.

For a chain, do not run the steps by hand first.
Read each tool's arguments with `tb call --describe <Tool>` and from its description, write the script, and run it once.
Have the script print each step's outcome as it goes, so a failure shows which step stopped it.

Write the script in the investigation's `scripts/` directory.
Open it with a comment giving the question it answers, the files it reads and the file it writes.
Put one short comment before each tool call, loop and condition saying what that operation does, as in `# Scan decay rates over selected masses`.
A comment describes the operation. It does not restate the code or explain error handling.
The module is `toolbase_client`.
`toolbase` itself cannot be imported from your Python.
The example uses `ComputeDecayRate`, whose result holds `width_GeV` when `values` is given.
The diagram and the symbols in `values` are an illustration.

```python
# Width of h -> s s against the scalar mass, for the curve in the answer.
# Reads records/h_to_ss_diagram.json and writes records/width_vs_mass.json.
import json
from toolbase_client import call

# The diagram of the direct call
diagram = json.load(open("records/h_to_ss_diagram.json"))

# Scan decay rates over selected masses
rows = []
for ms in [10, 20, 30, 40, 50, 60]:
    # Tree-level width at this mass
    out = call("ComputeDecayRate", diagram=diagram, values={"mh": 125.0, "ms": ms, "kappa": 0.01})
    if not out.call_id:
        raise SystemExit(f"ms = {ms} GeV has no call id, so nothing to cite it by")
    rows.append({"ms_GeV": ms, "width_GeV": out["width_GeV"], "call": out.call_id,
                 "warnings": out.get("warnings", [])})

# Record every point with its call id and warnings
json.dump(rows, open("records/width_vs_mass.json", "w"), indent=1)

# Summarise the scan
widths = [r["width_GeV"] for r in rows]
warned = [r["ms_GeV"] for r in rows if r["warnings"]]
print(f"{len(rows)} points, width from {min(widths):.3g} to {max(widths):.3g} GeV, warnings at {warned or 'no point'}")
```

`call` takes the tool's name as you see it, with or without the toolkit prefix, and its arguments by name.
`call_tool("<Tool>", {...})` takes the arguments as a dictionary instead.
It returns the tool's result as a dictionary.
`out.call_id` is the call's id in the trace and `out.text` is the result as you would have read it.
In a shell script, `tb call <Tool> '<JSON arguments>'` does the same.
It does not replace a direct call.
`tb call --list` lists the tools and `tb call --describe <Tool>` gives one tool's arguments.

## Rules

1. A tool that fails raises `ToolError` and stops the script. Let it. Never catch the error to carry on with the other points.
2. Write the numbers to `records/` with each point's `call_id`, one for every step of a chain, and cite a number from a script by its call, as `\cite{call:<id>}`, exactly as for a direct call. A point with no call id cannot be cited, so stop there.
3. Keep each result's warnings with its point and report them. A warning the script drops is one you never see.
4. Print a summary that would show a mistake. Give the number of points, the range of each quantity and any point that breaks the trend. Read it before using the numbers.
5. In a scan, check that the script reproduces the point you called directly.
6. A session allows a limited number of calls from scripts and runs only a few at a time. Keep a scan to the points the curve needs.
7. Run heavy tools (MadGraph, Pythia, Delphes) one after another, each as small as its question allows.
8. Save each point's result as it finishes, and have the script skip a point already saved, so a rerun after a failure repeats nothing. Delete the saved results when the settings change.
9. A script can call only the toolkit tools you hold. Grant yourself a bundle first, and call its tools from the next turn. A script cannot spawn agents, send messages or grant tools.
