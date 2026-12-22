"""The scripted-tools skill: its example runs against a result shaped as the tool's is, and it is served only
while a session has calls from scripts on."""
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "scripted-tools" / "SKILL.md"

# A client standing in for toolbase's: the fields ComputeDecayRate returns when `values` is given
# (heptapod tools/eda/compute_rate_tools.py: width_GeV, width_MeV, width_formula, symbols, warnings).
STUB = '''
import os

class Result(dict):
    call_id = None
    text = ""
    failed = False

def call(tool, /, **arguments):
    assert tool == "ComputeDecayRate" and set(arguments) == {"diagram", "values"}, (tool, arguments)
    ms = arguments["values"]["ms"]
    if os.environ.get("NO_CALL_ID") == str(ms):
        return Result({"status": "ok", "width_GeV": 1.0})
    out = Result({"status": "ok", "width_formula": "kappa**2*sqrt(mh**2 - 4*ms**2)", "symbols": ["kappa", "mh", "ms"],
                  "width_GeV": 1e-3 / ms, "width_MeV": 1.0 / ms, **({"warnings": ["near threshold"]} if ms == 60 else {})})
    out.call_id = f"c-{ms:04d}"
    return out
'''


def _example():
    blocks = re.findall(r"```python\n(.*?)```", SKILL.read_text(), re.S)
    assert len(blocks) == 1
    return blocks[0]


def _run(tmp_path, **env):
    (tmp_path / "toolbase_client.py").write_text(STUB)
    (tmp_path / "records").mkdir(exist_ok=True)
    (tmp_path / "records" / "h_to_ss_diagram.json").write_text('{"topology": "decay_1to2"}')
    (tmp_path / "scan.py").write_text(_example())
    return subprocess.run([sys.executable, "scan.py"], cwd=tmp_path, capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(tmp_path), **env})


def test_the_example_runs_on_the_tools_own_result_fields(tmp_path):
    done = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    rows = json.loads((tmp_path / "records" / "width_vs_mass.json").read_text())
    assert [r["ms_GeV"] for r in rows] == [10, 20, 30, 40, 50, 60]
    assert rows[0] == {"ms_GeV": 10, "width_GeV": 1e-4, "call": "c-0010", "warnings": []}
    assert rows[-1]["warnings"] == ["near threshold"]                     # kept with its point
    assert "6 points" in done.stdout and "warnings at [60]" in done.stdout


def test_the_example_stops_at_a_point_it_could_not_cite(tmp_path):
    done = _run(tmp_path, NO_CALL_ID="30")
    assert done.returncode != 0 and "no call id" in done.stderr
    assert not (tmp_path / "records" / "width_vs_mass.json").exists()


def test_the_skill_is_named_for_hylo_to_hold_back_and_is_in_every_ceiling():
    for preset in sorted((ROOT / "hylo").glob("*.yaml")):
        config = yaml.safe_load(preset.read_text())
        assert config["toolbase"]["script_call_skills"] == ["phenomaton__scripted-tools"], preset.name
        assert "script_tool_calls" not in (config.get("runtime") or {}), preset.name      # off unless chosen
    assert re.search(r"^name: phenomaton__scripted-tools$", SKILL.read_text(), re.M)
    solo = yaml.safe_load((ROOT / ".toolbase" / "loadouts" / "phenomaton-solo.yaml").read_text())
    assert "scripted-tools" in solo["toolkits"]["phenomaton"]["skills"]["enabled"]
