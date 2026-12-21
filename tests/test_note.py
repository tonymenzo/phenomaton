"""The Phenomaton note: checks, rendering, the example, and the version the footer prints."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import phenomaton
from phenomaton import note

ROOT = Path(__file__).resolve().parents[1]
ASSAY = ROOT / 'tests/fixtures/lrsm-zprime-nn'
EXAMPLE = ASSAY / 'note'
RECORDS = ASSAY


def test_version_matches_the_toolkit_and_the_package():
    toolkit = re.search(r'^version: (\S+)', (ROOT / 'toolkit.yaml').read_text(), re.M).group(1)
    project = re.search(r'^version = "(\S+)"', (ROOT / 'pyproject.toml').read_text(), re.M).group(1)
    assert phenomaton.__version__ == toolkit == project


@pytest.mark.parametrize('text,ok', [
    (r'A ratio of 0.59 to 1.34 at $m_{Z^\prime} \geq 1\,\TeV$.', True),
    (r'\(\sigma \times \BR\) in fb', True),
    ('50% of the signal', False),
    ('Smith & Jones', False),
    ('m_N = 100 GeV', False),
    ('an open $math', False),
    ('{unbalanced', False),
    (r'escaped \% \& \# \_', True),
])
def test_lint_fragment(text, ok):
    assert (not note.lint_fragment(text)) == ok, note.lint_fragment(text)


def test_example_passes_the_checks():
    advice = []
    findings, n = note.check(EXAMPLE, RECORDS, advice)
    assert findings == [] and [a for a in advice if 'tab:fields' not in a] == []
    tex = note.render(n)
    assert r'\documentclass{phenomaton-note}' in tex and r'\phmaketitle' in tex
    order = [r'\section{Model}', r'\section{NDA estimates}', r'\section{Existing constraints}',
             r'\section{Results}', r'\section{Summary}', r'\appendix', r'\section{Checks by step}',
             r'\phfinding{1}{Build}', r'\section{Provenance and records}', r'\begin{thebibliography}']
    assert [tex.index(x) for x in order] == sorted(tex.index(x) for x in order)
    # The box restates the question, then answers it with the overview, before the body; the assay id only in
    # the appendix.
    assert tex.index(r'\begin{phoverview}') < tex.index(r'\phquestion') < tex.index(r'\phpunchline') \
        < tex.index(n['overview'][:40]) < tex.index(r'\section{Model}')
    assert r'\phassay' not in tex and 'zprime' in tex[tex.index(r'\appendix'):]


def test_the_summary_is_required(tmp_path):
    d = _copy(tmp_path)
    _edit(d, lambda n: n.pop('summary'))
    assert 'summary: missing' in note.check(d, RECORDS)[0]
    d = _copy(tmp_path / 'b')
    (d / 'sections/summary.tex').write_text('% only a comment\n')
    assert any('is empty' in f for f in note.check(d, RECORDS)[0])


def _copy(tmp_path):
    d = tmp_path / 'note'
    shutil.copytree(EXAMPLE, d, ignore=shutil.ignore_patterns('note.*', '*.cls', 'logo.pdf', '*.png'))
    shutil.copy(EXAMPLE / 'note.json', d / 'note.json')
    return d


def _edit(d, f):
    n = json.loads((d / 'note.json').read_text())
    f(n)
    (d / 'note.json').write_text(json.dumps(n))


def test_checks_refuse_what_would_break_the_note(tmp_path):
    d = _copy(tmp_path)
    _edit(d, lambda n: n['findings'][0].update(record='not/in/the/table.json'))
    assert any('not in the records table' in f for f in note.check(d, RECORDS)[0])
    d = _copy(tmp_path / 'b')
    _edit(d, lambda n: n['records'].append({'number': 'x', 'record': 'records/missing.json', 'kind': 'computed'}))
    assert any('does not exist' in f for f in note.check(d, RECORDS)[0])
    d = _copy(tmp_path / 'c')
    _edit(d, lambda n: n.update(findings=[f for f in n['findings'] if f['stage'] != 'Constrain']))
    assert any('no finding for the Constrain step' in f for f in note.check(d, RECORDS)[0])
    d = _copy(tmp_path / 'd')
    (d / 'sections/results.tex').write_text('\\usepackage{cancel}\nText.\n')
    assert any('contains \\usepackage' in f for f in note.check(d, RECORDS)[0])
    d = _copy(tmp_path / 'e')
    _edit(d, lambda n: n.update(overview='A 50% effect & more.'))
    assert any(f.startswith('overview: unescaped') for f in note.check(d, RECORDS)[0])
    d = _copy(tmp_path / 'f')
    _edit(d, lambda n: n.update(packages=['geometry']))
    assert any('would change the layout' in f for f in note.check(d, RECORDS)[0])


def test_the_body_is_the_authors(tmp_path):
    """Section titles, number and order, sections inside a file, packages and macros are free."""
    d = _copy(tmp_path)
    (d / 'sections/signal.tex').write_text('\\section{Signal}\nThe signal, \\cancel{x}.\n'
                                           '\\subsection{Shape}\n$\\pTl$.\n')
    def edit(n):
        n['sections'] = [{'title': 'A title of my own', 'file': 'sections/results.tex', 'type': 'Sensitivity'},
                         {'file': 'sections/signal.tex', 'type': 'Build'},
                         {'title': 'Constraints', 'file': 'sections/existing-constraints.tex', 'type': 'Constrain'}]
        n['packages'] = ['cancel', '[normalem]{ulem}']
        n['macros'] = r'\newcommand{\pTl}{p_T^{\ell}}'
    _edit(d, edit)
    advice = []
    findings, n = note.check(d, RECORDS, advice)
    assert findings == [] and [a for a in advice if 'tab:fields' not in a] == []
    tex = note.render(n)
    assert r'\usepackage{cancel}' in tex and r'\usepackage[normalem]{ulem}' in tex and r'\pTl' in tex
    assert r'\section{A title of my own}' in tex and r'\section{Constraints}' in tex
    _edit(d, lambda n: [s.pop('type', None) for s in n['sections']])
    advice = []
    assert note.check(d, RECORDS, advice)[0] == []
    assert any('no section is marked as the Sensitivity step' in a for a in advice)


def test_init_suggests_each_types_sections(tmp_path):
    d = tmp_path / 'n'
    made = note.init(d, ['Build', 'Constrain', 'Sensitivity'], 'toy')
    titles = [s['title'] for s in json.loads((d / 'meta/note.json').read_text())['sections']]
    assert titles == ['Model', 'NDA estimates', 'Widths and production', 'Existing constraints',
                      'Simulation and event selection', 'Results']
    assert (d / 'meta/sections/summary.tex').exists()
    # A reader's view of the note directory: the figures, and later note.tex and note.pdf; the rest is in meta/.
    assert sorted(x.name for x in d.iterdir()) == ['figs', 'meta']
    assert made['sections'][0] == 'meta/sections/model.tex' and made['figures'] == 'figs/'
    with pytest.raises(FileExistsError):
        note.init(d, ['Build'], 'toy')


SKILL_EXAMPLE = ROOT / 'skills/writeup/examples/leptoquark'


def _skill_example(tmp_path):
    d = tmp_path / 'lq'
    shutil.copytree(SKILL_EXAMPLE, d, ignore=shutil.ignore_patterns(
        'note.tex', 'note.pdf', '*.aux', '*.log', '*.fls', '*.fdb_latexmk', '*.out', '*.toc', '*.cls', 'logo.pdf',
        'note-p1.png'))
    return d / 'note'


@pytest.mark.skipif(not shutil.which('latexmk'), reason='latexmk not installed')
def test_a_built_note_shows_the_source_the_pdf_and_the_figures(tmp_path):
    d = _skill_example(tmp_path)
    out = note.build(d, preview=bool(shutil.which('pdftoppm')))
    assert out['ok'], out
    assert sorted(x.name for x in d.iterdir() if not x.name.startswith('.')) == [
        'figs', 'meta', 'note.pdf', 'note.tex', 'software.bib']
    assert out['pdf'] == str(d / 'note.pdf') and out['software_bib'] == str(d / 'software.bib')
    # The references of the software the run used, for a paper that takes the note's results.
    assert '@article{Menzo:2026enc,' in (d / 'software.bib').read_text()
    if shutil.which('pdftoppm'):
        assert out['preview'] == str(d / 'meta/note-p1.png')
    # note.tex reads as the whole note: the sections are set in it, and the class and logo come from meta/.
    tex = (d / 'note.tex').read_text()
    assert r'\documentclass{meta/phenomaton-note}' in tex and r'\input{meta/sections' not in tex
    assert (d / 'meta/sections/model.tex').read_text().strip() in tex
    # The meta directory names the same note, and the build is repeatable.
    assert note.layout(d / 'meta') == (d, d / 'meta')
    assert note.build(d / 'meta', preview=False)['ok']


@pytest.mark.skipif(not shutil.which('latexmk'), reason='latexmk not installed')
def test_an_error_in_a_section_is_reported_at_its_own_line(tmp_path):
    d = _skill_example(tmp_path)
    f = d / 'meta/sections/decays.tex'
    f.write_text(f.read_text().rstrip('\n') + '\n\nA bad \\undefinedmacro here.\n')
    line = len(f.read_text().splitlines())
    out = note.build(d, preview=False)
    assert not out['ok'] and out['errors'][0].startswith(f'meta/sections/decays.tex:{line}: Undefined control sequence')


def test_the_figures_script_runs_from_the_note_directory(tmp_path):
    from phenomaton import notebook
    d = _skill_example(tmp_path)
    shutil.rmtree(d / 'figs')
    r = notebook.build(d / 'meta/figures.py')
    assert r['ok'] and r['notebook'] == str((d / 'meta/figures.ipynb').resolve())
    assert (d / 'figs/width.pdf').is_file() and not (d / 'meta/figs').exists()


@pytest.mark.skipif(not shutil.which('latexmk'), reason='latexmk not installed')
def test_example_builds_without_warnings(tmp_path):
    d = tmp_path / 'note'
    shutil.copytree(EXAMPLE, d, ignore=shutil.ignore_patterns('note.*', '*.cls', 'logo.pdf', '*.png'))
    shutil.copy(EXAMPLE / 'note.json', d / 'note.json')
    out = note.build(d, RECORDS, preview=False)
    assert out['ok'], out
    assert out['pages'] >= 3


def test_a_skeleton_is_not_a_note(tmp_path):
    d = tmp_path / 'n'
    note.init(d, ['Sensitivity'], 'toy')
    found = note.check(d)[0]
    for field in ('title', 'punchline', 'overview', 'findings[0].text', 'findings[0].record',
                  'prepared_with.harness', 'prepared_with.models[0]'):
        assert any(f.startswith(field + ':') and 'placeholder' in f for f in found), field


def test_authors_and_what_prepared_the_note(tmp_path):
    d = _copy(tmp_path)
    _edit(d, lambda n: n.pop('prepared_with'))
    assert 'prepared_with: missing' in note.check(d, RECORDS)[0]
    d = _copy(tmp_path / 'b')
    _edit(d, lambda n: n.update(prepared_with={'harness': 'Conjure 0.2.17', 'models': []}))
    assert any(f.startswith('prepared_with.models') for f in note.check(d, RECORDS)[0])
    n = json.loads((EXAMPLE / 'note.json').read_text())
    n.update(authors=['A. Author', 'B. Author', 'C. Author'],
             prepared_with={'harness': 'Conjure 0.2.17', 'models': ['Claude Opus 5.5', 'GPT-5']})
    tex = note.render(n)
    assert r'\phauthors{A. Author, B. Author and C. Author}' in tex
    assert (r'\phwith{\texttt{phenomaton@%s} \\ \texttt{heptapod@3.3.2,3.4.0} \\ '
            r'\texttt{recordkit@0.2.0} \\ \texttt{Conjure@0.2.17} \\ \texttt{Claude Opus 5.5} \\ '
            r'\texttt{GPT-5}}' % phenomaton.__version__) in tex
    assert r'\begin{phoverview}' in tex and r'\begin{phabstract}' not in tex


def test_figures_style_watermark_and_save(tmp_path):
    mpl = pytest.importorskip('matplotlib')
    mpl.use('Agg')
    import matplotlib.pyplot as plt
    from phenomaton import figures
    figures.use()
    assert plt.rcParams['mathtext.fontset'] == 'dejavusans' and not plt.rcParams['axes.grid']
    fig, (a, b) = plt.subplots(1, 2)
    a.plot([1, 2], [1, 2])
    figures.watermark(b, 'lower left')
    figures.watermark(b, 'lower left')            # replaced, not doubled
    out = figures.save(fig, tmp_path / 'f')
    assert [Path(p).name for p in out] == ['f.pdf', 'f.png'] and all(Path(p).stat().st_size > 0 for p in out)
    assert sum(1 for x in b.artists if x is getattr(b, figures._MARK)) == 1
    assert getattr(a, figures._MARK, None) is None             # no logo unless asked
    figures.save(fig, tmp_path / 'g', mark=True)
    assert getattr(a, figures._MARK) is not None
    with pytest.raises(ValueError):
        figures.watermark(a, 'middle')
    # The logo goes to a top corner clear of the data: a line through the top right sends it top left.
    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1])
    assert figures.best_corner(ax) == 'upper left'
    ax.plot([0, 1], [1, 0])
    assert figures.best_corner(ax) not in ('upper left', 'upper right') or figures._occupied(ax, figures.best_corner(ax), 0.13) > 0


@pytest.fixture(autouse=True)
def _no_harness(monkeypatch):
    for k in ('HYLO_RUN_RECORD', 'CONJURE_RUN_RECORD', 'PHENOMATON_HARNESS', 'PHENOMATON_MODELS', 'TOOLBASE_TRACE_DIR'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('PHENOMATON_AUTHORS', '/nonexistent/authors.yaml')


def test_the_harness_says_what_prepared_the_note(tmp_path, monkeypatch):
    run = tmp_path / 'sandbox'
    d = _copy(run / 'assay')
    _edit(d, lambda n: n.update(prepared_with={'harness': 'HARNESS and its version', 'models': ['MODEL']}))
    assert any('prepared_with' in f for f in note.check(d, RECORDS)[0])
    (run / '.conjure').mkdir(parents=True)
    (run / '.conjure' / 'run.json').write_text(json.dumps({
        'harness': 'Conjure', 'version': '0.2.18', 'agents': [
            {'id': 'a', 'model': 'claude-opus-5-5'}, {'id': 'b', 'model': 'gpt_5.5'}]}))
    findings, n = note.check(d, RECORDS)
    assert not findings, findings
    assert n['prepared_with'] == {'harness': 'Conjure 0.2.18', 'models': ['claude-opus-5-5', r'gpt\_5.5'],
                                  'source': str((run / '.conjure' / 'run.json').resolve())}
    monkeypatch.setenv('PHENOMATON_HARNESS', 'Codex 0.50')
    assert note.check(d, RECORDS)[1]['prepared_with']['harness'] == 'Conjure 0.2.18'
    (run / '.hylo').mkdir()          # hylo's record (Conjure's before 0.3.0) is read first
    (run / '.hylo' / 'run.json').write_text(json.dumps({'harness': 'hylo', 'version': '0.3.0', 'agents': []}))
    assert note.check(d, RECORDS)[1]['prepared_with']['harness'] == 'hylo 0.3.0'
    shutil.rmtree(run / '.hylo')
    shutil.rmtree(run / '.conjure')
    monkeypatch.setenv('PHENOMATON_MODELS', 'gpt-5.5, o4')
    assert note.check(d, RECORDS)[1]['prepared_with'] == {
        'harness': 'Codex 0.50', 'models': ['gpt-5.5', 'o4'], 'source': 'environment'}
    monkeypatch.delenv('PHENOMATON_HARNESS')
    e = _copy(tmp_path / 'plain')
    assert note.check(e, RECORDS)[1]['prepared_with']['source'] == 'note.json'


def test_the_model_gives_a_field_table(tmp_path):
    d = _copy(tmp_path)
    advice = []
    assert not note.check(d, RECORDS, advice)[0]
    assert not any('tab:fields' in a for a in advice)
    f = d / 'sections' / 'model.tex'
    f.write_text(f.read_text().replace(r'\label{tab:fields}', ''))
    advice = []
    assert not note.check(d, RECORDS, advice)[0]
    assert any('tab:fields' in a for a in advice)


def test_the_author_file_gives_the_authors(tmp_path, monkeypatch):
    d = _copy(tmp_path)
    f = tmp_path / 'authors.yaml'
    f.write_text("authors:\n"
                 "  - name: A. Physicist\n"
                 "    affiliations: [Dept. of Physics, Texas A&M University, Second Institute]\n"
                 "  - name: B. M{\\\"u}ller\n"
                 "    affiliations: [Second Institute]\n")
    monkeypatch.setenv('PHENOMATON_AUTHORS', str(f))
    findings, n = note.check(d, RECORDS)
    assert not findings, findings
    assert n['authors_source'] == str(f)
    tex = note.render(n)
    assert r'\phauthors{A. Physicist\textsuperscript{1,2,3} and B. M{\"u}ller\textsuperscript{3}}' in tex
    assert (r'\phaffiliations{\textsuperscript{1}Dept. of Physics \\ \textsuperscript{2}Texas A\&M University \\ '
            r'\textsuperscript{3}Second Institute}') in tex
    f.write_text("authors:\n  - name: A. Physicist\n    affiliations:\n      - Dept. of Physics\n      - Lab\n")
    tex = note.render(note.check(d, RECORDS)[1])
    assert r'\phauthors{A. Physicist}' in tex and r'\phaffiliations{Dept. of Physics \\ Lab}' in tex
    f.write_text("authors: []\n")
    assert note.check(d, RECORDS)[0][0].startswith('author file:')


def test_the_box_restates_the_question_answers_it_and_lists_what_is_still_to_check(tmp_path):
    n = json.loads((EXAMPLE / 'note.json').read_text())
    tex = note.render(n)
    box = tex[tex.index(r'\begin{phoverview}'):tex.index(r'\end{phoverview}')]
    assert box.index(r'\phquestion{%s}' % n['question']) < box.index(r'\phpunchline{%s}' % n['punchline']) \
        < box.index(n['overview'])
    assert 'Verdict' not in box and r'\phtocheck' not in box             # nothing still to check, no list
    n['to_check'] = ['Calibrate the four-photon background against a published search.']
    box = note.render(n)
    box = box[box.index(r'\begin{phoverview}'):box.index(r'\end{phoverview}')]
    assert box.index(n['overview']) < box.index(r'\phtocheck{\item Calibrate the four-photon')


def test_to_check_is_a_short_list(tmp_path):
    d = _copy(tmp_path)
    _edit(d, lambda n: n.update(to_check='calibrate'))
    assert any(f.startswith('to_check:') for f in note.check(d, RECORDS)[0])
    d = _copy(tmp_path / 'b')
    _edit(d, lambda n: n.update(to_check=['a', 'b', 'c', 'd']))
    advice = []
    findings, _ = note.check(d, RECORDS, advice)
    assert findings == [] and any(a.startswith('to_check: 4 items') for a in advice)


def test_a_verdict_from_an_older_note_becomes_the_punchline(tmp_path):
    d = _copy(tmp_path)
    _edit(d, lambda n: n.update(verdict={'text': n.pop('punchline')}))
    findings, n = note.check(d, RECORDS)
    assert findings == [] and n['punchline'] == n['verdict']['text']


def test_the_skill_example_is_a_complete_note():
    d = ROOT / 'skills/writeup/examples/leptoquark/note'
    advice = []
    findings, _ = note.check(d, d.parent, advice)
    assert findings == [] and advice == []


def test_leading_constraints_stay_in_the_main_text_and_the_rest_go_to_an_appendix():
    from phenomaton.note import split_constraints
    a, b, c = {'id': 'a', 'applies': 'yes', 'leading': True}, {'id': 'b', 'applies': 'yes'}, {'id': 'c', 'applies': 'no'}
    assert split_constraints([a, b, c]) == ([a], [b, c])
    assert split_constraints([b, c]) == ([b, c], [])


def test_the_answer_table_comes_first(tmp_path):
    d = _copy(tmp_path)
    answer = {'caption': r'The answer, one row per model.', 'columns': ['Model', r'$\BR$ cap', 'Leading channel'],
              'rows': [['Real singlet', r'$< 0.1$', r'$b\bar b\mu^+\mu^-$'], ['ALP', r'$< 0.05$', r'$4\gamma$']]}
    _edit(d, lambda n: n.update(answer=answer))
    findings, n = note.check(d, RECORDS)
    assert findings == [], findings
    tex = note.render(n)
    assert tex.index(r'\phcontents') < tex.index(r'\label{tab:answer}') < tex.index(r'\section{Model}')
    _edit(d, lambda n: n['answer']['rows'].append(['too', 'short']))
    assert any(f.startswith('answer.rows[2]') for f in note.check(d, RECORDS)[0])
    _edit(d, lambda n: n['answer'].update(caption='100% sure'))
    assert any(f.startswith('answer.caption') for f in note.check(d, RECORDS)[0])


def test_a_quote_keeps_its_math():
    assert note._quote(r'limits of $B_{\text{u.}}< 0.12$ at $125\,\GeV$, 95\% CL') == \
        r'limits of $B_{\text{u.}}< 0.12$ at $125\,\GeV$, 95\% CL'
    # an unknown macro or a bare special character is printed as written
    assert note._quote(r'$\mymacro{x}$ & 3_4') == r'\$\textbackslash{}mymacro\{x\}\$ \& 3\_4'


def test_versions_sort_whatever_they_say():
    assert sorted(['3.8.1', 'unknown', '3.10.0', 'abc123'], key=note._version_key) == ['3.8.1', '3.10.0', 'abc123', 'unknown']


def test_leading_entries_are_summarised_in_the_main_text_and_given_in_full_in_the_appendix():
    from phenomaton.note import render_constraint_summaries
    e = {'id': 'belle-3a', 'applies': 'yes', 'measurement': 'Belle dark Higgsstrahlung, long', 'name': 'Belle',
         'bound': r'\(x < 1\).', 'domain': r'\(m < 3\)', 'why': 'Same signal.', 'conversion': [r'x = y'],
         'source': {'quote': 'the limit', 'where': 'Fig. 4', 'cite': 'belle', 'file': 'external/b.tex'}}
    tex = '\n'.join(render_constraint_summaries([e]))
    assert r'\paragraph{Belle~\cite{belle}:} \(x < 1\). Valid for \(m < 3\) (Appendix~\ref{con:belle-3a}).' in tex
    assert 'Same signal' not in tex and r'\begin{align*}' not in tex


# ---------------------------------------------------------------- the run's trace and call citations

TRACE_RUN = ROOT / 'tests/fixtures/trace-run'
TRACES = TRACE_RUN / '.toolbase/traces'
CITING = ('\nThe signal cross section is $3.13\\times10^{-4}$\\,pb~\\cite{call:c-7f3a9e}, from the width '
          'of~\\cite{call:c-19b2d4}; the reach~\\cite{call:c-a03e51,cms}, after a failed shower~\\cite{call:c-0d5e77}. '
          'Again~\\cite{call:c-7f3a9e}.\n')


def _citing(tmp_path, text=CITING):
    d = _copy(tmp_path)
    f = d / 'sections/results.tex'
    f.write_text(f.read_text() + text)
    # the Build and Constrain steps cite their tool calls too
    for name in ('widths-and-production', 'existing-constraints'):
        g = d / f'sections/{name}.tex'
        g.write_text(g.read_text() + '\nAs computed~\\cite{call:c-19b2d4}.\n')
    return d


def test_the_trace_is_found_where_the_harness_or_the_note_names_it(tmp_path, monkeypatch):
    from phenomaton import trace
    d = _copy(tmp_path / 'sandbox' / 'assay')
    assert trace.locate(d, {}, note.run_records(d)) == ([], None)
    # note.json's trace, relative to the note directory; a directory of sessions reads them all
    rel = os.path.relpath(TRACES, d)
    assert trace.locate(d, {'trace': rel}, ())[1] == 'note.json (trace)'
    # TOOLBASE_TRACE_DIR, a session directory itself, comes before note.json
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES / 's-20261115T2200'))
    dirs, source = trace.locate(d, {'trace': rel}, ())
    assert source == 'TOOLBASE_TRACE_DIR' and [p.name for p in dirs] == ['s-20261115T2200']
    # the run record's trace comes first, relative to the sandbox holding .hylo
    run = tmp_path / 'sandbox'
    shutil.copytree(TRACES, run / '.toolbase/traces')
    (run / '.hylo').mkdir()
    (run / '.hylo/run.json').write_text(json.dumps({'harness': 'hylo', 'version': '0.3.0',
                                                       'trace': '.toolbase/traces/s-20261115T2200'}))
    dirs, source = trace.locate(d, {}, note.run_records(d))
    assert source.endswith('run.json (trace)') and dirs == [run / '.toolbase/traces/s-20261115T2200']


def test_provenance_comes_from_the_trace(tmp_path, monkeypatch):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES))
    d = _citing(tmp_path)
    _edit(d, lambda n: n['provenance'].pop('tools'))
    advice = []
    findings, n = note.check(d, RECORDS, advice)
    assert findings == [], findings
    assert any('could not be read' in a for a in advice)            # the cut-short last line is skipped
    assert n['provenance']['tools'] == [                 # in order of first call, 22:12+01:00 first
        {'name': 'MadGraphFromRunCard', 'toolkit': 'heptapod', 'version': '3.14.1', 'calls': 1},
        {'name': 'ComputeWidthsFromUFO', 'toolkit': 'heptapod', 'version': '3.14.1', 'calls': 1},
        {'name': 'PythiaFromRunCard', 'toolkit': 'heptapod', 'version': '3.13.0', 'calls': 1},
        {'name': 'BuildRateLimitTable', 'toolkit': 'recordkit', 'version': '0.2.1', 'calls': 1}]
    tex = note.render(n)
    with_ = re.search(r'\\phwith\{(.*)\}', tex).group(1)
    assert r'\texttt{heptapod@3.13.0,3.14.1} \\ \texttt{recordkit@0.2.1}' in with_
    assert '3.3.2' not in with_ and '0.2.0' not in with_        # note.json's hand-typed tools are ignored
    assert r'\begin{phtoolcalls}' in tex and "4 tool calls by 2 agents" in tex


def test_without_a_trace_the_note_is_as_before(tmp_path):
    d = _copy(tmp_path)
    findings, n = note.check(d, RECORDS)
    assert findings == [] and '_trace' not in n
    tex = note.render(n)
    assert r'\texttt{heptapod@3.3.2,3.4.0}' in tex and r'\begin{phtools}' in tex and 'phcall' not in tex
    assert tex == note.render(note.check(_copy(tmp_path / 'b'), RECORDS)[1])
    _edit(d, lambda n: n['provenance'].pop('tools'))
    assert any(f.startswith('provenance.tools: missing') for f in note.check(d, RECORDS)[0])


def test_a_call_citation_resolves_to_a_tool_call_box(tmp_path, monkeypatch):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES))
    d = _citing(tmp_path)
    _edit(d, lambda n: n.update(cite_args={'MadGraphFromRunCard': ['process', 'nevents']}))
    advice = []
    findings, n = note.check(d, RECORDS, advice)
    assert findings == [], findings
    assert [c['id'] for c in n['_trace']['cited']] == ['c-19b2d4', 'c-7f3a9e', 'c-a03e51', 'c-0d5e77']
    tex = note.render(n)
    bib = tex[tex.index(r'\begin{thebibliography}'):]
    # after the ordinary references, in the order they are first cited
    # (the Build section cites c-19b2d4 before the results section cites the rest)
    assert bib.index(r'\bibitem{cms}') < bib.index(r'\bibitem{call:c-19b2d4}') < bib.index(
        r'\bibitem{call:c-7f3a9e}') < bib.index(r'\bibitem{call:c-a03e51}') < bib.index(r'\bibitem{call:c-0d5e77}')
    box = bib[bib.index(r'\bibitem{call:c-7f3a9e}'):bib.index(r'\bibitem{call:c-a03e51}')]
    assert r'\begin{phcall}{MadGraphFromRunCard}{heptapod@3.14.1}' in box
    assert 'sensitivity agent, 2026-11-15 21:18 UTC' in box               # 22:18+01:00, in UTC
    assert r'\texttt{process~=~p p > mu+ n1, n1 > mu+ j j}' in box and 'nevents~=~5000' in box
    assert 'run' + r'\_\allowbreak{}card~=' not in box                     # only the declared arguments
    assert r'unweighted\_\allowbreak{}events.\allowbreak{}lhe}' in box and 'sha256 \\texttt{f7335752bb}' in box
    assert r'\phcallfield{result}\texttt{sigma = 3.\allowbreak{}13e-\allowbreak{}4 pb' in box
    assert 'toolbase call' not in box
    # without a declaration, the first few scalar arguments; a long result is left out; a failure says so
    w = bib[bib.index(r'\bibitem{call:c-19b2d4}'):bib.index(r'\bibitem{call:c-7f3a9e}')]
    assert 'assay lead' in w and 'ufo~=~models' in w and 'particles' not in w and 'result' not in w
    assert r'\phcallfield{result}\texttt{failed:\allowbreak{} Pythia exited' in bib


def test_an_unresolved_or_unsupported_citation_stops_the_build(tmp_path, monkeypatch):
    d = _citing(tmp_path)
    assert any('no trace of the run was found' in f for f in note.check(d, RECORDS)[0])
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES))
    d = _citing(tmp_path / 'b', CITING + 'And~\\cite{call:c-nothere} and~\\cite{cmd:k-12}.\n')
    _edit(d, lambda n: n['open_issues'].append(r'Rerun~\cite{call:c-gone}.'))
    findings = note.check(d, RECORDS)[0]
    assert any(f.startswith('sections/results.tex: \\cite{call:c-nothere}: no call c-nothere in the trace')
               for f in findings), findings
    assert any(f.startswith('open_issues[') and 'c-gone' in f for f in findings)
    assert any('cmd:k-12' in f and 'cited by the script they ran' in f for f in findings)
    d = _copy(tmp_path / 'c')
    _edit(d, lambda n: n['references'].append({'key': 'call:c-7f3a9e', 'text': 'x'}))
    assert any('reserved for the trace' in f for f in note.check(d, RECORDS)[0])


def test_a_cited_output_that_changed_is_a_warning(tmp_path, monkeypatch):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES))
    d = _citing(tmp_path)
    advice = []
    findings, _ = note.check(d, RECORDS, advice)
    assert findings == []
    changed = [a for a in advice if a.startswith('call:')]
    assert changed == ['call:c-a03e51 (BuildRateLimitTable): output records/limits.json has changed since the call '
                       '(sha256 999999999999 recorded, ' + changed[0].split(', ')[1]]
    assert 'c-7f3a9e' not in ' '.join(changed)                             # its files are as recorded


def test_salient_arguments_and_lines():
    from phenomaton import trace
    call = {'args': {'card': 'line one\nline two', 'n': 3, 'nested': {'a': 1}, 'empty': '', 'flag': True,
                     'path': 'a/' * 40 + 'events.lhe', 'x': 1.5, 'y': 2}}
    args = trace.salient_args(call)
    assert args[:3] == [('card', 'line one ...'), ('n', '3'), ('flag', 'True')] and args[3][0] == 'path'
    assert args[3][1].startswith('.../a/') and args[3][1].endswith('/events.lhe') and len(args[3][1]) <= 56
    assert trace.salient_args(call, ['nested.a', 'missing']) == [('nested.a', '1')]
    assert trace.size(183_000_000) == '183 MB' and trace.size(9) == '9 B' and trace.size(1234) == '1.23 kB'
    assert trace.cite_keys(r'a~\cite{call:c-1, cms} % \cite{call:c-2}' + '\n' + r'\citep[p.~3]{x}') == [
        'call:c-1', 'cms', 'x']


@pytest.mark.skipif(not shutil.which('latexmk'), reason='latexmk not installed')
def test_call_citations_build_without_overfull_lines(tmp_path, monkeypatch):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES))
    d = _citing(tmp_path)
    out = note.build(d, RECORDS, preview=False)
    assert out['ok'], out
    assert out['trace']['cited'] == ['c-19b2d4', 'c-7f3a9e', 'c-a03e51', 'c-0d5e77']
    assert any('limits.json has changed' in a for a in out['advice'])
    log = (d / 'note.log').read_text(errors='replace')
    assert 'Overfull' not in log, re.findall(r'Overfull.*', log)
    text = subprocess.run(['pdftotext', str(d / 'note.pdf'), '-'], capture_output=True, text=True).stdout \
        if shutil.which('pdftotext') else ''
    if text:
        assert 'MadGraphFromRunCard' in text and 'heptapod@3.14.1' in text and 'sensitivity agent' in text


def test_citations_take_cite_args_from_the_toolkits_own_yaml(tmp_path):
    from phenomaton import trace as tr
    d = tmp_path / 'heptapod' / '3.14.1'
    d.mkdir(parents=True)
    (d / 'toolkit.yaml').write_text('tools:\n  - name: MadGraphFromRunCardTool\n    cite_args: [nevents, seed]\n')
    tr._TOOLKIT_CITE_ARGS.clear()
    assert tr.toolkit_cite_args('heptapod', '3.14.1+editable', 'MadGraphFromRunCard', cache=tmp_path) == ['nevents', 'seed']
    assert tr.toolkit_cite_args('heptapod', '3.14.1', 'Other', cache=tmp_path) is None
    tr._TOOLKIT_CITE_ARGS.clear()


def test_a_call_box_names_outputs_before_inputs_and_leaves_out_files_outside_the_run():
    from phenomaton import trace
    call = {'id': 'c-1', 'ts_start': '2026-11-16T04:32:57.600Z', 'files': [
        {'path': 'models/m.fr', 'mtime': '2026-11-16T04:32:29.301Z'},
        {'path': '/usr/local/bin/wolframscript', 'mtime': '2025-07-09T00:55:27Z'},
        {'path': 'models/UFO_logs/stdout.log', 'mtime': '2026-11-16T04:33:27.611Z'}]}
    assert [(k, f['path']) for k, f in trace.call_files(call)] == [
        ('output', 'models/UFO_logs/stdout.log'), ('input', 'models/m.fr')]
    box = note.render_call(call, {})
    assert r'\phcallfield{output}' in box and r'\phcallfield{input}' in box and 'wolframscript' not in box


def test_a_script_citation_boxes_the_script_and_its_last_run(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    shutil.copytree(TRACE_RUN, run)
    session = run / '.toolbase/traces/s-20261115T2200'
    script = run / 'assays/x/scripts/reach.py'
    script.parent.mkdir(parents=True)
    script.write_text('print(1)\n')
    os.utime(script, (1763240000, 1763240000))                     # 2025-11-15, before both runs
    cmds = [{'id': 'cmd-aaaaaaaaaa', 'agent': 'ag-sens', 'tool': 'Bash', 'tool_use_id': 't1', 'ok': True,
             'ts_start': '2026-11-15T22:30:00Z', 'ts_end': '2026-11-15T22:30:05Z',
             'command': "cd assays/x\ncat > scripts/other.py <<'EOF'\nEOF\npython3 scripts/reach.py --grid fine > r.json"},
            {'id': 'cmd-bbbbbbbbbb', 'agent': 'ag-sens', 'tool': 'Bash', 'tool_use_id': 't0', 'ok': False,
             'ts_start': '2026-11-15T22:20:00Z', 'ts_end': '2026-11-15T22:20:01Z',
             'command': 'python3 assays/x/scripts/reach.py'},
            {'id': 'cmd-cccccccccc', 'agent': 'ag-sens', 'tool': 'Bash', 'tool_use_id': 't2', 'ok': True,
             'ts_start': '2026-11-15T22:40:00Z', 'ts_end': '2026-11-15T22:40:01Z', 'command': 'python3 reach.py'},
            {'id': 'cmd-dddddddddd', 'agent': 'ag-sens', 'tool': 'Bash', 'tool_use_id': 't3', 'ok': True,
             'ts_start': '2026-11-15T22:50:00Z', 'ts_end': '2026-11-15T22:50:01Z',
             'command': 'python -m py_compile assays/x/scripts/reach.py'}]
    (session / 'commands.jsonl').write_text(''.join(json.dumps(c) + '\n' for c in cmds))
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(session))
    d = _citing(tmp_path, '\nThe reach~\\cite{script:assays/x/scripts/reach.py} and~\\cite{script:nope.py}, '
                          'from~\\cite{call:c-7f3a9e}.\n')
    advice = []
    findings, n = note.check(d, RECORDS, advice)
    assert findings == ['sections/results.tex: \\cite{script:nope.py}: no file nope.py under the run (give its '
                        'path from the sandbox or the assay directory)'], findings
    d = _citing(tmp_path / 'b', '\nThe reach~\\cite{script:assays/x/scripts/reach.py}, from~\\cite{call:c-7f3a9e}.\n')
    findings, n = note.check(d, RECORDS, advice)
    assert findings == [] and not any('script:' in a for a in advice), advice
    [(kind, key, e)] = [x for x in n['_cited'] if x[0] == 'script']
    assert (kind, e['rel']) == ('script', 'assays/x/scripts/reach.py')
    # with the agents' sandbox inside the trace's project, the path reads from the sandbox
    sandbox = run / 'workspace'
    (sandbox / '.hylo').mkdir(parents=True)
    shutil.move(str(run / 'assays'), str(sandbox / 'assays'))
    (sandbox / '.hylo/run.json').write_text(json.dumps({'harness': 'hylo', 'version': '0.3.0'}))
    nd = sandbox / 'assays/x/note'
    shutil.copytree(d, nd)
    n2 = note.check(nd, RECORDS, [])[1]
    assert [x for x in n2['_cited'] if x[0] == 'script'][0][2]['rel'] == 'assays/x/scripts/reach.py'
    shutil.move(str(sandbox / 'assays'), str(run / 'assays'))
    shutil.rmtree(sandbox)
    assert [r['id'] for r in e['runs']] == ['cmd-aaaaaaaaaa', 'cmd-bbbbbbbbbb']   # a bare reach.py is not a match
    box = note.render(n)
    box = box[box.index(r'\bibitem{script:'):]
    assert box.startswith(r'\bibitem{script:assays/x/scripts/reach.py}\begin{phcall}{reach.py}{script}')
    assert '(2 runs)' in box and 'cmd-\\allowbreak{}aaaaaaaaaa' in box and 'grid fine' in box
    assert 'cat >' not in box and 'failed' not in box
    # edited after its last run
    os.utime(script, None)
    advice = []
    note.check(d, RECORDS, advice)
    assert any('edited after its last recorded run' in a for a in advice)


def test_a_reference_without_its_text_stops_the_check_not_the_build(tmp_path):
    d = _copy(tmp_path)
    _edit(d, lambda n: n['references'].append({'key': 'atlas'}))
    findings = note.check(d, RECORDS)[0]
    assert any(f.startswith('references[') and f.split(':')[0].endswith('.text') for f in findings), findings


def test_a_traced_note_that_cites_no_tool_call_stops_the_build(tmp_path, monkeypatch):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES))
    d = _copy(tmp_path)
    findings = note.check(d, RECORDS)[0]
    assert any(f.startswith('citations: the note cites no tool call') and 'MadGraphFromRunCard' in f
               for f in findings), findings
    d = _citing(tmp_path / 'b', '\nThe cross section~\\cite{call:c-7f3a9e}.\n')
    advice = []
    findings, _ = note.check(d, RECORDS, advice)
    assert findings == [], findings
    assert not any('was written by' in a for a in advice)          # no record of this note came from a tool call
    # a record the note rests on, written by an uncited call, is named with its call
    from phenomaton import trace as _t
    tr = _t.load([TRACES / 's-20261115T2200'])
    got = note._uncited_record_calls({'records': [{'number': 'widths', 'record': 'records/widths.json'},
                                                  {'number': 'x', 'record': 'records/limits.json'}]}, tr, set())
    assert [(r['record'], c['id']) for r, c in got] == [('records/widths.json', 'c-19b2d4')]
    assert note._uncited_record_calls({'records': [{'record': 'records/widths.json'}]}, tr, {'c-19b2d4'}) == []


def test_a_run_in_heading_ends_with_a_colon_and_a_section_can_sit_in_the_appendix(tmp_path):
    d = _copy(tmp_path)
    f = d / 'sections/results.tex'
    f.write_text(f.read_text() + '\n\\paragraph{Projection.} Text.\n')
    assert any('ends with a period' in x for x in note.check(d, RECORDS)[0])
    f.write_text(f.read_text().replace('\\paragraph{Projection.}', '\\paragraph{Projection:}'))
    (d / 'sections/inputs.tex').write_text('The background arithmetic.\n')
    _edit(d, lambda n: n['sections'].append({'title': 'Selection inputs', 'file': 'sections/inputs.tex',
                                             'appendix': True}))
    findings, n = note.check(d, RECORDS)
    assert findings == [], findings
    tex = note.render(n)
    assert tex.index(r'\appendix') < tex.index(r'\section{Selection inputs}') < tex.index(r'\section{Provenance')


def test_a_file_citation_resolves_to_the_call_that_wrote_it(tmp_path, monkeypatch):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES))
    d = _citing(tmp_path, '\nThe widths~\\cite{file:records/widths.json} and~\\cite{file:nope.json}.\n')
    findings = note.check(d, RECORDS)[0]
    assert any('file:nope.json' in f and 'no file' in f for f in findings), findings
    d = _citing(tmp_path / 'b', '\nThe widths~\\cite{file:records/widths.json}.\n')
    findings, n = note.check(d, RECORDS)
    assert findings == [], findings
    assert [(k, c['id']) for kind, k, c in n['_cited'] if k.startswith('file:')] == [
        ('file:records/widths.json', 'c-19b2d4')]
    tex = note.render(n)
    assert r'\bibitem{file:records/widths.json}\begin{phcall}{ComputeWidthsFromUFO}' in tex
    # a file no tool call wrote (older than the call that names it) says what to cite instead
    d = _citing(tmp_path / 'c', '\nThe limits~\\cite{file:records/limits.json}.\n')
    assert any('nothing in the trace wrote' in f for f in note.check(d, RECORDS)[0])


def test_each_step_cites_its_tool_calls(tmp_path, monkeypatch):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(TRACES))
    d = _copy(tmp_path)
    f = d / 'sections/results.tex'
    f.write_text(f.read_text() + '\nThe reach~\\cite{call:c-a03e51}.\n')
    findings = note.check(d, RECORDS)[0]
    steps = sorted(x.split(':')[0] for x in findings if 'cite no tool call' in x)
    assert steps == ['Build', 'Constrain'], findings          # Sensitivity cites; the other two do not


def test_a_section_file_that_repeats_its_heading_is_a_finding(tmp_path):
    d = _copy(tmp_path)
    n = json.loads((d / 'note.json').read_text())
    sec = n['sections'][-1]
    f = d / sec['file']
    f.write_text('\\section{%s}\n' % sec['title'] + f.read_text())
    assert any('repeats the heading' in x for x in note.check(d, RECORDS)[0])



def test_a_section_file_that_opens_with_another_heading_is_a_finding(tmp_path):
    # The build writes the heading from the title, so any opening \section shows twice.
    d = _copy(tmp_path)
    n = json.loads((d / 'note.json').read_text())
    sec = n['sections'][-1]
    f = d / sec['file']
    f.write_text('% drafted by a helper\n\\section{Something else}\n' + f.read_text())
    findings = note.check(d, RECORDS)[0]
    assert any('opens with \\section{Something else}' in x for x in findings), findings
    f.write_text('Text first.\n\\section{A further section}\n')
    assert not any('opens with' in x for x in note.check(d, RECORDS)[0])

def test_calls_of_one_tool_cited_together_share_an_entry():
    from phenomaton import trace as _t
    assert _t.cite_groups('a~\\cite{call:x,call:y} and \\cite{z}') == [['call:x', 'call:y'], ['z']]
    calls = [{'tool': 'T', 'args': {'ufo': 'U', 'overrides': {}}}, {'tool': 'T', 'args': {'ufo': 'U', 'overrides': {'a': 1}}}]
    assert _t.differing_args(calls) == ['overrides']
    tr = {'agents': {}, 'cite_args': {}}
    c1 = {'id': 'c-1', 'tool': 'CheckUFOCouplings', 'toolkit': 'heptapod', 'version': '3.14.6', 'agent': 'ag',
          'ts_end': '2026-11-16T21:04:00Z', 'args': {'ufo_dir': 'models/x_UFO', 'overrides': {}}}
    c2 = dict(c1, id='c-2', args={'ufo_dir': 'models/x_UFO', 'overrides': {'sthx': 0}})
    box = note.render_calls('call:c-1', [c1, c2], ['call:c-2'], tr)
    assert box.startswith(r'\bibitem{call:c-1}\begin{phcall}{CheckUFOCouplings (2 calls)}')
    assert box.endswith(r'\phcitealias{call:c-2}') and 'overrides' in box and 'sthx' in box


def test_a_file_no_tool_wrote_cites_the_script_or_edit_that_did(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    shutil.copytree(TRACE_RUN, run)
    session = run / '.toolbase/traces/s-20261115T2200'
    (run / 'assays/x/scripts').mkdir(parents=True)
    (run / 'assays/x/records').mkdir(parents=True)
    script = run / 'assays/x/scripts/reach.py'
    script.write_text('print(1)\n')
    os.utime(script, (1794776400, 1794776400))
    made = run / 'assays/x/records/reach.json'
    made.write_text('{}\n')
    os.utime(made, (1794780002, 1794780002))            # 2026-11-15T22:00:02Z, inside the command below
    hand = run / 'assays/x/records/notes.json'
    hand.write_text('{}\n')
    os.utime(hand, (1794780601, 1794780601))            # 2026-11-15T22:10:01Z
    cmds = [{'id': 'cmd-aaaaaaaaaa', 'agent': 'ag-sens', 'tool': 'Bash', 'tool_use_id': 't1', 'ok': True,
             'ts_start': '2026-11-15T22:00:00Z', 'ts_end': '2026-11-15T22:00:03Z',
             'command': 'cd assays/x && python3 scripts/reach.py > records/reach.json'},
            {'id': 'cmd-bbbbbbbbbb', 'agent': 'ag-sens', 'tool': 'Write', 'tool_use_id': 't2', 'ok': True,
             'ts_start': '2026-11-15T22:10:00Z', 'ts_end': '2026-11-15T22:10:01Z',
             'command': f'Write {hand}', 'writes': [str(hand)]}]
    (session / 'commands.jsonl').write_text(''.join(json.dumps(c) + '\n' for c in cmds))
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(session))
    d = _citing(tmp_path, '\nThe reach~\\cite{file:assays/x/records/reach.json}, notes~'
                          '\\cite{file:assays/x/records/notes.json}.\n')
    findings, n = note.check(d, RECORDS)
    assert findings == [], findings
    got = {k: e for kind, k, e in n['_cited'] if k.startswith('file:assays')}
    assert got['file:assays/x/records/reach.json']['rel'] == 'assays/x/scripts/reach.py'
    assert got['file:assays/x/records/reach.json']['wrote'] == 'assays/x/records/reach.json'
    assert got['file:assays/x/records/notes.json'].get('written_by')
    tex = note.render(n)
    assert r'\begin{phcall}{reach.py}{script}' in tex and r'\begin{phcall}{notes.json}{edit}' in tex
    # a file nothing in the trace wrote still fails
    (run / 'assays/x/records/orphan.json').write_text('{}\n')
    d = _citing(tmp_path / 'b', '\nAn orphan~\\cite{file:assays/x/records/orphan.json}.\n')
    assert any('orphan.json' in f for f in note.check(d, RECORDS)[0])


T0 = 1794780000                                          # 2026-11-15T22:00:00Z


def _at(seconds):
    import datetime as dt
    return dt.datetime.fromtimestamp(T0 + seconds, dt.timezone.utc).isoformat().replace('+00:00', 'Z')


def _file(path, text, seconds):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (T0 + seconds, T0 + seconds))
    return path


def _indirect_run(tmp_path):
    """A run whose files entered it indirectly: unpacked from an archive a call fetched, written into a directory a
    call was given, and written by an agent's inline code (Codex shell commands, which carry their end time only)."""
    import tarfile
    run = tmp_path / 'run'
    shutil.copytree(TRACE_RUN, run)
    session = run / '.toolbase/traces/s-20261115T2200'
    # A literature fetch: the tarball is written during the call; its members keep their 2019 mtimes.
    paper = run / 'external/p1v2'
    members = {'main.tex': '\\input{sec/s2}\n', 'sec/s2.tex': 'The quoted bound.\n', 'sec/s3.tex': 'Archived.\n'}
    stage = tmp_path / 'stage'
    for name, text in members.items():
        _file(stage / name, text, -246000000)
        _file(paper / 'source' / name, text, -246000000)
    with tarfile.open(paper / 'p1v2.eprint.tar.gz', 'w:gz') as t:
        for name in members:
            t.add(stage / name, arcname=name)
    os.utime(paper / 'p1v2.eprint.tar.gz', (T0 + 1203, T0 + 1203))
    _file(paper / 'source/notes.tex', 'Added later by hand.\n', -246000000)      # in no archive
    _file(paper / 'source/sec/s3.tex', 'ARCHIVED.\n', -246000000)                # a member's name, other bytes
    calls =[{'id': 'c-arch01', 'agent': 'ag-root01', 'ts_start': _at(1200), 'ts_end': _at(1205),
              'toolkit': 'heptapod', 'version': '3.14.1', 'tool': 'ArxivSource', 'ok': True,
              'args': {'arxiv_id': 'p1', 'output_dir': 'external'},
              'files': [{'path': 'external/p1v2/p1v2.eprint.tar.gz', 'mtime': _at(1203), 'sha256': None},
                        {'path': 'external/p1v2/source/main.tex', 'mtime': _at(-246000000), 'sha256': None}]},
             # A model build: the call records the UFO directory it was given, not the files it wrote there.
             {'id': 'c-ufo01', 'agent': 'ag-root01', 'ts_start': _at(1800), 'ts_end': _at(1840),
              'toolkit': 'heptapod', 'version': '3.14.1', 'tool': 'FeynRulesToUFO', 'ok': True,
              'args': {'model_path': 'models/x.fr', 'output_dir': 'models/x_UFO'}, 'files': []}]
    with open(session / 'calls.jsonl', 'a') as f:
        f.write(''.join(json.dumps(c) + '\n' for c in calls))
    _file(run / 'models/x_UFO/parameters.py', 'mX = 1\n', 1830)
    _file(run / 'models/x_UFO/later.py', 'edited after the build\n', 3600)       # outside the call's window
    # Inline code an agent ran, building the paths from parts.
    code = ("python - <<'PY'\nimport json\nfrom pathlib import Path\nbase=Path('experiments')\n"
            "base.joinpath('a-selection.json').write_text(json.dumps({}))\nfor m in [15,35]:\n"
            " Path(f'experiments/b-{m}-selection.json').write_text(json.dumps({}))\nPY")
    cmds = [{'id': 'cmd-prev', 'agent': 'ag-sens', 'tool': 'shell', 'ok': True, 'ts_start': _at(2390),
             'ts_end': _at(2390), 'command': 'ls experiments'},
            {'id': 'cmd-inline', 'agent': 'ag-sens', 'tool': 'shell', 'ok': True, 'ts_start': _at(2400),
             'ts_end': _at(2400), 'command': code}]
    (session / 'commands.jsonl').write_text(''.join(json.dumps(c) + '\n' for c in cmds))
    for name in ('a-selection.json', 'b-35-selection.json', 'c-selection.json'):
        _file(run / 'experiments' / name, '{}', 2399.9)
    return session


