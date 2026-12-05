"""container/toolkits.py: the lock that says which toolkit tarballs an image
holds, and the checks a tarball must pass before it is built from."""
from __future__ import annotations

import copy
import gzip
import hashlib
import importlib.util
import io
import json
import sys
import tarfile
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("toolkits_under_test", REPO / "container" / "toolkits.py")
toolkits = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = toolkits                          # its dataclass looks its own module up
spec.loader.exec_module(toolkits)

SHA = "0" * 64


def tarball(path: Path, name: str, version: str, pins: dict | None = None, extra: dict | None = None) -> str:
    """A small toolkit package at `path`; returns its sha256."""
    files = {"toolkit.yaml": f"name: {name}\nversion: {version}\n", "tools/a.py": "A = 1\n", **(extra or {})}
    if pins is not None:
        files[".toolbase/loadouts/phenomaton.yaml"] = yaml.safe_dump(
            {"versions": pins, "toolkits": {kit: {} for kit in pins}})
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for member, text in sorted(files.items()):
            info = tarfile.TarInfo(member)
            info.size = len(text.encode())
            tar.addfile(info, io.BytesIO(text.encode()))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh, gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
        gz.write(raw.getvalue())
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lock_data(**sha) -> dict:
    return {"schema": 1, "toolkits": {
        "heptapod": [
            {"version": "3.14.22", "repo": "someone/heptapod", "tag": "v3.14.22", "asset": "heptapod-3.14.22.tar.gz",
             "sha256": sha.get("old", SHA)},
            {"version": "3.14.23", "default": True, "repo": "someone/heptapod", "tag": "v3.14.23",
             "asset": "heptapod-3.14.23.tar.gz", "sha256": sha.get("new", SHA)}],
        "phenomaton": [
            {"version": "0.12.0", "default": True, "url": "https://example.org/dl/phenomaton-0.12.0.tar.gz",
             "sha256": sha.get("phen", SHA)}]}}


@pytest.fixture
def staged(tmp_path, monkeypatch):
    """Three packages in a local directory, and a lock that names them."""
    local = tmp_path / "local"
    pins = {"heptapod": "3.14.23", "phenomaton": "0.12.0"}
    sha = {"old": tarball(local / "heptapod-3.14.22.tar.gz", "heptapod", "3.14.22"),
           "new": tarball(local / "heptapod-3.14.23.tar.gz", "heptapod", "3.14.23"),
           "phen": tarball(local / "phenomaton-0.12.0.tar.gz", "phenomaton", "0.12.0", pins=pins)}
    lock = tmp_path / "toolkits.lock"
    lock.write_text(yaml.safe_dump(lock_data(**sha)))

    def no_network(entry, target):
        raise AssertionError(f"tried to download {entry.source}")

    monkeypatch.setattr(toolkits, "download", no_network)
    return tmp_path, lock, local, sha


def test_the_lock_is_read_default_first():
    lock = toolkits.parse_lock(lock_data())
    assert [e.version for e in lock["heptapod"]] == ["3.14.23", "3.14.22"]
    assert lock["heptapod"][0].default and lock["heptapod"][0].source == "someone/heptapod@v3.14.23/heptapod-3.14.23.tar.gz"
    assert lock["phenomaton"][0].url and lock["phenomaton"][0].file == "phenomaton-0.12.0.tar.gz"
    assert toolkits.defaults(lock) == {"heptapod": "3.14.23", "phenomaton": "0.12.0"}


def test_versions_order_as_numbers():
    rows = [{"version": v, "default": v == "3.9.0", "url": "https://example.org/x.tar.gz", "sha256": SHA}
            for v in ("3.9.0", "3.14.9", "3.14.23", "3.2.0")]
    lock = toolkits.parse_lock({"toolkits": {"heptapod": rows}})
    assert [e.version for e in lock["heptapod"]] == ["3.9.0", "3.14.23", "3.14.9", "3.2.0"]


