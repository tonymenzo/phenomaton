#!/usr/bin/env python3
"""Pack a toolkit at a git ref into `<name>-<version>.tar.gz`, the file
`tb install` takes and container/toolkits.lock names.

    scripts/pack_toolkit.py [--repo DIR] [--ref REF] [--out DIR] [--keep PATH]... [--latest]

The recipe is HEPTAPOD's: the ref's tracked files (`git archive`, so the
`export-ignore` lines of its .gitattributes are honoured and nothing untracked
can be packed), then `tb export`, which decides what a package holds and
leaves out consumer state. Two things are added here:

  --keep PATH   a tracked path `tb export` leaves out that this toolkit's
                package needs. Phenomaton's shipped loadouts are in
                .toolbase/loadouts, which toolbase treats as a project's own
                state; scripts/pack_release.sh keeps them.
  the same bytes on a rebuild: `tb export` records the packing user, the
                time and the order the filesystem lists files in. The archive
                is rewritten with its members sorted, owner 0 with no name,
                modes 0644 or 0755, one fixed time on every file, and no time
                or name in the gzip header.

The archive then depends on the ref's files and on nothing else: not on the
commit, the machine or the day. The tar stream is the same everywhere; the
gzip bytes are the same wherever zlib compresses alike (the reference zlib
does, on Linux and in the Pythons checked; a patched zlib may not), so the
file attached to a release is the reference, its sha256 goes in the lock, and
`tar sha256` below says whether a rebuild elsewhere holds the same content.

Needs git and toolbase 0.18 or later (`tb` on PATH, or TB=<its path>).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
VERSION = re.compile(r"^[0-9]+(\.[0-9]+){1,3}([.-]?[a-z0-9]+)*$")
MTIME = 946684800     # 2000-01-01T00:00:00Z, on every packed file


def die(msg: str) -> "None":
    sys.exit(f"pack_toolkit.py: {msg}")


def run(*cmd: str, **kw) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, **kw)
    if proc.returncode:
        die(f"{' '.join(cmd[:4])} ... failed:\n{proc.stderr.decode(errors='replace')[-2000:]}")
    return proc


def field(text: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*['\"]?([^'\"\s#]+)", text, re.M)
    if not m:
        die(f"toolkit.yaml has no `{key}:`")
    return m.group(1)


def normalise(src: Path, extra: list[tuple[str, Path]], dst: Path) -> str:
    """Rewrite the archive `tb export` made as described above, with the kept
    files added. Returns the sha256 of the tar stream."""
    members: dict[str, tuple[int, bytes]] = {}
    with tarfile.open(src, "r:gz") as tar:
        for m in tar:
            if not m.isfile():
                die(f"{m.name}: `tb export` packed something that is not a regular file")
            members[m.name] = (0o755 if m.mode & 0o100 else 0o644, tar.extractfile(m).read())
    for name, path in extra:
        members[name] = (0o755 if path.stat().st_mode & 0o100 else 0o644, path.read_bytes())
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(members):
            mode, data = members[name]
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), mode, MTIME
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    with open(dst, "wb") as fh, gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=fh, mtime=0) as gz:
        gz.write(raw.getvalue())
    return hashlib.sha256(raw.getvalue()).hexdigest()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]), help="the toolkit's git checkout (this one)")
    p.add_argument("--ref", default="HEAD", help="the commit, tag or branch to pack (HEAD)")
    p.add_argument("--out", default=None, help="where to write (the repository's build/)")
    p.add_argument("--keep", action="append", default=[], metavar="PATH", help="a tracked path `tb export` leaves out, to pack as well")
    p.add_argument("--latest", action="store_true", help="also write <name>.tar.gz, the same bytes")
    p.add_argument("--expect-version", default=None, help="stop unless toolkit.yaml says this version (a leading v is dropped)")
    args = p.parse_args()

    repo = Path(args.repo).resolve()
    out = Path(args.out).resolve() if args.out else Path(__file__).resolve().parents[1] / "build"
    tb = os.environ.get("TB") or shutil.which("tb")
    if not tb:
        die("no `tb` on PATH; install toolbase (pip install toolbase) or set TB to its path")
    commit = run("git", "-C", str(repo), "rev-parse", f"{args.ref}^{{commit}}").stdout.decode().strip()

    with tempfile.TemporaryDirectory(prefix="pack-toolkit-") as tmp:
        tree, packed = Path(tmp) / "tree", Path(tmp) / "packed"
        tree.mkdir()
        packed.mkdir()
        archive = run("git", "-C", str(repo), "archive", "--format=tar", commit).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tree, filter="data")
        text = (tree / "toolkit.yaml").read_text() if (tree / "toolkit.yaml").is_file() else die(f"{args.ref} has no toolkit.yaml")
        name, version = field(text, "name"), field(text, "version")
        if not NAME.match(name) or not VERSION.match(version):
            die(f"toolkit.yaml names {name!r} {version!r}, which cannot name a package")
        if args.expect_version and args.expect_version.removeprefix("v") != version:
            die(f"{args.ref} is {name} {version}, not {args.expect_version.removeprefix('v')}")
        # tb reads no project or user state for an export; HOME is still kept out of it.
        run(tb, "export", str(tree), "-o", str(packed), env={**os.environ, "HOME": tmp, "NO_COLOR": "1"})
        made = packed / f"{name}-{version}.tar.gz"
        if not made.is_file():
            die(f"`tb export` did not write {made.name}")
        extra: list[tuple[str, Path]] = []
        for keep in args.keep:
            root = (tree / keep).resolve()
            if tree.resolve() not in root.parents or not root.exists():
                die(f"--keep {keep}: not a tracked path of {args.ref}")
            for f in sorted([root] if root.is_file() else root.rglob("*")):
                if f.is_file() and not f.is_symlink():
                    extra.append((f.relative_to(tree.resolve()).as_posix(), f))
        out.mkdir(parents=True, exist_ok=True)
        target = out / made.name
        tar_sha = normalise(made, extra, target)

    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    print(f"{target}\n  {name} {version} at {commit}\n  sha256      {sha}\n  tar sha256  {tar_sha}\n  bytes       {target.stat().st_size}")
    if args.latest:
        shutil.copyfile(target, out / f"{name}.tar.gz")
        print(out / f"{name}.tar.gz")


if __name__ == "__main__":
    main()
