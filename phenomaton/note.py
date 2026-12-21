r"""The Phenomaton note: one layout, filled from data.

A note reads like a short phenomenology paper: the masthead and the box (the question restated, the answer with how it
was found, and the checks still open that could change it); an
optional answer table (the answer laid out as the question asks, e.g. a row per model for a comparison); the
sections the author writes, organised around the question; a Summary, the author's text followed by the open
issues; an appendix with the checks by step (the findings), the provenance and records; the references. It is a
directory
that shows a reader three things, with everything else in meta/:

  note.pdf          the note
  note.tex          its LaTeX source, written by the build with the sections set in it
  figs/             the figures the sections include
  meta/             what the note is built from, and what the build leaves:
    note.json         title, question, punchline, overview, to_check, authors, what prepared it (harness, models),
                      answer (optional: caption, columns, rows), findings, open issues, provenance, records,
                      references, the sections (title and file) in order, the summary's file, any extra packages
                      and macros
    sections/*.tex    the body, in LaTeX, and summary.tex
    figures.py        the figures' script, and figures.ipynb, its executed notebook
                      the class, the logo, LaTeX's own files, the preview of page 1, and any working file of the
                      author's (a reader's report, a helper script)

An earlier note, with note.json, sections/ and figures/ beside note.tex, is built as it is.

A section may also name a directory of constraint entries (`"constraints": "records/constraints"`, relative to the
assay directory; phenomaton.constraints gives the format). The build checks them and writes each after the
section's own text: the measurement, why it applies, the conversion to the model's parameters as equations, and
the bound; the searches that do not apply get one line each.

A section may likewise name a decay table written by HEPTAPOD's DecayTableToLaTeX (`"decay_table":
"tables/decay-table"`): the leading channels, with their diagrams, follow the section's text, and every channel is
listed in an appendix, Decay channels.

What prepared the note (the harness and the models) is the harness's to say, not the author's. The first of these
that exists fills it, and the build reports which:
  1. a run record, `.hylo/run.json`, in the note directory or any directory above it (hylo keeps one in the
     root agent's sandbox; `.conjure/run.json` before hylo 0.3.0), or the file named by HYLO_RUN_RECORD;
  2. the environment: PHENOMATON_HARNESS (e.g. "Codex 0.50") and PHENOMATON_MODELS (comma-separated), for a
     harness that keeps no run record;
  3. note.json's own `prepared_with`.

The tools the run used, and the toolkit versions the masthead lists, come from the run's toolbase trace when there
is one (phenomaton.trace says where it is looked for), and note.json's `provenance.tools` is then ignored; without a
trace they come from `provenance.tools`. A result cites the tool call behind it as \cite{call:<id>}, with the id a
tool result ends with (`[toolbase call <id>]`); the build resolves each in the trace and adds it to the references
as a tool-call box (the tool, toolkit and version, the agent and time, the salient arguments, the output files
with short hashes, a short result). `cite_args` in note.json, {tool: [argument names]}, chooses a tool's
arguments; otherwise the box shows the first few scalar ones. A result a script of the run computed cites the
script as \cite{script:<path>}, its path from the sandbox or the assay directory; its box gives the script's hash and
the command that last ran it, from the trace's commands.jsonl (written by hylo). A tool's result may also be
cited by the file it is in, \cite{file:<path>}: the build finds what wrote it, of any agent: the tool call whose
recorded outputs include it or an archive it was unpacked from, else the command in the trace's commands.jsonl
that wrote it (boxed as the script it ran, or the inline code or edit that did), else the tool call given a
directory holding it (an output directory, a UFO) while it was written. A file nothing in the trace wrote is a
finding.

The authors, likewise, are the user's to say. The first that exists gives them:
  1. the author file named by PHENOMATON_AUTHORS, else ~/.config/phenomaton/authors.yaml (AUTHORS.example.yaml
     at the top of the toolkit is the template): each author's name, affiliations (one per line in the note),
     and optionally email and ORCID;
  2. note.json's own `authors`, names or the same records.

`build` checks the data, writes note.tex from it with the class phenomaton-note (copied into meta/ with the logo,
never edited), compiles it with LaTeX's files kept in meta/, and reads the log.

The build refuses only what breaks the note's contract or its compilation:
  - a plan step (Build, Constrain, Sensitivity) without a finding, or no summary text;
  - a finding whose record is not in the records table, or a record path that does not exist (relative to the
    assay directory, the note directory's parent, unless --root says otherwise);
  - a constraint entry with a problem (its source file missing or changed, no quote, an applying entry without
    its conversion, bound, domain or data);
  - with a trace of the run, a note that cites none of its tool calls (tools that produced results but are never
    cited are advice when some are);
  - a \cite{call:<id>} that names no call of the trace, or any call: citation without a trace; a \cite{script:<path>}
    that names no file under the run; a \cite{cmd:<id>} (a command is cited by the script it ran). A cited call's
    output file that is gone or whose sha256 differs from the record, a cited script with no recorded run, and one
    edited after its last run are advice;
  - text left as init's placeholder;
  - a text field that would break the layout: unescaped % & # _ ^ outside math, unbalanced braces or dollars;
  - a section file with a preamble (\documentclass, \usepackage, \begin{document}) or a bibliography, and
    a package that would change the layout;
  - after compiling, a LaTeX error or an undefined reference or citation.
Everything else is the author's: section titles, their number and order, \section and \subsection inside a
file, extra packages and macros (`packages`, `macros` in note.json). The build gives advice where a plan step
has no section of its type, and warns of lines more than 6 pt too wide; neither stops it.

CLI
  python -m phenomaton.note init  <dir> --plan Build,Constrain,Sensitivity [--assay ID] [--kind assay]
  python -m phenomaton.note check <dir> [--root DIR]
  python -m phenomaton.note build <dir> [--root DIR]          # writes note.tex, note.pdf, meta/note-p1.png
  python -m phenomaton.note constraints <dir> [--root DIR]    # checks a directory of constraint entries
"""
import argparse
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from phenomaton import __version__
from phenomaton import constraints as _constraints
from phenomaton import software
from phenomaton import trace as _trace

ASSETS = Path(__file__).resolve().parent / 'note_assets'
META, FIGS = 'meta', 'figs'


def layout(note_dir):
    """(home, source) of a note: the directory a reader opens (note.tex, note.pdf, figs/) and the one holding
    note.json and the sections, home/meta. Given the meta directory itself, home is its parent. An earlier
    note keeps everything in one directory, and both are that directory."""
    d = Path(note_dir)
    if (d / META / 'note.json').is_file():
        return d, d / META
    if d.name == META and (d / 'note.json').is_file() and not (d.parent / 'note.json').is_file():
        return d.parent, d
    return d, d

DECAY_TABLE = ('decay-table.tex', 'decay-table-appendix.tex')
SCHEMA = 'phenomaton-note/1'
TYPES = ['Build', 'Constrain', 'Sensitivity']
GATES = ['passed', 'failed', 'pending', 'uncalibrated', 'none']
KINDS = ['computed', 'published', 'user', 'estimate']

# The sections InitNote starts each type with, in the order a phenomenology note usually runs: the model,
# estimates, widths and production, constraints, simulation and selection, results; the Summary follows.
# (title, recommended, what the section holds). The author may rename, merge, split, reorder or add sections.
SECTIONS = {
    'Build': [
        ('Model', True,
         'A table of the field content, labelled tab:fields: each new field (and any Standard Model field whose '
         'charges change) with its spin, its representation under the gauge group, its charge under any new symmetry, '
         'whether it is self-conjugate (Majorana, real), and its mass. The interaction Lagrangian and its conventions, '
         'the free '
         'parameters and the benchmark points. The implementation (the FeynRules model or UFO, the Standard Model it '
         'extends) and the checks it passed. The diagrams that matter, drawn from the generated matrix elements.'),
        ('NDA estimates', False,
         'The estimate of each width or rate that decides the phenomenology, as an explicit formula with its '
         'assumptions, against the computed value.'),
        ('Widths and production', True,
         'How each width, branching fraction and cross section was computed (process, coupling orders, events, '
         'Monte Carlo uncertainty), the values at the benchmark points and across the scan, lifetimes and the decay '
         'regime, and every independent check of them. Name the decay table in note.json ("decay_table": '
         '"tables/decay-table") and the build adds its leading channels here and every channel in an appendix.'),
    ],
    'Constrain': [
        ('Existing constraints', True,
         'How the constraints were searched for and what the model produces that they could see. The build adds the '
         'entries of records/constraints after this text (each measurement, why it applies, its conversion and the '
         'bound; one line for each search that does not apply); say here what no entry covers.'),
    ],
    'Sensitivity': [
        ('Simulation and event selection', True,
         'The signal generation and showering; the experiment descriptions screened against, with their exposures, '
         'regions and background libraries; the final states and the mass and lifetime grid; every cell taken '
         'further, with the published analysis, detector simulation or calibration used and its object definitions '
         'and cuts.'),
        ('Results', True,
         'The sensitivity map drawn over the existing exclusions: per experiment and region, the class of each '
         'cell and its evidence, the background that decides it, and the check of each experiment against a '
         'published benchmark with its ratio.'),
    ],
}
SUMMARY_HOLDS = ('The results in a few paragraphs: what the assay found at each step, the answer and the numbers '
                 'behind it, and what would change it. The build adds the table of results and the open issues after '
                 'this text; the punchline itself opens the overview.')
FORBIDDEN = [r'\\documentclass', r'\\begin\{document\}', r'\\end\{document\}', r'\\usepackage', r'\\RequirePackage',
             r'\\maketitle', r'\\begin\{thebibliography\}', r'\\bibliography\b']
# Packages that would change the layout the class fixes.
LAYOUT_PACKAGES = {'geometry', 'fontenc', 'inputenc', 'lmodern', 'titlesec', 'fancyhdr', 'hyperref', 'caption',
                   'newpxtext', 'newpxmath', 'mathpazo', 'times', 'helvet', 'palatino', 'fontspec', 'setspace',
                   'parskip', 'titling', 'sectsty', 'eso-pic', 'background', 'draftwatermark'}


