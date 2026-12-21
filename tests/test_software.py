"""The software a run used is cited: what its toolkit declares for the tools called, in the note and as BibTeX."""
import copy
from pathlib import Path

import pytest

from phenomaton import note, software

ROOT = Path(__file__).resolve().parents[1]
ASSAY = ROOT / 'tests/fixtures/lrsm-zprime-nn'

REGISTRY = '''
always: [kit]
packages:
  kit:
    name: The Kit
    cite:
      - arxiv: "2512.00001"
    tools: []
  generator:
    name: Gen_erator@NLO
    url: https://example.org/gen_erator
    cite:
      - arxiv: "1405.00002"
      - arxiv: "1412.00003"
        when: a run that reads parton densities
    tools: [GenerateFromCard]
  detector:
    name: Detector 3
    cite:
      - doi: "10.1000/det.3"
    tools: [SimulateDetector]
'''
BIB = '''% header
% lookup: 2512.00001
@article{Kit:2025abc,
    author = "Menzo, Tony and Roman, Alexander",
    title = "{The Kit}",
    eprint = "2512.00001",
    archivePrefix = "arXiv",
    year = "2025"
}

% lookup: 1405.00002
@article{Gen:2014hca,
    author = "Alpha, J. and Beta, R. and Gamma, F. and Delta, S.",
    title = "{The automated computation of everything}",
    eprint = "1405.00002",
    archivePrefix = "arXiv",
    doi = "10.1007/JHEP07(2014)079",
    journal = "JHEP",
    volume = "07",
    pages = "079",
    year = "2014"
}

% lookup: 1412.00003
@article{Pdf:2014ana,
    author = "Epsilon, Andy and others",
    title = "{Parton density access}",
    eprint = "1412.00003",
    archivePrefix = "arXiv",
    year = "2015"
}

% lookup: 10.1000/det.3
@article{Det:1993ex,
    author = "Zeta, Paulo",
    title = "{Automatic detector simulation}",
    doi = "10.1000/det.3",
    journal = "J. Comput. Phys.",
    volume = "105",
    pages = "279--289",
    year = "1993"
}
'''


@pytest.fixture
def cache(tmp_path, monkeypatch):
    data = tmp_path / '.toolbase' / 'cache' / 'heptapod' / '9.9.9' / 'data'
    data.mkdir(parents=True)
    (data / 'software.yaml').write_text(REGISTRY)
    (data / 'software.bib').write_text(BIB)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(software, '_REGISTRY', {})
    return tmp_path / '.toolbase' / 'cache'


def _tools(*names, version='9.9.9'):
    return [{'name': n, 'toolkit': 'heptapod', 'version': version} for n in names]


def test_a_run_owes_what_its_toolkit_declares_for_the_tools_it_called(cache):
    got = software.owed(_tools('GenerateFromCardTool', 'ConvertUnits'))
    assert [p['name'] for p in got] == ['Phenomaton', 'Hylo', 'ToolBase', 'ToolTrace', 'The Kit', 'Gen_erator@NLO']
    gen = got[-1]
    assert gen['tools'] == ['GenerateFromCard']
    assert [(r['key'], bool(r['when'])) for r in gen['references']] == [('Gen:2014hca', False), ('Pdf:2014ana', True)]
    keys = [r['key'] for p in got for r in p['references']]
    assert len(keys) == len(set(keys)) and 'Det:1993ex' not in keys
    text = software.bibliography(got)
    assert all('{%s,' % k in text for k in keys) and text.count('\n@') + 1 == len(keys)


def test_a_toolkit_that_declares_nothing_still_has_its_own_paper_cited(cache):
    got = software.owed(_tools('GenerateFromCard', version='1.0.0'))        # no registry at that version
    assert [p['name'] for p in got] == ['Phenomaton', 'Hylo', 'ToolBase', 'ToolTrace', 'HEPTAPOD']
    assert [p['name'] for p in software.owed([])] == ['Phenomaton', 'Hylo', 'ToolBase', 'ToolTrace']


def test_a_reference_is_printed_from_its_bibtex():
    entries = software.bib_entries(BIB)
    assert software.bib_text(entries['Gen:2014hca']) == (
        r'J. Alpha et al., The automated computation of everything, JHEP 07 (2014) 079, '
        r'\href{https://arxiv.org/abs/1405.00002}{arXiv:1405.00002}.')
    assert software.bib_text(entries['Kit:2025abc']).startswith('T. Menzo and A. Roman, The Kit, ')
    assert software.bib_text(entries['Pdf:2014ana']).startswith('A. Epsilon et al., ')
    assert software.bib_text(entries['Det:1993ex']) == (
        'P. Zeta, Automatic detector simulation, J. Comput. Phys. 105 (1993) 279--289.')
    own = software.bib_entries(software.OWN_BIB.read_text())
    assert {key for _, key, _ in software.OWN} <= set(own)
    assert software.bib_text(own['Menzo:Hylo']) == r'T. Menzo, Hylo, \url{https://github.com/tonymenzo/hylo} (2026).'


def test_the_note_cites_the_software_and_keeps_its_own_references(cache):
    findings, n = note.check(ASSAY / 'note', ASSAY)
    assert not findings
    n = copy.deepcopy(n)
    n.pop('_trace', None)
    n['provenance']['tools'] = _tools('GenerateFromCard', 'SimulateDetector')
    n['references'] = list(n.get('references') or []) + [{'key': 'Det:1993ex', 'text': 'The note\'s own wording.'}]
    tex = note.render(n)
    assert r'\subsection*{Software}' in tex
    assert (r'\item Gen\_erator@NLO (\url{https://example.org/gen_erator})~\cite{Gen:2014hca}; '
            r'\cite{Pdf:2014ana} for a run that reads parton densities') in tex
    assert r'\item Detector 3~\cite{Det:1993ex}' in tex and r'\item Phenomaton (\url{https://github.com/tonymenzo/phenomaton})~\cite{Menzo:2026enc}' in tex
    assert tex.count(r'\bibitem{Det:1993ex}') == 1 and r"\bibitem{Det:1993ex} The note's own wording." in tex
    assert r'\bibitem{Gen:2014hca} J. Alpha et al.' in tex
    assert tex.index(r'\subsection*{Software}') < tex.index(r'\subsection*{Records}')
    # A paper the note already lists under a key of its own is cited by that key, and printed once.
    n['references'] = [{'key': 'mg', 'text': 'J. Alpha et al., JHEP 07 (2014) 079, arXiv:1405.00002.'}]
    tex = note.render(n)
    assert r'~\cite{mg}; \cite{Pdf:2014ana}' in tex and r'\bibitem{Gen:2014hca}' not in tex
    assert software.same_as(software.bib_entries(BIB)['Gen:2014hca'], [{'key': 'x', 'text': 'arXiv:1405.000021'}]) is None
