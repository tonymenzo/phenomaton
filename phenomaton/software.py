"""The references owed for the software a piece of work ran.

A toolkit says which software each of its tools runs and what that software asks to be cited, in
data/software.yaml, with the BibTeX of those references in data/software.bib (HEPTAPOD does; the entries are
INSPIRE's). Both are read from the installed toolkit, ~/.toolbase/cache/<toolkit>/<version>/, for the tools a
run called, so a note credits the authors of what it used without anyone recalling a reference: none is written
here. Phenomaton's own references, and those of the harness, are in note_assets/software.bib.
"""
import re
from pathlib import Path

OWN_BIB = Path(__file__).resolve().parent / 'note_assets' / 'software.bib'
# Always owed by a note Phenomaton builds: (name as printed, key in OWN_BIB).
OWN = [('Phenomaton', 'Menzo:2026enc', 'https://github.com/tonymenzo/phenomaton'), ('Hylo', 'Menzo:Hylo', None),
       ('ToolBase', 'toolbase', None), ('ToolTrace', 'Menzo:ToolTrace', None)]     # the others' entries are their address

_ENTRY = re.compile(r'@(\w+)\{([^,]+),(.*?)\n\}', re.S)
_REGISTRY = {}


def bib_entries(text):
    """{key: entry} of a BibTeX file, in its order."""
    return {m.group(2).strip(): m.group(0) for m in _ENTRY.finditer(text)}


def bib_fields(entry):
    """{field: value} of one entry, lower-case names, the value without its outer quotes or braces."""
    out = {}
    for m in re.finditer(r'^\s*(\w+)\s*=\s*(.+?),?\s*$', entry, re.M):
        v = m.group(2).strip()
        while len(v) > 1 and ((v[0] == '"' and v[-1] == '"') or (v[0] == '{' and v[-1] == '}' and _balanced(v[1:-1]))):
            v = v[1:-1].strip()
        out[m.group(1).lower()] = v
    return out


def _balanced(s):
    depth = 0
    for ch in s:
        depth += (ch == '{') - (ch == '}')
        if depth < 0:
            return False
    return depth == 0


def _person(name):
    name = name.strip()
    if name.lower() == 'others':
        return None
    if ',' in name:
        last, first = (x.strip() for x in name.split(',', 1))
        initials = ' '.join(p[0] + '.' for p in re.split(r'[\s~]+', first) if p and p[0].isalpha())
        return f'{initials} {last}'.strip()
    return name


def bib_text(entry):
    """One reference as a note prints it: authors (the first and et al. beyond three), the title, the journal
    reference when there is one, the arXiv number, else the DOI or address."""
    f = bib_fields(entry)
    people = [p for p in (_person(a) for a in re.split(r'\s+and\s+', f.get('author', ''))) if p]
    listed = len(re.split(r'\s+and\s+', f.get('author', ''))) if f.get('author') else 0
    if f.get('collaboration') and listed <= 1 + ('others' in f.get('author', '')):
        who = f"{f['collaboration']} Collaboration" + (f', {people[0]} et al.' if people else '')
    elif listed > 3 or (people and listed > len(people)):
        who = people[0] + ' et al.'
    else:
        who = ', '.join(people[:-1]) + (' and ' if len(people) > 1 else '') + people[-1] if people else ''
    parts = [who] if who else []
    if f.get('title'):
        parts.append(f['title'])
    if f.get('journal'):
        ref = f['journal'] + (' ' + f['volume'] if f.get('volume') else '')
        ref += f" ({f['year']})" if f.get('year') else ''
        ref += ' ' + f['pages'] if f.get('pages') else ''
        parts.append(ref)
    if f.get('eprint'):
        parts.append(r'\href{https://arxiv.org/abs/%s}{arXiv:%s}' % (f['eprint'], f['eprint']))
    elif f.get('doi') and not f.get('journal'):
        parts.append(r'\href{https://doi.org/%s}{doi:%s}' % (f['doi'], f['doi'].replace('_', r'\_')))
    elif f.get('howpublished'):
        parts.append(f['howpublished'] + (f" ({f['year']})" if f.get('year') else ''))
    return ', '.join(parts) + '.'


