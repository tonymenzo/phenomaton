"""container/session.py where the image holds a toolkit in more than one
version: a project runs on one version of each toolkit, chosen before the hub
or a session starts, remembered in the project, and refused if not held."""
from __future__ import annotations

import re

import importlib.util
import json
import shutil
from pathlib import Path

import pytest
import yaml

# This repository's version, as the shipped loadouts pin it: read, not written here, so a release does not break these tests.
PHEN = re.search(r"^version:\s*(\S+)", (Path(__file__).resolve().parent.parent / "toolkit.yaml").read_text(), re.M).group(1)


REPO = Path(__file__).resolve().parents[1]
SESSION = REPO / "container" / "session.py"
HAVE_TOOLBASE = importlib.util.find_spec("toolbase") is not None


def image(root: Path, heptapod: list[str]) -> None:
    """An image's /opt/phenomaton: image.json, the default phenomaton as the
    build unpacks it, and the engine settings."""
    kit = root / "toolkits" / "phenomaton" / PHEN
    (kit / ".toolbase").mkdir(parents=True)
    shutil.copytree(REPO / ".toolbase" / "loadouts", kit / ".toolbase" / "loadouts")
    shutil.copytree(REPO / "hylo", kit / "hylo")
    shutil.copytree(REPO / "container" / "engines", root / "engines")
    (root / "image.json").write_text(json.dumps({
        "image": "phenomaton:test", "toolkits": {"heptapod": heptapod, "phenomaton": [PHEN]},
        "defaults": {"heptapod": heptapod[0], "phenomaton": PHEN}}))


