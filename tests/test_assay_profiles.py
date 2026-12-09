"""The loadouts and the stage grants: the tools skill's table lists bundles of the default loadout, and the
one-loop loadout is the default with the loop bundles."""
import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]
LOADOUTS = ROOT / ".toolbase" / "loadouts"
LOOP = {"oneloop", "oneloop_martin", "looptools", "packagex", "martin", "martin_run"}
# The bundles the default took in at 0.13.16, when it became every bundle heptapod has.
LATER = {"units", "reverse", "arxiv", "figures", "bsm", "sherpa", "sherpa_cpp", "llp", "eft", "frgen",
         "diagrams", "qgraf"}                    # and the two heptapod 3.16.0 added


def bundles(loadout):
    return yaml.safe_load((LOADOUTS / f"{loadout}.yaml").read_text())["toolkits"]["heptapod"]["bundles"]


def test_the_loadouts_are_the_default_and_the_root_and_both_hold_the_loop_bundles():
    assert {p.stem for p in LOADOUTS.glob("*.yaml")} == {"phenomaton", "phenomaton-solo"}
    assert LOOP <= set(bundles("phenomaton")) and set(bundles("phenomaton-solo")) == set(bundles("phenomaton"))


def _session():
    import importlib.util
    spec = importlib.util.spec_from_file_location("phenomaton_session", ROOT / "container" / "session.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_shipped_loadouts_grant_is_recorded():
    # A project's copy follows the toolkit only while its grant is one a release shipped
    # (container/session.py, SHIPPED_GRANTS): a loadout changed here must be added there.
    session = _session()
    for f in LOADOUTS.glob("*.yaml"):
        assert session.grant_digest(f.read_text()) in session.SHIPPED_GRANTS[f.name], f.name


def test_a_projects_copy_follows_the_toolkit_unless_the_user_changed_it(tmp_path, monkeypatch):
    session = _session()
    project = tmp_path / "loadouts"
    project.mkdir()
    monkeypatch.setattr(session, "LOADOUTS", project)
    monkeypatch.setattr(session, "KIT", ROOT)
    shipped = (LOADOUTS / "phenomaton.yaml").read_text()
    earlier = yaml.safe_load(shipped)
    held = earlier["toolkits"]["heptapod"]["bundles"]
    earlier["toolkits"]["heptapod"]["bundles"] = [b for b in held if b not in LOOP | LATER]
    with_loops = yaml.safe_load(shipped)
    with_loops["toolkits"]["heptapod"]["bundles"] = [b for b in held if b not in LATER]
    for old in (earlier, with_loops):                # both had the forward run-card skill off, until 0.13.17
        old["toolkits"]["heptapod"]["skills"]["disabled"] = ["pythia_forward_run_cards", "setup"]
    assert session.grant_digest(yaml.safe_dump(earlier)) in session.SHIPPED_GRANTS["phenomaton.yaml"]     # 0.13.9's default
    (project / "phenomaton.yaml").write_text(yaml.safe_dump(earlier))
    (project / "phenomaton-oneloop.yaml").write_text(yaml.safe_dump(with_loops))    # 0.13.9's one-loop loadout granted this
    mine = yaml.safe_load(shipped)
    mine["toolkits"]["heptapod"]["bundles"] = ["pdg", "mg5"]
    (project / "phenomaton-solo.yaml").write_text(yaml.safe_dump(mine))             # the user's own cut of a shipped name
    (project / "study.yaml").write_text(yaml.safe_dump(earlier))                    # the user's own name
    (project / "phenomaton-heptapod-9-9-9.yaml").write_text(session.DERIVED + " phenomaton.yaml each time.\n" + shipped)
    session.refresh_shipped()
    assert (project / "phenomaton.yaml").read_text() == shipped                     # brought up to this release
    assert not (project / "phenomaton-oneloop.yaml").exists()                       # no longer shipped
    assert yaml.safe_load((project / "phenomaton-solo.yaml").read_text()) == mine   # changed by the user: left alone
    assert (project / "study.yaml").is_file() and (project / "phenomaton-heptapod-9-9-9.yaml").is_file()


def test_the_loadouts_pin_the_same_versions():
    v = [yaml.safe_load((LOADOUTS / f"{n}.yaml").read_text())["versions"] for n in ("phenomaton", "phenomaton-solo")]
    assert v[0] == v[1] and "feyntable" not in v[0]