@pytest.mark.parametrize('cited, kind, writer', [
    ('external/p1v2/source/sec/s2.tex', 'call', 'c-arch01'),       # unpacked from the archive the call wrote
    ('external/p1v2/source/main.tex', 'call', 'c-arch01'),         # recorded, with the archive's old mtime
    ('models/x_UFO/parameters.py', 'call', 'c-ufo01'),             # written into the directory the call was given
    ('experiments/a-selection.json', 'script', 'cmd-inline'),      # base.joinpath('a-selection.json').write_text
    ('experiments/b-35-selection.json', 'script', 'cmd-inline'),   # f'experiments/b-{m}-selection.json'
])
def test_a_file_that_entered_the_run_indirectly_cites_what_wrote_it(tmp_path, monkeypatch, cited, kind, writer):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(_indirect_run(tmp_path)))
    d = _citing(tmp_path, '\nThe input~\\cite{file:%s}.\n' % cited)
    findings, n = note.check(d, RECORDS)
    assert findings == [], findings
    (got,) = [(k, e) for k, key, e in n['_cited'] if key == f'file:{cited}']
    assert got[0] == kind
    assert (got[1]['id'] if kind == 'call' else got[1]['runs'][0]['id']) == writer


@pytest.mark.parametrize('cited', [
    'external/p1v2/source/notes.tex',      # beside the unpacked archive but not in it
    'external/p1v2/source/sec/s3.tex',     # named as a member of the archive, but not its bytes
    'models/x_UFO/later.py',               # in the call's directory, written after the call
    'experiments/c-selection.json',        # written while the inline code ran, but it names another file
])
def test_a_file_nothing_in_the_trace_wrote_is_still_a_finding(tmp_path, monkeypatch, cited):
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(_indirect_run(tmp_path)))
    d = _citing(tmp_path, '\nThe input~\\cite{file:%s}.\n' % cited)
    assert any(f'file:{cited}' in f and 'nothing in the trace wrote' in f for f in note.check(d, RECORDS)[0])


