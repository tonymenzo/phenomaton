#!/usr/bin/env python3
"""The toolkits an image holds: container/toolkits.lock, read, fetched,
verified and unpacked.

    toolkits.py check   --lock FILE
    toolkits.py stage   --lock FILE --dest DIR --scan DIR [--cache DIR] [--tarballs DIR[:DIR...]]
    toolkits.py unpack  --image image.json --from DIR --to DIR

`check` reads the lock and says what is wrong with it. `stage` is build.sh's
step: every tarball the lock names is found (the cache, a local directory, or
its release), its sha256 compared with the lock's, and the file placed in the
build context; each is also unpacked under --scan so the build's credential
scan reads what the tarballs hold; the record for image.json goes to standard
output. `unpack` runs in the image build: each tarball is checked against
image.json once more and unpacked to <to>/<toolkit>/<version>.

The lock is the only statement of what goes in: a tarball whose bytes are not
the ones it names is refused wherever it came from, a local directory included.

Only `check` and `stage` need PyYAML; `unpack` runs on the image's own Python.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
VERSION = re.compile(r"^[0-9]+(\.[0-9]+){1,3}([.-]?[a-z0-9]+)*\Z")
SHA256 = re.compile(r"^[0-9a-f]{64}\Z")
REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}\Z")
TAG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
ASSET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.tar\.gz\Z")
URL = re.compile(r"^https://[A-Za-z0-9.-]+(:[0-9]+)?/[A-Za-z0-9._~%/+=@-]*\Z")
ENTRY_KEYS = {"version", "default", "sha256", "repo", "tag", "asset", "url"}
MAX_TARBALL_BYTES = 2 * 1024**3
MAX_UNPACKED_BYTES = 8 * 1024**3


class LockError(ValueError):
    """The lock, or a tarball measured against it, is not acceptable."""


@dataclass(frozen=True)
class Entry:
    name: str
    version: str
    sha256: str
    default: bool
    repo: str | None = None
    tag: str | None = None
    asset: str | None = None
    url: str | None = None

    @property
    def file(self) -> str:
        """The tarball's name in the cache, the build context and a local directory."""
        return f"{self.name}-{self.version}.tar.gz"

    @property
    def source(self) -> str:
        return self.url or f"{self.repo}@{self.tag}/{self.asset}"


def version_key(version: str) -> tuple:
    """Order versions as numbers where they are numbers: 3.14.9 before 3.14.23."""
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"[.-]", version))


def parse_lock(data: object, where: str = "toolkits.lock") -> dict[str, list[Entry]]:
    """The lock as entries per toolkit, the default first and the rest newest
    first. Anything unexpected is an error: the lock decides what an image
    serves, so a typo must not pass as an intention."""
    if not isinstance(data, dict) or set(data) - {"schema", "toolkits"}:
        raise LockError(f"{where}: expected `schema:` and `toolkits:` and nothing else")
    if data.get("schema", 1) != 1:
        raise LockError(f"{where}: schema {data.get('schema')!r} is not one this build reads (1)")
    kits = data.get("toolkits")
    if not isinstance(kits, dict) or not kits:
        raise LockError(f"{where}: `toolkits:` must map each toolkit to a list of versions")
    out: dict[str, list[Entry]] = {}
    for name, rows in kits.items():
        if not isinstance(name, str) or not NAME.match(name):
            raise LockError(f"{where}: {name!r} is not a toolkit name")
        if not isinstance(rows, list) or not rows:
            raise LockError(f"{where}: {name}: expected a list of versions")
        entries: list[Entry] = []
        for i, row in enumerate(rows):
            at = f"{where}: {name}[{i}]"
            if not isinstance(row, dict):
                raise LockError(f"{at}: expected a mapping")
            extra = sorted(set(row) - ENTRY_KEYS)
            if extra:
                raise LockError(f"{at}: unknown key {extra[0]!r}")
            version = row.get("version")
            if not isinstance(version, str):
                raise LockError(f"{at}: version {version!r} must be a string (quote it: YAML reads 1.10 as the number 1.1)")
            if not VERSION.match(version):
                raise LockError(f"{at}: {version!r} is not a version")
            at = f"{where}: {name} {version}"
            if any(e.version == version for e in entries):
                raise LockError(f"{at}: listed twice")
            sha = row.get("sha256")
            if not isinstance(sha, str) or not SHA256.match(sha):
                raise LockError(f"{at}: sha256 must be 64 lowercase hex digits")
            default = row.get("default", False)
            if not isinstance(default, bool):
                raise LockError(f"{at}: default must be true or false")
            release = [row.get(k) for k in ("repo", "tag", "asset")]
            url = row.get("url")
            if url is not None and any(v is not None for v in release):
                raise LockError(f"{at}: give a `url`, or a `repo`, `tag` and `asset`, not both")
            if url is not None:
                if not isinstance(url, str) or not URL.match(url):
                    raise LockError(f"{at}: url must be a plain https address")
                entries.append(Entry(name, version, sha, default, url=url))
                continue
            repo, tag, asset = release
            if not (isinstance(repo, str) and REPO.match(repo)):
                raise LockError(f"{at}: repo must be owner/name on GitHub (or give a `url`)")
            if not (isinstance(tag, str) and TAG.match(tag)):
                raise LockError(f"{at}: tag {tag!r} is not a release tag")
            if not (isinstance(asset, str) and ASSET.match(asset)):
                raise LockError(f"{at}: asset must be the name of a .tar.gz file")
            entries.append(Entry(name, version, sha, default, repo=repo, tag=tag, asset=asset))
        defaults = [e.version for e in entries if e.default]
        if len(defaults) != 1:
            raise LockError(f"{where}: {name}: exactly one version must say `default: true` (found {len(defaults)})")
        entries.sort(key=lambda e: version_key(e.version), reverse=True)
        entries.sort(key=lambda e: not e.default)
        out[name] = entries
    return out


