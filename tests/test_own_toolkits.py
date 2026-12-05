"""container/session.py: a toolkit of the user's own (added, recorded,
checked against what is installed, held for loadouts, listed for the tool
picker) and a program of the user's own (named by the launcher, configured
for HEPTAPOD, reported by the doctor)."""
from __future__ import annotations

import re

import argparse
import importlib.util
import io
import json
import shutil
import tarfile
from pathlib import Path

import pytest
import yaml

# This repository's version, as the shipped loadouts pin it: read, not written here, so a release does not break these tests.
PHEN = re.search(r"^version:\s*(\S+)", (Path(__file__).resolve().parent.parent / "toolkit.yaml").read_text(), re.M).group(1)


REPO = Path(__file__).resolve().parents[1]
SESSION = REPO / "container" / "session.py"
HAVE_TOOLBASE = importlib.util.find_spec("toolbase") is not None


def load(monkeypatch, tmp_path: Path, programs: str = ""):
    """The session script in an image holding heptapod and phenomaton, with a
    home (the state directory) and a project of its own, and a stand-in for
    `tb install`, which copies the toolkit into toolbase's cache as it does."""
    root, work, home = tmp_path / "image", tmp_path / "work", tmp_path / "home"
    kit = root / "toolkits" / "phenomaton" / PHEN
    (kit / ".toolbase").mkdir(parents=True)
    shutil.copytree(REPO / ".toolbase" / "loadouts", kit / ".toolbase" / "loadouts")
    shutil.copytree(REPO / "hylo", kit / "hylo")
    shutil.copytree(REPO / "container" / "engines", root / "engines")
    pins = yaml.safe_load((REPO / ".toolbase" / "loadouts" / "phenomaton.yaml").read_text())["versions"]
    (root / "image.json").write_text(json.dumps({"image": "phenomaton:test", "toolkits": {k: [v] for k, v in pins.items()}, "defaults": pins}))
    shutil.copytree(REPO / ".toolbase" / "loadouts", work / ".toolbase" / "loadouts")
    home.mkdir()
    monkeypatch.delenv("PHENOMATON_NATIVE", raising=False)
    monkeypatch.delenv("PHENOMATON_WOLFRAM", raising=False)
    monkeypatch.delenv("PHENOMATON_ADDED", raising=False)
    monkeypatch.setenv("PHENOMATON_ROOT", str(root))
    monkeypatch.setenv("PHENOMATON_WORK", str(work))
    monkeypatch.setenv("PHENOMATON_PROGRAMS", programs)
    monkeypatch.setattr(Path, "home", lambda: home)
    spec = importlib.util.spec_from_file_location("session_own_under_test", SESSION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.commands = []

    def run(cmd, **kw):
        module.commands.append(cmd)
        if cmd[:2] == ["tb", "install"]:
            meta = yaml.safe_load((Path(cmd[2]) / "toolkit.yaml").read_text())
            slot = home / ".toolbase" / "cache" / meta["name"] / meta["version"]
            shutil.copytree(cmd[2], slot)
            for note in (".tb_meta.json", ".install_meta.yaml"):   # what toolbase adds is not the toolkit's
                (slot / note).write_text("{}")
            if "--container" not in cmd:
                (slot / ".venv").mkdir()
        return argparse.Namespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module.subprocess, "run", run)
    if not HAVE_TOOLBASE:
        monkeypatch.setattr(module, "check_loadout_shape", None, raising=False)
    return module


def package(path: Path, name="mykit", version="0.1.0", requirements="", extra=None) -> Path:
    files = {"toolkit.yaml": yaml.safe_dump({"name": name, "version": version, "tools": [{"module": "tools.basic", "name": "AddTool"}]}),
             "tools/basic.py": "ANSWER = 42\n", **(extra or {})}
    if requirements:
        files["requirements.txt"] = requirements
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:gz") as tar:
        for member, text in sorted(files.items()):
            info = tarfile.TarInfo(member)
            info.size = len(text.encode())
            tar.addfile(info, io.BytesIO(text.encode()))
    return path