def test_an_archive_member_matches_by_its_path_and_bytes(tmp_path):
    import zipfile
    from phenomaton import trace
    with zipfile.ZipFile(tmp_path / 'a.zip', 'w') as z:
        z.writestr('./pkg/x.txt', 'archived\n')
    _file(tmp_path / 'out/pkg/x.txt', 'archived\n', 0)
    _file(tmp_path / 'out/pkg/y.txt', 'archived\n', 0)
    assert trace.archive_member(tmp_path / 'a.zip', tmp_path / 'out/pkg/x.txt') == 'pkg/x.txt'
    assert trace.archive_member(tmp_path / 'a.zip', tmp_path / 'out/pkg/y.txt') is None
    _file(tmp_path / 'out/pkg/x.txt', 'changed!\n', 0)                           # same size, other bytes
    assert trace.archive_member(tmp_path / 'a.zip', tmp_path / 'out/pkg/x.txt') is None
    assert trace.archive_member(tmp_path / 'a.zip', tmp_path.parent / 'x.txt') is None   # not below the archive


def test_a_file_written_by_a_later_script_of_a_chain_or_under_a_built_name_cites_that_script(tmp_path):
    from phenomaton import trace
    root = tmp_path
    (root / 'scripts').mkdir()
    (root / 'records').mkdir()
    (root / 'scripts/collect.py').write_text('import json\njson.dump({}, open("records/raw.json", "w"))\n')
    (root / 'scripts/check.py').write_text('import json\nraw = json.load(open("records/raw.json"))\n'
                                           'json.dump(raw, open("records/check.json", "w"))\n')
    (root / 'scripts/summary.py').write_text('import json\nc = json.load(open("records/check.json"))\n')
    (root / 'scripts/regions.py').write_text('for i in range(1, 6):\n    open(f"records/SR{i}.json", "w").write("{}")\n')
    for name in ('check.json', 'SR3.json'):
        f = root / 'records' / name
        f.write_text('{}\n')
        os.utime(f, (1794780002, 1794780002))
    cmds = [{'id': 'cmd-1', 'agent': 'ag', 'tool': 'Bash', 'ok': True, 'cwd': str(root),
             'ts_start': '2026-11-15T22:00:00Z', 'ts_end': '2026-11-15T22:00:03Z',
             'command': 'python3 scripts/collect.py && python3 scripts/check.py && python3 scripts/summary.py'}]
    c = trace.command_that_wrote(cmds, 'records/check.json', root / 'records/check.json', 1794780002,
                                 scripts_root=[root])
    assert c is not None
    assert trace.script_that_wrote(c['command'], 'records/check.json', str(root), [root]).name == 'check.py'
    cmds[0]['command'] = 'python3 scripts/regions.py'
    c = trace.command_that_wrote(cmds, 'records/SR3.json', root / 'records/SR3.json', 1794780002,
                                 scripts_root=[root])
    assert c is not None
    assert trace.script_that_wrote(c['command'], 'records/SR3.json', str(root), [root]).name == 'regions.py'


