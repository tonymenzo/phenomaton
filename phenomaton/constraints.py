r"""Constraint entries: one file per measurement weighed against the model.

An entry (`phenomaton-constraint/1`) says what was measured, where it was read, whether it applies to this model and
why, how it converts to the model's parameters, and what it then excludes. The assay keeps them in
`records/constraints/<id>.json`; the note renders them, and a reader can check each one against its source.

  schema       "phenomaton-constraint/1"
  id           the file's stem
  measurement  LaTeX: the experiment, the process and final state, the exposure
  name         LaTeX: a short name for the main text, the experiment, process and exposure in a few words, e.g.
               "Belle $e^+e^- \\to A'h'$, $977~\\mathrm{fb}^{-1}$" (optional; the measurement otherwise)
  source       {"id": the source's versioned identifier (arXiv:2103.02708v2, a DOI, or
                HEPData:ins1849964/v2/t3), "file": the paper, table or HEPData file kept in the assay, relative to
                the assay directory, "sha256": its hash, "quote": the sentence, caption or table row the bound is
                read from (a sentence as the source writes it, its $...$ math kept; a HEPData row as
                "column = value, ..." with the table's own names, not the file's YAML), "where": the table, figure
                or equation, "cite": a key of the note's references, or a trace citation call:<id>, file:<path> or script:<path> (optional)}
  applies      "yes", "after translation" (it applies once converted) or "no"
  why          LaTeX: what the measurement assumed against this model (production, decays, lifetime, mass range,
               quantum numbers, nature), and so why it applies or not
  status       "published", "preliminary" or "projected"
  cl           the confidence level, e.g. 0.95 (optional)
  leading      true for the strongest and most relevant bounds, which the note gives in its main text; the others
               go to an appendix (optional; when no entry of a directory is leading, all stay in the main text)

and, for an entry that applies:

  conversion   a list of LaTeX equations, from the quantity measured to the model's parameters; for a measurement
               that applies to several models, each model's equations in turn, labelled (\text{Model 1:} ...)
  bound        LaTeX: the bound in the model's terms, in one sentence
  domain       LaTeX: where in the model's parameters it holds
  data         the bound as numbers, in the model's own parameters:
                 {"x": parameter name, "y": parameter name, "units": {name: unit},
                  "excluded": "above", "below" or "inside",
                  "curve": [[x, y], ...] with x increasing (a closed polygon for "inside"),
                  "expected": the expected curve in the same form (optional),
                  "domain": {"x": [lo, hi]}}
               or a table {"columns": [...], "rows": [[...], ...], "excluded": ...} for a bound that is not a curve
               in two parameters.

An entry that does not apply needs only its measurement, source and why; the note gives it one line.

`check(dir, root)` returns the problems of every entry in a directory; `load(dir)` the entries, applying first.
"""
import hashlib
import json
from pathlib import Path

SCHEMA = 'phenomaton-constraint/1'
APPLIES = ['yes', 'after translation', 'no']
STATUS = ['published', 'preliminary', 'projected']
EXCLUDED = ['above', 'below', 'inside']


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def load(directory):
    """The entries of a directory, those that apply first, each in file order."""
    entries = []
    for p in sorted(Path(directory).glob('*.json')):
        e = json.loads(p.read_text())
        e.setdefault('id', p.stem)
        entries.append(e)
    return sorted(entries, key=lambda e: e.get('applies') == 'no')


def _check_data(w, data):
    out = []
    if not isinstance(data, dict):
        return [f'{w}.data: missing (the bound as numbers in the model\'s parameters)']
    if data.get('excluded') not in EXCLUDED:
        out.append(f'{w}.data.excluded: {data.get("excluded")!r} is not one of {EXCLUDED}')
    if 'curve' in data:
        for k in ('x', 'y'):
            if not data.get(k):
                out.append(f'{w}.data.{k}: missing (the parameter on that axis)')
        c = data['curve']
        if not (isinstance(c, list) and len(c) >= 2 and all(
                isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p)
                for p in c)):
            out.append(f'{w}.data.curve: a list of at least two [x, y] number pairs')
        elif data.get('excluded') != 'inside' and any(b[0] <= a[0] for a, b in zip(c, c[1:])):
            out.append(f'{w}.data.curve: x must increase (a closed region is excluded "inside")')
        x = data.get('expected')
        if x is not None and not (isinstance(x, list) and len(x) >= 2 and all(
                isinstance(p, (list, tuple)) and len(p) == 2 for p in x)):
            out.append(f'{w}.data.expected: a list of at least two [x, y] pairs, like the curve')
        dom = (data.get('domain') or {}).get('x')
        if dom is not None and not (isinstance(dom, list) and len(dom) == 2 and dom[0] < dom[1]):
            out.append(f'{w}.data.domain.x: [lo, hi] with lo < hi')
    elif 'rows' in data:
        cols = data.get('columns') or []
        if not cols or any(len(r) != len(cols) for r in data['rows']):
            out.append(f'{w}.data.rows: every row has one value per column')
    else:
        out.append(f'{w}.data: give a curve (x, y, curve) or a table (columns, rows)')
    return out