def load_lock(path: Path) -> dict[str, list[Entry]]:
    import yaml

    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise LockError(f"{path.name}: cannot be read: {str(exc).splitlines()[0]}") from exc
    return parse_lock(data, path.name)


def defaults(lock: dict[str, list[Entry]]) -> dict[str, str]:
    return {name: entries[0].version for name, entries in lock.items()}


def check_pins(lock: dict[str, list[Entry]], loadouts: dict[str, dict]) -> None:
    """The shipped loadouts (file name to parsed YAML) must pin exactly the
    lock's defaults: a session that names no version runs under them, so the
    default is whatever they say and the two must not disagree."""
    want = defaults(lock)
    if not loadouts:
        raise LockError("the default phenomaton ships no loadouts to compare the lock's defaults with")
    for fname, data in sorted(loadouts.items()):
        pins = (data or {}).get("versions") or {}
        if not isinstance(pins, dict):
            raise LockError(f"{fname}: `versions:` must be a mapping")
        for kit in ((data or {}).get("toolkits") or {}):
            if kit not in pins:
                raise LockError(f"{fname}: names {kit} without pinning its version")
        for kit, pin in pins.items():
            if kit not in want:
                raise LockError(f"{fname}: pins {kit} {pin}, which the lock does not list")
            if str(pin) != want[kit]:
                raise LockError(f"{fname}: pins {kit} {pin}, but the lock's default is {want[kit]}; "
                                "the default must be the version the loadouts pin")


# ── tarballs ────────────────────────────────────────────────────────────────

def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify(path: Path, entry: Entry, origin: str) -> None:
    got = sha256_of(path)
    if got != entry.sha256:
        raise LockError(f"{entry.name} {entry.version}: {origin} has sha256 {got}, the lock says {entry.sha256}; "
                        "refusing to use it")


def members(tar: tarfile.TarFile, what: str):
    """The regular files of a toolkit tarball. A package holds files (and the
    directories that hold them) and nothing else: no link, device or path that
    leaves the root."""
    total = 0
    for m in tar:
        parts = m.name.split("/")
        if m.name.startswith("/") or ".." in parts or "\\" in m.name or "\x00" in m.name:
            raise LockError(f"{what}: member {m.name!r} would leave the directory it is unpacked in")
        if m.isdir():
            continue
        if not m.isfile():
            raise LockError(f"{what}: member {m.name!r} is not a regular file")
        total += m.size
        if total > MAX_UNPACKED_BYTES:
            raise LockError(f"{what}: unpacks to more than {MAX_UNPACKED_BYTES >> 30} GiB")
        yield m


def read_member(path: Path, name: str) -> bytes | None:
    with tarfile.open(path, "r:gz") as tar:
        for m in members(tar, path.name):
            if m.name in (name, f"./{name}"):
                return tar.extractfile(m).read()
    return None


