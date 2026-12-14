"""Start and build a Phenomaton note, and check its constraint entries.

Thin tool wrappers around ``phenomaton.note``; the same operations are available from the shell as
``python -m phenomaton.note``.
"""

import json
import os
import sys
from pathlib import Path
from typing import List, Optional

from orchestral.tools.base.tool import BaseTool
from orchestral.tools.base.field_utils import RuntimeField, StateField

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from phenomaton import note  # noqa: E402


def _inside(base_directory: str, rel_or_abs: str) -> Optional[str]:
    base = os.path.realpath(base_directory)
    full = os.path.realpath(os.path.join(base, rel_or_abs))
    if full != base and not full.startswith(base + os.sep):
        return None
    return full


class InitNoteTool(BaseTool):
    r"""
    Start an assay's note: write meta/note.json and a suggested section file for each part of the plan under
    meta/sections/, each saying what it usually holds, and make figs/ for the figures. The note directory shows a
    reader only note.tex, note.pdf and figs/; note.json, the sections, figures.py and any working file of yours
    (a reader's report, a helper script) go in its meta/. BuildNote typesets the rest from note.json, the same in every note: the
    masthead, the overview box opened by the punchline, the Summary's table of results and open issues, the
    appendix of provenance and records, and the references. The body is yours: rename, merge, split, reorder
    or add sections; the build writes each file's heading from its title in note.json, so a file opens with its text
    and uses \subsection (or \section only for a further top-level section); add packages and macros in note.json.

    Input:
        note_dir: The note directory to create, relative to base_directory, the note directory of the study it reports (<study>/note), not a bare note/.
        plan: The assay's stages in order, from Build, Constrain, Sensitivity.
        assay_id: The assay's id.
        kind: The assay's mode (assay for a full assay, catalogue), or a single stage's name.

    Output (JSON): note.json and the section files written.
    """

    note_dir: str = RuntimeField(description="Note directory to create, relative to base_directory")
    plan: List[str] = RuntimeField(description="Assay stages in order: Build, Constrain, Sensitivity")
    assay_id: str = RuntimeField(description="The assay's id")
    kind: Optional[str] = RuntimeField(default=None, description="The assay's mode: assay (full) or catalogue")
    base_directory: str = StateField(description="Base sandbox directory")

    def _run(self) -> str:
        d = _inside(self.base_directory, self.note_dir)
        if d is None:
            return self.format_error(error="Access Denied", reason="note_dir escapes base_directory")
        bad = [t for t in self.plan if t not in note.TYPES]
        if bad:
            return self.format_error(error="Unknown Type", reason=f"{bad} not in {note.TYPES}")
        try:
            out = note.init(d, list(self.plan), self.assay_id, self.kind)
            out['note'] = os.path.relpath(out['note'], os.path.realpath(self.base_directory))
            return json.dumps(out)
        except FileExistsError as exc:
            return self.format_error(error="Note Exists", reason=str(exc),
                                     suggestion="Edit the existing note.json, or start in another directory")


class BuildNoteTool(BaseTool):
    """
    Check and build an assay's note: validate meta/note.json and the section files, write note.tex with the
    Phenomaton layout (the sections set in it), compile it to note.pdf, and read the log. The class, the logo,
    LaTeX's own files and the preview go in meta/. An error in a section is reported at that file's own line. It stops only for what would break the note: a plan
    step without a finding, a finding whose record is not in the records table, a record path that does
    not exist, placeholder text, a text field with unescaped % & # _ ^ outside math, a preamble in a section
    file, a package that would change the layout, a LaTeX error, or an undefined reference or citation.
    Advice (a plan step no section is marked as) and wide lines are reported without stopping it; ok is
    true when the PDF is built clean of errors. Look at the preview of page 1 before reporting the note.
    What prepared the note (harness and models) comes from the harness when it says: hylo's run record
    (.hylo/run.json in the sandbox) or PHENOMATON_HARNESS and PHENOMATON_MODELS; note.json's
    prepared_with counts only when neither exists. The report's prepared_with says which was used.
    The tools and toolkit versions come from the run's toolbase trace when one is found (the run record's
    trace, else TOOLBASE_TRACE_DIR, else note.json's "trace"), and provenance.tools is then ignored. Cite the
    tool call behind each result the punchline, the answer table and the main figure rest on, as
    \\cite{file:<path>} for the file the tool wrote or \\cite{call:<id>} with the id the tool's result ends with
    ([toolbase call <id>]), where the result is established; the build typesets each cited call in the references as a box with its tool, version,
    agent, arguments and output files, fails on an id the trace does not hold, and advises when a cited
    output has changed since the call. note.json's cite_args, {tool: [argument names]}, picks the arguments
    a box shows. A result a script of the run computed is cited as \\cite{script:<path>}, the path from the
    sandbox; its box gives the script's hash and the command that last ran it. A script that works on a tool's
    output is cited together with the call that made that output, in one \\cite.

    Input:
        note_dir: The note directory (holding meta/note.json), relative to base_directory.
        root: The directory record paths are relative to, relative to base_directory (default: the note
            directory's parent, the assay directory).
        check_only: Validate without compiling.

    Output (JSON): ok, the findings or the compile report (pdf, pages, errors, warnings, advice, preview,
        prepared_with with its source, trace with its directories, call count and the calls cited).
    """

    note_dir: str = RuntimeField(description="Note directory (holding meta/note.json), relative to base_directory")
    root: Optional[str] = RuntimeField(default=None, description="Directory record paths are relative to")
    check_only: Optional[bool] = RuntimeField(default=False, description="Validate without compiling")
    base_directory: str = StateField(description="Base sandbox directory")

    def _run(self) -> str:
        d = _inside(self.base_directory, self.note_dir)
        root = _inside(self.base_directory, self.root) if self.root else None
        if d is None or (self.root and root is None):
            return self.format_error(error="Access Denied", reason="a path escapes base_directory")
        if self.check_only:
            advice = []
            findings, _ = note.check(d, root, advice)
            return json.dumps({'ok': not findings, 'findings': findings, 'advice': advice})
        out = note.build(d, root)
        base = os.path.realpath(self.base_directory)
        for k in ('pdf', 'preview'):
            if out.get(k):
                out[k] = os.path.relpath(out[k], base)
        if out.get('trace'):
            out['trace']['dirs'] = [os.path.relpath(x, base) if x.startswith(base + os.sep) else x
                                    for x in out['trace']['dirs']]
        src = (out.get('prepared_with') or {}).get('source', '')
        if os.path.isabs(src) and src.startswith(base + os.sep):
            out['prepared_with']['source'] = os.path.relpath(src, base)
        return json.dumps(out)


