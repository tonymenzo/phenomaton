r"""A run's toolbase trace, read for the note: the calls an agent cites and the tools the run used.

toolbase writes a trace directory per server session (schema toolbase-call/1), append-only JSONL:

  agents.jsonl   agent_started {id, label, parent, model, engine, harness, ts} and agent_ended {id, ts}
  calls.jsonl    one record per call: id, agent, ts_start, ts_end, toolkit, version, tool, args, ok, error,
                 result {sha256, head}, files [{path, bytes, mtime, sha256}], parent

  commands.jsonl one record per shell command an agent ran, written by a harness that sees them (hylo):
                 id, agent, tool, tool_use_id, ts_start, ts_end, command, ok, and for an edit (a Write, an
                 apply_patch) writes [the files it wrote]. Codex reports a command when it ends, so its ts_start
                 is its ts_end. Without a recorded cwd, a Claude Code Bash command is taken to start where the
                 agent's previous one left its shell (after its last cd), since that shell keeps its directory.

With tracing on, every tool result ends with `[toolbase call <id>]`, and the note cites that call as
`\cite{call:<id>}`. A number a script computed cites the script, `\cite{script:<path>}`: the script as it is now
(its hash) and the last run of it in commands.jsonl, when the harness wrote one.

The trace is found, first that exists: the key `trace` of the run record (.hylo/run.json), the environment's
TOOLBASE_TRACE_DIR, the key `trace` of note.json (relative to the note directory). A directory holding calls.jsonl
is one session; a directory of sessions (toolbase's .toolbase/traces/) is read as all of them.
"""
import datetime as _dt
import fnmatch
import functools
import hashlib
import json
import os
import re
import tarfile
import zipfile
from pathlib import Path

CITE = re.compile(r'\\(?:no)?cite[a-zA-Z]*\*?(?:\[[^\]]*\]){0,2}\{([^}]*)\}')
CALL_LINE = re.compile(r'\s*\[toolbase call [^\]]+\]\s*$')


def cite_keys(text):
    """The keys of every \\cite in a LaTeX text, comments removed, in order."""
    body = re.sub(r'(?<!\\)%.*', '', str(text))
    return [k.strip() for m in CITE.finditer(body) for k in m.group(1).split(',') if k.strip()]


def cite_groups(text):
    """The keys of each \\cite in a LaTeX text, one list per \\cite, comments removed, in order."""
    body = re.sub(r'(?<!\\)%.*', '', str(text))
    return [[k.strip() for k in m.group(1).split(',') if k.strip()] for m in CITE.finditer(body)]


def differing_args(calls):
    """The argument names whose values differ among calls of one tool, in the first call's order."""
    names = []
    for c in calls:
        for k in (c.get('args') or {}):
            if k not in names:
                names.append(k)
    return [k for k in names
            if len({json.dumps((c.get('args') or {}).get(k), sort_keys=True) for c in calls}) > 1]


def _sessions(path):
    path = Path(path)
    if (path / 'calls.jsonl').is_file():
        return [path]
    if path.is_dir():
        return sorted(p for p in path.iterdir() if (p / 'calls.jsonl').is_file())
    return []


def locate(note_dir, note=None, run_records=()):
    """The trace directories and where they were named, (dirs, source), or ([], None) when there is none.
    run_records gives (path, record) pairs of the run records, nearest first."""
    for path, rec in run_records:
        if rec.get('trace'):
            p = Path(rec['trace']).expanduser()
            if not p.is_absolute():       # relative to the sandbox, the directory holding .hylo (.conjure before)
                base = path.parent.parent if path.parent.name in ('.hylo', '.conjure') else path.parent
                p = base / p
            if _sessions(p):
                return _sessions(p), f'{path} (trace)'
    if os.environ.get('TOOLBASE_TRACE_DIR') and _sessions(Path(os.environ['TOOLBASE_TRACE_DIR']).expanduser()):
        return _sessions(Path(os.environ['TOOLBASE_TRACE_DIR']).expanduser()), 'TOOLBASE_TRACE_DIR'
    if note and note.get('trace'):
        p = Path(note['trace']).expanduser()
        p = p if p.is_absolute() else Path(note_dir) / p
        if _sessions(p):
            return _sessions(p), 'note.json (trace)'
    return [], None