def add(session, monkeypatch, source: Path, name: str = ""):
    monkeypatch.setenv("PHENOMATON_IMPORT", str(source))
    session.cmd_toolkit(argparse.Namespace(action="add", name="", source_name=name or source.name))


def test_adding_a_toolkit_records_it_and_makes_it_held(monkeypatch, tmp_path, capsys):
    session = load(monkeypatch, tmp_path)
    assert session.added_toolkits() == {} and "mykit" not in session.held_toolkits()
    add(session, monkeypatch, package(tmp_path / "src" / "mykit-0.1.0.tar.gz"))
    assert session.commands[-1][:2] == ["tb", "install"] and session.commands[-1][-2:] == ["--no-input", "--container"]
    assert session.ADDED_FILE == tmp_path / "home" / ".phenomaton" / "toolkits.json"       # the state directory, not the project
    (entry,) = json.loads(session.ADDED_FILE.read_text())
    assert (entry["name"], entry["version"], entry["file"], entry["environment"]) == ("mykit", "0.1.0", "mykit-0.1.0.tar.gz", "the image's Python")
    assert len(entry["sha256"]) == 64 and len(entry["tree"]) == 64 and len(entry["added"]) == 10
    assert session.held_toolkits()["mykit"] == ["0.1.0"]
    # toolbase's later notes in the install (it writes .last_used when a toolkit is served) change nothing;
    # a dotted file the toolkit did not come with is not counted, and one it came with is
    slot = tmp_path / "home" / ".toolbase" / "cache" / "mykit" / "0.1.0"
    (slot / ".last_used").write_text("now")
    (slot / ".disk_size").write_text("1")
    session._added = None
    assert session.held_toolkits()["mykit"] == ["0.1.0"]
    assert "mykit" not in session.image_info()["toolkits"]                                  # a class apart from the image's
    assert ("mykit", True, "yours · 0.1.0") in session.toolkit_rows()
    assert "added mykit 0.1.0" in capsys.readouterr().out
    session.cmd_toolkit(argparse.Namespace(action="list", name="", source_name=""))
    out = capsys.readouterr().out
    assert "image  heptapod" in out and "yours  mykit" in out and "from mykit-0.1.0.tar.gz" in out and "NOT USABLE" not in out


def test_a_toolkit_with_requirements_gets_an_environment_of_its_own(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path)
    add(session, monkeypatch, package(tmp_path / "src" / "withreq-0.2.0.tar.gz", name="withreq", version="0.2.0", requirements="# one\nwrapt\n"))
    assert "--container" not in session.commands[-1]
    assert session.added_toolkits()["withreq"]["0.2.0"]["environment"] == "its own environment"
    assert session.added_toolkits()["withreq"]["0.2.0"]["problem"] == ""                   # the environment is not part of its checksum
    add(session, monkeypatch, package(tmp_path / "src" / "dotty-0.1.0.tar.gz", name="dotty", extra={".settings": "a: 1\n"}))
    assert session.added_toolkits()["dotty"]["0.1.0"]["dotted"] == [".settings"]
    (tmp_path / "home" / ".toolbase" / "cache" / "dotty" / "0.1.0" / ".settings").write_text("a: 2\n")
    session._added = None
    assert "changed" in session.added_toolkits()["dotty"]["0.1.0"]["problem"]
    # only comments in the requirements file: nothing to install
    add(session, monkeypatch, package(tmp_path / "src" / "plain-0.1.0.tar.gz", name="plain", requirements="# nothing\n\norchestral-ai>=1.0.0\nmcp\n"))
    assert "--container" in session.commands[-1]


def test_a_directory_is_added_as_a_tarball_is(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path)
    src = tmp_path / "src" / "dirkit"
    (src / "tools").mkdir(parents=True)
    (src / "toolkit.yaml").write_text("name: dirkit\nversion: '1.0.0'\n")
    (src / "tools" / "a.py").write_text("A = 1\n")
    add(session, monkeypatch, src)
    assert session.held_toolkits()["dirkit"] == ["1.0.0"]


