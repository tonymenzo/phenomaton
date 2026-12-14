"""Constraint entries: their checks, the note's rendering of them, and the exclusions drawn."""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from phenomaton import constraints, note

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'skills/writeup/examples/leptoquark'


@pytest.fixture(autouse=True)
def _no_harness(monkeypatch):
    for k in ('HYLO_RUN_RECORD', 'CONJURE_RUN_RECORD', 'PHENOMATON_HARNESS', 'PHENOMATON_MODELS'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('PHENOMATON_AUTHORS', '/nonexistent/authors.yaml')


def _entry(**kw):
    e = {'schema': constraints.SCHEMA, 'measurement': r'CMS dimuon resonances, \(140\,\invfb\)',
         'source': {'id': 'arXiv:2103.02708v2', 'file': 'external/search.txt',
                    'quote': 'No significant excess_ is observed; 95% CL limits',
                    'where': 'Fig. 5', 'cite': 'cms'},
         'applies': 'yes', 'why': r"A narrow \(Z'\) decaying to muons, as the search assumed.",
         'conversion': [r"\sigma(pp\to Z') \, \BR(Z'\to\mu\mu) &= \sigma_0 \, (g/g_0)^2"],
         'bound': r"\(g < 0.01\) at \(m_{Z'} = 3\,\TeV\).", 'domain': r"\(0.2 < m_{Z'} < 5\,\TeV\)",
         'status': 'published',
         'data': {'x': 'm_Zp_GeV', 'y': 'g_BL', 'excluded': 'above',
                  'curve': [[200, 0.001], [3000, 0.01], [5000, 0.1]], 'domain': {'x': [200, 5000]}}}
    e.update(kw)
    return e


def _assay(tmp_path, entries):
    d = tmp_path / 'assay'
    shutil.copytree(EXAMPLE, d)
    src = d / 'external/search.txt'
    src.parent.mkdir(parents=True)
    src.write_text('the paper\n')
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    (d / 'records/constraints').mkdir(parents=True)
    for i, e in entries.items():
        if e.get('source', {}).get('file') == 'external/search.txt' and 'sha256' not in e['source']:
            e['source']['sha256'] = sha
        (d / 'records/constraints' / f'{i}.json').write_text(json.dumps(e))
    n = json.loads((d / 'note/meta/note.json').read_text())
    n['sections'].append({'type': n['assay']['plan'][0], 'title': 'Existing constraints',
                          'constraints': 'records/constraints'})
    n['references'].append({'key': 'cms', 'text': 'CMS Collaboration.'})
    (d / 'note/meta/note.json').write_text(json.dumps(n))
    return d


def test_a_complete_entry_passes(tmp_path):
    d = _assay(tmp_path, {'cms-dimuon': _entry()})
    assert constraints.check(d / 'records/constraints', d) == []


@pytest.mark.parametrize('change,expect', [
    (lambda e: e['source'].update(sha256='0' * 64), 'does not match'),
    (lambda e: e['source'].pop('quote'), 'source.quote: missing'),
    (lambda e: e['source'].pop('id'), 'source.id: missing'),
    (lambda e: e.update(cl=95), 'cl: a confidence level'),
    (lambda e: e['data'].update(expected=[1, 2]), 'data.expected'),
    (lambda e: e.pop('conversion'), 'conversion'),
    (lambda e: e.update(applies='maybe'), 'applies'),
    (lambda e: e['data'].update(curve=[[3000, 0.01], [200, 0.001]]), 'x must increase'),
    (lambda e: e['data'].update(excluded='left'), 'data.excluded'),
    (lambda e: e.update(data=None), 'data: missing'),
    (lambda e: e.update(id='other'), "not the file's stem"),
])
def test_the_checks_name_what_is_missing(tmp_path, change, expect):
    e = _entry()
    e['source']['sha256'] = None
    d = _assay(tmp_path, {'cms-dimuon': e})
    e = json.loads((d / 'records/constraints/cms-dimuon.json').read_text())
    if e['source']['sha256'] is None:
        e['source']['sha256'] = hashlib.sha256((d / 'external/search.txt').read_bytes()).hexdigest()
    change(e)
    (d / 'records/constraints/cms-dimuon.json').write_text(json.dumps(e))
    found = constraints.check(d / 'records/constraints', d)
    assert any(expect in f for f in found), found


def test_an_entry_that_does_not_apply_needs_only_its_reason(tmp_path):
    out = {'schema': constraints.SCHEMA, 'measurement': 'ATLAS dijet resonances', 'applies': 'no',
           'why': r"The coupling to quarks is a third of the leptons'; the dijet rate is below the limit.",
           'source': {'id': 'arXiv:0000.00000v1', 'file': 'external/search.txt', 'quote': 'limits on a leptophobic boson'}}
    d = _assay(tmp_path, {'atlas-dijet': out})
    assert constraints.check(d / 'records/constraints', d) == []


def test_the_note_renders_each_entry(tmp_path):
    out = {'schema': constraints.SCHEMA, 'measurement': 'ATLAS dijet resonances', 'applies': 'no',
           'why': 'Leptophobic only.', 'source': {'id': 'arXiv:0000.00000v1', 'file': 'external/search.txt', 'quote': 'q', 'cite': 'cms'}}
    d = _assay(tmp_path, {'cms-dimuon': _entry(), 'atlas-dijet': out})
    findings, n = note.check(d / 'note', d)
    assert findings == [], findings
    tex = note.render(n)
    assert r'\subsection{CMS dimuon resonances, \(140\,\invfb\)}\label{con:cms-dimuon}' in tex
    assert r"``No significant excess\_ is observed; 95\% CL limits'' (Fig. 5)~\cite{cms}" in tex
    assert r'\begin{align*}' in tex and r"&= \sigma_0 \, (g/g_0)^2" in tex
    assert r'\paragraph{Bound:} \(g < 0.01\)' in tex
    assert r'\item ATLAS dijet resonances~\cite{cms}: Leptophobic only.' in tex
    assert tex.index('con:cms-dimuon') < tex.index('Searches that do not apply')


def test_a_broken_entry_stops_the_note(tmp_path):
    e = _entry()
    e['source']['cite'] = 'unknown'
    d = _assay(tmp_path, {'cms-dimuon': e})
    found = note.check(d / 'note', d)[0]
    assert any('source.cite' in f for f in found), found


def test_the_note_builds_with_entries(tmp_path):
    if not shutil.which('latexmk'):
        pytest.skip('latexmk not on PATH')
    d = _assay(tmp_path, {'cms-dimuon': _entry()})
    out = note.build(d / 'note', d, preview=False)
    assert out['ok'], out


def test_the_exclusions_are_drawn(tmp_path):
    plt = pytest.importorskip('matplotlib.pyplot')
    from phenomaton import figures
    proj = _entry(status='projected')
    other = _entry()
    other['data'] = dict(other['data'], y='eps')
    d = _assay(tmp_path, {'a': _entry(), 'b': proj, 'c': other})
    fig, ax = plt.subplots()
    ax.set_ylim(1e-4, 1)
    assert figures.exclusions(ax, d / 'records/constraints', 'm_Zp_GeV', 'g_BL') == ['a', 'b']
    assert len(ax.collections) == 1 and len(ax.lines) == 1
    plt.close(fig)


def test_the_tool_checks_a_directory(tmp_path):
    pytest.importorskip('orchestral')
    import sys
    sys.path.insert(0, str(ROOT))
    from tools.writeup import CheckConstraintsTool
    d = _assay(tmp_path, {'cms-dimuon': _entry()})
    out = json.loads(CheckConstraintsTool(base_directory=str(tmp_path)).execute(
        constraints_dir='assay/records/constraints'))
    assert out['ok'] and out['entries'] == [{'id': 'cms-dimuon', 'applies': 'yes', 'curve': True}]


def test_check_constraints_catches_what_would_stop_the_build(tmp_path):
    bad = _entry(why='A 50% effect & more', conversion=[r'\sigma &= \frac{a}{b'])
    bad['source']['cite'] = 'atlas'
    d = _assay(tmp_path, {'cms-dimuon': _entry(), 'bad': bad})
    problems = note.check_constraints(d / 'records/constraints', d)
    assert any(p.startswith('entries.bad.why') for p in problems), problems
    assert any('bad.conversion[0]: unbalanced braces' in p for p in problems)
    assert any("source.cite: 'atlas' is not a key" in p for p in problems)
    assert not any('cms-dimuon' in p for p in problems)
    # the same entries stop the build, so passing CheckConstraints means BuildNote takes them
    assert any('bad' in f for f in note.check(d / 'note', d)[0])
    assert note.check_constraints(d / 'records/constraints', d) != []
    import os
    os.remove(d / 'records/constraints/bad.json')
    assert note.check_constraints(d / 'records/constraints', d) == []


def test_unicode_latex_cannot_set_is_caught_before_the_build(tmp_path):
    e = _entry()
    e['source']['quote'] = 'limits on \U0001d435(h \u2192 aa) for m in 15\u201360 GeV'
    d = _assay(tmp_path, {'cms-dimuon': e})
    problems = note.check_constraints(d / 'records/constraints', d)
    assert any('source.quote' in p and 'cannot set' in p for p in problems), problems
    assert not any('\u2013' in p for p in problems)        # an en dash is fine


def test_a_trace_citation_needs_no_reference_and_is_resolved_like_text(tmp_path):
    e = _entry()
    e['source']['cite'] = 'call:c-0123456789'
    d = _assay(tmp_path, {'cms-dimuon': e})
    # registered keys only: a trace key is accepted without a reference entry
    assert constraints.check(d / 'records/constraints', d, cites={'cms'}) == []
    # an unknown ordinary key still fails
    e2 = _entry()
    e2['source']['cite'] = 'nonesuch'
    d2 = _assay(tmp_path / 'b', {'cms-dimuon': e2})
    assert any('nonesuch' in p for p in constraints.check(d2 / 'records/constraints', d2, cites={'cms'}))
    # the entry's trace citation is among the texts the build resolves
    assert ('w.source.cite', r'\cite{call:c-0123456789}') in list(constraints.texts(e, 'w'))
    assert not any(k.endswith('source.cite') for k, _ in constraints.texts(_entry(), 'w'))


def test_math_delimiters_in_a_conversion_are_caught_before_the_build(tmp_path):
    # the conversion is set inside align*: '$...$' around an equation stops the build (a campaign run's entry)
    bad = _entry(conversion=[r'$\mathrm{BR}(h\to XX)_{\text{visible}} \le B_{\text{u.}}$',
                             r'$B_{\text{u.}} < 0.12$ (all three models, any $m_X$)'])
    worse = _entry(conversion=[r'\begin{equation} a = 50% b \end{equation}'])
    ok = _entry(conversion=[r'\mathrm{BR}(h\to XX) < 0.12\quad\text{(any $m_X$)}', r'a &= b \\[2pt] c &= 5\%'])
    d = _assay(tmp_path, {'bad': bad, 'worse': worse, 'ok': ok})
    problems = note.check_constraints(d / 'records/constraints', d)
    assert any('bad.conversion[0]' in p and 'math delimiter' in p for p in problems), problems
    assert any('bad.conversion[1]' in p and 'math delimiter' in p for p in problems)
    assert any('worse.conversion[0]' in p and 'display environment' in p for p in problems)
    assert any('worse.conversion[0]' in p and 'unescaped %' in p for p in problems)
    assert not any('entries.ok.' in p for p in problems), problems
    if shutil.which('latexmk'):
        import os
        os.remove(d / 'records/constraints/bad.json')
        os.remove(d / 'records/constraints/worse.json')
        assert note.check_constraints(d / 'records/constraints', d) == []
        out = note.build(d / 'note', d, preview=False)
        assert out['ok'], out


def test_a_macro_the_note_does_not_define_is_caught_before_the_build(tmp_path):
    """Regression: CheckConstraints passed a bound with $h\\toA$, which stopped
    BuildNote's compile with an undefined control sequence, and a helper's doubly escaped \\\\to."""
    run_on = _entry(bound=r'$\mathrm{BR}(h\toA A) < 0.1$.')
    doubled = _entry(why=r'Its $h\\to A A$ selection holds here.')
    d = _assay(tmp_path, {'run-on': run_on, 'doubled': doubled, 'ok': _entry()})
    problems = note.check_constraints(d / 'records/constraints', d)
    assert any(p.startswith('entries.doubled.why') and 'doubly escaped' in p for p in problems), problems
    import os
    os.remove(d / 'records/constraints/doubled.json')
    problems = note.check_constraints(d / 'records/constraints', d)
    if shutil.which('pdflatex'):
        assert len(problems) == 1 and problems[0].startswith('entries.run-on: LaTeX error'), problems
        assert 'Undefined control sequence' in problems[0] and r'\toA' in problems[0]
        os.remove(d / 'records/constraints/run-on.json')
        assert note.check_constraints(d / 'records/constraints', d) == []