def test_a_script_run_from_its_directory_or_imported_and_a_glob_edit_are_found(tmp_path):
    """Regression: a Claude Bash shell keeps its directory, so 'python3 b2_accept.py'
    after an earlier 'cd .../scripts' ran it; b2_model.py ran only as a module the others import; and the last
    writer of records/constraints/belle.json was "sed -i ... records/constraints/*.json" after a cd. None was
    found: no recorded run, and 'nothing in the trace wrote' the file."""
    from phenomaton import trace
    root = tmp_path
    (root / 'scripts').mkdir()
    (root / 'records/constraints').mkdir(parents=True)
    (root / 'scripts/accept.py').write_text('import model\nprint(model.f())\n')
    (root / 'scripts/model.py').write_text('def f():\n    return 1\n')
    belle = root / 'records/constraints/belle.json'
    belle.write_text('{}\n')
    os.utime(belle, (1794780062, 1794780062))
    scripts = str(root / 'scripts')

    def cmd(i, command, tool='Bash', agent='ag', t=0):
        return {'id': 'cmd-%d' % i, 'agent': agent, 'tool': tool, 'ok': True, 'command': command,
                'ts_start': '2026-11-15T22:0%d:00Z' % t, 'ts_end': '2026-11-15T22:0%d:03Z' % t}
    cmds = [cmd(1, 'cd %s && ls' % scripts, t=0),
            cmd(2, 'time python3 accept.py > ../records/log.txt 2>&1', t=1),
            cmd(3, 'cd %s; sed -i "" "s/a/b/" records/constraints/*.json' % root, t=1),
            cmd(4, 'python3 accept.py', tool='shell', agent='codex', t=2)]
    trace.infer_dirs(cmds)
    assert cmds[1]['cwd'] == scripts and cmds[1]['cwd_inferred']
    assert 'cwd' not in cmds[3]                         # a Codex shell starts afresh
    runs = trace.script_runs(cmds, 'scripts/accept.py', root / 'scripts/accept.py')
    assert [c['id'] for c in runs] == ['cmd-2']
    assert [c['id'] for c in trace.script_runs(cmds, 'scripts/model.py', root / 'scripts/model.py')] == ['cmd-2']
    c = trace.command_that_wrote(cmds, 'records/constraints/belle.json', belle, 1794780062, scripts_root=[root])
    assert c is not None and c['id'] == 'cmd-3'
    # a module imported by inline code run from its directory
    inline = [cmd(5, "cd %s && python3 - <<'EOF'\nimport model as m\nprint(m.f())\nEOF" % scripts)]
    assert trace.script_runs(inline, 'scripts/model.py', root / 'scripts/model.py') == inline