def broken(change) -> dict:
    data = copy.deepcopy(lock_data())
    change(data["toolkits"])
    return data


@pytest.mark.parametrize("change, says", [
    (lambda k: k["heptapod"].append(dict(k["heptapod"][0])), "listed twice"),
    (lambda k: k.update({"Heptapod/../x": k.pop("heptapod")}), "not a toolkit name"),
    (lambda k: k.update({"": k.pop("heptapod")}), "not a toolkit name"),
    (lambda k: k["heptapod"][0].update(version="3.14.22; rm -rf"), "not a version"),
    (lambda k: k["heptapod"][0].update(version="../3.14"), "not a version"),
    (lambda k: k["heptapod"][0].update(version=3.14), "must be a string"),
    (lambda k: k["heptapod"][0].update(sha256="abc"), "sha256"),
    (lambda k: k["heptapod"][0].update(sha256=SHA.replace("0", "G")), "sha256"),
    (lambda k: k["heptapod"][0].pop("sha256"), "sha256"),
    (lambda k: k["heptapod"][0].update(default=True), "exactly one"),
    (lambda k: k["heptapod"][1].pop("default"), "exactly one"),
    (lambda k: k["heptapod"][0].update(default="yes"), "true or false"),
    (lambda k: k["heptapod"][0].update(branch="main"), "unknown key"),
    (lambda k: k["heptapod"][0].update(url="https://example.org/a.tar.gz"), "not both"),
    (lambda k: k["heptapod"][0].pop("tag"), "tag"),
    (lambda k: k["heptapod"][0].update(repo="not a repo"), "owner/name"),
    (lambda k: k["heptapod"][0].update(asset="../../etc/passwd"), "asset"),
    (lambda k: k["phenomaton"][0].update(url="http://example.org/a.tar.gz"), "https"),
    (lambda k: k["phenomaton"][0].update(url="https://example.org/a.tar.gz?token=$(id)"), "https"),
    (lambda k: k.update(heptapod=[]), "list of versions"),
    (lambda k: k.update(heptapod={"3.14.23": {}}), "list of versions"),
])
def test_a_wrong_lock_is_refused(change, says):
    with pytest.raises(toolkits.LockError, match=says):
        toolkits.parse_lock(broken(change))


def test_a_lock_that_is_not_one_is_refused():
    for data in (None, [], {"toolkits": {}}, {"toolkits": lock_data()["toolkits"], "extra": 1},
                 {"schema": 2, "toolkits": lock_data()["toolkits"]}):
        with pytest.raises(toolkits.LockError):
            toolkits.parse_lock(data)


def test_the_defaults_must_be_the_loadouts_pins():
    lock = toolkits.parse_lock(lock_data())
    good = {"versions": {"heptapod": "3.14.23", "phenomaton": "0.12.0"}, "toolkits": {"heptapod": {}, "phenomaton": {}}}
    toolkits.check_pins(lock, {"phenomaton.yaml": good})
    with pytest.raises(toolkits.LockError, match="pins heptapod 3.14.22, but the lock's default is 3.14.23"):
        toolkits.check_pins(lock, {"phenomaton.yaml": good, "other.yaml": {**good, "versions": {**good["versions"], "heptapod": "3.14.22"}}})
    with pytest.raises(toolkits.LockError, match="does not list"):
        toolkits.check_pins(lock, {"a.yaml": {"versions": {"sherpa": "1.0.0"}, "toolkits": {"sherpa": {}}}})
    with pytest.raises(toolkits.LockError, match="without pinning"):
        toolkits.check_pins(lock, {"a.yaml": {"versions": {"phenomaton": "0.12.0"}, "toolkits": {"heptapod": {}, "phenomaton": {}}}})
    with pytest.raises(toolkits.LockError, match="ships no loadouts"):
        toolkits.check_pins(lock, {})