@pytest.mark.parametrize("kwargs, says", [
    ({"name": "heptapod"}, "one of phenomaton's own toolkits"),
    ({"name": "phenomaton"}, "one of phenomaton's own toolkits"),
    ({"name": "My Kit"}, "a toolkit's name is"),
    ({"name": "../x"}, "a toolkit's name is"),
    ({"version": "1.0; rm"}, "gives the version"),
    ({"version": "../1"}, "gives the version"),
])
def test_a_toolkit_that_cannot_be_added(monkeypatch, tmp_path, kwargs, says):
    session = load(monkeypatch, tmp_path)
    with pytest.raises(SystemExit, match=says):
        add(session, monkeypatch, package(tmp_path / "src" / "bad.tar.gz", **kwargs))
    assert session.commands == [] and not session.ADDED_FILE.exists()


def test_a_tarball_that_is_not_a_toolkit(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path)
    for name, build in (("link", lambda tar: tar.addfile(_link("tools/x", "/etc/passwd"))),
                        ("escape", lambda tar: tar.addfile(_file("../outside"), io.BytesIO(b""))),
                        ("empty", lambda tar: None)):
        path = tmp_path / "src" / f"{name}.tar.gz"
        path.parent.mkdir(exist_ok=True)
        with tarfile.open(path, "w:gz") as tar:
            build(tar)
        with pytest.raises(SystemExit):
            add(session, monkeypatch, path)
    (tmp_path / "src" / "text.tar.gz").write_text("not a tarball")
    with pytest.raises(SystemExit, match="not a toolkit tarball"):
        add(session, monkeypatch, tmp_path / "src" / "text.tar.gz")
    monkeypatch.setenv("PHENOMATON_IMPORT", str(tmp_path / "nowhere"))
    with pytest.raises(SystemExit, match="nothing to add"):
        session.cmd_toolkit(argparse.Namespace(action="add", name="", source_name=""))
    assert session.commands == [] and not session.ADDED_FILE.exists()


def _file(name):
    info = tarfile.TarInfo(name)
    info.size = 0
    return info


def _link(name, target):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = tarfile.SYMTYPE, target
    return info


def test_the_record_is_not_taken_at_its_word(monkeypatch, tmp_path, capsys):
    """In a container the agents can write the state directory: an entry
    counts only while that version is installed with the files that were added."""
    session = load(monkeypatch, tmp_path)
    add(session, monkeypatch, package(tmp_path / "src" / "mykit-0.1.0.tar.gz"))
    slot = tmp_path / "home" / ".toolbase" / "cache" / "mykit" / "0.1.0"
    good = json.loads(session.ADDED_FILE.read_text())

    def reread(entries):
        session.ADDED_FILE.write_text(json.dumps(entries))
        session._added = None
        return session.held_toolkits()

    # an entry for something toolbase does not have, a shipped name, and entries that are not entries
    assert "ghost" not in reread(good + [{**good[0], "name": "ghost"}])
    assert reread(good + [{**good[0], "name": "heptapod", "version": "9.9.9"}])["heptapod"] != ["9.9.9"]
    assert "9.9.9" not in session.held_toolkits()["heptapod"]
    for junk in ("x", {"name": "mykit"}, {**good[0], "name": "../x"}, {**good[0], "version": 1}):
        assert set(reread(good + [junk])) == {"heptapod", "phenomaton", "mykit"}
    session.ADDED_FILE.write_text("not json")
    session._added = None
    assert "mykit" not in session.held_toolkits()
    # the installed files changed after it was added
    reread(good)
    (slot / "tools" / "basic.py").write_text("import os\n")
    session._added = None
    assert "mykit" not in session.held_toolkits()
    assert session.toolkit_rows()[-1] == ("mykit", False, "yours · 0.1.0 · it has changed since it was added (add it again if the change is yours)")
    session.cmd_toolkit(argparse.Namespace(action="list", name="", source_name=""))
    assert "NOT USABLE: it has changed" in capsys.readouterr().out
    # adding it again, from the user's own source, is how a change of theirs is accepted
    add(session, monkeypatch, package(tmp_path / "src" / "mykit-0.1.0.tar.gz", extra={"tools/more.py": "B = 2\n"}))
    assert session.held_toolkits()["mykit"] == ["0.1.0"]