def _jsonl(path):
    out, bad = [], 0
    if not path.is_file():
        return out, bad
    for line in path.read_text(errors='replace').splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            bad += 1        # a line cut short by a killed run
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out, bad


def load(dirs):
    """{'dirs', 'calls': {id: record}, 'agents': {id: record}, 'commands': [record], 'bad_lines'} from the
    sessions' JSONL files."""
    calls, agents, commands, bad = {}, {}, [], 0
    for d in dirs:
        recs, b = _jsonl(Path(d) / 'commands.jsonl')
        bad += b
        commands += [r for r in recs if r.get('id') and isinstance(r.get('command'), str)]
        recs, b = _jsonl(Path(d) / 'agents.jsonl')
        bad += b
        for r in recs:
            event = r.get('event') or r.get('type') or r.get('kind') or ('agent_started' if 'label' in r else '')
            if r.get('id') and event != 'agent_ended':
                agents.setdefault(r['id'], {}).update(r)
            elif r.get('id'):
                agents.setdefault(r['id'], {})['ended'] = r.get('ts')
        recs, b = _jsonl(Path(d) / 'calls.jsonl')
        bad += b
        for r in recs:
            if r.get('id'):
                calls[str(r['id'])] = {**r, '_dir': str(d)}
    infer_dirs(commands)
    return {'dirs': [str(d) for d in dirs], 'calls': calls, 'agents': agents, 'commands': commands,
            'bad_lines': bad}


def tools(trace):
    """The tools the run called, [{name, toolkit, version, calls}], in order of first call."""
    seen = {}
    for c in sorted(trace['calls'].values(), key=lambda c: _instant(c.get('ts_start'))):
        k = (c.get('tool') or '?', c.get('toolkit') or '?', str(c.get('version') or 'unknown'))
        seen.setdefault(k, 0)
        seen[k] += 1
    return [{'name': n, 'toolkit': t, 'version': v, 'calls': x} for (n, t, v), x in seen.items()]


def project_roots(trace, extra=()):
    """Where a call's relative file paths may be rooted: the project of each session (.toolbase/traces/<s>),
    then the given directories."""
    out = []
    for d in trace['dirs']:
        p = Path(d).resolve()
        for a in p.parents:
            if a.name == '.toolbase':
                out.append(a.parent)
                break
        out.append(p)
    return list(dict.fromkeys([*out, *(Path(x).resolve() for x in extra)]))


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def call_files(call):
    """A call's recorded files under the run, as (kind, file): 'output' for one modified during the call, 'input'
    for one older than it; outputs first. Files outside the run (absolute paths) are left out."""
    start = _instant(call.get('ts_start'))
    out, inp = [], []
    for f in call.get('files') or []:
        if not isinstance(f, dict) or not f.get('path') or str(f['path']).startswith(('/', '~')):
            continue
        (out if not start or _instant(f.get('mtime')) >= start else inp).append(f)
    return [('output', f) for f in out] + [('input', f) for f in inp]


def changed_files(call, roots):
    """Problems with a call's recorded files as they are now: (path, what) for each that is missing or whose
    sha256 differs from the record. A file recorded without a hash is not checked."""
    out = []
    for f in call.get('files') or []:
        if not isinstance(f, dict) or not f.get('path') or not f.get('sha256'):
            continue
        p = Path(f['path'])
        found = p if p.is_absolute() and p.exists() else next(
            (r / p for r in roots if not p.is_absolute() and (r / p).is_file()), None)
        if found is None:
            out.append((f['path'], 'no longer exists'))
        elif sha256(found) != f['sha256']:
            out.append((f['path'], f'has changed since the call (sha256 {f["sha256"][:12]} recorded, '
                                   f'{sha256(found)[:12]} now)'))
    return out