def check_entry(e, root, where='entry', cites=None):
    """The problems of one entry. Paths are relative to root (the assay directory)."""
    w, out = where, []
    if e.get('schema') != SCHEMA:
        out.append(f'{w}.schema: {e.get("schema")!r} is not {SCHEMA!r}')
    for k in ('measurement', 'why'):
        if not e.get(k):
            out.append(f'{w}.{k}: missing')
    for k in ('name', 'measurement', 'why', 'bound', 'domain'):
        if k in e and not isinstance(e[k], str):
            out.append(f'{w}.{k}: a LaTeX string, not {type(e[k]).__name__} (keep structured ranges in data.domain)')
    if isinstance(e.get('conversion'), list) and not all(isinstance(x, str) for x in e['conversion']):
        out.append(f'{w}.conversion: every equation a LaTeX string')
    if e.get('applies') not in APPLIES:
        out.append(f'{w}.applies: {e.get("applies")!r} is not one of {APPLIES}')
    if e.get('status', 'published') not in STATUS:
        out.append(f'{w}.status: {e.get("status")!r} is not one of {STATUS}')
    src = e.get('source') or {}
    if not src.get('file'):
        out.append(f'{w}.source.file: missing (the paper or table the bound is read from, kept in the assay)')
    else:
        f = Path(root) / src['file']
        if not f.is_file():
            out.append(f'{w}.source.file: {src["file"]} does not exist under {root}')
        elif not src.get('sha256'):
            out.append(f'{w}.source.sha256: missing')
        elif _sha256(f) != src['sha256']:
            out.append(f'{w}.source.sha256: does not match {src["file"]}')
    if not src.get('id'):
        out.append(f'{w}.source.id: missing (arXiv:<id>v<n>, a DOI, or HEPData:ins<id>/v<n>/<table>)')
    if 'leading' in e and not isinstance(e['leading'], bool):
        out.append(f'{w}.leading: true or false')
    if e.get('leading') and not e.get('name'):
        out.append(f'{w}.name: missing (a leading entry is named in the main text in a few words)')
    if 'cl' in e and not (isinstance(e['cl'], (int, float)) and 0 < e['cl'] < 1):
        out.append(f'{w}.cl: a confidence level between 0 and 1')
    if not src.get('quote'):
        out.append(f'{w}.source.quote: missing (the text the bound is read from)')
    if cites is not None and src.get('cite') and src['cite'] not in cites and not str(src['cite']).startswith(TRACE_KEYS):
        out.append(f'{w}.source.cite: {src["cite"]!r} is not a key of the note\'s references, nor a trace citation '
                   '(call:<id>, file:<path>, script:<path>)')
    if e.get('applies') in ('yes', 'after translation'):
        if not e.get('conversion') or not isinstance(e['conversion'], list):
            out.append(f'{w}.conversion: a list of equations from the measured quantity to the model\'s parameters')
        for k in ('bound', 'domain'):
            if not e.get(k):
                out.append(f'{w}.{k}: missing')
        out += _check_data(w, e.get('data'))
    return out


TRACE_KEYS = ('call:', 'file:', 'script:')


def texts(e, where='entry'):
    """The LaTeX text fields of an entry, with their paths; a trace citation in `source.cite` is given as the
    \\cite the note prints, so the build resolves it as it does one in the text."""
    for k in ('name', 'measurement', 'why', 'bound', 'domain'):
        if e.get(k):
            yield f'{where}.{k}', e[k]
    if (e.get('source') or {}).get('where'):
        yield f'{where}.source.where', e['source']['where']
    cite = str((e.get('source') or {}).get('cite') or '')
    if cite.startswith(TRACE_KEYS):
        yield f'{where}.source.cite', r'\cite{%s}' % cite


def check(directory, root, cites=None):
    """The problems of every entry in a directory."""
    d = Path(directory)
    if not d.is_dir():
        return [f'{d}: not a directory']
    out = []
    files = sorted(d.glob('*.json'))
    if not files:
        out.append(f'{d}: no constraint entries')
    for p in files:
        try:
            e = json.loads(p.read_text())
        except ValueError as exc:
            out.append(f'{p.name}: {exc}')
            continue
        if e.get('id') and e['id'] != p.stem:
            out.append(f'{p.name}.id: {e["id"]!r} is not the file\'s stem')
        out += check_entry(e, root, p.name, cites)
    return out
