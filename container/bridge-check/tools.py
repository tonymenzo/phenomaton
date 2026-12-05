"""More of heptapod's Mathematica tools through the bridge, each a small real
run, from inside the container with no agent (container/check-bridge.sh
--tools runs this).

    python3 tools.py DIR

  ValidateLagrangianTool   the FeynRules driver with ChecksOnly
  WriteFeynArtsModel       the FeynArts driver, then the load script (FeynCalc)
  RunWolframScriptBatch    four scripts at once
  ComputeDecayRate         eda: FeynCalc, V -> f fbar against its closed form
  OneLoopAmplitude         oneloop: FeynCalc and FeynArts, the QED vacuum polarisation

The last three need FeynCalc in Mathematica's own Applications folder; the
first two need PHENOMATON_WOLFRAM_FEYNRULES. A tool whose requirement is
missing is reported as skipped.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import sys
import time
from pathlib import Path

WS = "/opt/phenomaton-bridge/wolframscript"
HERE = Path(sys.argv[1])
PROJECT = Path(os.environ["PHENOMATON_WORK"])
FEYNRULES = os.environ.get("PHENOMATON_WOLFRAM_FEYNRULES") or ""
TOOLKIT = Path(sorted(glob.glob(str(Path.home() / ".toolbase/cache/heptapod/*")))[-1])
sys.path.insert(0, str(TOOLKIT))
failures: list[str] = []
jobs_note: list[str] = []


def step(title: str) -> float:
    print(f"\n== {title}", flush=True)
    return time.monotonic()


def expect(ok: bool, what: str) -> None:
    print(f"  {'passed' if ok else 'FAILED'}  {what}", flush=True)
    if not ok:
        failures.append(what)


def result(raw: str) -> dict:
    try:
        return json.loads(raw)
    except ValueError:
        return {"_raw": raw}


def brief(out: dict, keys: tuple) -> str:
    return json.dumps({k: out[k] for k in keys if k in out}, default=str)[:700]


BASE = HERE / "tools"
shutil.rmtree(BASE, ignore_errors=True)
(BASE / "models").mkdir(parents=True)
shutil.copyfile(TOOLKIT / "tools/feynrules/test_files/models/S1_LQ_RR.fr", BASE / "models/S1_LQ_RR.fr")

from tools.wolfram.wolfram_runner import WolframRunner

feyncalc, message = WolframRunner(wolframscript_path=WS).check_package("FeynCalc", timeout_sec=120)
print(f"FeynCalc: {'loads' if feyncalc else 'does not load'} ({message.strip().splitlines()[-1][:120] if message.strip() else ''})")

if FEYNRULES:
    t0 = step("ValidateLagrangianTool on S1_LQ_RR.fr")
    from tools.feynrules.feynrules import ValidateLagrangianTool

    out = result(ValidateLagrangianTool(base_directory=str(BASE), feynrules_path=FEYNRULES, wolframscript_path=WS,
                                        model_path="models/S1_LQ_RR.fr", lagrangian="LSM + LBSM",
                                        timeout_sec=900)._run())
    print(f"  {time.monotonic() - t0:.0f} s  " + brief(out, ("ok", "checks_summary", "error", "reason")))
    expect(bool(out.get("ok")) and "passed" in str(out.get("checks_summary")), "the checks ran and passed")

    t0 = step("WriteFeynArtsModel on the same model (FeynArts driver, UFO comparison, then the load in FeynCalc)")
    from tools.feynrules.feynarts_model import WriteFeynArtsModel

    out = result(WriteFeynArtsModel(base_directory=str(BASE), feynrules_path=FEYNRULES, wolframscript_path=WS,
                                    model_path="models/S1_LQ_RR.fr", lagrangian="LSM + LBSM", name="S1LQ",
                                    output_dir="feynarts", timeout_sec=1200)._run())
    print(f"  {time.monotonic() - t0:.0f} s  " + brief(out, ("status", "ok", "error", "reason", "model_dir", "lint", "checks",
                                                              "load", "ufo_comparison", "warnings")))
    made = sorted(p.name for p in (BASE / "feynarts").glob("*")) if (BASE / "feynarts").is_dir() else []
    print(f"  written: {made}")
    expect("error" not in out and any(n.endswith("_FeynCalc") for n in made) and (BASE / "feynarts/S1LQ/S1LQ.mod").is_file(),
           "the FeynArts model was written and patched for FeynCalc")
    expect('"verdict": "failed"' not in json.dumps(out), "no check of it failed (the load in FeynCalc's FeynArts included)")
else:
    print("\n== ValidateLagrangianTool, WriteFeynArtsModel: skipped, no FeynRules directory is configured")

t0 = step("RunWolframScriptBatch with four scripts")
from tools.wolfram.run_wolfram_tool import RunWolframScriptBatch

(BASE / "scripts").mkdir()
paths = []
for i in range(1, 5):
    p = BASE / "scripts" / f"batch{i}.wl"
    p.write_text(f'Pause[2]; Print["NUMERICAL_RESULT[v]: ", N[Zeta[{i + 1}]]];\n'
                 f'Export[FileNameJoin[{{DirectoryName[$InputFileName], "batch{i}.txt"}}], "{i}", "Text"];\n')
    paths.append(str(p))
out = result(RunWolframScriptBatch(base_directory=str(BASE), wolframscript_path=WS, script_paths=paths, timeout=120)._run())
took = time.monotonic() - t0
print(f"  {took:.1f} s  " + brief(out, ("total_scripts", "succeeded", "failed", "total_time_s")))
expect(out.get("succeeded") == 4 and all((BASE / "scripts" / f"batch{i}.txt").is_file() for i in range(1, 5)),
       "all four ran and wrote their files")
expect(took < 7, f"they ran at once ({took:.1f} s for four scripts that each pause 2 s)")

if feyncalc:
    t0 = step("ComputeDecayRate: V -> f fbar with a vector coupling (FeynCalc)")
    from tools.eda.compute_rate_tools import ComputeDecayRate

    out = result(ComputeDecayRate(
        diagram={"topology": "decay_1to2", "initial": [{"label": "V", "spin": 1}],
                 "final": [{"label": "f", "spin": 0.5}, {"label": "fbar", "spin": 0.5}],
                 "vertices": [{"type": "vector", "coupling": "g"}]},
        values={"g": 0.47, "mV": 2150, "mf": 640, "mfbar": 640}, assume_real_couplings=True,
        base_directory=str(BASE), wolframscript_path=WS)._run())
    print(f"  {time.monotonic() - t0:.1f} s  " + brief(out, ("status", "width_GeV", "width_formula", "error", "reason")))
    # heptapod's own reference for this case: g^2 mV/(12 pi) (1 + 2 mf^2/mV^2) sqrt(1 - 4 mf^2/mV^2)
    expect(out.get("status") == "ok" and abs(out.get("width_GeV", 0) - 11.915957872612209) < 1e-8,
           "the width is heptapod's reference value, 11.915957872612209 GeV")

    t0 = step("OneLoopAmplitude: the QED vacuum polarisation in FeynArts' SM (FeynCalc and FeynArts)")
    from tools.oneloop import OneLoopAmplitude

    out = result(OneLoopAmplitude(
        base_directory=str(BASE), wolframscript_path=WS, model="SM", process="V[1] -> V[1]",
        incoming_momenta=["p"], outgoing_momenta=["p"], invariants={"p.p": "pp"},
        exclude_particles=["S[_]", "V[2|3]", "U[_]", "F[1]", "F[2, {2|3}]", "F[3|4]"], name="vp", timeout=900)._run())
    print(f"  {time.monotonic() - t0:.1f} s  " + brief(out, ("status", "classes", "uv_pole", "versions", "error", "reason")))
    expect(out.get("status") == "ok" and out.get("classes") == {"bubble": 1},
           "one bubble, reduced to Passarino-Veltman functions")
    pv = (out.get("files") or {}).get("pvexpr")
    expect(bool(pv) and Path(pv).is_file(), f"its pvexpr file was written: {Path(pv).name if pv else 'none'}")
else:
    print("\n== ComputeDecayRate, OneLoopAmplitude: skipped, FeynCalc does not load in this Mathematica")

print("\nFAILED: " + "; ".join(failures) if failures else "\nall tool runs passed")
sys.exit(1 if failures else 0)