def resolve(path, roots):
    """The existing file or directory a recorded path names: absolute as it is, else under the first root that
    holds it; None when none does."""
    p = Path(str(path)).expanduser()
    if p.is_absolute():
        return p.resolve() if p.exists() else None
    return next(((r / p).resolve() for r in roots if (r / p).exists()), None)


def call_dirs(call, roots):
    """The directories a call was given or recorded: each string argument (in lists and dicts too) and each
    recorded file path that names an existing directory, resolved. A tool that writes into a directory (a UFO, an
    output_dir) records the directory, not each file it writes there."""
    out, stack = [], [call.get('args') or {}]
    stack += [f.get('path') for f in call.get('files') or [] if isinstance(f, dict)]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            stack += list(v.values())
        elif isinstance(v, (list, tuple)):
            stack += list(v)
        elif isinstance(v, str) and v.strip() and len(v) < 1024 and '\n' not in v:
            p = resolve(v, roots)
            if p is not None and p.is_dir() and p not in out:
                out.append(p)
    return out


ARCHIVE_EXT = ('.tar', '.tar.gz', '.tgz', '.tar.bz2', '.tbz2', '.tar.xz', '.txz', '.zip')
ARCHIVE_MAX_BYTES = 1 << 30


def _member_name(name):
    return name.replace('\\', '/').lstrip('/').removeprefix('./')


@functools.lru_cache(maxsize=32)
def _archive_index(path, mtime, size):
    """{member name: size} of the regular files of a tar or zip archive ({} when it cannot be read); the archive's
    mtime and size key the cache."""
    try:
        if path.lower().endswith('.zip'):
            with zipfile.ZipFile(path) as z:
                return {_member_name(i.filename): i.file_size for i in z.infolist() if not i.is_dir()}
        with tarfile.open(path, 'r:*') as t:
            return {_member_name(m.name): m.size for m in t if m.isfile()}
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError, ValueError):
        return {}


def _member_sha256(path, name):
    h = hashlib.sha256()

    def take(f):
        with f:
            for block in iter(lambda: f.read(1 << 20), b''):
                h.update(block)
    try:
        if path.lower().endswith('.zip'):
            with zipfile.ZipFile(path) as z:
                take(z.open(next(i for i in z.infolist() if _member_name(i.filename) == name)))
        else:
            with tarfile.open(path, 'r:*') as t:
                take(t.extractfile(next(m for m in t if m.isfile() and _member_name(m.name) == name)))
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError, ValueError, StopIteration):
        return None
    return h.hexdigest()


def archive_member(archive, found):
    """The member of the tar or zip archive `archive` that the file `found` was unpacked from: a regular member whose
    name ends the file's path below the archive's directory (at a directory boundary) and whose bytes are the
    file's; None when there is none. An unpacked file keeps the archive's modification time, older than the call
    that unpacked it, so the archive, written during the call, is what ties the file to it."""
    archive, found = Path(archive), Path(found)
    if not archive.name.lower().endswith(ARCHIVE_EXT) or not archive.is_file() or not found.is_file():
        return None
    try:
        below = found.relative_to(archive.parent).as_posix()
    except ValueError:
        return None
    st = archive.stat()
    if st.st_size > ARCHIVE_MAX_BYTES:
        return None
    size = found.stat().st_size
    names = [n for n, s in _archive_index(str(archive), st.st_mtime, st.st_size).items()
             if s == size and n and (below == n or below.endswith('/' + n))]
    if not names:
        return None
    digest = sha256(found)
    return next((n for n in names if _member_sha256(str(archive), n) == digest), None)


_TOKEN = re.compile(r"[^\s\"'`<>()\[\]{},;|&=]+")


_INTERPRETER = re.compile(r'^(?:.*/)?(?:python[\d.]*|pypy[\d.]*|bash|sh|zsh|Rscript|julia|perl|ruby|node|uv|time|'
                          r'nice|nohup|timeout|env|exec|run|mpirun)$')
_HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")


def ran_lines(command):
    """The lines of a command's text that the shell runs: a heredoc's body (a file being written) is left out."""
    out, end = [], None
    for line in str(command).splitlines():
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        out.append(line)
        m = _HEREDOC.search(line)
        if m:
            end = m.group(1)
    return out


def _runs(line, tails):
    """Whether a shell line runs a script named by one of `tails`: the path follows an interpreter (flags and their
    values between, as in python3 -u x.py or uv run x.py) or starts a command (./x.py)."""
    # quoted text is an argument, not a command: drop '...' and any "..." with a space in it
    line = re.sub(r"'[^']*'|\"[^\"]*\s[^\"]*\"", ' ', line)
    for seg in re.split(r'&&|\|\||[;|]', line):
        toks = [t.strip('\'"').removeprefix('./').strip(',:') for t in _TOKEN.findall(seg)]
        toks = [t for t in toks if t]
        while toks and re.match(r'^[A-Za-z_]\w*=', toks[0]):           # VAR=value prefixes
            toks.pop(0)
        for i, t in enumerate(toks):
            if t not in tails:
                continue
            j = i - 1
            while j >= 0 and (toks[j].startswith('-') or (j > 0 and toks[j - 1] in ('-m', '-c', '--with'))):
                if toks[j] in ('-m', '-c') or (j > 0 and toks[j - 1] in ('-m', '-c')):
                    break                   # python -m py_compile x.py: a module or code ran, given the script
                j -= 1
            else:
                if j < 0 or _INTERPRETER.match(toks[j]):
                    return True
    return False


_CD = re.compile(r"^\s*\(?\s*cd\s+(\S+)\s*$")
# Harness tools whose shell keeps its working directory from one command to the next (Claude Code's Bash); a
# Codex shell starts afresh in the session's directory.
PERSISTENT_SHELLS = ('Bash',)


def _segments(command):
    """The shell segments of the lines a command runs, in order (split at && || ; |)."""
    for line in ran_lines(command or ''):
        yield from re.split(r'&&|\|\||[;|]', line)


def _cd(seg, cwd):
    """(whether the segment is a cd, the directory after it): None when the target is not known (cd -, ~, a
    variable, or a relative path with no known start)."""
    m = _CD.match(seg)
    if not m:
        return False, cwd
    t = m.group(1).strip('\'"')
    if t == '-' or t.startswith('~') or '$' in t:
        return True, None
    p = Path(t)
    if not p.is_absolute():
        if cwd is None:
            return True, None
        p = Path(cwd) / p
    return True, os.path.normpath(str(p))


def infer_dirs(commands):
    """Fill the `cwd` a harness did not record: the directory a command started in, when known. A shell that keeps
    its directory (PERSISTENT_SHELLS) starts where the agent's previous command left it, after its last cd; such a
    `cwd` is marked `cwd_inferred`."""
    cur = {}
    for c in sorted(commands or [], key=lambda c: _instant(c.get('ts_start') or c.get('ts_end'))):
        persistent = c.get('tool') in PERSISTENT_SHELLS
        agent = c.get('agent')
        if not c.get('cwd') and persistent and cur.get(agent):
            c['cwd'], c['cwd_inferred'] = cur[agent], True
        d = c.get('cwd')
        for seg in _segments(c.get('command')):
            if seg.lstrip().startswith('('):
                continue                        # a subshell's cd does not carry over
            is_cd, after = _cd(seg, d)
            if is_cd:
                d = after
        if persistent:
            cur[agent] = d


def _dirs_of(command, cwd):
    """(segment, the directory it runs in) for each segment of a command, following its cd's from `cwd`."""
    d = cwd
    for seg in _segments(command):
        is_cd, after = _cd(seg, d)
        if is_cd:
            d = after
            continue
        yield seg, d