def test_a_control_character_in_note_json_is_a_finding():
    got = note._control_characters({'punchline': 'B(N \x08ar{q})', 'answer': {'rows': [['ok']]}})
    assert len(got) == 1 and 'note.json.punchline' in got[0] and 'U+0008' in got[0]
    assert note._control_characters({'punchline': 'line\nnext\tcol \\bar{q}'}) == []


def test_a_file_citation_of_a_directory_is_a_finding(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    shutil.copytree(TRACE_RUN, run)
    (run / 'assays/x/records').mkdir(parents=True)
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(run / '.toolbase/traces/s-20261115T2200'))
    d = _citing(tmp_path, '\nThe records~\\cite{file:assays/x/records}.\n')
    findings = note.check(d, RECORDS)[0]
    assert any('is a directory' in f for f in findings), findings


def test_an_underscore_in_a_citation_key_is_literal(tmp_path, monkeypatch):
    """Regression: the text lint flagged the _ of \\cite{file:a_b.json}, and the
    escaped path it asked for then named no file, so CheckConstraints and BuildNote disagreed."""
    assert note.lint_fragment(r'see \cite{file:records/a_b.json}, \citep[p.~2]{x_y} and \ref{fig:x_y}') == []
    assert note.lint_fragment(r'but a_b outside one is flagged') != []
    run = tmp_path / 'run'
    shutil.copytree(TRACE_RUN, run)
    monkeypatch.setenv('TOOLBASE_TRACE_DIR', str(run / '.toolbase/traces/s-20261115T2200'))
    d = _citing(tmp_path, '\nThe record~\\cite{file:assays/x/records/a\\_b.json}.\n')
    findings = note.check(d, RECORDS)[0]
    assert any('read literally' in f and r'\cite{file:assays/x/records/a_b.json}' in f for f in findings), findings