def toolkit_software(toolkit, version, cache=None):
    """(packages, always, {lookup: (key, entry)}) a toolkit declares, or None when it declares none."""
    if not toolkit or not version:
        return None
    version = str(version).split('+', 1)[0]
    key = (str(cache), toolkit, version)
    if key not in _REGISTRY:
        found = None
        data = Path(cache or Path.home() / '.toolbase' / 'cache') / toolkit / version / 'data'
        try:
            import yaml
            spec = yaml.safe_load((data / 'software.yaml').read_text(encoding='utf-8'))
            text = (data / 'software.bib').read_text(encoding='utf-8')
            by = {m.group(1).strip(): (m.group(3).strip(), m.group(2))
                  for m in re.finditer(r'^% lookup: ([^\n]+)\n(@\w+\{([^,]+),.*?\n\})', text, re.S | re.M)}
            if isinstance(spec.get('packages'), dict):
                found = (spec['packages'], list(spec.get('always') or []), by)
        except Exception:
            found = None
        _REGISTRY[key] = found
    return _REGISTRY[key]


def owed(tools, cache=None):
    """What a run owes, from its tools [{name, toolkit, version}]: [{name, url, tools, references: [{key, when,
    bibtex}]}], url being the program's repository or home page when its toolkit gives one. Phenomaton and the harness first, then each toolkit's always-cited packages, then the software
    its tools ran, in the toolkit's order. A reference is listed once, under the first package that names it."""
    own = bib_entries(OWN_BIB.read_text(encoding='utf-8'))
    out = [{'name': name, 'url': url, 'tools': [], 'references': [{'key': key, 'when': None, 'bibtex': own[key]}]}
           for name, key, url in OWN if key in own]
    seen = {r['key'] for p in out for r in p['references']}
    kits = {}
    for x in tools or []:
        if x.get('toolkit') and x.get('version') and x.get('name'):
            kits.setdefault((x['toolkit'], str(x['version'])), set()).add(str(x['name']).removesuffix('Tool'))
    merged = {}
    for (kit, version), called in kits.items():
        reg = toolkit_software(kit, version, cache)
        if not reg:
            # A HEPTAPOD from before it declared its software: its own paper is still owed.
            if kit == 'heptapod' and 'Menzo:2025cim' in own and 'Menzo:2025cim' not in seen:
                seen.add('Menzo:2025cim')
                out.append({'name': 'HEPTAPOD', 'url': 'https://github.com/tonymenzo/heptapod', 'tools': [],
                            'references': [{'key': 'Menzo:2025cim', 'when': None, 'bibtex': own['Menzo:2025cim']}]})
            continue
        packages, always, by = reg
        for pid in always + [p for p in packages if p not in always]:
            pkg = packages[pid]
            used = sorted(called & {str(t).removesuffix('Tool') for t in pkg.get('tools') or []})
            if pid not in always and not used:
                continue
            url = pkg.get('url') if str(pkg.get('url') or '').startswith(('https://', 'http://')) else None
            row = merged.setdefault((kit, pid), {'name': pkg.get('name') or pid, 'url': url, 'tools': set(),
                                                 'references': []})
            row['tools'] |= set(used)
            for ref in pkg.get('cite') or []:
                look = ref.get('arxiv') or ref.get('doi') or ref.get('inspire')
                if look not in by or by[look][0] in seen:
                    continue
                seen.add(by[look][0])
                row['references'].append({'key': by[look][0], 'when': ref.get('when'), 'bibtex': by[look][1]})
    for row in merged.values():
        if row['references']:
            out.append({**row, 'tools': sorted(row['tools'])})
    return out


def same_as(entry, references):
    """The key of the note's own reference that is this one (its text names the same arXiv number or DOI), or
    None: a note that already cites a program's paper keeps its entry, and the software list points at it."""
    f = bib_fields(entry)
    marks = [m for m in (f.get('eprint'), f.get('doi')) if m]
    for r in references or []:
        text = str(r.get('text') or '')
        if any(re.search(r'(?<![\w./])' + re.escape(m) + r'(?![\w/])', text) for m in marks):
            return r.get('key')
    return None


def bibliography(packages):
    """The BibTeX of what is owed, one entry each, in order."""
    return '\n\n'.join(r['bibtex'] for p in packages for r in p['references']) + '\n'