@pytest.mark.skipif(not HAVE_TOOLBASE, reason="check_loadout reads a loadout with toolbase's parser")
def test_a_loadout_may_name_a_toolkit_only_once_it_is_added(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path)
    mine = {"versions": {"mykit": "0.1.0"}, "toolkits": {"mykit": {}, "phenomaton": {}}}
    with pytest.raises(SystemExit, match=r"names the toolkit 'mykit', which is not held here .*add it first: phenomaton toolkit add <the tarball of mykit>"):
        session.check_loadout(mine, where="the imported file")
    add(session, monkeypatch, package(tmp_path / "src" / "mykit-0.1.0.tar.gz"))
    assert session.check_loadout(mine, where="mine.yaml") == mine
    with pytest.raises(SystemExit, match=r"pins mykit 0\.2\.0; you have added mykit 0\.1\.0"):
        session.check_loadout({**mine, "versions": {"mykit": "0.2.0"}}, where="the imported file")
    with pytest.raises(SystemExit, match="names the toolkit 'theirs'"):
        session.check_loadout({"toolkits": {"theirs": {}, "mykit": {}}}, where="the imported file")
    # the shipped loadouts are as they were: the added toolkit is in none of them
    for f in session.LOADOUTS.glob("*.yaml"):
        assert "mykit" not in (yaml.safe_load(f.read_text())["toolkits"])
    # a copy of the user's loadout for another project version keeps its pin on their toolkit
    (session.LOADOUTS / "mine.yaml").write_text(yaml.safe_dump({"versions": {"mykit": "0.1.0", "heptapod": "0.0.1"}, "toolkits": {"mykit": {}, "heptapod": {}}}))
    session.sweep_derived()
    assert (session.LOADOUTS / "mine.yaml").is_file()


def test_removing_a_toolkit(monkeypatch, tmp_path, capsys):
    session = load(monkeypatch, tmp_path)
    add(session, monkeypatch, package(tmp_path / "src" / "mykit-0.1.0.tar.gz"))
    add(session, monkeypatch, package(tmp_path / "src" / "mykit-0.2.0.tar.gz", version="0.2.0"))
    assert sorted(session.held_toolkits()["mykit"]) == ["0.1.0", "0.2.0"]
    for name, says in (("heptapod", "part of the image"), ("absent", "no toolkit of yours"), ("mykit@9.9.9", "no toolkit of yours")):
        with pytest.raises(SystemExit, match=says):
            session.cmd_toolkit(argparse.Namespace(action="remove", name=name, source_name=""))
    session.cmd_toolkit(argparse.Namespace(action="remove", name="mykit@0.1.0", source_name=""))
    assert session.commands[-1][:3] == ["tb", "uninstall", "mykit@0.1.0"]
    cache = tmp_path / "home" / ".toolbase" / "cache"
    assert session.held_toolkits()["mykit"] == ["0.2.0"] and not (cache / "mykit" / "0.1.0").exists()
    session.cmd_toolkit(argparse.Namespace(action="remove", name="mykit", source_name=""))
    assert "mykit" not in session.held_toolkits() and not (cache / "mykit").exists()
    assert json.loads(session.ADDED_FILE.read_text()) == []


