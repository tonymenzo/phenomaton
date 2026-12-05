"""The figures notebook: a percent-format script executed into a notebook, and the note's check of it."""
import json

from phenomaton import notebook, note, figures

SCRIPT = """# %% [markdown]
# Figure 1 shows a line.
# %%
import matplotlib.pyplot as plt
print('hello')
fig, ax = plt.subplots()
ax.plot([0, 1], [0, 1])
fig.savefig('line.png')
"""


def test_build_executes_cells_and_keeps_outputs(tmp_path):
    s = tmp_path / 'figures.py'
    s.write_text(SCRIPT)
    r = notebook.build(s)
    assert r['ok'] and r['figures'] == 1 and (tmp_path / 'line.png').is_file()
    nb = json.loads((tmp_path / 'figures.ipynb').read_text())
    kinds = [c['cell_type'] for c in nb['cells']]
    assert kinds == ['markdown', 'code']
    outs = nb['cells'][1]['outputs']
    assert outs[0]['text'] == ['hello\n'] and 'image/png' in outs[1]['data']


def test_a_figure_a_cell_closes_is_still_captured_and_none_at_all_fails(tmp_path):
    """Regression: each cell saved its figure and closed it, so the notebook captured
    none and BuildFigures said ok with 0 figures."""
    s = tmp_path / 'figures.py'
    s.write_text('# %%\nimport matplotlib.pyplot as plt\nfig, ax = plt.subplots()\nax.plot([0, 1])\n'
                 'fig.savefig("a.png")\nplt.close(fig)\n'
                 '# %%\nplt.figure()\nplt.plot([1, 0])\nplt.close()\nplt.figure(); plt.close("all")\n')
    r = notebook.build(s)
    assert r['ok'] and r['figures'] == 3, r
    nb = json.loads((tmp_path / 'figures.ipynb').read_text())
    assert [len(c['outputs']) for c in nb['cells']] == [1, 2]
    import matplotlib.pyplot as plt
    assert plt.close.__module__.startswith('matplotlib')       # restored
    s.write_text('# %%\nx = 1\n')
    r = notebook.build(s)
    assert not r['ok'] and 'no figure' in r['error']


def test_an_error_stops_the_build(tmp_path):
    s = tmp_path / 'figures.py'
    s.write_text('# %%\nraise ValueError("no record")\n# %%\nprint(1)\n')
    r = notebook.build(s)
    assert not r['ok'] and 'no record' in r['error']


def test_every_included_figure_needs_a_notebook_cell(tmp_path):
    (tmp_path / 's.tex').write_text('\\includegraphics[width=\\linewidth]{figures/reach}\n')
    n = {'sections': [{'file': 's.tex'}]}
    assert 'no figures.ipynb' in note._notebook_advice(tmp_path, n)[0]
    (tmp_path / 'figures.py').write_text('# %%\nx = 1\n')
    notebook.build(tmp_path / 'figures.py')
    assert 'no cell makes reach' in note._notebook_advice(tmp_path, n)[0]


def test_small_text_is_reported():
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    ax.set_xlabel('m', fontsize=6)
    assert figures.smallest_text(fig) == 6
    plt.close(fig)