def slug(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')


# Characters pdflatex sets from UTF-8 text: Latin-1 and common typography. Anything else (Greek, arrows,
# mathematical alphanumerics such as U+1D435) breaks the build and is written in LaTeX instead.
_TYPOGRAPHY = set('\u2013\u2014\u2018\u2019\u201c\u201d\u2026\u2212')


def _unsettable(text):
    return sorted({c for c in str(text) if ord(c) > 0xFF and c not in _TYPOGRAPHY})


def _lint_entries(entries, w):
    """The LaTeX problems of constraint entries' text fields, quotes and conversions, as BuildNote finds them."""
    out = []
    for e in entries:
        quote = (e.get('source') or {}).get('quote')
        fields = list(_constraints.texts(e, f'{w}.{e.get("id")}')) + (
            [(f'{w}.{e.get("id")}.source.quote', quote)] if isinstance(quote, str) else [])
        fields += [(f'{w}.{e.get("id")}.conversion[{j}]', eq) for j, eq in enumerate(e.get('conversion') or [])
                   if isinstance(eq, str)]
        for where, text in fields:
            bad = _unsettable(text)
            if bad:
                out.append(f'{where}: characters LaTeX cannot set ({" ".join(bad)}); write them in LaTeX '
                           r'($\mu$, $\to$, $B$)')
        for where, text in _constraints.texts(e, f'{w}.{e.get("id")}'):
            if isinstance(text, str):
                out += [f'{where}: {x}' for x in lint_fragment(text)]
        for where, text in fields:
            if '.conversion[' not in where and isinstance(text, str) and re.search(r'(?<!\\)\\\\[A-Za-z]', text):
                out.append(f'{where}: a doubly escaped macro (\\\\to, a line break and the word "to"); '
                           'write a single backslash, \\to')
        for j, eq in enumerate(e.get('conversion') or []):
            if not isinstance(eq, str) or eq.count('{') - eq.count('\\{') != eq.count('}') - eq.count('\\}'):
                out.append(f'{w}.{e.get("id")}.conversion[{j}]: unbalanced braces')
            elif isinstance(eq, str):
                out += [f'{w}.{e.get("id")}.conversion[{j}]: {x}' for x in _lint_display_math(eq)]
    return out


_MATH_SHIFT = re.compile(r'(?<!\\)\$|(?<!\\)\\[\(\)\[\]]')
_DISPLAY_ENV = re.compile(r'\\(?:begin|end)\{(equation|align|gather|multline|eqnarray|displaymath|math)\*?\}')


_TEXT_CMD = re.compile(r'\\(?:text|textrm|textit|textbf|textsf|texttt|mbox)\s*\{')


def _without_text(eq):
    """The equation with the arguments of \\text{...} and its kin removed: math shifts are legal inside them."""
    out, i = [], 0
    for m in _TEXT_CMD.finditer(eq):
        if m.start() < i:
            continue
        out.append(eq[i:m.start()])
        depth, j = 1, m.end()
        while j < len(eq) and depth:
            if eq[j] == '\\':
                j += 2
                continue
            depth += {'{': 1, '}': -1}.get(eq[j], 0)
            j += 1
        i = j
    out.append(eq[i:])
    return ''.join(out)


def _lint_display_math(eq):
    """The problems of one conversion equation, which the note sets as a line of an align* environment."""
    out = []
    if _MATH_SHIFT.search(_without_text(eq)):
        out.append(r'a math delimiter ($, \(, \[) inside an equation the note already sets in align*; drop it, '
                   r'and write words as \text{...}')
    if _DISPLAY_ENV.search(eq):
        out.append('a display environment inside an equation the note already sets in align*; give the equation '
                   'alone')
    if re.search(r'(?<!\\)%', eq):
        out.append(r'an unescaped % comments out the rest of the line; write \%')
    if re.search(r'\n\s*\n', eq):
        out.append('a blank line ends the align* environment; keep the equation on consecutive lines')
    return out


def check_constraints(directory, root='.'):
    """CheckConstraints: every check BuildNote makes of a directory of constraint entries, so entries that pass
    also build. The structure and sources (phenomaton.constraints), the LaTeX of every text field and conversion,
    and, when the assay has a note (<root>/note/meta/note.json, else the first */meta/note.json or */note.json under root), that each
    source.cite is a key of its references; then, when the text passes those checks, the entries compiled as the
    note sets them (compile_entries), so a macro the note does not define is found here, not at the build."""
    root = Path(root)
    cites, note = None, {}
    for nj in [root / 'note' / META / 'note.json', root / 'note' / 'note.json', *sorted(root.glob(f'*/{META}/note.json')),
               *sorted(root.glob('*/note.json'))]:
        if nj.is_file():
            try:
                note = json.loads(nj.read_text())
                cites = {r.get('key') for r in note.get('references') or []}
            except (OSError, ValueError, AttributeError):
                cites, note = None, {}
            break
    problems = _constraints.check(directory, root, cites)
    try:
        entries = _constraints.load(directory) if Path(directory).is_dir() else []
    except (OSError, ValueError):
        entries = []
    lint = _lint_entries(entries, 'entries')
    return problems + lint + (compile_entries(entries, note, 'entries') if not lint else [])


def compile_entries(entries, note=None, w='entries'):
    """The LaTeX errors of constraint entries set as the note sets them (each entry in full and as a summary),
    compiled with the note's class and its packages and macros: an undefined macro (\\toA, a macro of the
    source paper's own preamble in a quote, a doubly escaped \\\\to) or a construct that breaks, as
    '<w>.<id>: ...'. Empty without pdflatex."""
    import tempfile
    if not entries or not shutil.which('pdflatex'):
        return []
    note = note or {}
    L = [r'\documentclass{phenomaton-note}'] + [
        r'\usepackage%s' % (p if '{' in p else '{%s}' % p) for p in note.get('packages', [])] + (
        [note['macros']] if note.get('macros') else []) + [r'\begin{document}']
    spans = []
    for e in entries:
        try:
            body = render_constraints([e]) + render_constraint_summaries([e])
        except (KeyError, TypeError, AttributeError):
            continue                    # a structural problem, which check reports
        start = sum(x.count('\n') + 1 for x in L) + 1
        L += body
        spans.append((start, sum(x.count('\n') + 1 for x in L), e.get('id')))
    L += [r'\end{document}', '']
    with tempfile.TemporaryDirectory() as tmp:
        for f in ('phenomaton-note.cls', 'logo.pdf'):
            shutil.copyfile(ASSETS / f, Path(tmp) / f)
        (Path(tmp) / 'entries.tex').write_text('\n'.join(L))
        try:
            subprocess.run(['pdflatex', '-interaction=nonstopmode', '-file-line-error', '-draftmode', 'entries.tex'],
                           cwd=tmp, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return [f'{w}: the entries did not compile within 120 s when set as the note sets them']
        log = (Path(tmp) / 'entries.log').read_text(errors='replace') if (Path(tmp) / 'entries.log').exists() else ''
    out, lines = [], log.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r'^\S*entries\.tex:(\d+): (.*)', line)
        if not m:
            continue
        n, msg = int(m.group(1)), m.group(2).strip()
        context = next((x.strip() for x in lines[i + 1:i + 4] if re.match(r'^l\.\d+', x)), '')
        who = next((eid for a, b, eid in spans if a <= n <= b), None)
        where = f'{w}.{who}' if who else w
        text = f'{where}: LaTeX error where the note sets this entry: {msg}'
        if context:
            text += f' ({context[:120]})'
        if 'Undefined control sequence' in msg:
            text += ('; a macro the note does not define (one of the source paper\'s own, a misspelt one, a '
                     'doubly escaped \\\\, or a letter run on after one, \\toA for \\to A); write it out')
        if not any(x.startswith(f'{where}: LaTeX error where the note sets this entry: {msg}') for x in out):
            out.append(text)
    return out[:20]


# ---------------------------------------------------------------- LaTeX fragments

# Commands whose braced argument is a key or a URL, where _ # % are characters, not LaTeX: \cite{file:a_b.json}.
_KEY_ARG = re.compile(r'\\(?:(?:no)?cite[a-zA-Z]*\*?(?:\[[^\]]*\]){0,2}|ref|eqref|autoref|pageref|label|url|href)'
                      r'\{[^{}]*\}')


def lint_fragment(text):
    """Problems that would break the layout in a LaTeX text fragment, as strings."""
    problems, depth, i, math = [], 0, 0, None
    while i < len(text):
        c = text[i]
        key = _KEY_ARG.match(text, i) if c == '\\' else None
        if key:
            i = key.end()           # a citation key, label or URL: its _ and # are literal
            continue
        if c == '\\':
            nxt = text[i + 1:i + 2]
            if nxt in ('(', '['):
                math = ')' if nxt == '(' else ']'
            elif nxt in (')', ']') and math == nxt:
                math = None
            i += 2
            continue
        if c == '$':
            if text[i:i + 2] == '$$':
                problems.append('use $...$ or \\(...\\), not $$')
                i += 2
                continue
            math = None if math == '$' else ('$' if math is None else math)
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth < 0:
                problems.append('unbalanced }')
                depth = 0
        elif c in '%&#' or (c in '_^' and math is None):
            problems.append(f'unescaped {c!r} (write \\{c}' + (' or put it in math' if c in '_^' else '') + ')')
        i += 1
    if depth:
        problems.append('unbalanced {')
    if math:
        problems.append('unclosed math')
    return problems


def tt(text):
    """A path or identifier as typewriter text, escaped, with break points after / . _ - #."""
    out = []
    for c in str(text):
        out.append({'\\': r'\textbackslash{}', '_': r'\_', '#': r'\#', '%': r'\%', '&': r'\&', '$': r'\$',
                    '{': r'\{', '}': r'\}', '~': r'\textasciitilde{}', '^': r'\textasciicircum{}'}.get(c, c))
        if c in '/._-#@:':
            out.append(r'\allowbreak{}')
    return r'\texttt{' + ''.join(out) + '}'


# ---------------------------------------------------------------- what prepared the note

def _plain(text):
    """A harness or model name as LaTeX text (they are identifiers, never LaTeX)."""
    return re.sub(r'([_#%&$])', r'\\\1', str(text)).replace('{', r'\{').replace('}', r'\}')


RUN_DIRS = ('.hylo', '.conjure')       # hylo's run directory; .conjure before hylo 0.3.0


def run_records(note_dir):
    """The run records that can speak for the note, (path, record), nearest first: HYLO_RUN_RECORD (or
    CONJURE_RUN_RECORD), else .hylo/run.json (or .conjure/run.json) in the note directory or above it."""
    named = os.environ.get('HYLO_RUN_RECORD') or os.environ.get('CONJURE_RUN_RECORD')
    paths = [Path(named)] if named else [
        p / d / 'run.json' for p in [Path(note_dir).resolve(), *Path(note_dir).resolve().parents] for d in RUN_DIRS]
    for path in paths:
        if path.is_file():
            try:
                rec = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(rec, dict):
                yield path, rec


def harness_record(note_dir):
    """What the harness says prepared the note, {'harness', 'models', 'source'}, or None when it says nothing: a run
    record (HYLO_RUN_RECORD, else .hylo/run.json in the note directory or above it), else
    PHENOMATON_HARNESS and PHENOMATON_MODELS."""
    for path, rec in run_records(note_dir):
        models = rec.get('models') or sorted({a['model'] for a in rec.get('agents') or [] if a.get('model')})
        if rec.get('harness'):
            return {'harness': ' '.join(str(x) for x in (rec['harness'], rec.get('version')) if x),
                    'models': list(models), 'source': str(path)}
    if os.environ.get('PHENOMATON_HARNESS'):
        return {'harness': os.environ['PHENOMATON_HARNESS'],
                'models': [m.strip() for m in os.environ.get('PHENOMATON_MODELS', '').split(',') if m.strip()],
                'source': 'environment'}
    return None


def _text(text):
    """User-written text as LaTeX: & % # _ $ escaped unless already escaped; braces and accents kept."""
    return re.sub(r'(?<!\\)([_#%&$])', r'\\\1', str(text))


def author_file():
    """The author file: PHENOMATON_AUTHORS, else ~/.config/phenomaton/authors.yaml (or .json)."""
    import os
    if os.environ.get('PHENOMATON_AUTHORS'):
        return Path(os.environ['PHENOMATON_AUTHORS']).expanduser()
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'phenomaton'
    return next((base / f for f in ('authors.yaml', 'authors.yml', 'authors.json') if (base / f).is_file()),
                base / 'authors.yaml')


def _authors(raw):
    """Authors as records {name, affiliations, email, orcid}, from names or records."""
    out = []
    for a in raw or []:
        if isinstance(a, str):
            out.append({'name': a, 'affiliations': []})
        elif isinstance(a, dict):
            aff = a.get('affiliations', a.get('affiliation', []))
            out.append({**a, 'affiliations': [aff] if isinstance(aff, str) else list(aff or [])})
        else:
            out.append({'name': None, 'affiliations': []})
    return out


def author_record():
    """The authors from the author file, {'authors', 'source'}, or None when there is no file. Raises ValueError
    on a file that cannot be read."""
    path = author_file()
    if not path.is_file():
        return None
    text = path.read_text()
    if path.suffix == '.json':
        data = json.loads(text)
    else:
        import yaml
        data = yaml.safe_load(text)
    raw = data.get('authors') if isinstance(data, dict) else data
    if not isinstance(raw, list) or not raw:
        raise ValueError(f'{path}: expected a list under authors:')
    authors = [{**a, 'name': _text(a['name']) if a.get('name') else a.get('name'),
                'affiliations': [_text(x) for x in a['affiliations']]} for a in _authors(raw)]
    return {'authors': authors, 'source': str(path)}


# ---------------------------------------------------------------- checks

def _texts(note):
    """Every LaTeX text field of the note, with its path."""
    yield 'title', note.get('title', '')
    for k in ('subtitle', 'short_title', 'overview', 'question', 'subject', 'scope'):
        if note.get(k):
            yield k, note[k]
    for i, a in enumerate(_authors(note.get('authors'))):
        yield f'authors[{i}].name', a.get('name') or ''
        for j, x in enumerate(a['affiliations']):
            yield f'authors[{i}].affiliations[{j}]', x
    pw = note.get('prepared_with') or {}
    if pw.get('harness'):
        yield 'prepared_with.harness', pw['harness']
    for i, m in enumerate(pw.get('models') or []):
        yield f'prepared_with.models[{i}]', m
    if note.get('punchline'):
        yield 'punchline', note['punchline']
    ans = note.get('answer') if isinstance(note.get('answer'), dict) else {}
    if ans.get('caption'):
        yield 'answer.caption', ans['caption']
    for j, c in enumerate(ans.get('columns') or []):
        yield f'answer.columns[{j}]', c
    for i, row in enumerate(ans.get('rows') or []):
        for j, c in enumerate(row if isinstance(row, list) else []):
            yield f'answer.rows[{i}][{j}]', c
    for i, f in enumerate(note.get('findings', [])):
        for k in ('text', 'result'):
            yield f'findings[{i}].{k}', f.get(k, '')
    for i, x in enumerate(note.get('open_issues', [])):
        yield f'open_issues[{i}]', x
    for i, x in enumerate(note.get('to_check') or []):
        yield f'to_check[{i}]', x
    for i, r in enumerate(note.get('records', [])):
        yield f'records[{i}].number', r.get('number', '')
    for i, r in enumerate(note.get('references', [])):
        if isinstance(r, dict) and isinstance(r.get('text'), str):
            yield f'references[{i}].text', r['text']
    for i, x in enumerate((note.get('provenance') or {}).get('environment', [])):
        yield f'provenance.environment[{i}]', x
    for i, a in enumerate((note.get('provenance') or {}).get('artifacts', [])):
        yield f'provenance.artifacts[{i}].what', a.get('what', '')


def _is_path(record):
    r = record.split('#', 1)[0]
    return not (re.match(r'^[a-z]+:', r, re.I) or '@' in r or ' ' in r or not r)


def _notebook_advice(d, note):
    """Every figure the sections include comes from a cell of the executed figures notebook."""
    figs = []
    for sec in note.get('sections', []):
        f = d / sec.get('file', '') if sec.get('file') else None
        if f and f.is_file():
            body = re.sub(r'(?<!\\)%.*', '', f.read_text())
            figs += [Path(x).stem for x in re.findall(r'\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}', body)]
    if not figs:
        return []
    nb = d / 'figures.ipynb'
    how = 'write figures.py with one cell per figure, reading records only, and build it with BuildFigures'
    if not nb.is_file():
        return [f'figures: no figures.ipynb; {how}']
    try:
        cells = json.loads(nb.read_text()).get('cells', [])
    except ValueError:
        return ['figures.ipynb: not a notebook (JSON)']
    out = []
    code = [c for c in cells if c.get('cell_type') == 'code']
    if any(o.get('output_type') == 'error' for c in code for o in c.get('outputs', [])) or any(
            c.get('execution_count') is None for c in code):
        out.append(f'figures.ipynb: not executed cleanly; {how}')
    text = ''.join(''.join(c.get('source', [])) for c in code)
    missing = sorted({f for f in figs if f not in text})
    if missing:
        out.append(f'figures.ipynb: no cell makes {", ".join(missing)}; each figure in the note comes from the notebook')
    return out


_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def _control_characters(value, where='note.json'):
    """A finding for each string of note.json holding a control character, which LaTeX cannot set: most often a
    backslash that a writing script's string turned into one (\\b of \\bar into a backspace, \\f of \\frac into a
    form feed)."""
    if isinstance(value, dict):
        return [f for k, v in value.items() if not str(k).startswith('_') for f in _control_characters(v, f'{where}.{k}')]
    if isinstance(value, list):
        return [f for i, v in enumerate(value) for f in _control_characters(v, f'{where}[{i}]')]
    if isinstance(value, str):
        m = _CONTROL.search(value)
        if m:
            near = value[max(0, m.start() - 20):m.start()]
            return [f'{where}: control character U+{ord(m.group()):04X} after {near!r}; a script\'s string probably '
                    'turned a backslash into it (write \\\\bar, or use a raw string)']
    return []


def check(note_dir, root=None, advice_out=None):
    """The findings of every check that needs no compiler (each one stops the build), and the note. Advice
    that does not stop the build is appended to advice_out when a list is given."""
    home, d = layout(note_dir)          # d holds note.json and the sections
    root = Path(root) if root else home.resolve().parent
    findings = []
    _trace.clear_cache()
    try:
        note = json.loads((d / 'note.json').read_text())
    except (OSError, ValueError) as exc:
        return [f'note.json: {exc}'], None
    note['_home'], note['_src'] = home, d
    supplied = harness_record(d)
    if supplied:
        written = note.get('prepared_with') or {}
        note['prepared_with'] = {'harness': _plain(supplied['harness']),
                                 'models': [_plain(m) for m in supplied['models']] or written.get('models') or [],
                                 'source': supplied['source']}
    elif note.get('prepared_with'):
        note['prepared_with']['source'] = 'note.json'
    try:
        people = author_record()
    except (OSError, ValueError, ImportError) as exc:
        return [f'author file: {exc}'], None
    if people:
        note['authors'] = people['authors']
    note['authors_source'] = people['source'] if people else 'note.json'
    if not note.get('punchline') and isinstance(note.get('verdict'), dict) and note['verdict'].get('text'):
        note['punchline'] = note['verdict']['text']
    advice = []
    dirs, source = _trace.locate(d, note, run_records(d))
    if dirs:
        tr = _trace.load(dirs)
        tr['source'] = source
        note['_trace'] = tr
        note['provenance'] = {**(note.get('provenance') or {}), 'tools': _trace.tools(tr)}
        if tr['bad_lines']:
            advice.append(f'trace: {tr["bad_lines"]} line(s) of the trace could not be read and were skipped')
    elif note.get('trace'):
        advice.append(f'trace: {note["trace"]} holds no calls.jsonl; the note is built without a trace')
    findings += _control_characters(note)
    if note.get('schema') != SCHEMA:
        findings.append(f'schema: {note.get("schema")!r} is not {SCHEMA!r}')
    for k in ('title', 'assay', 'punchline', 'overview', 'question', 'findings', 'sections', 'summary',
              'prepared_with', 'open_issues', 'provenance', 'records'):
        if k not in note or note[k] in (None, '', []) and k not in ('open_issues',):
            findings.append(f'{k}: missing')
    tc = note.get('to_check')
    if tc is not None and not (isinstance(tc, list) and all(isinstance(x, str) for x in tc)):
        findings.append('to_check: a list of short texts, the checks still open that could change the answer')
    elif tc and len(tc) > 3:
        advice.append(f'to_check: {len(tc)} items; the box keeps the few that could change the answer, and the '
                      'rest belong in open_issues')
    assay = note.get('assay') or {}
    plan = assay.get('plan') or []
    if not assay.get('id'):
        findings.append('assay.id: missing')
    for t in plan:
        if t not in TYPES:
            findings.append(f'assay.plan: {t!r} is not one of {TYPES}')
    if len(set(plan)) != len(plan):
        findings.append('assay.plan: a type appears twice')
    pw = note.get('prepared_with') or {}
    if note.get('prepared_with') is not None:
        if not pw.get('harness'):
            findings.append('prepared_with.harness: missing (the harness that ran the assay, e.g. hylo 0.3.0)')
        if not pw.get('models'):
            findings.append('prepared_with.models: missing (the models that did the work)')
    if note.get('authors') is not None and not isinstance(note['authors'], list):
        findings.append('authors: a list of names or of {name, affiliations} records')
    for i, a in enumerate(_authors(note.get('authors') if isinstance(note.get('authors'), list) else [])):
        if not a.get('name'):
            findings.append(f'authors[{i}]: no name')
        if not all(isinstance(x, str) and x for x in a['affiliations']):
            findings.append(f'authors[{i}].affiliations: a list of non-empty lines')

    ans = note.get('answer')
    if ans is not None:
        if not isinstance(ans, dict) or not ans.get('columns') or not ans.get('rows') or not ans.get('caption'):
            findings.append('answer: {caption, columns, rows}: the answer laid out as the question asks, e.g. a row '
                            'per model and a column per quantity asked for')
        else:
            for i, row in enumerate(ans['rows']):
                if not isinstance(row, list) or len(row) != len(ans['columns']):
                    findings.append(f'answer.rows[{i}]: {len(ans["columns"])} cells, one per column')
    for i, f in enumerate(note.get('findings', [])):
        w = f'findings[{i}]'
        if f.get('stage') not in plan:
            findings.append(f'{w}.stage: {f.get("stage")!r} is not in the plan {plan}')
        if f.get('gate') not in GATES:
            findings.append(f'{w}.gate: {f.get("gate")!r} is not one of {GATES}')
        for k in ('text', 'result', 'record'):
            if not f.get(k):
                findings.append(f'{w}.{k}: missing')
    for t in plan:
        if not any(f.get('stage') == t for f in note.get('findings', [])):
            findings.append(f'findings: no finding for the {t} step of the plan')

    # sections: free in title, number and order; each needs a file without a preamble
    for i, sec in enumerate(note.get('sections', [])):
        w = f'sections[{i}]'
        if sec.get('type') and sec['type'] not in plan:
            advice.append(f'{w}.type: {sec["type"]!r} is not in the plan {plan}')
        if sec.get('constraints'):
            cdir = root / sec['constraints']
            cites = {r.get('key') for r in note.get('references', [])}
            findings += [f'{w}.constraints: {x}' for x in _constraints.check(cdir, root, cites)]
            try:
                entries = _constraints.load(cdir) if cdir.is_dir() else None
            except (OSError, ValueError):
                entries = None
            if entries is not None:
                findings += _lint_entries(entries, f'{w}.constraints')
                sec['_entries'] = entries
        if sec.get('decay_table'):
            ddir = root / sec['decay_table']
            missing = [f for f in DECAY_TABLE if not (ddir / f).is_file()]
            if missing:
                findings.append(f'{w}.decay_table: {", ".join(missing)} not in {sec["decay_table"]} (DecayTableToLaTeX '
                                'writes them)')
            else:
                sec['_decay'] = Path(os.path.relpath(ddir.resolve(), home.resolve())).as_posix()
        if not sec.get('file') and (sec.get('constraints') or sec.get('decay_table')):
            continue
        p = d / sec.get('file', '')
        if not sec.get('file') or not p.is_file():
            findings.append(f'{w}.file: {sec.get("file")!r} not found')
            continue
        body = re.sub(r'(?<!\\)%.*', '', p.read_text())
        for m in re.finditer(r'\\begin\{(figure|table)\*?\}\[([^\]]*)\]', body):
            if 'h' in m.group(2).lower():
                advice.append(f'{w}.file {sec["file"]}: {m.group(0)}; place floats at the tops of pages, [t] or [tp] '
                              '(or no option, which the class sets to the top)')
        title = (sec.get('title') or '').strip()
        for m in re.finditer(r'\\section\*?\{([^{}]*)\}', body):
            if title and m.group(1).strip() == title:
                findings.append(f'{w}.file {sec["file"]}: repeats the heading \\section{{{title}}}, which the build '
                                'writes from the section title; remove it from the file')
        opening = re.match(r'(?:\s|%[^\n]*\n)*\\section\*?\{([^{}]*)\}', body)
        if title and opening and opening.group(1).strip() != title:
            findings.append(f'{w}.file {sec["file"]}: opens with \\section{{{opening.group(1).strip()}}}, but the build '
                            f'already writes this section\'s heading from its title ({title!r}), so the note would '
                            'show two headings; remove the line, and put the wording you prefer in the title in note.json')
        for m in re.finditer(r'\\(?:sub)?paragraph\*?\{([^{}]*)\}', body):
            if m.group(1).rstrip().endswith('.'):
                findings.append(f'{w}.file {sec["file"]}: the run-in heading {m.group(0)} ends with a period; end it '
                                'with a colon, or drop the heading and start the paragraph with its point')
        for pat in FORBIDDEN:
            m = re.search(pat, body)
            if m:
                findings.append(f'{w}.file {sec["file"]}: contains {m.group(0)}; the build writes the preamble and '
                                'the references (packages and macros go in note.json)')
    if 'Build' in plan and not any(
            r'\label{tab:fields}' in (d / sec['file']).read_text() for sec in note.get('sections', [])
            if sec.get('file') and (d / sec['file']).is_file()):
        advice.append('sections: no table of the field content (\\label{tab:fields}); the Model section gives one beside '
                      'the Lagrangian: each field with its spin, representation, charges, self-conjugacy and mass')
    advice += _notebook_advice(d, note)
    for t in plan:
        if not any(sec.get('type') == t for sec in note.get('sections', [])):
            advice.append(f'sections: no section is marked as the {t} step (type: {t!r}); the reader may not find it')
    for pkg in note.get('packages', []):
        name = re.sub(r'^\[[^\]]*\]', '', str(pkg)).strip('{} ')
        if name in LAYOUT_PACKAGES:
            findings.append(f'packages: {name!r} would change the layout the class fixes')
        elif not re.match(r'^(\[[^\]]*\])?\{?[A-Za-z0-9-]+\}?$', str(pkg)):
            findings.append(f'packages: {pkg!r} is not a package name, optionally with [options]')
    if note.get('macros'):
        depth = 0
        for c in re.sub(r'\\[{}]', '', note['macros']):
            depth += (c == '{') - (c == '}')
            if depth < 0:
                break
        if depth:
            findings.append('macros: unbalanced braces')
        if re.search(r'\\(documentclass|usepackage|begin\{document\})', note['macros']):
            findings.append('macros: definitions only; packages go in packages')

    summ = note.get('summary')
    if summ:
        p = d / summ
        if not p.is_file():
            findings.append(f'summary: {summ!r} not found')
        else:
            body = re.sub(r'(?<!\\)%.*', '', p.read_text())
            if not body.strip():
                findings.append(f'summary: {summ} is empty')
            for pat in FORBIDDEN:
                m = re.search(pat, body)
                if m:
                    findings.append(f'summary: {summ} contains {m.group(0)}')

    # records
    recs = note.get('records', [])
    names = {r.get('record') for r in recs}
    for i, r in enumerate(recs):
        if r.get('kind') not in KINDS:
            findings.append(f'records[{i}].kind: {r.get("kind")!r} is not one of {KINDS}')
        rec = r.get('record') or ''
        if not rec:
            findings.append(f'records[{i}].record: missing')
        elif _is_path(rec) and not (root / rec.split('#', 1)[0]).exists():
            findings.append(f'records[{i}].record: {rec.split("#", 1)[0]} does not exist under {root}')
    for i, f in enumerate(note.get('findings', [])):
        if f.get('record') and f['record'] not in names:
            findings.append(f'findings[{i}].record: {f["record"]!r} is not in the records table')

    prov = note.get('provenance') or {}
    from_trace = '_trace' in note
    if not from_trace and not prov.get('tools'):
        findings.append('provenance.tools: missing (or a trace of the run, which gives the tools)')
    for i, x in enumerate([] if from_trace else prov.get('tools', [])):
        for k in ('name', 'toolkit', 'version'):
            if not x.get(k):
                findings.append(f'provenance.tools[{i}].{k}: missing')
    refs = note.get('references', [])
    if not isinstance(refs, list):
        findings.append('references: a list of {"key", "text"}')
        refs = []
    for i, r in enumerate(refs):
        if not isinstance(r, dict) or not isinstance(r.get('key'), str) or not r.get('key'):
            findings.append(f'references[{i}].key: missing (the key a section cites, \\cite{{key}})')
        if not isinstance(r, dict) or not isinstance(r.get('text'), str) or not r.get('text', '').strip():
            findings.append(f'references[{i}].text: missing (the reference as printed: authors, title, journal, '
                            'arXiv id)')
    keys = [r.get('key') for r in refs if isinstance(r, dict)]
    if len(set(keys)) != len(keys):
        findings.append('references: a key appears twice')
    for k in keys:
        if str(k).startswith(('call:', 'cmd:', 'script:', 'file:')):
            findings.append(f'references: the key {k!r} is reserved for the trace; give the reference another key')
    findings += _check_citations(d, root, note, advice)

    skeleton = _placeholders()
    for where, text in _texts(note):
        if isinstance(text, str) and text in skeleton:
            findings.append(f'{where}: still the skeleton\'s placeholder')
    for i, f in enumerate(note.get('findings', [])):
        if f.get('record') in skeleton:
            findings.append(f'findings[{i}].record: still the skeleton\'s placeholder')
    for i, x in enumerate([] if from_trace else prov.get('tools', [])):
        if x.get('name') in skeleton:
            findings.append(f'provenance.tools[{i}].name: still the skeleton\'s placeholder')
    for where, text in _texts(note):
        if not isinstance(text, str):
            findings.append(f'{where}: not a string')
            continue
        for p in lint_fragment(text):
            findings.append(f'{where}: {p}')
    if advice_out is not None:
        advice_out.extend(advice)
    return findings, note


def _citing_texts(d, note):
    """(where, text) of everything the note prints that may cite, in the order it is printed."""
    for k in ('question', 'punchline', 'overview'):
        if isinstance(note.get(k), str):
            yield k, note[k]
    for i, x in enumerate(note.get('to_check') or []):
        if isinstance(x, str):
            yield f'to_check[{i}]', x
    ans = note.get('answer') if isinstance(note.get('answer'), dict) else {}
    for i, row in enumerate(ans.get('rows') or []):
        for j, c in enumerate(row if isinstance(row, list) else []):
            yield f'answer.rows[{i}][{j}]', c
    if ans.get('caption'):
        yield 'answer.caption', ans['caption']
    for i, sec in enumerate(note.get('sections', [])):
        f = d / sec['file'] if sec.get('file') else None
        if f and f.is_file():
            yield sec['file'], f.read_text()
        for e in sec.get('_entries') or []:
            yield from _constraints.texts(e, f'sections[{i}].constraints.{e.get("id")}')
    if note.get('summary') and (d / note['summary']).is_file():
        yield note['summary'], (d / note['summary']).read_text()
    for i, x in enumerate(note.get('open_issues') or []):
        yield f'open_issues[{i}]', x
    for i, f in enumerate(note.get('findings') or []):
        for k in ('text', 'result'):
            yield f'findings[{i}].{k}', f.get(k, '')
    for i, r in enumerate(note.get('references') or []):
        yield f'references[{i}].text', r.get('text', '')


# Tools whose calls are bookkeeping, reading or checking, not results a note would cite.
NOT_RESULT_TOOLS = {'BuildNote', 'BuildFigures', 'InitNote', 'CheckConstraints', 'SubmitJob', 'JobStatus', 'JobResult',
                    'CancelJob', 'AuditTrail', 'ArxivSearch', 'ArxivSource', 'ArxivPDF', 'PDFToTeX', 'QuoteSource',
                    'InspireSearch', 'InspirePaper', 'InspireAuthor', 'InspireBibTeX', 'InspireCitation',
                    'InspireConference', 'InspireExperiment', 'InspireInstitution', 'InspireJournal', 'InspireNotes',
                    'InspireReadingList', 'HEPDataSearch', 'PDGSearch', 'PDGDatabase', 'PythiaSettingsSearch',
                    'ValidatePythiaRunCard', 'ValidateSherpaRunCard', 'ToolCatalog', 'CheckExperiment'}


def _check_citations(d, root, note, advice):
    """The findings of the call:, script: and cmd: citations. Each call: key must name a call of the trace; each
    script: key a file under the run. The entries cited are kept, in the order they are first cited, for the
    references (note['_cited']). A cited call whose output file has changed or gone, a script with no recorded
    run, and a script edited after its last run are advice."""
    findings, cited, seen = [], [], set()
    tr = note.get('_trace')
    cite_args = note.get('cite_args') or {}
    if not isinstance(cite_args, dict) or not all(
            isinstance(v, list) and all(isinstance(x, str) for x in v) for v in cite_args.values()):
        findings.append('cite_args: {tool name: [argument names]}, the arguments a citation of that tool shows')
        cite_args = {}
    sandboxes = [p.parent.parent if p.parent.name in RUN_DIRS else p.parent for p, _ in run_records(d)]
    # the agents' sandbox first, so a cited path reads as the agents wrote it, then the trace's project
    roots = list(dict.fromkeys([*(Path(x).resolve() for x in sandboxes), *(_trace.project_roots(tr) if tr else []),
                                Path(root).resolve(), *Path(root).resolve().parents]))
    for where, text in _citing_texts(d, note):
        for key in _trace.cite_keys(text):
            if key in seen or not key.startswith(('call:', 'cmd:', 'script:', 'file:')):
                continue
            seen.add(key)
            ident = key.split(':', 1)[1]
            if '\\' in ident and key.startswith(('script:', 'file:')):
                plain = key.split(':', 1)[0] + ':' + re.sub(r'\\(?=[_#%&])', '', ident)
                findings.append(f'{where}: \\cite{{{key}}}: a citation key is read literally, so write the path '
                                f'as it is on disk, \\cite{{{plain}}}')
                continue
            if key.startswith('cmd:'):
                findings.append(f'{where}: \\cite{{{key}}}: commands are cited by the script they ran, '
                                '\\cite{script:<path>}')
            elif key.startswith('file:'):
                if tr is None:
                    findings.append(f'{where}: \\cite{{{key}}}: no trace of the run was found, so the call that wrote '
                                    'the file cannot be found')
                    continue
                p = Path(ident)
                found = p if p.is_absolute() else next((r / p for r in roots if (r / p).exists()), None)
                if found is not None and found.is_dir():
                    findings.append(f'{where}: \\cite{{{key}}}: {ident} is a directory; cite a file in it')
                    continue
                call, why = _call_that_wrote(ident, roots, tr)
                if call is not None:
                    cited.append(('call', key, call))
                else:
                    # Not a tool's output: the script, or the command or edit, that wrote it.
                    entry = _writer_entry(ident, roots, tr)
                    # Else a call that wrote it into a directory it was given, recording the directory only.
                    call = _call_given_directory(ident, roots, tr) if entry is None else None
                    if entry is not None:
                        cited.append(('script', key, entry))
                    elif call is not None:
                        cited.append(('call', key, call))
                    else:
                        findings.append(f'{where}: \\cite{{{key}}}: {why}')
            elif key.startswith('script:'):
                entry = _script_entry(ident, roots, tr)
                if entry is None:
                    findings.append(f'{where}: \\cite{{{key}}}: no file {ident} under the run (give its path from '
                                    'the sandbox or the assay directory)')
                    continue
                cited.append(('script', key, entry))
                if tr is None or not entry['runs']:
                    advice.append(f'{key}: no recorded run of the script'
                                  + ('' if tr else ' (no trace of the run)') + '; the citation gives its hash only')
                elif entry['edited_after_run']:
                    advice.append(f'{key}: the script was edited after its last recorded run; rerun it so the '
                                  'numbers it gave match the script cited')
            elif tr is None:
                findings.append(f'{where}: \\cite{{{key}}}: no trace of the run was found (looked for the run '
                                'record\'s trace, TOOLBASE_TRACE_DIR and note.json\'s trace)')
            elif ident not in tr['calls']:
                findings.append(f'{where}: \\cite{{{key}}}: no call {ident} in the trace ({", ".join(tr["dirs"])}); '
                                'use the id a tool result ends with, [toolbase call <id>]')
            else:
                cited.append(('call', key, tr['calls'][ident]))
    if tr is not None and tr['calls']:
        # Each step's sections cite the tool calls its results came from: its helper held the ids.
        plan = (note.get('assay') or {}).get('plan') or []
        by_step = {}
        for sec in note.get('sections') or []:
            if sec.get('type') in plan and sec.get('file'):
                f = Path(d) / sec['file']
                keys = _trace.cite_keys(f.read_text()) if f.is_file() else []
                by_step.setdefault(sec['type'], []).append(
                    (sec['file'], any(k.startswith(('call:', 'file:')) for k in keys)))
        for step, secs in by_step.items():
            if not any(ok for _, ok in secs):
                findings.append(f'{step}: its sections ({", ".join(f for f, _ in secs)}) cite no tool call; cite the '
                                'call behind each result where it is established, \\cite{file:<path>} or '
                                '\\cite{call:<id>} (the helper who ran the tools holds them)')
        cited_calls = {c['id'] for kind, _, c in cited if kind == 'call'}
        uncited = sorted({c.get('tool') for c in tr['calls'].values()
                          if c.get('ok') and c.get('tool') not in NOT_RESULT_TOOLS and c['id'] not in cited_calls})
        if not cited_calls:
            findings.append('citations: the note cites no tool call, though the run made '
                            f'{len(tr["calls"])}; a result a tool computed is cited as \\cite{{call:<id>}} where it is '
                            'established, so a reader can see the tool, version and arguments behind it'
                            + (f' (tools that produced results here: {", ".join(uncited)})' if uncited else ''))
        else:
            # Only the results the note itself rests on: a record in its records table that a tool call wrote and
            # no citation reaches. A tool the note does not draw on needs no citation.
            for rec, call in _uncited_record_calls(note, tr, cited_calls)[:8]:
                advice.append(f'citations: {rec["record"]} (behind "{rec.get("number", "")}") was written by '
                              f'{call.get("tool")} call {call["id"]}, which the note does not cite; cite it where '
                              f'that result is established, \\cite{{file:{rec["record"]}}}')
    if tr is not None:
        calls = [c for kind, _, c in cited if kind == 'call']
        for c in calls:
            for path, what in _trace.changed_files(c, roots):
                advice.append(f'call:{c["id"]} ({c.get("tool")}): output {path} {what}')
        tr['cited'] = calls
        tr['cite_args'] = cite_args
    note['_cited'] = cited
    note['_merged'], note['_distinct'] = _merge_plan(d, note, cited)
    return findings


def _merge_plan(d, note, cited):
    """How the call boxes are grouped. Calls of one tool cited in one \\cite (a check run at three parameter
    points) share a box, keyed by the first: {first key: [the other keys]}. Boxes of one tool that are cited
    apart show the arguments that tell them apart: {key: [argument names]}."""
    calls = {key: c for kind, key, c in cited if kind == 'call'}
    merged, absorbed = {}, set()
    for _, text in _citing_texts(d, note):
        for group in _trace.cite_groups(text):
            by_tool = {}
            for k in group:
                if k in calls and k not in absorbed and k not in merged:
                    by_tool.setdefault(calls[k].get('tool'), []).append(k)
            for keys in by_tool.values():
                ids = list(dict.fromkeys(calls[k]['id'] for k in keys))
                if len(ids) > 1:
                    merged[keys[0]] = keys[1:]
                    absorbed.update(keys[1:])
    distinct, by_tool = {}, {}
    for key, c in calls.items():
        if key not in absorbed:
            by_tool.setdefault(c.get('tool'), []).append(key)
    for keys in by_tool.values():
        if len(keys) > 1:
            names = _trace.differing_args([calls[k] for k in keys])
            for k in keys:
                distinct[k] = names
    return merged, distinct


def _uncited_record_calls(note, tr, cited_ids):
    """(record entry, call) for each record of the note's records table that a tool call wrote and that call is not
    cited: the high-impact citations missing."""
    out = []
    for rec in note.get('records') or []:
        path = str(rec.get('record') or '').strip('/')
        if not path:
            continue
        best = None
        for c in tr['calls'].values():
            if c.get('tool') in NOT_RESULT_TOOLS:
                continue                    # a build or a check that names the file did not compute it
            start = _trace._instant(c.get('ts_start'))
            for f in c.get('files') or []:
                fp = str((f or {}).get('path') or '')
                if (fp == path or fp.endswith('/' + path)) and _trace._instant(f.get('mtime')) >= start:
                    if best is None or _trace._instant(c.get('ts_end')) > _trace._instant(best.get('ts_end')):
                        best = c
        if best is not None and best['id'] not in cited_ids:
            out.append((rec, best))
    return out


def _latest_writer(calls):
    """Of the calls that wrote a file, the one to cite: a call that computes over one that fetches, builds or checks
    (a BuildNote that lists the file), then the latest."""
    return max(calls, key=lambda c: (c.get('tool') not in NOT_RESULT_TOOLS, _trace._instant(c.get('ts_end'))),
               default=None)


def _call_that_wrote(path, roots, tr):
    """The tool call that last wrote a file of the run, from its recorded files: (call, None), or (None, why not).
    A call wrote the file when it records the file modified during the call, or records an archive modified during
    the call that holds the file (unpacked below the archive's directory, with the archive's old modification time).
    The path is from the sandbox or the assay directory."""
    p = Path(path)
    found = p if p.is_absolute() and p.exists() else next((r / p for r in roots if (r / p).exists()), None)
    if found is None:
        return None, f'no file {path} under the run (give its path from the sandbox or the assay directory)'
    found = found.resolve()
    rels = {found.relative_to(r).as_posix() for r in roots if found.is_relative_to(r)}
    wrote = []
    for c in tr['calls'].values():
        start = _trace._instant(c.get('ts_start'))
        for f in c.get('files') or []:
            if not isinstance(f, dict) or not f.get('path') or _trace._instant(f.get('mtime')) < start:
                continue
            fp = str(f['path'])
            if fp in rels or fp == str(found):
                wrote.append(c)
                break
            if fp.lower().endswith(_trace.ARCHIVE_EXT):
                archive = _trace.resolve(fp, roots)
                if archive is not None and _trace.archive_member(archive, found) is not None:
                    wrote.append(c)
                    break
    if not wrote:
        return None, (f'nothing in the trace wrote {path}: no tool call recorded it or an archive holding it, '
                      'none was given a directory holding it while it was written, and no command or edit in the '
                      'trace\'s commands.jsonl names it; cite the script that computed it, \\cite{script:<path>}')
    return _latest_writer(wrote), None


def _call_given_directory(path, roots, tr, slack=2.0):
    """The tool call that wrote a file into a directory it was given (an output_dir, a UFO it built) and records the
    directory, not the file: a call given a directory holding the file, other than a root of the run, whose time
    window holds the file's modification time. The deepest such directory decides, then _latest_writer. None when
    no call was."""
    p = Path(path)
    found = p if p.is_absolute() and p.exists() else next((r / p for r in roots if (r / p).exists()), None)
    if found is None or not found.is_file():
        return None
    found = found.resolve()
    mtime, top = found.stat().st_mtime, {Path(r).resolve() for r in roots}
    best, depth = [], -1
    for c in tr['calls'].values():
        a, b = _trace._instant(c.get('ts_start')), _trace._instant(c.get('ts_end') or c.get('ts_start'))
        if not (a and a - slack <= mtime <= b + slack):
            continue
        dirs = [x for x in _trace.call_dirs(c, roots) if x not in top and found.is_relative_to(x)]
        n = max((len(x.parts) for x in dirs), default=-1)
        if n > depth:
            best, depth = [c], n
        elif n == depth and n >= 0:
            best.append(c)
    return _latest_writer(best) if depth >= 0 else None


def _writer_entry(path, roots, tr):
    """For a file of the run no tool call wrote: the script whose command wrote it (a script entry, as
    \\cite{script:...} gives), else the command or edit itself; None when the trace's commands hold neither."""
    p = Path(path)
    found = p if p.is_absolute() and p.exists() else next((r / p for r in roots if (r / p).exists()), None)
    if found is None or not (tr or {}).get('commands'):
        return None
    found = found.resolve()
    rel = next((found.relative_to(r).as_posix() for r in roots if found.is_relative_to(r)), found.name)
    cmd = _trace.command_that_wrote(tr['commands'], rel, found, found.stat().st_mtime, scripts_root=roots)
    if cmd is None:
        return None
    src = _trace.script_that_wrote(cmd.get('command'), rel, cmd.get('cwd'), roots)
    if src is None:
        script = _trace.script_in(cmd.get('command'))
        src = _trace._find_script(script, cmd.get('cwd'), roots, cmd.get('command')) if script else None
    if src is not None:
        entry = _script_entry(str(src.resolve()), roots, tr)
        if entry is not None:
            entry['wrote'] = rel
            return entry
    st = found.stat()
    return {'path': str(path), 'rel': rel, 'sha256': _trace.sha256(found), 'bytes': st.st_size,
            'mtime': st.st_mtime, 'runs': [cmd], 'edited_after_run': False, 'written_by': True}


def _script_entry(path, roots, tr):
    """A cited script: its path relative to the root it was found under, hash, size, mtime, and its recorded runs
    (latest first); None when no root holds the file."""
    p = Path(path)
    found = p if p.is_absolute() and p.is_file() else next((r / p for r in roots if (r / p).is_file()), None)
    if found is None:
        return None
    found = found.resolve()
    rel = next((found.relative_to(r).as_posix() for r in roots if found.is_relative_to(r)), found.name)
    st = found.stat()
    runs = _trace.script_runs((tr or {}).get('commands'), rel, found)
    last = runs[0] if runs else None
    return {'path': str(path), 'rel': rel, 'sha256': _trace.sha256(found), 'bytes': st.st_size,
            'mtime': st.st_mtime, 'runs': runs,
            'edited_after_run': bool(last) and st.st_mtime > _trace._instant(last.get('ts_start')) + 1}


# ---------------------------------------------------------------- writing note.tex

def _names(names):
    names = list(names)
    if len(names) <= 2:
        return ' and '.join(names)
    return ', '.join(names[:-1]) + ' and ' + names[-1]


def _byline(raw):
    """(names, affiliation lines) for the masthead. One author, or authors who share every affiliation: the
    affiliations one per line, unnumbered. Otherwise each distinct affiliation is numbered in order of
    appearance and marked after each name."""
    people = _authors(raw)
    affs = list(dict.fromkeys(x for a in people for x in a['affiliations']))
    shared = all(a['affiliations'] == people[0]['affiliations'] for a in people) if people else True
    if shared:
        return _names(a['name'] for a in people), affs
    marks = {x: i for i, x in enumerate(affs, 1)}
    names = [a['name'] + (r'\textsuperscript{%s}' % ','.join(str(marks[x]) for x in a['affiliations'])
                          if a['affiliations'] else '') for a in people]
    return _names(names), [r'\textsuperscript{%d}%s' % (marks[x], x) for x in affs]


def _version_key(v):
    """Versions in order, numbers by value; a part that is not a number (\"unknown\", a commit) sorts after them."""
    return [(0, int(x), '') if x.isdigit() else (1, 0, x) for x in re.split(r'[.\-]', str(v))]


def _at(name):
    """A name and its version as name@version ("hylo 0.3.0" and "hylo@0.3.0" alike); a name without one
    as it is."""
    m = re.match(r'^(.*\S)\s+v?(\d+(?:\.\d+)+\S*)$', str(name))
    return f'{m[1]}@{m[2]}' if m else str(name)


def _with(pw, tools=()):
    """What prepared the note, one per line in typewriter type: phenomaton, every other toolkit of the provenance
    with each version it ran at (heptapod@3.3.2,3.4.0), the harness and the models, as name@version."""
    items = [r'\texttt{phenomaton@%s}' % __version__]
    versions = {}
    for x in tools:
        if x.get('toolkit') and x.get('toolkit') != 'phenomaton' and x.get('version'):
            versions.setdefault(x['toolkit'], set()).add(str(x['version']))
    for kit, vs in versions.items():
        items.append(r'\texttt{%s@%s}' % (_plain(kit), _plain(','.join(sorted(vs, key=_version_key)))))
    if pw.get('harness'):
        items.append(r'\texttt{%s}' % _at(pw['harness']))
    items += [r'\texttt{%s}' % m for m in pw.get('models') or []]
    return r' \\ '.join(items)


def render(note):
    """The LaTeX source of a checked note: title and overview, the sections, the Summary (the author's text, the
    table of results, the open issues), the appendix of provenance and records, the references."""
    a = note['assay']
    byline = _byline(note.get('authors'))
    src, home = note.get('_src'), note.get('_home')
    split = src is not None and src != home          # the note's own files are in meta/
    at = META + '/' if split else ''
    note['_spans'] = spans = []

    def body(rel):
        """A section's text. With the note's files in meta/ it is set into note.tex, so that file reads as the whole
        note; its lines are kept, so an error LaTeX reports in note.tex is given back by the section's own line."""
        text = (src / rel).read_text() if split and (src / rel).is_file() else None
        if text is None or r'\endinput' in text:
            return [r'\input{%s}' % (at + Path(rel).with_suffix('').as_posix())]
        text = text.rstrip('\n')
        spans.append((sum(x.count('\n') + 1 for x in L) + 2, text.count('\n') + 1, at + rel))
        return ['%% ---- %s' % (at + rel), text, '% ----']

    L = ['%% Generated by phenomaton.note from %snote.json and %ssections/. Do not edit this file:' % (at, at),
         '% change those and run `python -m phenomaton.note build` (or BuildNote) again.',
         r'\documentclass{%sphenomaton-note}' % at] + (
         [r'\graphicspath{{%s/}{%s/}{./}}' % (FIGS, META)] if split else []) + [
         r'\usepackage%s' % (p if '{' in p else '{%s}' % p) for p in note.get('packages', [])] + (
         [note['macros']] if note.get('macros') else []) + [
         r'\phtitle{%s}' % note['title'],
         r'\phsubtitle{%s}' % note.get('subtitle', ''),
         r'\phshorttitle{%s}' % note.get('short_title', note['title']),
         r'\phdate{%s}' % note.get('date', _dt.date.today().isoformat()),
         r'\phauthors{%s}' % byline[0],
         r'\phaffiliations{%s}' % r' \\ '.join(byline[1]),
         r'\phwith{%s}' % _with(note.get('prepared_with') or {}, (note.get('provenance') or {}).get('tools', [])),
         r'\phversion{%s}' % __version__,
         r'\hypersetup{pdftitle={%s},pdfauthor={%s},pdfsubject={Phenomaton note, assay %s}}' % (
             re.sub(r'[\\$^_{}]', '', note['title']),
             re.sub(r'[\\$^_{}]', '', ', '.join(x['name'] or '' for x in _authors(note.get('authors')))),
             re.sub(r'[\\$^_{}]', '', a['id'])),
         r'\begin{document}', r'\phmaketitle',
         r'\begin{phoverview}', r'\phquestion{%s}' % note['question'], r'\phpunchline{%s}' % note['punchline'],
         note['overview']] + (
         [r'\phtocheck{%s}' % ''.join(r'\item %s' % x for x in note['to_check'])] if note.get('to_check') else []) + [
         r'\end{phoverview}', r'\phcontents', '']
    ans = note.get('answer')
    if ans:
        n = len(ans['columns'])
        L += [r'\begin{table}[t]\footnotesize\centering',
              r'\begin{tabularx}{\linewidth}{@{}%s@{}}\toprule' % ('l' + ' Y' * (n - 1)),
              ' & '.join(r'\textbf{%s}' % c for c in ans['columns']) + r'\\\midrule']
        L += [' & '.join(row) + r'\\' for row in ans['rows']]
        L += [r'\bottomrule\end{tabularx}', r'\caption{%s}\label{tab:answer}' % ans['caption'], r'\end{table}', '']
    for s in [x for x in note['sections'] if not x.get('appendix')]:
        if s.get('title'):
            L.append(r'\section{%s}\label{sec:%s}' % (s['title'], slug(s['title'])))
        if s.get('file'):
            L += body(s['file']) + ['']
        if s.get('_entries') is not None:
            main, rest = split_constraints(s['_entries'])
            L += render_constraint_summaries(main) if rest else render_constraints(main)
            if rest:
                L += [r'Further constraints, weaker or less relevant, are in Appendix~\ref{app:other-constraints}.', '']
        if s.get('_decay'):
            L += [r'\input{%s/decay-table}' % s['_decay'], '']
    L += [r'\FloatBarrier', r'\section{Summary}\label{sec:summary}']
    L += body(note['summary']) + ['']
    if note.get('open_issues'):
        L += [r'\paragraph{Open issues:}', r'\begin{itemize}'] + [r'\item %s' % x for x in note['open_issues']] + [
            r'\end{itemize}']
    prov = note['provenance']
    L += ['', r'\FloatBarrier', r'\appendix',
          r'\section{Checks by step}\label{app:checks}',
          r'Table~\ref{tab:results} gives each step of the work, what it found, and the check behind it.',
          r'\begin{table}[h]\footnotesize\centering',
          r'\begin{tabularx}{\linewidth}{@{}l Y R{0.22\linewidth} l@{}}\toprule',
          r'\textbf{Step} & \textbf{Finding} & \textbf{Result} & \textbf{Check}\\\midrule']
    for n, f in enumerate(note['findings'], 1):
        L.append(r'\phfinding{%d}{%s}{%s}{%s}{%s}' % (n, f['stage'], f['text'], f['result'], f['gate']))
    L += [r'\bottomrule\end{tabularx}',
          r'\caption{Checks by step. The record behind each result is listed in '
          r'Appendix~\ref{app:provenance}.}\label{tab:results}', r'\end{table}', r'\FloatBarrier', '']
    for s in [x for x in note['sections'] if x.get('appendix')]:
        # A section the author placed in the appendix: detail the main text points to.
        if s.get('title'):
            L.append(r'\section{%s}\label{sec:%s}' % (s['title'], slug(s['title'])))
        if s.get('file'):
            L += body(s['file']) + [r'\FloatBarrier', '']
    split = [split_constraints(s['_entries']) for s in note['sections'] if s.get('_entries') is not None]
    rest = [e for main, more in split if more for e in main + more]
    if rest:
        L += [r'\section{Constraint entries}\label{app:other-constraints}',
              r'Each constraint weighed, the leading ones first, with its source, why it applies, the conversion to '
              r"the model's parameters and the bound.", ''] + render_constraints(rest) + [
            r'\FloatBarrier', '']
    for s in note['sections']:
        if s.get('_decay'):
            L += [r'\section{Decay channels}\label{app:decay-channels}', r'\input{%s/decay-table-appendix}' % s['_decay'],
                  r'\FloatBarrier', '']
    L += [r'\section{Provenance and records}\label{app:provenance}',
          r'The assay \texttt{%s}%s, run as %s.' % (
              tt(a['id']).replace(r'\texttt{', '{'), f" ({a['kind']})" if a.get('kind') else '',
              r'\,$\to$\,'.join(a['plan'])),
          r'Each number in Table~\ref{tab:results} is held by the record listed against it below.',
          '', r'\subsection*{Tools}']
    tr = note.get('_trace')
    if tr:
        n_agents = len({c.get('agent') for c in tr['calls'].values()})
        L += ["From the run's trace: %d tool call%s by %d agent%s." % (
            len(tr['calls']), 's' * (len(tr['calls']) != 1), n_agents, 's' * (n_agents != 1)), '',
            r'\begin{phtoolcalls}']
        L += [r'%s & %s & %s & %d\\' % (tt(x['name']), tt(x['toolkit']), tt(x['version']), x['calls'])
              for x in prov['tools']]
        L.append(r'\end{phtoolcalls}')
    else:
        L.append(r'\begin{phtools}')
        for x in prov['tools']:
            L.append(r'%s & %s & %s\\' % (tt(x['name']), tt(x['toolkit']), tt(x['version'])))
        L.append(r'\end{phtools}')
    if prov.get('environment'):
        L += [r'\begin{itemize}'] + [r'\item %s' % x for x in prov['environment']] + [r'\end{itemize}']
    owed = note.get('_software')
    if owed is None:
        owed = note['_software'] = software.owed(prov.get('tools') or [])
    if owed:
        L += [r'\subsection*{Software}',
              r'This work ran the software below through the tools above. Its authors ask for these references; '
              r'cite them when you use a result of this note.', r'\begin{itemize}']
        # A reference the note already lists (the same arXiv number or DOI) is cited by the note's own key.
        alias = {r['key']: software.same_as(r['bibtex'], note.get('references'))
                 for pkg in owed for r in pkg['references']}
        for pkg in owed:
            keys = ','.join(alias[r['key']] or r['key'] for r in pkg['references'] if not r['when'])
            parts = [r'\cite{%s}' % keys] if keys else []
            parts += [r'\cite{%s} for %s' % (alias[r['key']] or r['key'], _plain(r['when']))
                      for r in pkg['references'] if r['when']]
            where = r' (\url{%s})' % pkg['url'] if pkg.get('url') and not re.search(r'[\s{}\\]', pkg['url']) else ''
            L.append(r'\item %s%s~%s' % (_plain(pkg['name']), where, '; '.join(parts)))
        L.append(r'\end{itemize}')
    if prov.get('artifacts'):
        L += [r'\subsection*{Artifacts}', r'\begin{itemize}'] + [
            r'\item %s: %s' % (x['what'], tt(x['path'])) for x in prov['artifacts']] + [r'\end{itemize}']
    if prov.get('regenerate'):
        L += [r'\subsection*{To regenerate}', r'\begin{phcommands}'] + list(prov['regenerate']) + [r'\end{phcommands}']
    L += [r'\subsection*{Records}', r'\begin{phrecords}']
    for r in note['records']:
        L.append(r'%s & %s & \phkind{%s}\\' % (r['number'], tt(r['record']), r['kind']))
    L.append(r'\end{phrecords}')
    cited = note.get('_cited') or [('call', 'call:' + c['id'], c) for c in (tr or {}).get('cited') or []]
    if note.get('references') or cited or owed:
        L += ['', r'\begin{thebibliography}{99}\small']
        L += [r'\bibitem{%s} %s' % (r['key'], r['text']) for r in note.get('references') or []]
        # The software's references, unless the note's own list already has the key or the paper.
        own_keys = {r['key'] for r in note.get('references') or []}
        L += [r'\bibitem{%s} %s' % (r['key'], software.bib_text(r['bibtex']))
              for pkg in owed for r in pkg['references']
              if r['key'] not in own_keys and not software.same_as(r['bibtex'], note.get('references'))]
        merged = note.get('_merged') or {}
        absorbed = {k for ks in merged.values() for k in ks}
        by_key = {key: c for kind, key, c in cited if kind == 'call'}
        for kind, key, c in cited:
            if key in absorbed:
                continue
            if kind != 'call':
                L.append(render_script(key, c, tr))
            elif key in merged:
                L.append(render_calls(key, [c] + [by_key[k] for k in merged[key]], merged[key], tr))
            else:
                L.append(render_call(c, tr, key, (note.get('_distinct') or {}).get(key)))
        L.append(r'\end{thebibliography}')
    L += [r'\end{document}', '']
    return '\n'.join(L)


# Commands a quote from a TeX source may keep in its math: standard math and the class's units. A math span with any
# other command is printed as written, so an author's own macro never breaks the build.
QUOTE_MATH = set("""text textrm textit mathrm mathit mathbf mathcal mathsf rm it bf operatorname frac dfrac tfrac sqrt
to rightarrow leftarrow leftrightarrow times cdot pm mp le leq ge geq ll gg lesssim gtrsim sim simeq approx propto
neq infty prime ell hbar partial nabla left right big Big bigl bigr bar overline tilde widetilde hat widehat vec dot
ddot alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi rho sigma tau
upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega ln log exp sin cos tan
min max quad qquad GeV TeV MeV fb invfb BR""".split())
_QUOTE_LITERAL = {'\\': r'\textbackslash{}', '_': r'\_', '#': r'\#', '%': r'\%', '&': r'\&', '$': r'\$',
                  '{': r'\{', '}': r'\}', '~': r'\textasciitilde{}', '^': r'\textasciicircum{}'}


def _literal(text):
    return ''.join(_QUOTE_LITERAL.get(c, c) for c in str(text))


def _quote(text):
    """Text quoted from a source, as LaTeX. The words print as written; a $...$ or \\(...\\) span from a TeX source
    is set as math when it uses only standard commands (QUOTE_MATH) with balanced braces, else as written; the
    text spacing and escapes of TeX (\\, \\% \\& \\_ \\# ~) keep their meaning."""
    text, out, i = str(text), [], 0
    for m in re.finditer(r'(?<!\\)\$([^$]+)(?<!\\)\$|\\\((.+?)\\\)', text):
        out.append(_text_quote(text[i:m.start()]))
        body = m.group(1) if m.group(1) is not None else m.group(2)
        ok = (set(re.findall(r'\\([A-Za-z]+)', body)) <= QUOTE_MATH and not lint_fragment('$%s$' % body)
              and body.count('{') == body.count('}'))
        out.append('$%s$' % body if ok else _literal(m.group(0)))
        i = m.end()
    out.append(_text_quote(text[i:]))
    return ''.join(out)


def _text_quote(text):
    """Quoted words outside math: TeX's spacing and escaped characters kept, everything else printed as written."""
    return re.sub(r'\\[,%&_#]|~|[^~\\]+|\\', lambda m: m.group(0) if m.group(0).startswith('\\') and len(m.group(0)) == 2
                  or m.group(0) == '~' else _literal(m.group(0)), text)


def render_script(key, entry, trace):
    r"""The \bibitem of a cited script, in the tool-call box: the script's name on the frame's top left and `script`
    on its top right; the agent and time of its last recorded run with the command's id; the command line that
    ran it; the script with its short hash and size; a failed run says so."""
    runs = entry.get('runs') or []
    last = runs[0] if runs else None
    lines = []
    if last:
        agent = ((trace or {}).get('agents') or {}).get(last.get('agent')) or {}
        who = agent.get('label') or last.get('agent') or 'unknown agent'
        more = ' (%d runs)' % len(runs) if len(runs) > 1 else ''
        lines.append(r'%s, %s%s\hfill command %s' % (_literal(who), _literal(_trace.when(last.get('ts_end') or
                                                       last.get('ts_start'))), more, tt(last.get('id') or '?')))
        lines.append(r'\phcallfield{ran}' + tt(_trace.command_line(last.get('command'), entry['rel'])))
    else:
        lines.append('no recorded run')
    lines.append(r'\phcallfield{script}%s\enspace(sha256 \texttt{%s}, %s)' % (
        tt(entry['rel']), _literal(entry['sha256'][:10]), _trace.size(entry.get('bytes'))))
    if last and last.get('ok') is False:
        lines.append(r'\phcallfield{result}\texttt{failed}')
    title = _literal(entry['rel'].rsplit('/', 1)[-1])
    if entry.get('written_by'):
        lines = [x.replace(r'\phcallfield{script}', r'\phcallfield{file}') for x in lines]
        return r'\bibitem{%s}\begin{phcall}{%s}{%s}%s\end{phcall}' % (
            key, title, 'edit' if (runs and runs[0].get('writes')) else 'command', r'\par '.join(lines))
    if entry.get('wrote'):
        lines.append(r'\phcallfield{wrote}' + tt(entry['wrote']))
    return r'\bibitem{%s}\begin{phcall}{%s}{script}%s\end{phcall}' % (key, title, r'\par '.join(lines))


def render_calls(key, calls, aliases, trace):
    r"""One box for several calls of a tool cited together: the tool and its toolkit on the frame, a line per call
    with its agent, time and id and the arguments that differ among them, and the other keys pointing to the same
    reference."""
    c0 = calls[0]
    title = r'%s (%d calls)' % (_literal(c0.get('tool') or 'unknown tool'), len(calls))
    kit = _literal(c0.get('toolkit') or '?') + ('@' + _literal(c0['version']) if c0.get('version') else '')
    common = [(k, v) for k, v in _trace.salient_args(c0, (trace.get('cite_args') or {}).get(c0.get('tool')))
              if k not in _trace.differing_args(calls) and not k.startswith('output')]
    lines = []
    if common:
        lines.append(r'\phcallfield{args}' + r';\enspace '.join(
            r'\texttt{%s~=~%s}' % (tt(k)[8:-1], tt(v)[8:-1]) for k, v in common))
    differ = _trace.differing_args(calls)
    salient = [k for k, _ in _trace.salient_args(c0, (trace.get('cite_args') or {}).get(c0.get('tool')), n=99)]
    # What tells the calls apart: the differing arguments a citation of the tool shows, else the first two other
    # differing ones (outputs aside); with none, the hash of each call's first input file.
    shown = [k for k in differ if k in salient] or [k for k in differ if not k.startswith('output')][:2]
    agents = trace.get('agents') or {}
    for c in calls:
        who = (agents.get(c.get('agent')) or {}).get('label') or c.get('agent') or 'unknown agent'
        vals = [(k, _trace.shorten((c.get('args') or {}).get(k) if isinstance((c.get('args') or {}).get(k),
                                                                              (str, int, float, bool))
                                   else json.dumps((c.get('args') or {}).get(k), separators=(',', ':'))))
                for k in shown]
        if not vals:
            first = next((f for f in c.get('files') or [] if isinstance(f, dict) and f.get('sha256')), None)
            if first:
                vals = [(Path(first['path']).name + ' sha256', first['sha256'][:10])]
        status = '' if c.get('ok', True) else r'\enspace failed'
        lines.append(r'\phcallfield{call}%s\enspace %s, %s%s%s' % (
            tt(c['id']), _literal(who), _literal(_trace.when(c.get('ts_end') or c.get('ts_start'))),
            (r';\enspace ' + r';\enspace '.join(r'\texttt{%s~=~%s}' % (tt(k)[8:-1], tt(v)[8:-1]) for k, v in vals))
            if vals else '', status))
    return (r'\bibitem{%s}\begin{phcall}{%s}{%s}%s\end{phcall}' % (key, title, kit, r'\par '.join(lines))
            + ''.join(r'\phcitealias{%s}' % a for a in aliases))


def render_call(call, trace, key=None, distinct=None):
    r"""The \bibitem of a cited tool call, typeset as a tool-call box: the tool on the frame's top left and
    toolkit@version on its top right;
    the agent and the time; the salient arguments; the files it wrote, then those it read, with short hashes and
    sizes; the result when short."""
    agent = (trace.get('agents') or {}).get(call.get('agent')) or {}
    who = agent.get('label') or call.get('agent') or 'unknown agent'
    title = _literal(call.get('tool') or 'unknown tool')
    kit = _literal(call.get('toolkit') or '?') + ('@' + _literal(call['version']) if call.get('version') else '')
    lines = [r'%s, %s\hfill call %s' % (_literal(who), _literal(_trace.when(call.get('ts_end') or call.get('ts_start'))),
                                       tt(call['id']))]
    args = _trace.salient_args(call, (trace.get('cite_args') or {}).get(call.get('tool')))
    # Arguments that tell this box apart from another box of the same tool, when they are not shown already.
    shown = {k for k, _ in args}
    for k in distinct or []:
        v = (call.get('args') or {}).get(k)
        if k not in shown and v is not None:
            args.append((k, _trace.shorten(v if isinstance(v, (str, int, float, bool))
                                           else json.dumps(v, separators=(',', ':')))))
    if args:
        lines.append(r'\phcallfield{args}' + r';\enspace '.join(
            r'\texttt{%s~=~%s}' % (tt(k)[8:-1], tt(v)[8:-1]) for k, v in args))
    files = _trace.call_files(call)
    for kind, f in files[:3]:
        meta = ', '.join(x for x in (r'sha256 \texttt{%s}' % _literal(f['sha256'][:10]) if f.get('sha256') else
                                     'not hashed', _trace.size(f.get('bytes'))) if x)
        lines.append(r'\phcallfield{%s}%s\enspace(%s)' % (kind, tt(f['path']), meta))
    if len(files) > 3:
        lines.append(r'\phcallfield{}and %d more file%s' % (len(files) - 3, 's' * (len(files) > 4)))
    res = _trace.result_line(call)
    if res:
        lines.append(r'\phcallfield{result}' + tt(res))
    return r'\bibitem{%s}\begin{phcall}{%s}{%s}%s\end{phcall}' % (key or 'call:' + call['id'], title, kit,
                                                                     r'\par '.join(lines))


def split_constraints(entries):
    """The entries for the main text and those for the appendix. Entries marked leading, with the searches that do
    not apply listed in the appendix, when any is marked; otherwise all in the main text."""
    if not any(e.get('leading') for e in entries):
        return entries, []
    return [e for e in entries if e.get('leading')], [e for e in entries if not e.get('leading')]


def render_constraint_summaries(entries):
    """The main text's form of the leading entries: for each, its short name with the citation, the bound and where it
    holds; the source's sentence, why it applies and the conversion are in its full entry in the appendix."""
    L = []
    for e in entries:
        if e.get('applies') == 'no':
            continue
        src = e['source']
        status = '' if e.get('status', 'published') == 'published' else r' \emph{(%s)}' % e['status']
        L += [r'\paragraph{%s%s:} %s%s Valid for %s (Appendix~\ref{con:%s}).' % (
                  e.get('name') or e['measurement'], r'~\cite{%s}' % src['cite'] if src.get('cite') else '',
                  e['bound'].rstrip(), status, e['domain'].rstrip().rstrip('.'), slug(e['id'])), '']
    return L


def render_constraints(entries):
    """The LaTeX of a section's constraint entries: each that applies as a subsection (measurement, source, why
    it applies, conversion, bound), then one line for each that does not."""
    L = []
    for e in entries:
        if e.get('applies') == 'no':
            continue
        src = e['source']
        status = '' if e.get('status', 'published') == 'published' else r' \emph{(%s)}' % e['status']
        L += [r'\subsection{%s}\label{con:%s}' % (e['measurement'], slug(e['id'])),
              r"\paragraph{Source:} ``%s''%s%s; %s." % (
                  _quote(src['quote']), f" ({src['where']})" if src.get('where') else '',
                  r'~\cite{%s}' % src['cite'] if src.get('cite') else '', tt(src['file'])),
              r'\paragraph{Why it applies%s:} %s' % (' after translation' if e['applies'] == 'after translation'
                                                     else '', e['why']),
              r'\paragraph{Conversion:}', r'\begin{align*}', ' \\\\\n'.join(e['conversion']), r'\end{align*}',
              r'\paragraph{Bound:} %s%s Valid for %s.' % (e['bound'], status, e['domain'].rstrip().rstrip('.')), '']
    out = [e for e in entries if e.get('applies') == 'no']
    if out:
        L += [r'\paragraph{Searches that do not apply:}', r'\begin{itemize}']
        L += [r'\item %s%s: %s' % (e['measurement'], r'~\cite{%s}' % e['source']['cite']
                                   if (e.get('source') or {}).get('cite') else '', e['why']) for e in out]
        L += [r'\end{itemize}', '']
    return L


# ---------------------------------------------------------------- build

def _read_log(log):
    errors, warnings, pages = [], [], None
    lines = log.splitlines()
    for i, line in enumerate(lines):
        if line.startswith('!') or re.match(r'^\S+\.(tex|sty|cls|def|fd):\d+: ', line):
            errors.append(' '.join(x.strip() for x in lines[i:i + 3]))
        elif 'undefined' in line and ('Reference' in line or 'Citation' in line):
            warnings.append(line.strip())
        m = re.match(r'^Overfull \\hbox \((\d+(?:\.\d+)?)pt too wide\).*?lines? (\d+)', line)
        if m and float(m.group(1)) > 6:
            warnings.append(f'overfull line, {m.group(1)} pt too wide, {line.split(" in ")[-1].strip()}')
        m = re.search(r'Output written on \S+ \((\d+) pages?', line)
        if m:
            pages = int(m.group(1))
    return errors, sorted(set(warnings)), pages


def _own_line(error, spans):
    """A LaTeX error at a line of note.tex that came from a section file, given by that file and its own line."""
    def own(m):
        n = int(m.group(1))
        for start, count, rel in spans:
            if start <= n < start + count:
                return f'{rel}:{n - start + 1}:'
        return m.group(0)
    return re.sub(r'(?:\./)?note\.tex:(\d+):', own, error)


def _trace_report(note):
    tr = note.get('_trace')
    if not tr:
        return None
    return {'dirs': tr['dirs'], 'source': tr['source'], 'calls': len(tr['calls']), 'agents': len(tr['agents']),
            'cited': [c['id'] for c in tr.get('cited') or []],
            'scripts': [e['rel'] for kind, _, e in note.get('_cited') or [] if kind == 'script']}


def build(note_dir, root=None, preview=True):
    """Check, write note.tex, compile and read the log. Returns a report dict; ok is False on any finding."""
    d, src = layout(note_dir)           # d: note.tex, note.pdf and figs/; src: everything else
    split = src != d
    advice = []
    findings, note = check(d, root, advice)
    if findings:
        return {'ok': False, 'stage': 'check', 'findings': findings, 'advice': advice}
    for f in ('phenomaton-note.cls', 'logo.pdf'):
        shutil.copyfile(ASSETS / f, src / f)
    (d / 'note.tex').write_text(render(note))
    # The same references as BibTeX, for a paper that uses the note's results.
    if note.get('_software'):
        (d / 'software.bib').write_text(software.bibliography(note['_software']))
    if not shutil.which('latexmk'):
        return {'ok': False, 'stage': 'compile', 'findings': ['latexmk not found on PATH']}
    r = subprocess.run(['latexmk', '-pdf', '-interaction=nonstopmode', '-halt-on-error', '-file-line-error']
                       + ([f'-outdir={META}'] if split else []) + ['note.tex'],
                       cwd=d, capture_output=True, text=True, timeout=600)
    if split and r.returncode == 0 and (src / 'note.pdf').is_file():
        shutil.copyfile(src / 'note.pdf', d / 'note.pdf')
    log = (src / 'note.log').read_text(errors='replace') if (src / 'note.log').exists() else r.stdout
    errors, warnings, pages = _read_log(log)
    errors = [_own_line(e, note.get('_spans') or []) for e in errors]
    undefined = [w for w in warnings if 'undefined' in w]
    out = {'ok': r.returncode == 0 and not errors and not undefined, 'stage': 'compile',
           'pdf': str(d / 'note.pdf') if (d / 'note.pdf').exists() else None, 'pages': pages,
           'errors': errors[:10] + undefined[:10], 'warnings': [w for w in warnings if w not in undefined][:20],
           'advice': advice, 'prepared_with': note['prepared_with'], 'trace': _trace_report(note),
           'authors': {'names': [x['name'] for x in _authors(note.get('authors'))], 'source': note['authors_source']}}
    if r.returncode != 0 and not errors:
        out['errors'] = [r.stdout[-1500:]]
    if (d / 'software.bib').is_file() and note.get('_software'):
        out['software_bib'] = str(d / 'software.bib')
    if preview and out['pdf'] and shutil.which('pdftoppm'):
        subprocess.run(['pdftoppm', '-png', '-r', '80', '-f', '1', '-l', '1', '-singlefile', str((d / 'note.pdf').resolve()),
                        'note-p1'], cwd=src, capture_output=True)
        if (src / 'note-p1.png').exists():
            out['preview'] = str(src / 'note-p1.png')
    return out


# ---------------------------------------------------------------- init

def init(note_dir, plan, assay_id='ASSAY-ID', kind=None):
    """A skeleton note for a plan: note.json, a suggested file for each section, and the Summary's file."""
    home = Path(note_dir)
    d = home / META
    for old in (home / 'note.json', d / 'note.json'):
        if old.exists():
            raise FileExistsError(f'{old} exists')
    (d / 'sections').mkdir(parents=True, exist_ok=True)
    (home / FIGS).mkdir(exist_ok=True)
    sections = []
    for t in plan:
        for title, required, holds in SECTIONS[t]:
            f = f'sections/{slug(title)}.tex'
            sections.append({'type': t, 'title': title, 'file': f})
            (d / f).write_text(f'% {title} ({t}{"" if required else "; optional"}). A suggestion: rename, merge, split\n'
                               f'% or drop sections in note.json as the work needs.\n% {holds}\n'
                               f'% The build writes this heading from note.json; \\subsection and further \\section\n'
                               f'% are yours. No preamble or bibliography (packages and macros go in note.json).\n')
    (d / 'sections/summary.tex').write_text(f'% Summary. {SUMMARY_HOLDS}\n')
    note = {
        'schema': SCHEMA,
        'title': 'TITLE: what was assayed, in plain words',
        'short_title': 'A short title for the running head',
        'assay': {'id': assay_id, 'kind': kind or 'assay', 'plan': plan},
        'date': _dt.date.today().isoformat(),
        'authors': [],
        'prepared_with': {'harness': 'HARNESS and its version', 'models': ['MODEL']},
        'question': 'What the request asked to be analysed, restated for a reader who never saw it.',
        'punchline': 'The answer, for each object asked about, with its key numbers and their status.',
        'overview': 'How it was found: what was studied, the method, the conditions on the answer.',
        'to_check': ['A check still open that could change the answer (leave the list empty if none).'],
        'findings': [{'stage': t, 'text': f'What the {t} step found.', 'result': 'Its key number.',
                      'gate': 'passed', 'record': 'path/to/record.json'} for t in plan],
        'sections': sections,
        'summary': 'sections/summary.tex',
        'open_issues': ['What was not checked, approximate or unresolved, and its effect.'],
        'provenance': {'tools': [{'name': 'ToolName', 'toolkit': 'heptapod', 'version': 'X.Y.Z'}],
                       'environment': [], 'artifacts': [{'what': 'Runs', 'path': 'runs/'}],
                       'regenerate': ['commands that rerun everything']},
        'records': [{'number': 'Its key number.', 'record': 'path/to/record.json', 'kind': 'computed'}],
        'references': [],
        'packages': [],
        'macros': '',
    }
    (d / 'note.json').write_text(json.dumps(note, indent=1, ensure_ascii=False) + '\n')
    return {'note': str(d / 'note.json'), 'sections': [f'{META}/{s["file"]}' for s in sections]
            + [f'{META}/sections/summary.tex'], 'figures': f'{FIGS}/'}


def _placeholders():
    """The texts of init's skeleton, which a finished note must have replaced."""
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        init(Path(t) / 'n', ['Build'], 'x')
        n = json.loads((Path(t) / 'n' / META / 'note.json').read_text())
    out = {text for _, text in _texts(n) if isinstance(text, str)}
    out |= {n['findings'][0]['record'], n['provenance']['tools'][0]['name'], n['provenance']['regenerate'][0]}
    out |= {f'What the {t} step found.' for t in TYPES}
    out |= {'HARNESS and its version', 'MODEL'}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m phenomaton.note', description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sp = sub.add_parser('init')
    sp.add_argument('dir')
    sp.add_argument('--plan', required=True, help='comma-separated: ' + ','.join(TYPES))
    sp.add_argument('--assay', default='ASSAY-ID')
    sp.add_argument('--kind')
    for name in ('check', 'build'):
        sp = sub.add_parser(name)
        sp.add_argument('dir')
        sp.add_argument('--root')
    sp = sub.add_parser('constraints', help='check a directory of constraint entries')
    sp.add_argument('dir')
    sp.add_argument('--root', default='.')
    a = ap.parse_args(argv)
    if a.cmd == 'constraints':
        problems = check_constraints(a.dir, a.root)
        print(json.dumps({'ok': not problems, 'problems': problems}, indent=1))
        return 0 if not problems else 1
    if a.cmd == 'init':
        print(json.dumps(init(a.dir, a.plan.split(','), a.assay, a.kind), indent=1))
        return 0
    if a.cmd == 'check':
        advice = []
        findings, _ = check(a.dir, a.root, advice)
        print(json.dumps({'ok': not findings, 'findings': findings, 'advice': advice}, indent=1))
        return 0 if not findings else 1
    out = build(a.dir, a.root)
    print(json.dumps(out, indent=1))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
