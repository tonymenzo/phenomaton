r"""The figures notebook of a note: a script with cells, executed into a notebook a reader can open.

The agent writes `note/meta/figures.py`, a plain Python script whose cells are marked as in Jupytext's percent
format:

    # %% [markdown]
    # Figure 1 shows the decay length against the mass; it reads records/widths.json.
    # %%
    fig, ax = plt.subplots()
    ...
    figures.save(fig, 'figs/ctau')

`build` runs the code cells in order in one namespace, from the note directory (the script's own directory when
it is not a note's meta/), with matplotlib's Agg backend, and writes `figures.ipynb` beside the script with each
cell's printed output and figures. So a cell saves to `figs/` and reads `../records`. It needs no Jupyter.
The cells read records only; simulation belongs in the assay's scripts, not here.

CLI
  python -m phenomaton.notebook build note/meta/figures.py  # writes note/meta/figures.ipynb; exit 1 on an error
"""
import base64
import contextlib
import io
import json
import os
import sys
import traceback
from pathlib import Path


def parse(text):
    """The cells of a percent-format script: a list of (kind, source) with kind 'markdown' or 'code'."""
    cells, kind, lines = [], 'code', []

    def flush():
        src = '\n'.join(lines).strip('\n')
        if src.strip():
            if kind == 'markdown':
                src = '\n'.join(l[2:] if l.startswith('# ') else l.lstrip('#') for l in src.splitlines())
            cells.append((kind, src))

    for line in text.splitlines():
        if line.startswith('# %%'):
            flush()
            kind, lines = ('markdown' if '[markdown]' in line else 'code'), []
        else:
            lines.append(line)
    flush()
    return cells


def _source(src):
    lines = src.splitlines(keepends=True)
    return lines if lines else ['']


def build(script, out=None):
    """Execute the script's cells and write the notebook. Returns {'ok', 'notebook', 'figures', 'error'}."""
    script = Path(script).resolve()
    out = Path(out).resolve() if out else script.with_suffix('.ipynb')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    ns = {'__name__': '__main__', '__file__': str(script)}
    cells, n, figures, error = [], 0, 0, None
    cwd = os.getcwd()
    # A note's script is in its meta/, and runs from the note directory, where figs/ is.
    os.chdir(script.parent.parent if script.parent.name == 'meta' and (script.parent / 'note.json').is_file()
             else script.parent)
    sys.path.insert(0, str(script.parent))
    # A cell that closes its figure (plt.close(fig) after saving it) leaves nothing open to show: the figure is
    # captured as it closes.
    closed, before, real_close = {}, set(), plt.close

    def close(fig=None):
        import matplotlib.figure
        if fig is None:
            nums = [plt.gcf().number] if plt.get_fignums() else []
        elif isinstance(fig, str) and fig == 'all':
            nums = list(plt.get_fignums())
        elif isinstance(fig, matplotlib.figure.Figure):
            nums = [fig.number] if fig.number in plt.get_fignums() else []
        elif isinstance(fig, int):
            nums = [fig] if fig in plt.get_fignums() else []
        else:
            nums = []
        for num in nums:
            f = plt.figure(num)
            if num not in before and id(f) not in closed:
                closed[id(f)] = (f, _png(f))      # the figure is kept so its id is not reused
        return real_close(fig)

    plt.close = close
    try:
        for kind, src in parse(script.read_text()):
            if kind == 'markdown':
                cells.append({'cell_type': 'markdown', 'metadata': {}, 'source': _source(src)})
                continue
            n += 1
            outputs, buf = [], io.StringIO()
            before.clear()
            before.update(plt.get_fignums())
            closed.clear()
            if error is None:
                try:
                    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                        exec(compile(src, f'{script.name}[cell {n}]', 'exec'), ns)
                except Exception:
                    error = traceback.format_exc(limit=-3)
                    outputs.append({'output_type': 'error', 'ename': 'Error', 'evalue': error.splitlines()[-1],
                                    'traceback': error.splitlines()})
                if buf.getvalue():
                    outputs.insert(0, {'output_type': 'stream', 'name': 'stdout', 'text': _source(buf.getvalue())})
                shown = [png for _, png in closed.values()] + [_png(plt.figure(k)) for k in plt.get_fignums() if k not in before]
                for png in shown:
                    outputs.append({'output_type': 'display_data', 'metadata': {},
                                    'data': {'image/png': base64.b64encode(png).decode(),
                                             'text/plain': ['<Figure>']}})
                    figures += 1
                for num in [k for k in plt.get_fignums() if k not in before]:
                    real_close(num)
            cells.append({'cell_type': 'code', 'execution_count': n if error is None or outputs else None,
                          'metadata': {}, 'outputs': outputs, 'source': _source(src)})
    finally:
        plt.close = real_close
        os.chdir(cwd)
        sys.path.remove(str(script.parent))
    nb = {'cells': cells, 'metadata': {'kernelspec': {'name': 'python3', 'display_name': 'Python 3',
                                                      'language': 'python'},
                                       'language_info': {'name': 'python'},
                                       'phenomaton': {'source': script.name}},
          'nbformat': 4, 'nbformat_minor': 5}
    out.write_text(json.dumps(nb, indent=1) + '\n')
    result = {'ok': error is None, 'notebook': str(out), 'figures': figures, 'error': error}
    if error is None and not figures:
        result['ok'] = False
        result['error'] = ('the notebook holds no figure: no cell left a matplotlib figure open or closed one it '
                           'made (a figure drawn by another library, or saved to a file only, does not show)')
    return result


def _png(fig):
    png = io.BytesIO()
    fig.savefig(png, format='png', dpi=110, bbox_inches='tight')
    return png.getvalue()


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='python -m phenomaton.notebook')
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build', help='execute a percent-format script into a notebook')
    b.add_argument('script')
    b.add_argument('--out')
    a = ap.parse_args(argv)
    r = build(a.script, a.out)
    print(json.dumps(r, indent=1))
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
