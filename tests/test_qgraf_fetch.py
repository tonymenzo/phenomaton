"""QGRAF is fetched and built on the user's machine, never shipped (container/session.py): the
download is checked against a pinned sha256, built with the image's compiler, kept in the state
directory, and a failure is not tried again at every start."""
import hashlib
import http.server
import importlib.util
import io
import os
import tarfile
import threading
from pathlib import Path

import pytest

pytest.importorskip("yaml")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    spec = importlib.util.spec_from_file_location("phenomaton_session_q", ROOT / "container" / "session.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "NATIVE", False)
    monkeypatch.setattr(module, "image_programs", lambda: {"martin_path": "/opt/martin"})
    monkeypatch.setattr(module, "own_programs", lambda: {})
    monkeypatch.delenv("PHENOMATON_QGRAF", raising=False)
    return module


def _archive(version, body=b"! a line of the header\n! not to be redistributed without explicit permission\n      program q\n      end\n"):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in ((f"qgraf-{version}.f08", body), ("qgraf.dat", b"x\n")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


@pytest.fixture()
def served(tmp_path):
    """A loopback server for one file, and what was asked of it."""
    box = {"data": b"", "asked": []}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            box["asked"].append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Length", str(len(box["data"])))
            self.end_headers()
            self.wfile.write(box["data"])

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    box["url"] = f"http://127.0.0.1:{server.server_port}/links/qgraf-{{version}}.tgz"
    yield box
    server.shutdown()


def _compiler(tmp_path, ok=True):
    """A stand-in for gfortran: writes the program named after -o, or fails."""
    exe = tmp_path / "gfortran"
    exe.write_text("#!/bin/sh\n" + ('printf "#!/bin/sh\\necho qgraf\\n" > "$3"; chmod +x "$3"\n' if ok else 'echo "Error: bad source" >&2; exit 1\n'))
    exe.chmod(0o755)
    return str(exe)


def test_it_is_fetched_checked_built_and_kept(session, served, tmp_path, monkeypatch):
    served["data"] = _archive(session.QGRAF_VERSION)
    monkeypatch.setattr(session, "QGRAF_SHA256", hashlib.sha256(served["data"]).hexdigest())
    said = []
    exe = session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path), say=said.append)
    assert exe == session.qgraf_dir() / "qgraf" and os.access(exe, os.X_OK)
    assert served["asked"][0][0] == f"/links/qgraf-{session.QGRAF_VERSION}.tgz" and served["asked"][0][1].startswith("Basic ")
    assert "not to be redistributed" in (exe.parent / "LICENSE").read_text()       # its terms are kept beside it
    assert sorted(p.name for p in exe.parent.iterdir()) == ["LICENSE", "qgraf", f"qgraf-{session.QGRAF_VERSION}.f08"]
    assert "academic use only" in said[0] and len(said[0]) - len("phenomaton: ") <= 90     # the app shows 90 characters
    # there already: nothing is asked for again
    assert session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path), say=said.append) == exe
    assert len(served["asked"]) == 1


def test_another_file_than_the_one_checked_is_refused_and_not_tried_again_at_once(session, served, tmp_path):
    served["data"] = _archive(session.QGRAF_VERSION, body=b"      program other\n      end\n")
    said = []
    assert session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path), say=said.append) is None
    assert "not the release this version was checked with" in said[-1] and not session.qgraf_dir().exists()
    assert session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path), say=said.append) is None
    assert len(served["asked"]) == 1                                               # the second start asked nothing
    assert not [p for p in session.qgraf_dir().parent.iterdir() if p.is_dir()]     # and nothing half-made is left


def test_a_source_that_does_not_compile_leaves_nothing_behind(session, served, tmp_path, monkeypatch):
    served["data"] = _archive(session.QGRAF_VERSION)
    monkeypatch.setattr(session, "QGRAF_SHA256", hashlib.sha256(served["data"]).hexdigest())
    said = []
    assert session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path, ok=False), say=said.append) is None
    assert "did not compile: Error: bad source" in said[-1] and session.qgraf_built() is None


def test_it_is_not_fetched_when_turned_off_or_not_needed(session, served, tmp_path, monkeypatch):
    served["data"] = _archive(session.QGRAF_VERSION)
    for off in ("off", "OFF", "0", "no"):
        monkeypatch.setenv("PHENOMATON_QGRAF", off)
        assert session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path)) is None
    monkeypatch.delenv("PHENOMATON_QGRAF")
    monkeypatch.setattr(session, "own_programs", lambda: {"qgraf_path": "/mine/qgraf"})      # the user's own copy
    assert session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path)) is None
    monkeypatch.setattr(session, "own_programs", lambda: {})
    monkeypatch.setattr(session, "image_programs", lambda: {})                               # no MaRTIn to use it
    assert session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path)) is None
    monkeypatch.setattr(session, "NATIVE", True)
    assert session.fetch_qgraf(url=served["url"], compiler=_compiler(tmp_path)) is None
    assert served["asked"] == []


def test_a_path_of_another_machine_gives_way_to_the_one_built_here(session, tmp_path, monkeypatch):
    """A project used earlier on the machine itself holds that machine's QGRAF, which is not in the
    container: it is set aside for the one built here, and one that does exist here is kept."""
    import json
    import yaml
    work = tmp_path / "work"
    config = work / ".toolbase" / "config" / "heptapod.yaml"
    config.parent.mkdir(parents=True)
    monkeypatch.setattr(session, "WORK", work)
    monkeypatch.setattr(session, "BRIDGE", False)
    monkeypatch.setattr(session, "bridge_paths", lambda: {})
    ours = session.qgraf_dir() / "qgraf"
    ours.parent.mkdir(parents=True)
    ours.write_text("#!/bin/sh\n")
    ours.chmod(0o755)
    config.write_text(yaml.safe_dump({"qgraf_path": "/Users/someone/qgraf-3.4.2/qgraf", "background_store": "/Users/someone/store"}))
    session.bridge_config()
    assert yaml.safe_load(config.read_text()) == {"qgraf_path": str(ours), "background_store": "/Users/someone/store"}
    assert json.loads((config.parent / ".phenomaton-host-paths.json").read_text()) == {"qgraf_path": "/Users/someone/qgraf-3.4.2/qgraf"}
    mine = tmp_path / "qgraf"
    mine.write_text("")
    config.write_text(yaml.safe_dump({"qgraf_path": str(mine)}))
    session.bridge_config()
    assert yaml.safe_load(config.read_text()) == {"qgraf_path": str(mine)}
    # not built here: the other machine's path is left as it was
    ours.unlink()
    config.write_text(yaml.safe_dump({"qgraf_path": "/Users/someone/qgraf-3.4.2/qgraf"}))
    session.bridge_config()
    assert yaml.safe_load(config.read_text()) == {"qgraf_path": "/Users/someone/qgraf-3.4.2/qgraf"}