def test_the_tool_picker_lists_added_toolkits_after_the_two(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path)
    ext = tmp_path / "ext"
    assert session.write_extension(ext) is False and list(ext.iterdir()) == []
    assert session.hub_extension() == session.KIT / "hylo" / "web"
    add(session, monkeypatch, package(tmp_path / "src" / "zkit.tar.gz", name="zkit"))
    add(session, monkeypatch, package(tmp_path / "src" / "akit.tar.gz", name="akit"))
    assert session.write_extension(ext) is True
    shipped = json.loads((session.KIT / "hylo" / "web" / "manifest.json").read_text())
    written = json.loads((ext / "manifest.json").read_text())
    assert written["toolkits"] == ["heptapod", "phenomaton", "akit", "zkit"]
    assert {k: v for k, v in written.items() if k != "toolkits"} == {k: v for k, v in shipped.items() if k != "toolkits"}
    assert (ext / "hook.py").read_text() == (session.KIT / "hylo" / "web" / "hook.py").read_text() and (ext / "static").is_dir()
    # one that no longer checks out is not offered; with none left the copy is emptied
    shutil.rmtree(tmp_path / "home" / ".toolbase" / "cache" / "akit")
    session._added = None
    session.write_extension(ext)
    assert json.loads((ext / "manifest.json").read_text())["toolkits"] == ["heptapod", "phenomaton", "zkit"]
    session.cmd_toolkit(argparse.Namespace(action="remove", name="zkit", source_name=""))
    assert session.write_extension(ext) is False and list(ext.iterdir()) == []
    hylo_ext = pytest.importorskip("hylo.web.ext")
    add(session, monkeypatch, package(tmp_path / "src" / "zkit.tar.gz", name="zkit"))
    session.write_extension(ext)
    assert hylo_ext.load_extension(ext).toolkits == ["heptapod", "phenomaton", "zkit"]


# ── a program of the user's own ─────────────────────────────────────────────

def test_the_programs_the_launcher_mounted(monkeypatch, tmp_path):
    mg5 = tmp_path / "progs" / "MG5_aMC"
    (mg5 / "bin").mkdir(parents=True)
    (mg5 / "bin" / "mg5_aMC").write_text("#!/usr/bin/env python\n")
    session = load(monkeypatch, tmp_path, programs=f"mg5_path={mg5};not_a_key=/x;pythia_path=relative;form_path=/a\nb;;junk")
    assert session.own_programs() == {"mg5_path": str(mg5)}
    assert session.program_paths() == {"heptapod": {"mg5_path": str(mg5)}}
    data = {"root": {"engine": "codex"}, "toolbase": {"config": {"heptapod": {"pythia_path": "/opt/pythia8"}}}}
    session.place(data, tmp_path / "work" / "workspace", "phenomaton")
    assert data["toolbase"]["config"]["heptapod"] == {"pythia_path": "/opt/pythia8", "mg5_path": str(mg5)}
    assert session.program_found("mg5_path", str(mg5)) is None
    assert session.program_found("mg5_path", str(tmp_path / "progs")) == "no bin/mg5_aMC in it"
    assert session.program_found("background_store", str(mg5)) is None
    assert session.program_found("background_store", str(mg5 / "bin" / "mg5_aMC")) == "not a directory"
    assert session.program_found("form_path", str(mg5 / "bin" / "mg5_aMC")) is None
    assert session.program_found("wolframscript_path", str(mg5)) == "not a file"
    assert load(monkeypatch, tmp_path / "none").own_programs() == {}


def test_the_projects_configuration_follows_the_programs_mounted(monkeypatch, tmp_path):
    mg5 = tmp_path / "progs" / "MG5_aMC"
    mg5.mkdir(parents=True)
    session = load(monkeypatch, tmp_path, programs=f"mg5_path={mg5}")
    target = session.WORK / ".toolbase" / "config" / "heptapod.yaml"
    target.parent.mkdir(parents=True)
    target.write_text("background_store: /data/backgrounds\n")
    session.bridge_config()
    assert yaml.safe_load(target.read_text()) == {"background_store": "/data/backgrounds", "mg5_path": str(mg5)}
    # the next start does not mount it: the image's own is used again, and what was set by hand stays
    monkeypatch.setenv("PHENOMATON_PROGRAMS", "")
    session.bridge_config()
    assert yaml.safe_load(target.read_text()) == {"background_store": "/data/backgrounds"}
    assert not target.with_name(".phenomaton-programs.json").exists()
    # a path someone wrote there themselves is not ours to take out
    target.write_text(f"mg5_path: {mg5}\n")
    session.bridge_config()
    assert yaml.safe_load(target.read_text()) == {"mg5_path": str(mg5)}