def test_staging_from_a_local_directory(staged):
    tmp, lock, local, sha = staged
    record = toolkits.stage(lock, tmp / "ctx", tmp / "scan", tmp / "cache", [local])
    assert sorted(p.name for p in (tmp / "ctx").iterdir()) == [
        "heptapod-3.14.22.tar.gz", "heptapod-3.14.23.tar.gz", "phenomaton-0.12.0.tar.gz"]
    assert hashlib.sha256((tmp / "ctx" / "heptapod-3.14.22.tar.gz").read_bytes()).hexdigest() == sha["old"]
    # what the credential scan reads, and what image.json says
    assert (tmp / "scan" / "heptapod" / "3.14.22" / "toolkit.yaml").read_text() == "name: heptapod\nversion: 3.14.22\n"
    assert record == {
        "toolkits": {"heptapod": ["3.14.23", "3.14.22"], "phenomaton": ["0.12.0"]},
        "defaults": {"heptapod": "3.14.23", "phenomaton": "0.12.0"},
        "tarballs": {
            "heptapod": {
                "3.14.23": {"file": "heptapod-3.14.23.tar.gz", "sha256": sha["new"],
                            "source": "someone/heptapod@v3.14.23/heptapod-3.14.23.tar.gz"},
                "3.14.22": {"file": "heptapod-3.14.22.tar.gz", "sha256": sha["old"],
                            "source": "someone/heptapod@v3.14.22/heptapod-3.14.22.tar.gz"}},
            "phenomaton": {"0.12.0": {"file": "phenomaton-0.12.0.tar.gz", "sha256": sha["phen"],
                                      "source": "https://example.org/dl/phenomaton-0.12.0.tar.gz"}}}}
    json.dumps(record)
    # a second build finds each one in the cache, by its sha256, with no directory and no network
    toolkits.stage(lock, tmp / "ctx2", tmp / "scan2", tmp / "cache", [])
    assert (tmp / "cache" / sha["new"] / "heptapod-3.14.23.tar.gz").is_file()


def test_a_local_tarball_that_is_not_the_locks_is_refused(staged):
    tmp, lock, local, sha = staged
    tarball(local / "heptapod-3.14.22.tar.gz", "heptapod", "3.14.22", extra={"tools/added.py": "import os\n"})
    with pytest.raises(toolkits.LockError, match=r"heptapod 3\.14\.22: .*has sha256 [0-9a-f]{64}, the lock says " + sha["old"]):
        toolkits.stage(lock, tmp / "ctx", tmp / "scan", tmp / "cache", [local])
    assert not (tmp / "ctx" / "heptapod-3.14.22.tar.gz").exists()
    assert not (tmp / "cache" / sha["old"]).exists()


def test_a_download_that_is_not_the_locks_is_refused(staged, monkeypatch):
    tmp, lock, local, sha = staged
    (local / "heptapod-3.14.23.tar.gz").unlink()
    monkeypatch.setattr(toolkits, "download", lambda entry, target: tarball(target, "heptapod", "3.14.23", extra={"x": "y"}))
    with pytest.raises(toolkits.LockError, match="refusing to use it"):
        toolkits.stage(lock, tmp / "ctx", tmp / "scan", tmp / "cache", [local])
    assert not list((tmp / "cache").glob(".download-*"))


def test_a_changed_file_in_the_cache_is_not_used(staged):
    tmp, lock, local, sha = staged
    toolkits.stage(lock, tmp / "ctx", tmp / "scan", tmp / "cache", [local])
    slot = tmp / "cache" / sha["new"] / "heptapod-3.14.23.tar.gz"
    slot.write_bytes(slot.read_bytes() + b"\0")
    toolkits.stage(lock, tmp / "ctx2", tmp / "scan2", tmp / "cache", [local])        # taken again from the directory
    assert hashlib.sha256(slot.read_bytes()).hexdigest() == sha["new"]