def identity(path: Path) -> tuple[str, str]:
    """The name and version a tarball's own toolkit.yaml states."""
    text = read_member(path, "toolkit.yaml")
    if text is None:
        raise LockError(f"{path.name}: no toolkit.yaml at its root; not a `tb export` package")
    found = {}
    for key in ("name", "version"):
        m = re.search(rf"^{key}:\s*['\"]?([^'\"\s#]+)", text.decode("utf-8", "replace"), re.M)
        found[key] = m.group(1) if m else ""
    return found["name"], found["version"]


def check_identity(path: Path, entry: Entry) -> None:
    name, version = identity(path)
    if (name, version) != (entry.name, entry.version):
        raise LockError(f"{entry.file}: the lock lists it as {entry.name} {entry.version}, "
                        f"but its toolkit.yaml says {name or '?'} {version or '?'}")


def unpack(path: Path, dest: Path) -> None:
    """Unpack a toolkit tarball into `dest`, which must not exist. Files only,
    modes 0644 or 0755, nothing outside `dest`."""
    dest.mkdir(parents=True)
    root = dest.resolve()
    with tarfile.open(path, "r:gz") as tar:
        for m in members(tar, path.name):
            target = (root / m.name).resolve()
            if root not in target.parents:
                raise LockError(f"{path.name}: member {m.name!r} would leave the directory it is unpacked in")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(m) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            target.chmod(0o755 if m.mode & 0o100 else 0o644)


def loadouts_in(path: Path) -> dict[str, dict]:
    """The loadouts a phenomaton tarball ships, parsed."""
    import yaml

    out: dict[str, dict] = {}
    with tarfile.open(path, "r:gz") as tar:
        for m in members(tar, path.name):
            name = m.name.removeprefix("./")
            if name.startswith(".toolbase/loadouts/") and name.endswith(".yaml") and name.count("/") == 2:
                out[name.rsplit("/", 1)[1]] = yaml.safe_load(tar.extractfile(m).read()) or {}
    return out


def download(entry: Entry, target: Path) -> None:
    """Fetch an entry's tarball to `target`. A release asset is fetched with
    `gh`, which reads private repositories with your login or GH_TOKEN; a url
    is fetched over https, and must stay on https through any redirect."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if entry.url:
        with urllib.request.urlopen(urllib.request.Request(entry.url, headers={"User-Agent": "toolkits-lock"}), timeout=120) as resp:
            if not resp.geturl().startswith("https://"):
                raise LockError(f"{entry.name} {entry.version}: {entry.url} redirected away from https")
            size = 0
            with open(target, "wb") as out:
                for block in iter(lambda: resp.read(1 << 20), b""):
                    size += len(block)
                    if size > MAX_TARBALL_BYTES:
                        raise LockError(f"{entry.name} {entry.version}: larger than {MAX_TARBALL_BYTES >> 30} GiB")
                    out.write(block)
        return
    if not shutil.which("gh"):
        raise LockError(f"{entry.name} {entry.version}: fetching {entry.source} needs the GitHub CLI (`gh`), "
                        f"or put {entry.file} in a directory and name it in TOOLKIT_TARBALLS")
    proc = subprocess.run(["gh", "release", "download", entry.tag, "--repo", entry.repo, "--pattern", entry.asset,
                           "--output", str(target), "--clobber"], capture_output=True, text=True)
    if proc.returncode or not target.is_file():
        said = (proc.stderr or proc.stdout).strip().splitlines()
        raise LockError(f"{entry.name} {entry.version}: could not download {entry.source}: "
                        f"{said[-1] if said else 'gh said nothing'}"
                        f" (is the asset attached, and can `gh` read {entry.repo}? "
                        f"Or put {entry.file} in a directory and name it in TOOLKIT_TARBALLS)")


def obtain(entry: Entry, cache: Path, local: list[Path]) -> tuple[Path, str]:
    """The verified tarball for an entry, in the cache, and where it came
    from. The cache is keyed by sha256, so a file in it is the lock's by
    construction, and is checked again all the same. A file in a local
    directory is used before any download, and refused if it is not the
    lock's: it is never passed over silently for the released one."""
    slot = cache / entry.sha256 / entry.file
    if slot.is_file() and sha256_of(slot) == entry.sha256:
        return slot, "cache"
    for directory in local:
        for candidate in (directory / entry.file, *( [directory / entry.asset] if entry.asset else [] )):
            if candidate.is_file():
                verify(candidate, entry, str(candidate))
                slot.parent.mkdir(parents=True, exist_ok=True)
                tmp = slot.with_name(f".{slot.name}.{os.getpid()}")
                shutil.copyfile(candidate, tmp)
                os.replace(tmp, slot)
                return slot, str(candidate)
    tmp = cache / f".download-{os.getpid()}-{entry.file}"
    try:
        download(entry, tmp)
        verify(tmp, entry, entry.source)
        slot.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, slot)
    finally:
        tmp.unlink(missing_ok=True)
    return slot, entry.source