def test_a_script_search_stays_below_the_innermost_roots(tmp_path, monkeypatch):
    from phenomaton import trace
    run = tmp_path / 'run'
    (run / 'assays/x/scripts').mkdir(parents=True)
    (run / 'assays/x/scripts/reach.py').write_text('print(1)\n')
    walked = []
    real = trace.os.walk
    monkeypatch.setattr(trace.os, 'walk', lambda r: walked.append(Path(r)) or real(r))
    trace.clear_cache()
    roots = [run, *run.parents]
    assert trace._find_script('x/scripts/reach.py', None, roots) == run / 'assays/x/scripts/reach.py'
    assert walked == [run]


def test_a_user_style_is_applied_on_top_of_the_house_style(tmp_path, monkeypatch, capsys):
    mpl = pytest.importorskip('matplotlib')
    mpl.use('Agg')
    import matplotlib.pyplot as plt
    from phenomaton import figures
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'none'))
    monkeypatch.delenv('PHENOMATON_STYLE', raising=False)
    assert figures.user_style() is None
    figures.use()
    house = plt.rcParams['lines.linewidth']
    mine = tmp_path / 'mine.mplstyle'
    mine.write_text('lines.linewidth: 3.25\n')
    monkeypatch.setenv('PHENOMATON_STYLE', str(mine))
    figures.use()
    assert plt.rcParams['lines.linewidth'] == 3.25 and house != 3.25
    assert plt.rcParams['mathtext.fontset'] == 'dejavusans'        # the rest is still the house style
    cfg = tmp_path / 'cfg' / 'phenomaton'
    cfg.mkdir(parents=True)
    (cfg / 'figures.mplstyle').write_text('lines.linewidth: 2.5\n')
    monkeypatch.delenv('PHENOMATON_STYLE')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'cfg'))
    figures.use()
    assert plt.rcParams['lines.linewidth'] == 2.5
    (cfg / 'figures.mplstyle').write_text('not.a.setting: 1\nlines.linewidth: oops\n')
    figures.use()                                                   # reported, and the house style stands
    assert plt.rcParams['lines.linewidth'] == house


