"""A decay table named by a section: its leading channels in the section, every channel in an appendix."""
import json
import shutil
from pathlib import Path

import pytest

from phenomaton import note

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'skills/writeup/examples/leptoquark'
MAIN = r"""\begingroup\small\setlength\LTcapwidth{\linewidth}\begin{longtable}{@{}c l r@{}}
\caption{The leading channels; every channel is in Table~\ref{tab:decay-table-all}.}\label{tab:decay-table}\\
\toprule Diagram & Estimate & BR \\ \midrule \endfirsthead \bottomrule \endfoot
\begin{tikzpicture}\begin{feynman}\vertex (a) at (0,0) {\(A'\)}; \vertex (b) at (1,0); \vertex (c) at (2,0.4) {\(e^-\)};
\vertex (d) at (2,-0.4) {\(e^+\)}; \diagram* {(a) -- [photon] (b), (b) -- [fermion] (c), (b) -- [anti fermion] (d)};
\end{feynman}\end{tikzpicture} & \(\Gamma\approx\alpha\varepsilon^2 m/3\) & 1 \\
\end{longtable}\endgroup
"""
APPENDIX = r"""\begingroup\small\begin{longtable}{@{}l r@{}}
\caption{Every channel.}\label{tab:decay-table-all}\\ \toprule Channel & BR \\ \midrule \endfirsthead \bottomrule \endfoot
\(A'\to e^+e^-\) & 1 \\
\end{longtable}\endgroup
"""


@pytest.fixture(autouse=True)
def _no_harness(monkeypatch):
    for k in ('HYLO_RUN_RECORD', 'CONJURE_RUN_RECORD', 'PHENOMATON_HARNESS', 'PHENOMATON_MODELS'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('PHENOMATON_AUTHORS', '/nonexistent/authors.yaml')


def _assay(tmp_path, write=True):
    d = tmp_path / 'assay'
    shutil.copytree(EXAMPLE, d)
    t = d / 'tables/decay-table'
    t.mkdir(parents=True)
    if write:
        (t / 'decay-table.tex').write_text(MAIN)
        (t / 'decay-table-appendix.tex').write_text(APPENDIX)
    n = json.loads((d / 'note/meta/note.json').read_text())
    n['sections'][0]['decay_table'] = 'tables/decay-table'
    (d / 'note/meta/note.json').write_text(json.dumps(n))
    return d


def test_the_section_and_the_appendix_take_the_tables(tmp_path):
    d = _assay(tmp_path)
    findings, n = note.check(d / 'note', d)
    assert findings == [], findings
    tex = note.render(n)
    assert r'\input{../tables/decay-table/decay-table}' in tex
    assert tex.index(r'\appendix') < tex.index(r'\section{Decay channels}') < tex.index(r'\section{Provenance')
    assert r'\input{../tables/decay-table/decay-table-appendix}' in tex


def test_missing_tables_are_named(tmp_path):
    d = _assay(tmp_path, write=False)
    assert any('decay-table.tex' in f and 'DecayTableToLaTeX' in f for f in note.check(d / 'note', d)[0])


def test_the_note_builds_with_the_tables(tmp_path):
    if not shutil.which('latexmk'):
        pytest.skip('latexmk not on PATH')
    d = _assay(tmp_path)
    out = note.build(d / 'note', d, preview=False)
    assert out['ok'], out