class CheckConstraintsTool(BaseTool):
    """
    Check a directory of constraint entries (phenomaton-constraint/1), one JSON file per measurement weighed
    against the model: measurement; source (id: its arXiv, DOI or HEPData identifier; file kept in the assay,
    its sha256, the quote the bound is read from, where, cite); applies ("yes", "after translation", "no"); why;
    status ("published", "preliminary", "projected"); cl (optional); and for an entry that applies, conversion
    (a list of LaTeX equations from the measured quantity to the model's parameters), bound (one sentence in the
    model's terms), domain, and data, the bound as numbers in the model's own parameters: {"x", "y", "units",
    "excluded": "above"/"below"/"inside", "curve": [[x, y], ...], "expected" (optional, the same form),
    "domain": {"x": [lo, hi]}}, or a table {"columns", "rows", "excluded"}. An entry
    that does not apply needs only its measurement, source and why. BuildNote renders a section's entries when
    the section names the directory ("constraints": "records/constraints"), and phenomaton.figures.exclusions
    draws their curves. The check is the one BuildNote makes, so entries that pass also build, the LaTeX of
    every text field and conversion included, and each source.cite is checked against the references of the
    assay's note when it has one. Fix a problem in the script that writes the entries, so a rerun keeps it.

    Input:
        constraints_dir: The directory of entries, relative to base_directory.
        root: The assay directory the source files are relative to, relative to base_directory (default: the
            entries directory's grandparent, the assay directory for records/constraints).

    Output (JSON): ok, the problems, and per entry its id, applies and whether it has a curve.
    """

    constraints_dir: str = RuntimeField(description="Directory of constraint entries, relative to base_directory")
    root: Optional[str] = RuntimeField(default=None, description="Assay directory source files are relative to")
    base_directory: str = StateField(description="Base sandbox directory")

    def _run(self) -> str:
        from phenomaton import constraints, note
        d = _inside(self.base_directory, self.constraints_dir)
        root = _inside(self.base_directory, self.root) if self.root else (
            str(Path(d).parent.parent) if d else None)
        if d is None or root is None:
            return self.format_error(error="Access Denied", reason="a path escapes base_directory")
        problems = note.check_constraints(d, root)
        try:
            entries = [{'id': e['id'], 'applies': e.get('applies'), 'curve': 'curve' in (e.get('data') or {})}
                       for e in constraints.load(d)] if os.path.isdir(d) else []
        except ValueError:
            entries = []
        return json.dumps({'ok': not problems, 'problems': problems, 'entries': entries})


class BuildFiguresTool(BaseTool):
    """
    Build a note's figures notebook: execute note/meta/figures.py, a script with one cell per figure (cells marked
    `# %%`, with a `# %% [markdown]` cell above each saying what the figure shows and which records it reads),
    and write figures.ipynb beside it with each cell's output and figures. It runs in its own process, from
    the note directory (so a cell saves to figs/ and reads ../records), with matplotlib, numpy and phenomaton
    importable; the cells read records only and
    simulate nothing. BuildNote checks that each figure in the note comes from a cell of this notebook.

    Input:
        script: The figures script, relative to base_directory (usually <study>/note/meta/figures.py).

    Output (JSON): ok, the notebook path, the number of figures, the error of the first failing cell, and the
        legibility warnings `phenomaton.figures.save` printed.
    """

    script: str = RuntimeField(description="Figures script (percent-format cells), relative to base_directory")
    base_directory: str = StateField(description="Base sandbox directory")

    def _run(self) -> str:
        import subprocess
        s = _inside(self.base_directory, self.script)
        if s is None:
            return self.format_error(error="Access Denied", reason="the path escapes base_directory")
        if not os.path.isfile(s):
            return self.format_error(error="Not found", reason=f"{self.script} does not exist")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([_ROOT] + [p for p in [os.environ.get('PYTHONPATH')] if p]),
                   MPLBACKEND='Agg')
        try:
            r = subprocess.run([sys.executable, '-m', 'phenomaton.notebook', 'build', s], capture_output=True,
                               text=True, timeout=900, env=env, cwd=os.path.dirname(s))  # the build picks its own directory
        except subprocess.TimeoutExpired:
            return self.format_error(error="Timeout", reason="the figures took more than 15 minutes; they should "
                                                             "read records only")
        try:
            out = json.loads(r.stdout[r.stdout.index('{'):])
        except ValueError:
            return self.format_error(error="Build failed", reason=(r.stderr or r.stdout)[-2000:])
        base = os.path.realpath(self.base_directory)
        out['notebook'] = os.path.relpath(out['notebook'], base)
        out['warnings'] = [l for l in r.stderr.splitlines() if l.startswith('phenomaton.figures:')]
        return json.dumps(out)