def test_the_example_style_changes_nothing():
    mpl = pytest.importorskip('matplotlib')
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / 'STYLE.example.mplstyle').read_text()
    assert all(not line.strip() or line.startswith('#') for line in text.splitlines())


def test_a_script_is_found_through_the_directory_its_command_changed_into(tmp_path):
    from phenomaton import trace
    (tmp_path / 'assays/x/scripts').mkdir(parents=True)
    script = tmp_path / 'assays/x/scripts/reach.py'
    script.write_text('print(1)\n')
    inner = tmp_path / '.toolbase/traces/s'            # a root below the sandbox: the sandbox is still searched
    inner.mkdir(parents=True)
    roots = [tmp_path, inner]
    assert trace._cd_dirs("cd a; cd 'b c' && python x.py") == [Path('a'), Path('a/b c')]
    assert trace._cd_dirs('abcd x && python z.py') == [] and trace._cd_dirs('python x.py') == []
    assert trace._find_script('scripts/reach.py', None, roots) is None
    assert trace._find_script('scripts/reach.py', None, roots, 'cd assays/x && python3 scripts/reach.py') == script
    assert trace._find_script('scripts/reach.py', None, roots, f'cd {tmp_path}/assays/x && python3 scripts/reach.py') == script
    assert trace._find_script('scripts/reach.py', None, roots, 'cd elsewhere && python3 scripts/reach.py') is None