def _same_file(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def _runs_here(command, cwd, absolute):
    """Whether a command runs the script at `absolute` by a path relative to the directory it ran in (python3
    x.py after cd scripts)."""
    if not absolute:
        return False
    for seg, d in _dirs_of(command, cwd):
        if d is None:
            continue
        for t in _TOKEN.findall(seg):
            t = t.strip('\'"').removeprefix('./').strip(',:')
            if t and not os.path.isabs(t) and _same_file(os.path.join(d, t), absolute) and _runs(seg, {t}):
                return True
    return False


def _imports(text, stem):
    return re.search(r'^\s*(?:from\s+%s\s+import\b|import\s+(?:[\w.]+\s*,\s*)*%s\b)' % (re.escape(stem),
                                                                                         re.escape(stem)),
                     text, re.M) is not None


def _imports_here(command, cwd, absolute):
    """Whether a command imports the module at `absolute` (a .py file): code given inline (python - <<EOF) that
    imports it from the module's directory, or a script in that directory, run by the command, that imports it."""
    if not absolute or not str(absolute).endswith('.py'):
        return False
    stem, home = Path(absolute).stem, os.path.realpath(os.path.dirname(absolute))
    dirs = [d for _, d in _dirs_of(command, cwd) if d]
    if _imports(command or '', stem) and any(os.path.realpath(d) == home for d in dirs):
        return True
    for seg, d in _dirs_of(command, cwd):
        for t in _TOKEN.findall(seg):
            t = t.strip('\'"').removeprefix('./')
            if not t.endswith('.py') or not _runs(seg, {t}):
                continue
            src = Path(t) if os.path.isabs(t) else Path(d) / t if d else None
            if src is None or not src.is_file() or os.path.realpath(src.parent) != home or _same_file(src, absolute):
                continue
            try:
                if _imports(src.read_text(errors='ignore'), stem):
                    return True
            except OSError:
                continue
    return False


def script_runs(commands, rel, absolute=None):
    """The commands that ran the script at `rel` (its path relative to the sandbox), latest first. A command runs
    it when a line the shell executes (not a heredoc's body) gives the script to an interpreter or starts with it,
    naming it by the path itself, its absolute form, or a tail of it at a directory boundary that keeps at least
    the file's directory (scripts/x.py for assays/a/scripts/x.py), or by a path relative to the directory the
    command ran in (its cwd, recorded or inferred, and its own cd's). A module the command imports from its
    directory, or that a script it runs beside the module imports, counts as run."""
    tails = _tails(rel, absolute)
    out = [c for c in commands or [] if any(_runs(line, tails) for line in ran_lines(c.get('command') or ''))
           or _runs_here(c.get('command'), c.get('cwd'), absolute)
           or _imports_here(c.get('command'), c.get('cwd'), absolute)]
    return sorted(out, key=lambda c: _instant(c.get('ts_end') or c.get('ts_start')), reverse=True)


SCRIPT_EXT = ('.py', '.sh', '.jl', '.wl', '.m', '.R', '.C', '.cc', '.cpp')


def command_that_wrote(commands, rel, absolute, mtime, slack=2.0, scripts_root=None):
    """The latest command or edit that wrote the file at `rel` (sandbox-relative; `absolute` its full path) and
    whose time window holds its modification time: an edit tool that lists it in `writes`, or a shell command
    that names it. None when none did."""
    tails = _tails(rel, absolute)
    best = None
    # Codex reports a command only when it ends, so its start is unknown: it began after the agent's previous one.
    prev, starts = {}, {}
    for c in sorted(commands or [], key=lambda c: _instant(c.get('ts_end') or c.get('ts_start'))):
        a, b = _instant(c.get('ts_start')), _instant(c.get('ts_end') or c.get('ts_start'))
        starts[id(c)] = prev.get(c.get('agent'), b - 600) if b - a < 0.01 else a
        prev[c.get('agent')] = b
    for c in commands or []:
        a, b = starts.get(id(c), _instant(c.get('ts_start'))), _instant(c.get('ts_end') or c.get('ts_start'))
        if not (a - slack <= mtime <= b + slack):
            continue
        writes = {str(w) for w in c.get('writes') or []}
        named = writes & ({str(absolute)} | tails) or any(
            t.strip('\'"').removeprefix('./') in tails for line in ran_lines(c.get('command') or '')
            for t in _TOKEN.findall(line))
        if not named:
            # A path relative to the directory the command ran in, or a glob (sed -i ... records/*.json).
            named = _names_here(c.get('command'), c.get('cwd'), absolute, tails)
        if not named:
            # Inline code (python - <<EOF ... EOF) that names the file in its body.
            named = any(t.strip('\'"').removeprefix('./') in tails
                        for t in _TOKEN.findall(c.get('command') or '') if '/' in t or t == Path(rel).name)
        if not named:
            # Inline code that builds the path from parts, base.joinpath('x.json') or f'x-{m}.json': a line of the
            # command that names the file and writes it.
            named = any(writes_file(line, Path(rel).name) for line in str(c.get('command') or '').splitlines())
        if not named:
            # A script that writes the file itself (open(...) inside it) and is run without naming it: the
            # command ran a script whose source names the file.
            if scripts_root is not None:
                named = script_that_wrote(c.get('command') or '', rel, c.get('cwd'), scripts_root) is not None
        if named and (best is None or b > _instant(best.get('ts_end') or best.get('ts_start'))):
            best = c
    return best


def _names_here(command, cwd, absolute, tails):
    """Whether a shell segment of the command names the file at `absolute` by a path relative to the directory
    it ran in, or by a glob matching it (from that directory, or as a tail of its path)."""
    for seg, d in _dirs_of(command, cwd):
        for t in _TOKEN.findall(seg):
            t = t.strip('\'"').removeprefix('./')
            if not t:
                continue
            if any(ch in t for ch in '*?'):
                if ('/' in t and any(fnmatch.fnmatchcase(x, t) for x in tails)) or (
                        d and fnmatch.fnmatchcase(os.path.realpath(absolute), os.path.realpath(os.path.join(d, t)))):
                    return True
            elif d and not os.path.isabs(t) and _same_file(os.path.join(d, t), absolute):
                return True
    return False


_CD_ANY = re.compile(r"""(?:^|&&|;|\|\|)\s*cd\s+(?:--\s+)?('[^']+'|"[^"]+"|[^\s;&|]+)""")


def _cd_dirs(command):
    """The directories a command changes into before it runs its script (cd assays/x && python3 scripts/a.py),
    each relative to where the command started; chained cd's accumulate."""
    out, here = [], Path()
    for m in _CD_ANY.finditer(str(command or '')):
        d = Path(m.group(1).strip('\'"'))
        here = d if d.is_absolute() else here / d
        out.append(here)
    return out


def _find_script(script, cwd, roots, command=None):
    """The file a command's script token names: from the command's working directory, else under one of the
    roots (the sandbox, the assay directory), else from a directory the command itself changed into, else a
    unique file of that name and directory below the roots."""
    p = Path(script)
    if p.is_absolute():
        return p if p.is_file() else None
    for base in [Path(cwd)] if cwd else []:
        if (base / p).is_file():
            return base / p
    for r in roots:
        if (r / p).is_file():
            return r / p
    # A script named relative to a directory the command changed into: found without any search, from the
    # command's own working directory or from a root (the sandbox the command started in).
    for d in reversed(_cd_dirs(command)):
        for base in ([d] if d.is_absolute() else ([Path(cwd)] if cwd else []) + [Path(r) for r in roots]):
            hit = base / p if d.is_absolute() else base / d / p
            if hit.is_file():
                return hit
    # The search below a root covers only the innermost roots: the others are their parents (up to /), and a
    # search below those walks the whole disk.
    resolved = [Path(r) for r in roots]
    inner = [r for r in resolved if not any(o != r and o.is_relative_to(r) for o in resolved)]
    for r in inner:
        hits = [h for h in _files_below(r).get(p.name, ()) if h.as_posix().endswith(p.as_posix())]
        if len(hits) == 1:
            return hits[0]
    return None


@functools.lru_cache(maxsize=8)
def _files_below(root):
    """Every file below `root`, by name; one walk per root for a whole check (clear_cache() starts afresh)."""
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            out.setdefault(f, []).append(Path(d) / f)
    return out


def clear_cache():
    """Forget the file listings, so a new check sees the files as they are now."""
    _files_below.cache_clear()


def scripts_in(command):
    """The scripts a shell command ran, in order (each path with a script extension given to an interpreter or run
    directly)."""
    out = []
    for line in ran_lines(command or ''):
        for t in _TOKEN.findall(line):
            t = t.strip('\'"')
            if t.endswith(SCRIPT_EXT) and _runs(line, {t.removeprefix('./')} | {t}) and t not in out:
                out.append(t)
    return out


def script_in(command):
    """The script a shell command ran (the first path with a script extension given to an interpreter or run
    directly), or None."""
    found = scripts_in(command)
    return found[0] if found else None


def names_file(text, name):
    """Whether source text names the file `name`, literally or as a name built at run time: every part of the name
    between its digit runs appears in the text, as f'SR{i}.json' names SR1.json."""
    if name in text:
        return True
    parts = [x for x in re.split(r'\d+', name) if x]
    return len(parts) > 1 and len(parts[0]) >= 2 and all(x in text for x in parts)


_WRITES = re.compile(r"""['"][wax]b?\+?['"]|\.write|dump\(|savefig|to_csv|to_json|np\.save|write_text|write_bytes""")


def writes_file(line, name):
    """Whether one line of code or shell names the file `name` (as names_file does) and writes: an open for writing,
    a dump or a save on the line, or a shell redirection into the file."""
    if not names_file(line, name):
        return False
    return bool(_WRITES.search(line) or re.search(r'>>?\s*[\'"]?\S*' + re.escape(name), line))


def script_that_wrote(command, rel, cwd, roots):
    """Of the scripts a command ran, the one whose source names the file at `rel` on a line that writes (an open
    for writing, a dump, a save), else the last that names it at all; None when none does. A script that only reads
    the file names it too, so the writing line decides."""
    name, best, best_score = Path(rel).name, None, 0
    for script in scripts_in(command):
        src = _find_script(script, cwd, roots, command)
        try:
            text = src.read_text(errors='ignore') if src is not None else ''
        except OSError:
            continue
        if not names_file(text, name):
            continue
        score = 2 if any(names_file(line, name) and _WRITES.search(line) for line in text.splitlines()) else 1
        if score >= best_score:
            best, best_score = src, score
    return best


def _tails(rel, absolute=None):
    """The names a command may give the script at `rel`: the path, its tails that keep the file's directory, and
    its absolute form."""
    parts = str(rel).replace(os.sep, '/').split('/')
    tails = {'/'.join(parts[i:]) for i in range(len(parts) - (1 if len(parts) > 1 else 0))}
    if absolute:
        tails.add(str(absolute))
    return tails


def command_line(command, rel, width=150):
    """The part of a command that ran the script at `rel` (from && or ; to the next), shortened to `width`; else
    its first line the shell runs."""
    tails = _tails(rel)
    lines = [x.strip() for x in ran_lines(command) if x.strip()]
    part = next((seg.strip() for line in lines for seg in re.split(r'&&|\|\||;', line) if _runs(seg, tails)),
                lines[0] if lines else '')
    return part if len(part) <= width else part[:width - 1] + '\u2026'


def _instant(ts):
    """An ISO time as seconds since the epoch, for ordering; 0 when it is not one."""
    try:
        t = _dt.datetime.fromisoformat(str(ts).replace('Z', '+00:00'))
    except ValueError:
        return 0.0
    return (t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)).timestamp()


