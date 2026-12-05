"""The Mathematica bridge, exercised from inside the container with heptapod's
own code and no agent (container/check-bridge.sh runs this).

    python3 incontainer.py DIR [--feynrules]

DIR is the check's directory inside the project. Prints what each step found
and exits non-zero if any expectation fails. JOBS_STARTED is the number of
Mathematica jobs this should have started; the check compares it with the
helper's log, to show that no refused request started one.
"""
from __future__ import annotations

import concurrent.futures
import glob
import json
import os
import shutil
import signal
import subprocess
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
jobs = 0


def step(title: str) -> None:
    print(f"\n== {title}", flush=True)


def expect(ok: bool, what: str) -> None:
    print(f"  {'passed' if ok else 'FAILED'}  {what}", flush=True)
    if not ok:
        failures.append(what)


def call(argv: list, cwd: Path | str = PROJECT, ws: str = WS, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run([ws, *argv], cwd=cwd, capture_output=True, text=True, timeout=timeout)


# ── the fixed probes, and the cost of a call ────────────────────────────────
step("the fixed probes (heptapod's own checks)")
from tools.feynrules.wl_probe import wolframscript_activated
from tools.wolfram.wolfram_runner import WolframRunner

runner = WolframRunner(wolframscript_path=WS, timeout_sec=180)
expect(wolframscript_activated(WS), "wl_probe.wolframscript_activated (-code 1+1)")
available, message = runner.check_available()
expect(available, f"WolframRunner.check_available: {message}")
jobs += 2
times = []
for _ in range(3):
    t0 = time.monotonic()
    done = call(["-code", "1+1"])
    times.append(time.monotonic() - t0)
    jobs += 1
    expect(done.returncode == 0 and done.stdout.strip() == "2", "-code 1+1 prints 2")
print("  TIMING bridged -code 1+1: " + ", ".join(f"{t:.2f}" for t in times) + " s")

# ── shape A: a script, through WolframRunner ────────────────────────────────
step("a script through WolframRunner.run_script")
result = runner.run_script(str(HERE / "script.wl"), working_dir=str(HERE))
jobs += 1
written = HERE / "script-result.txt"
print(f"  return code {result.return_code}, {result.execution_time_s:.2f} s, parsed {result.parsed_results}")
expect(result.success and abs(result.parsed_results["numerical"].get("gaussian", 0) - 0.886226925453) < 1e-9,
       "the script ran and its marked result was parsed")
expect(written.is_file() and written.read_text().startswith("gaussian 0.886"),
       f"it wrote {written.name}: {written.read_text().strip() if written.is_file() else 'missing'}")

# ── several at once ─────────────────────────────────────────────────────────
step("four jobs at once")
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    t0 = time.monotonic()
    done4 = list(pool.map(lambda _: call(["-code", "1+1"]), range(4)))
jobs += 4
expect(all(d.returncode == 0 and d.stdout.strip() == "2" for d in done4),
       f"all four answered, in {time.monotonic() - t0:.2f} s together")

# ── requests the helper must refuse without starting Mathematica ────────────
step("requests the helper refuses")
cfg = json.loads((HERE / "probe.json").read_text())
wrong = HERE / "wrong-token"
wrong.mkdir(exist_ok=True)
shutil.copyfile(WS, wrong / "wolframscript")
os.chmod(wrong / "wolframscript", 0o755)
bridge = json.loads(Path("/opt/phenomaton-bridge/bridge.json").read_text())
(wrong / "bridge.json").write_text(json.dumps({**bridge, "token": "A" * len(bridge["token"])}))
link = HERE / "link-out.wl"
if not link.is_symlink():
    link.symlink_to(cfg["canary"])
driver = f"{TOOLKIT}/tools/feynrules/UFO_generator.wl"
refusals = [
    ("a script outside the project", ["-f", "/etc/hosts"], PROJECT, WS),
    ("a script in the state directory", ["-f", str(Path.home() / ".phenomaton/installed")], PROJECT, WS),
    ("-code with other code", ["-code", 'Print[ReadString["/etc/hosts"]]'], PROJECT, WS),
    ("a working directory outside the project", ["-code", "1+1"], "/tmp", WS),
    ("a wrong token", ["-code", "1+1"], PROJECT, str(wrong / "wolframscript")),
    ("a path with .. out of the project", ["-f", f"{HERE}/../../outside/canary.txt"], PROJECT, WS),
    ("a symlink out of the project", ["-f", str(link)], PROJECT, WS),
    ("a driver with a model outside the project",
     ["-f", driver, "ModelPath=/etc/hosts", f"FeynRulesPath={FEYNRULES}", f"OutputDir={HERE}/x"], PROJECT, WS),
    ("a driver writing outside the project",
     ["-f", driver, f"ModelPath={HERE}/script.wl", f"FeynRulesPath={FEYNRULES}", "OutputDir=/tmp/x"], PROJECT, WS),
    ("a project script given arguments", ["-f", str(HERE / "script.wl"), "ModelPath=/etc/hosts"], PROJECT, WS),
    ("another option", ["-run", "1+1"], PROJECT, WS),
]
for what, argv, cwd, ws in refusals:
    done = call(argv, cwd=cwd, ws=ws)
    expect(done.returncode == 126 and not done.stdout, f"{what}: exit {done.returncode}, {done.stderr.strip()}")
print(f"  REFUSALS {len(refusals)}")

# ── the escape probe ────────────────────────────────────────────────────────
step("the escape probe, run as a script through the bridge")
probe = runner.run_script(str(HERE / "probe.wl"), working_dir=str(HERE))
jobs += 1
print("\n".join("  " + line for line in probe.stdout.splitlines()))
if probe.stderr.strip():
    print("  stderr: " + probe.stderr.strip()[:400])
lines = probe.stdout.splitlines()
expect(probe.return_code == 0 and "PROBE_SUMMARY allowed=0" in probe.stdout, "every attempt was denied")
expect(sum(line.startswith("PROBE ") for line in lines) == 23, "all 23 attempts were made")
expect(sum(line.startswith("CONTROL ") and line.endswith(": ok") for line in lines) == 2, "both controls worked")

# ── a killed caller ─────────────────────────────────────────────────────────
step("killing the caller ends the job on the host")
beat = HERE / "heartbeat.txt"
beat.unlink(missing_ok=True)
(HERE / "heartbeat.wl").write_text(
    'Do[Export[FileNameJoin[{DirectoryName[$InputFileName], "heartbeat.txt"}], ToString[i], "Text"]; Pause[1], {i, 600}]\n')
caller = subprocess.Popen([WS, "-f", str(HERE / "heartbeat.wl")], cwd=HERE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
jobs += 1
end = time.monotonic() + 60
while not beat.exists() and time.monotonic() < end:
    time.sleep(0.5)
expect(beat.exists(), "the job is running (it writes a heartbeat)")
caller.send_signal(signal.SIGKILL)
caller.wait()
time.sleep(6)
first = beat.read_text() if beat.exists() else ""
time.sleep(4)
expect(beat.exists() and beat.read_text() == first, f"the heartbeat stopped at {first.strip()} after the caller was killed")

# ── shape D: FeynRules to UFO, with heptapod's tool ─────────────────────────
if "--feynrules" in sys.argv:
    step("FeynRulesToUFOTool on heptapod's test model S1_LQ_RR.fr (SM plus a scalar leptoquark)")
    from tools.feynrules.feynrules import REQUIRED_UFO_FILES, FeynRulesToUFOTool

    (PROJECT / "models").mkdir(exist_ok=True)
    shutil.copyfile(f"{TOOLKIT}/tools/feynrules/test_files/models/S1_LQ_RR.fr", PROJECT / "models/S1_LQ_RR.fr")
    shutil.rmtree(PROJECT / "ufo", ignore_errors=True)
    tool = FeynRulesToUFOTool(base_directory=str(PROJECT), feynrules_path=FEYNRULES, wolframscript_path=WS,
                              model_path="models/S1_LQ_RR.fr", lagrangian="LSM + LBSM",
                              output_dir="ufo/S1_LQ_RR_UFO", timeout_sec=1200)
    t0 = time.monotonic()
    output = json.loads(tool._run())
    jobs += 1
    took = time.monotonic() - t0
    shown = {k: v for k, v in output.items() if k not in ("stdout", "stderr", "stdout_tail", "files_created")}
    print("  tool result: " + json.dumps(shown, indent=1, default=str)[:3000].replace("\n", "\n  "))
    out = PROJECT / "ufo/S1_LQ_RR_UFO"
    print("  files: " + ", ".join(sorted(p.name for p in out.iterdir())) if out.is_dir() else "  no output directory")
    expect(bool(output.get("ok")), f"the tool reports ok, after {took:.0f} s")
    expect(all((out / f).is_file() and (out / f).stat().st_size > 0 for f in REQUIRED_UFO_FILES),
           "the required UFO files exist: " + ", ".join(REQUIRED_UFO_FILES))
    print(f"  TIMING bridged FeynRules run: {took:.0f} s")

print(f"\nJOBS_STARTED {jobs}")
print("FAILED: " + "; ".join(failures) if failures else "all in-container checks passed")
sys.exit(1 if failures else 0)