def load(monkeypatch, tmp_path: Path, heptapod: list[str], work: Path | None = None):
    """The session script for an image holding these heptapod versions, in a
    project of its own (or `work`, an existing one)."""
    image(tmp_path / "image", heptapod)
    new = work is None
    work = work or tmp_path / "work"
    if new:
        (work / ".toolbase" / "loadouts").mkdir(parents=True)
        for f in (REPO / ".toolbase" / "loadouts").glob("*.yaml"):
            shutil.copyfile(f, work / ".toolbase" / "loadouts" / f.name)
    monkeypatch.delenv("PHENOMATON_NATIVE", raising=False)
    monkeypatch.delenv("PHENOMATON_WOLFRAM", raising=False)
    monkeypatch.setenv("PHENOMATON_ROOT", str(tmp_path / "image"))
    monkeypatch.setenv("PHENOMATON_WORK", str(work))
    spec = importlib.util.spec_from_file_location("session_versions_under_test", SESSION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not HAVE_TOOLBASE:                                  # the shape check is toolbase's; the rest is tested here
        monkeypatch.setattr(module, "check_loadout", lambda data, where: data)
    return module


PIN = yaml.safe_load((REPO / ".toolbase" / "loadouts" / "phenomaton.yaml").read_text())["versions"]["heptapod"]
OTHER = "3.14.22" if PIN != "3.14.22" else "3.14.21"
COPY = "phenomaton-heptapod-" + OTHER.replace(".", "-")


def config() -> dict:
    return {"root": {"engine": "claude_agent"}, "toolbase": {"loadout": "phenomaton", "authority": "loadout"}}


def active(session) -> str:
    return yaml.safe_load((session.WORK / ".toolbase" / "serve.yaml").read_text())["default"]["loadout"]


def test_the_default_phenomaton_is_where_the_presets_are_read(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    assert session.KIT == tmp_path / "image" / "toolkits" / "phenomaton" / PHEN
    assert (session.KIT / "hylo" / "web" / "manifest.json").is_file()


def test_a_project_runs_on_the_defaults_until_it_chooses(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, "3.14.9", OTHER])
    assert session.version_choices() == {"heptapod": [PIN, OTHER, "3.14.9"], "phenomaton": [PHEN]}
    assert session.project_versions() == ({"heptapod": PIN, "phenomaton": PHEN}, [])
    assert session.activate(session.start_versions()) == "phenomaton" == active(session)
    assert session.hub_session(config(), "hylo-aaaaaa")["toolbase"]["loadout"] == "phenomaton"
    assert [f.stem for f in session.LOADOUTS.glob("phenomaton-heptapod*")] == []


def test_the_option_is_parsed(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    assert session.parse_versions([f"heptapod={OTHER}", "phenomaton=default"]) == {"heptapod": OTHER, "phenomaton": "default"}
    assert session.parse_versions(None) == {}
    for bad in ("heptapod", "=3.14.22", "heptapod=", "hept apod=1.0", "heptapod=3.14.22;id", "heptapod=../x"):
        with pytest.raises(SystemExit, match="NAME=VERSION"):
            session.parse_versions([bad])


def test_a_choice_is_remembered_and_cleared(monkeypatch, tmp_path, capsys):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    session.choose_versions({"heptapod": OTHER})
    assert json.loads(session.VERSIONS_FILE.read_text()) == {"chosen": {"heptapod": OTHER}}
    assert session.VERSIONS_FILE == session.WORK / ".hylo" / "toolkit-versions.json"
    versions = session.start_versions()
    assert versions == {"heptapod": OTHER, "phenomaton": PHEN}
    assert session.activate(versions) == COPY == active(session)
    written = yaml.safe_load((session.LOADOUTS / f"{COPY}.yaml").read_text())
    base = yaml.safe_load((session.LOADOUTS / "phenomaton.yaml").read_text())
    assert written["versions"] == {**base["versions"], "heptapod": OTHER} and written["toolkits"] == base["toolkits"]
    assert base["versions"]["heptapod"] == PIN             # the shipped loadout is left as it was

    # a later start that names no version runs the same; so does a new process
    again = load(monkeypatch, tmp_path / "again", [PIN, OTHER], work=session.WORK)
    again.choose_versions({})
    assert again.activate(again.start_versions()) == COPY

    # `default`, or the default version itself, clears it
    for clear in ("default", PIN):
        session.choose_versions({"heptapod": OTHER})
        session.choose_versions({"heptapod": clear})
        assert "chosen" not in json.loads(session.VERSIONS_FILE.read_text())
        assert session.activate(session.start_versions()) == "phenomaton" == active(session)
    assert capsys.readouterr().err == ""                  # no session yet: nothing to say


def test_a_version_not_held_is_refused_before_anything_is_written(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    before = sorted(p for p in session.WORK.rglob("*"))
    for options, says in (({"heptapod": "3.0.0"}, r"heptapod 3\.0\.0 is not held here \(held: "),
                          ({"sherpa": "1.0.0"}, "not a toolkit a project here can choose"),
                          ({"sherpa": "default"}, "not a toolkit a project here can choose"),
                          ({"heptapod": OTHER, "phenomaton": "9.9.9"}, "phenomaton 9.9.9 is not held here")):
        with pytest.raises(SystemExit, match=says):
            session.choose_versions(options)
    assert sorted(p for p in session.WORK.rglob("*")) == before


def test_the_file_is_data_and_cannot_name_what_is_not_held(monkeypatch, tmp_path, capsys):
    """The file is in the project, which agents in a container can write."""
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    session.VERSIONS_FILE.parent.mkdir(parents=True)
    for text in ("not json", "[]", '{"chosen": ["heptapod"]}', '{"chosen": {"heptapod": 3.14}}',
                 '{"chosen": {"heptapod": "../../etc/passwd"}}', '{"chosen": {"../x": "1.0"}}'):
        session.VERSIONS_FILE.write_text(text)
        assert session.project_versions()[0] == {"heptapod": PIN, "phenomaton": PHEN}
    session.VERSIONS_FILE.write_text(json.dumps({"chosen": {"heptapod": "3.0.0"}}))
    versions, notes = session.project_versions()
    assert versions["heptapod"] == PIN and notes == [
        f"this project was set to heptapod 3.0.0, which is not held here; it runs on {PIN}"]
    assert session.activate(session.start_versions()) == "phenomaton"
    assert "which is not held here" in capsys.readouterr().err
    assert "chosen" not in json.loads(session.VERSIONS_FILE.read_text())      # dropped, and said once
    session.start_versions()
    assert capsys.readouterr().err == ""


def test_every_session_of_the_hub_runs_on_the_projects_version(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    session.choose_versions({"heptapod": OTHER})
    session.activate(session.start_versions())
    data = session.hub_session(config(), "hylo-aaaaaa")
    assert data["toolbase"]["loadout"] == COPY and data["toolbase"]["authority"] == "loadout"
    solo = config()
    solo["toolbase"]["loadout"] = "phenomaton-solo"
    name = session.hub_session(solo, "hylo-bbbbbb")["toolbase"]["loadout"]
    assert name == "phenomaton-solo-heptapod-" + OTHER.replace(".", "-")
    assert yaml.safe_load((session.LOADOUTS / f"{name}.yaml").read_text())["versions"]["heptapod"] == OTHER
    # back on the default, a session that names the copy is given the loadout it was made from
    session.choose_versions({"heptapod": "default"})
    assert session.activate(session.start_versions()) == "phenomaton"
    stale = config()
    stale["toolbase"]["loadout"] = COPY
    assert session.hub_session(stale, "hylo-cccccc")["toolbase"]["loadout"] == "phenomaton"


def test_one_session_without_the_page(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    session.choose_versions({"heptapod": OTHER})
    data, loadout = session.build_config("assistant", "solo", "claude", None, session.start_versions())
    assert loadout == data["toolbase"]["loadout"] == "phenomaton-solo-heptapod-" + OTHER.replace(".", "-")
    data, loadout = session.build_config("assistant", "solo", "claude", None, {"heptapod": PIN})
    assert loadout == "phenomaton-solo"
    with pytest.raises(SystemExit, match="not held here"):
        session.build_config("assistant", "solo", "claude", None, {"heptapod": "3.0.0"})


def test_a_project_with_sessions_opened_on_another_version_is_told_once(monkeypatch, tmp_path, capsys):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")        # nothing installed there
    session.start_versions()
    (session.STORE / "sessions" / "hylo-aaaaaa").mkdir(parents=True)
    session.choose_versions({"heptapod": OTHER})
    session.start_versions()
    said = capsys.readouterr().err
    assert said == f"phenomaton: this project's earlier sessions ran on heptapod {PIN}; from now it runs on heptapod {OTHER}\n"
    rows = {name: (good, detail) for name, good, detail in session.toolkit_rows()}
    assert rows["heptapod"][1] == f"{OTHER} · also held: {PIN} · this project's earlier sessions ran on {PIN} · not installed: {OTHER}, {PIN}"
    # the next start on the same version says nothing, here or on the setup page
    session.start_versions()
    assert capsys.readouterr().err == ""
    assert "earlier sessions" not in dict((n, d) for n, _g, d in session.toolkit_rows())["heptapod"]


def test_a_project_without_sessions_changes_version_silently(monkeypatch, tmp_path, capsys):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    session.start_versions()
    session.choose_versions({"heptapod": OTHER})
    session.start_versions()
    assert capsys.readouterr().err == ""


def test_the_setup_rows(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    cache = tmp_path / "home" / ".toolbase" / "cache"
    for kit, version in (("heptapod", PIN), ("heptapod", OTHER), ("phenomaton", PHEN)):
        (cache / kit / version).mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    assert session.toolkit_rows() == [("heptapod", True, f"{PIN} · also held: {OTHER}"), ("phenomaton", True, PHEN)]
    session.choose_versions({"heptapod": OTHER})
    assert session.toolkit_rows()[0] == ("heptapod", True, f"{OTHER} · also held: {PIN}")
    shutil.rmtree(cache / "heptapod" / PIN)
    assert session.toolkit_rows()[0] == ("heptapod", False, f"{OTHER} · also held: {PIN} · not installed: {PIN}")
    (cache / "heptapod" / PIN).mkdir()
    one = load(monkeypatch, tmp_path / "one", [PIN])
    assert one.toolkit_rows()[0] == ("heptapod", True, PIN)


@pytest.mark.skipif(not HAVE_TOOLBASE, reason="check_loadout reads a loadout with toolbase's parser")
def test_a_project_on_another_version_passes_the_loadout_check(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    name = session.pin_versions("phenomaton", {"heptapod": OTHER})
    session.check_loadout(yaml.safe_load((session.LOADOUTS / f"{name}.yaml").read_text()), where=name)
    held_one = load(monkeypatch, tmp_path / "second", [PIN])
    shutil.copyfile(session.LOADOUTS / f"{name}.yaml", held_one.LOADOUTS / f"{name}.yaml")
    with pytest.raises(SystemExit, match=f"pins heptapod {OTHER}; this image holds heptapod {PIN}"):
        held_one.check_loadout(yaml.safe_load((held_one.LOADOUTS / f"{name}.yaml").read_text()), where=name)


def test_a_project_moved_to_an_image_without_its_version(monkeypatch, tmp_path, capsys):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    session.choose_versions({"heptapod": OTHER})
    assert session.activate(session.start_versions()) == COPY
    mine = session.LOADOUTS / "mine.yaml"
    mine.write_text(yaml.safe_dump({"versions": {"heptapod": "3.0.0"}, "toolkits": {"heptapod": {}}}))
    later = load(monkeypatch, tmp_path / "later", [PIN], work=session.WORK)
    assert later.activate(later.start_versions()) == "phenomaton" == active(later)
    assert f"was set to heptapod {OTHER}, which is not held here; it runs on {PIN}" in capsys.readouterr().err
    assert not (later.LOADOUTS / f"{COPY}.yaml").exists()  # ours, and no longer servable
    assert mine.is_file()                                  # a loadout someone made is theirs to fix


def test_a_loadout_of_the_users_own_stays_the_active_base(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, [PIN, OTHER])
    shutil.copyfile(session.LOADOUTS / "phenomaton.yaml", session.LOADOUTS / "mine.yaml")
    (session.WORK / ".toolbase" / "serve.yaml").write_text("default:\n  loadout: mine\n  disabled_tools: [heptapod__X]\n")
    session.choose_versions({"heptapod": OTHER})
    assert session.activate(session.start_versions()) == "mine-heptapod-" + OTHER.replace(".", "-")
    assert yaml.safe_load((session.WORK / ".toolbase" / "serve.yaml").read_text())["default"]["disabled_tools"] == ["heptapod__X"]
    session.choose_versions({"heptapod": "default"})
    assert session.activate(session.start_versions()) == "mine"