def when(ts):
    """An ISO time as 2026-11-15 22:18 UTC; anything else as it is."""
    try:
        t = _dt.datetime.fromisoformat(str(ts).replace('Z', '+00:00'))
    except ValueError:
        return str(ts or '')
    if t.tzinfo is not None:
        t = t.astimezone(_dt.timezone.utc)
    return t.strftime('%Y-%m-%d %H:%M UTC')


def size(n):
    """Bytes as 183 MB (decimal units, two or three significant digits)."""
    try:
        n = float(n)
    except (TypeError, ValueError):
        return ''
    for unit in ('B', 'kB', 'MB', 'GB', 'TB'):
        if n < 1000 or unit == 'TB':
            return f'{n:.0f} {unit}' if unit == 'B' or n >= 100 else f'{n:.3g} {unit}'
        n /= 1000


def shorten(value, width=56):
    """A value on one line, at most width characters: a path keeps its end, other text its start."""
    s = ' '.join(str(value).split()) if not isinstance(value, str) or '\n' not in value else (
        value.strip().splitlines()[0].strip() + ' ...')
    if len(s) <= width:
        return s
    if '/' in s and ' ' not in s:      # a path: its last components, whole where they fit
        tail = s[-(width - 4):]
        return '.../' + (tail.split('/', 1)[1] if '/' in tail else tail)
    return s[:width - 3].rstrip() + '...'


