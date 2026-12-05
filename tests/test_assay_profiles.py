"""The loadouts and the stage grants: the tools skill's table lists bundles of the default loadout, and the
one-loop loadout is the default with the loop bundles."""
import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]
LOADOUTS = ROOT / ".toolbase" / "loadouts"
STAGES = ["Build", "Decay table", "Constrain", "Sensitivity"]
LOOP = {"oneloop", "oneloop_martin", "looptools", "packagex", "martin", "martin_run"}


def bundles(loadout):
    return yaml.safe_load((LOADOUTS / f"{loadout}.yaml").read_text())["toolkits"]["heptapod"]["bundles"]


def table_bundles(stage):
    row = next(l for l in (ROOT / "skills/tools/SKILL.md").read_text().splitlines() if l.startswith(f"| {stage} |"))
    return re.findall(r"`([a-z0-9_]+)`", row.split("|")[2])


def test_the_loadouts_are_the_default_the_one_loop_and_the_root():
    assert {p.stem for p in LOADOUTS.glob("*.yaml")} == {"phenomaton", "phenomaton-oneloop", "phenomaton-solo"}
    assert set(bundles("phenomaton-oneloop")) == set(bundles("phenomaton")) | LOOP
    assert not LOOP & set(bundles("phenomaton"))


@pytest.mark.parametrize("stage", STAGES)
def test_each_stage_grant_is_within_the_default(stage):
    assert table_bundles(stage) and set(table_bundles(stage)) <= set(bundles("phenomaton"))


def test_the_loadouts_pin_the_same_versions():
    v = [yaml.safe_load((LOADOUTS / f"{n}.yaml").read_text())["versions"] for n in ("phenomaton", "phenomaton-oneloop", "phenomaton-solo")]
    assert v[0] == v[1] == v[2] and "feyntable" not in v[0]
