"""container/session.py with the Mathematica bridge on: the paths heptapod is
given, and the project configuration that follows the bridge on and off."""
from __future__ import annotations

import json

import importlib.util
from pathlib import Path

import pytest
import yaml

SESSION = Path(__file__).resolve().parents[1] / "container" / "session.py"


def load(monkeypatch, work: Path, bridge: bool):
    monkeypatch.delenv("PHENOMATON_NATIVE", raising=False)
    monkeypatch.setenv("PHENOMATON_WORK", str(work))
    if bridge:
        monkeypatch.setenv("PHENOMATON_WOLFRAM", "host")
        monkeypatch.setenv("PHENOMATON_WOLFRAM_FEYNRULES", "/host/FeynRules")
    else:
        monkeypatch.delenv("PHENOMATON_WOLFRAM", raising=False)
    spec = importlib.util.spec_from_file_location("session_under_test", SESSION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_paths_with_the_bridge_on(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, bridge=True)
    assert session.WORK == tmp_path
    assert session.program_paths() == {"heptapod": {
        "wolframscript_path": "/opt/phenomaton-bridge/wolframscript", "feynrules_path": "/host/FeynRules"}}
    data = {"toolbase": {"config": {"heptapod": {"mg5_path": "/opt/MG5_aMC"}}}, "root": {"engine": "codex"}}
    session.place(data, tmp_path / "workspace", "phenomaton")
    assert data["toolbase"]["config"]["heptapod"] == {
        "mg5_path": "/opt/MG5_aMC", "wolframscript_path": "/opt/phenomaton-bridge/wolframscript",
        "feynrules_path": "/host/FeynRules"}


def test_no_paths_with_the_bridge_off(monkeypatch, tmp_path):
    session = load(monkeypatch, tmp_path, bridge=False)
    assert session.program_paths() == {}
    data = {"root": {"engine": "codex"}}
    session.place(data, tmp_path / "workspace", "phenomaton")
    assert "config" not in data["toolbase"]


def test_project_configuration_follows_the_bridge(monkeypatch, tmp_path):
    target = tmp_path / ".toolbase" / "config" / "heptapod.yaml"
    target.parent.mkdir(parents=True)
    target.write_text("background_store: /data/backgrounds\n")
    load(monkeypatch, tmp_path, bridge=True).bridge_config()
    assert yaml.safe_load(target.read_text()) == {
        "background_store": "/data/backgrounds", "feynrules_path": "/host/FeynRules",
        "wolframscript_path": "/opt/phenomaton-bridge/wolframscript"}
    load(monkeypatch, tmp_path, bridge=False).bridge_config()
    assert yaml.safe_load(target.read_text()) == {"background_store": "/data/backgrounds"}
    target.unlink()
    load(monkeypatch, tmp_path, bridge=True).bridge_config()
    load(monkeypatch, tmp_path, bridge=False).bridge_config()
    assert not target.exists()                             # nothing of the bridge's is left behind


def test_a_mathematica_the_user_configured_is_left_alone(monkeypatch, tmp_path):
    target = tmp_path / ".toolbase" / "config" / "heptapod.yaml"
    target.parent.mkdir(parents=True)
    target.write_text("wolframscript_path: /opt/mathematica/wolframscript\nfeynrules_path: /opt/feynrules\n")
    load(monkeypatch, tmp_path, bridge=False).bridge_config()
    assert yaml.safe_load(target.read_text()) == {
        "wolframscript_path": "/opt/mathematica/wolframscript", "feynrules_path": "/opt/feynrules"}


def test_another_machines_program_paths_do_not_hide_the_images_own(monkeypatch, tmp_path):
    """A project used on the machine itself, then in the container: its paths to programs the
    image has are set aside when they do not exist here, and nothing else is touched."""
    target = tmp_path / ".toolbase" / "config" / "heptapod.yaml"
    target.parent.mkdir(parents=True)
    here = tmp_path / "pythia"
    here.mkdir()
    target.write_text(yaml.safe_dump({"mg5_path": "/Users/someone/MG5", "pythia_path": str(here),
                                      "background_store": "/data/backgrounds", "mode": "x"}))
    session = load(monkeypatch, tmp_path, bridge=False)
    monkeypatch.setattr(session, "image_programs", lambda: {"mg5_path": "/opt/MG5_aMC", "pythia_path": "/opt/pythia8"})
    session.bridge_config()
    assert yaml.safe_load(target.read_text()) == {"pythia_path": str(here), "background_store": "/data/backgrounds", "mode": "x"}
    assert json.loads((target.parent / ".phenomaton-host-paths.json").read_text()) == {"mg5_path": "/Users/someone/MG5"}
    session.bridge_config()                                   # again: nothing more to do
    assert yaml.safe_load(target.read_text())["mode"] == "x"


def test_codex_in_the_container_runs_without_its_own_sandbox(monkeypatch, tmp_path):
    """bubblewrap cannot start inside the container, so Codex's shell would fail on every command."""
    session = load(monkeypatch, tmp_path, bridge=False)
    data = {"root": {"engine": "codex"}, "codex": {"sandbox": "workspace-write", "permissions": {"x": "read"}}}
    session.place(data, tmp_path / "workspace", "phenomaton")
    assert data["codex"] == {"sandbox": "danger-full-access"}
    other = {"root": {"engine": "claude_agent"}}
    session.place(other, tmp_path / "workspace", "phenomaton")
    assert "codex" not in other


def test_a_programs_version_is_read_from_its_installation(tmp_path):
    for name, files in {"mg5_path": {"VERSION": "version = 3.8.1\ndate = x\n"},
                        "pythia_path": {"include/Pythia8/Pythia.h": "#define PYTHIA_VERSION 8.318\n"},
                        "delphes_path": {"CHANGELOG": "3.5.1:\n\n- added\n"},
                        "rivet_path": {"conda-meta/rivet-4.1.5-py313_1.json": "{}", "conda-meta/rivet-hepmc-1.json": "{}"}}.items():
        root = tmp_path / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
    src = (Path(__file__).resolve().parents[1] / "container" / "session.py").read_text()
    body = src[src.index("def program_version("):src.index("def image_feyncalc(")]
    ns: dict = {"re": __import__("re"), "Path": Path}
    exec(body, ns)
    got = {k: ns["program_version"](k, str(tmp_path / k)) for k in ("mg5_path", "pythia_path", "delphes_path", "rivet_path")}
    assert got == {"mg5_path": "3.8.1", "pythia_path": "8.318", "delphes_path": "3.5.1", "rivet_path": "4.1.5"}
    assert ns["program_version"]("form_path", str(tmp_path)) == "" and ns["program_version"]("mg5_path", str(tmp_path / "none")) == ""