def image_record(lock: dict[str, list[Entry]]) -> dict:
    """What image.json says of the toolkits: every version held (the default
    first), which is the default, and each tarball's sha256 and source."""
    return {
        "toolkits": {name: [e.version for e in entries] for name, entries in lock.items()},
        "defaults": defaults(lock),
        "tarballs": {name: {e.version: {"file": e.file, "sha256": e.sha256, "source": e.source} for e in entries}
                     for name, entries in lock.items()},
    }


def stage(lock_path: Path, dest: Path, scan: Path, cache: Path, local: list[Path]) -> dict:
    lock = load_lock(lock_path)
    if "phenomaton" not in lock:
        raise LockError(f"{lock_path.name}: lists no phenomaton, whose loadouts and presets the image runs on")
    for directory in local:
        if not directory.is_dir():
            raise LockError(f"TOOLKIT_TARBALLS: {directory} is not a directory")
    dest.mkdir(parents=True, exist_ok=True)
    for name, entries in lock.items():
        for entry in entries:
            path, origin = obtain(entry, cache, local)
            check_identity(path, entry)
            if entry.default and name == "phenomaton":
                check_pins(lock, loadouts_in(path))
            shutil.copyfile(path, dest / entry.file)
            unpack(path, scan / name / entry.version)
            print(f"  {name} {entry.version}{' (default)' if entry.default else ''}  {entry.sha256[:16]}  from {origin}", file=sys.stderr)
    return image_record(lock)


def unpack_image(image_json: Path, source: Path, to: Path) -> None:
    record = json.loads(image_json.read_text())
    for name, versions in record["tarballs"].items():
        for version, tarball in versions.items():
            if not NAME.match(name) or not VERSION.match(version):
                raise LockError(f"image.json: {name!r} {version!r} is not a toolkit and a version")
            path = source / tarball["file"]
            entry = Entry(name, version, tarball["sha256"], False)
            verify(path, entry, path.name)
            check_identity(path, entry)
            unpack(path, to / name / version)
            print(f"unpacked {name} {version}")


def main() -> None:
    p = argparse.ArgumentParser(prog="toolkits.py")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check")
    c.add_argument("--lock", required=True, type=Path)
    s = sub.add_parser("stage")
    s.add_argument("--lock", required=True, type=Path)
    s.add_argument("--dest", required=True, type=Path)
    s.add_argument("--scan", required=True, type=Path)
    s.add_argument("--cache", type=Path, default=None)
    s.add_argument("--tarballs", default=os.environ.get("TOOLKIT_TARBALLS", ""))
    u = sub.add_parser("unpack")
    u.add_argument("--image", required=True, type=Path)
    u.add_argument("--from", dest="source", required=True, type=Path)
    u.add_argument("--to", required=True, type=Path)
    args = p.parse_args()
    try:
        if args.command == "check":
            lock = load_lock(args.lock)
            for name, entries in lock.items():
                print(f"{name}: " + ", ".join(e.version + (" (default)" if e.default else "") for e in entries))
        elif args.command == "stage":
            cache = args.cache or Path(os.environ.get("TOOLKIT_CACHE") or Path(
                os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "phenomaton" / "toolkits")
            local = [Path(d).expanduser().resolve() for d in args.tarballs.split(os.pathsep) if d]
            print(json.dumps(stage(args.lock, args.dest, args.scan, cache.expanduser(), local)))
        else:
            unpack_image(args.image, args.source, args.to)
    except (LockError, tarfile.TarError, OSError) as exc:
        sys.exit(f"toolkits.py: {exc}")


if __name__ == "__main__":
    main()