def _get(args, key):
    cur = args
    for part in key.split('.'):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


_TOOLKIT_CITE_ARGS = {}


def toolkit_cite_args(toolkit, version, tool, cache=None):
    """The cite_args a toolkit declares for a tool in its toolkit.yaml (a per-tool key toolbase passes over, so it
    is read from the installed toolkit's own file, ~/.toolbase/cache/<toolkit>/<version>/toolkit.yaml), or None.
    The tool matches by its name with or without the Tool suffix."""
    if not toolkit or not version or not tool:
        return None
    version = str(version).split('+', 1)[0]
    key = (toolkit, version)
    if key not in _TOOLKIT_CITE_ARGS:
        table = {}
        path = Path(cache or Path.home() / '.toolbase' / 'cache') / toolkit / version / 'toolkit.yaml'
        try:
            import yaml
            for t in (yaml.safe_load(path.read_text()) or {}).get('tools') or []:
                names = t.get('cite_args') if isinstance(t, dict) else None
                if t.get('name') and isinstance(names, list) and all(isinstance(x, str) for x in names):
                    table[str(t['name']).removesuffix('Tool')] = names
        except Exception:
            table = {}
        _TOOLKIT_CITE_ARGS[key] = table
    return _TOOLKIT_CITE_ARGS[key].get(str(tool).removesuffix('Tool'))