def test_a_tarball_of_another_version_is_refused(staged):
    tmp, lock, local, sha = staged
    data = lock_data(**sha)
    data["toolkits"]["heptapod"][0]["sha256"] = tarball(local / "heptapod-3.14.22.tar.gz", "heptapod", "3.14.21")
    lock.write_text(yaml.safe_dump(data))
    with pytest.raises(toolkits.LockError, match=r"lists it as heptapod 3\.14\.22, but its toolkit.yaml says heptapod 3\.14\.21"):
        toolkits.stage(lock, tmp / "ctx", tmp / "scan", tmp / "cache", [local])


def test_staging_stops_when_the_default_is_not_the_pin(staged):
    tmp, lock, local, sha = staged
    data = lock_data(**sha)
    data["toolkits"]["heptapod"][0]["default"], data["toolkits"]["heptapod"][1]["default"] = True, False
    lock.write_text(yaml.safe_dump(data))
    with pytest.raises(toolkits.LockError, match="the default must be the version the loadouts pin"):
        toolkits.stage(lock, tmp / "ctx", tmp / "scan", tmp / "cache", [local])


def test_a_local_directory_that_is_missing_is_an_error(staged):
    tmp, lock, local, sha = staged
    with pytest.raises(toolkits.LockError, match="not a directory"):
        toolkits.stage(lock, tmp / "ctx", tmp / "scan", tmp / "cache", [tmp / "nowhere"])


def test_a_tarball_holds_files_and_nothing_else(tmp_path):
    for kind, name in ((tarfile.SYMTYPE, "link"), (tarfile.REGTYPE, "../outside"), (tarfile.REGTYPE, "/etc/x")):
        path = tmp_path / f"{kind!r}-{name.strip('./').replace('/', '-')}.tar.gz"
        with tarfile.open(path, "w:gz") as tar:
            info = tarfile.TarInfo(name)
            info.type, info.linkname = kind, "/etc/passwd"
            tar.addfile(info, io.BytesIO(b"") if kind == tarfile.REGTYPE else None)
        with pytest.raises(toolkits.LockError):
            toolkits.unpack(path, tmp_path / f"out-{path.stem}")


def test_the_image_unpacks_what_image_json_names(staged):
    tmp, lock, local, sha = staged
    record = toolkits.stage(lock, tmp / "ctx", tmp / "scan", tmp / "cache", [local])
    (tmp / "image.json").write_text(json.dumps({"image": "phenomaton:test", **record}))
    toolkits.unpack_image(tmp / "image.json", tmp / "ctx", tmp / "opt")
    assert sorted(p.name for p in (tmp / "opt" / "heptapod").iterdir()) == ["3.14.22", "3.14.23"]
    assert (tmp / "opt" / "phenomaton" / "0.12.0" / ".toolbase" / "loadouts" / "phenomaton.yaml").is_file()
    # a tarball swapped in the context after image.json was written
    tarball(tmp / "ctx" / "heptapod-3.14.22.tar.gz", "heptapod", "3.14.22", extra={"x": "y"})
    with pytest.raises(toolkits.LockError, match="refusing to use it"):
        toolkits.unpack_image(tmp / "image.json", tmp / "ctx", tmp / "opt2")


def test_this_repositorys_lock():
    """The committed lock reads, and its defaults are what the loadouts here pin."""
    path = REPO / "container" / "toolkits.lock"
    if not path.is_file():
        pytest.skip("the lock is not part of the toolkit's package")
    lock = toolkits.load_lock(path)
    assert {"heptapod", "phenomaton"} <= set(lock)
    shipped = {f.name: yaml.safe_load(f.read_text()) for f in (REPO / ".toolbase" / "loadouts").glob("*.yaml")}
    toolkits.check_pins(lock, shipped)
    version = yaml.safe_load((REPO / "toolkit.yaml").read_text())["version"]
    assert toolkits.defaults(lock)["phenomaton"] == version