def salient_args(call, declared=None, n=4):
    """The arguments a citation shows, [(name, text)]: the declared names (note.json's cite_args for the tool,
    else the record's own cite_args, else the toolkit's cite_args in its toolkit.yaml), else the first n scalar
    arguments."""
    args = call.get('args') if isinstance(call.get('args'), dict) else {}
    names = declared or call.get('cite_args') or toolkit_cite_args(call.get('toolkit'), call.get('version'),
                                                                   call.get('tool'))
    if names:
        out = []
        for k in names:
            v = _get(args, k)
            if v is not None:
                out.append((k, shorten(v if isinstance(v, (str, int, float, bool)) else
                                       json.dumps(v, separators=(',', ':')))))
        return out
    scalars = [(k, v) for k, v in args.items() if isinstance(v, (str, int, float, bool)) and v != '']
    return [(k, shorten(v)) for k, v in scalars[:n]]


def result_line(call, width=150):
    """The call's result head on one line when it is short, else None; the error of a failed call."""
    if call.get('ok') is False:
        return 'failed: ' + shorten(call.get('error') or (call.get('result') or {}).get('head') or '', width)
    head = (call.get('result') or {}).get('head') if isinstance(call.get('result'), dict) else None
    if not head:
        return None
    head = CALL_LINE.sub('', str(head)).strip()
    one = ' '.join(head.split())
    return one if one and len(one) <= width else None
