"""The Mathematica bridge's helper (container/wolfram_bridge.py): what it
accepts, how it translates paths, the sandbox profile it writes, and how it
runs and ends a job. None of this needs Mathematica: where a job is run, a
small Python process stands in for it. The checks against a real Mathematica
are container/check-bridge.sh."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

CONTAINER = Path(__file__).resolve().parents[1] / "container"
spec = importlib.util.spec_from_file_location("wolfram_bridge", CONTAINER / "wolfram_bridge.py")
wb = importlib.util.module_from_spec(spec)
sys.modules["wolfram_bridge"] = wb
spec.loader.exec_module(wb)

VERSION_PROBE = 'Print["WolframScript " <> ToString[$VersionNumber]]'
DRIVER = ".toolbase/cache/heptapod/3.14.23/tools/feynrules/UFO_generator.wl"


@pytest.fixture
def cfg(tmp_path):
    home = tmp_path / "home"
    for d in ("proj/scripts", "proj/models", "state/.claude", "fr", "elsewhere", "Library/Wolfram"):
        (home / d).mkdir(parents=True)
    driver = home / "state" / DRIVER
    driver.parent.mkdir(parents=True)
    driver.write_text("(* driver *)\n")
    (home / "proj/scripts/a.wl").write_text("1+1\n")
    (home / "proj/models/m.fr").write_text("(* model *)\n")
    (home / "elsewhere/secret.wl").write_text("2+2\n")
    (home / "state/.claude/login.wl").write_text("3+3\n")
    (home / "fr/FeynRules.m").write_text("")
    ws = tmp_path / "wolframscript"
    ws.write_text("#!/bin/sh\n")
    return wb.Config(project=home / "proj", state=home / "state", wolframscript=ws, feynrules=home / "fr",
                     home=home, temp=[tmp_path / "tmp"])


def req(cfg, argv, cwd=None, env=None):
    return {"token": "t", "argv": argv, "cwd": str(cwd or cfg.project), "env": env or {}}


def driver_argv(cfg, **over):
    args = {"script": f"/home/phenomaton/{DRIVER}", "model": cfg.project / "models/m.fr", "fr": cfg.feynrules,
            "out": cfg.project / "ufo", "extras": ["Lagrangian=LSM + LBSM", "LoadSM=true"]}
    args.update(over)
    return ["-f", str(args["script"]), f"ModelPath={args['model']}", f"FeynRulesPath={args['fr']}",
            f"OutputDir={args['out']}", *args["extras"]]


# ── what is accepted ────────────────────────────────────────────────────────

def test_script_inside_the_project(cfg):
    job = wb.validate(req(cfg, ["-f", str(cfg.project / "scripts/a.wl")], cwd=cfg.project / "scripts"), cfg)
    assert job.argv == ["-f", str(cfg.project / "scripts/a.wl")]
    assert job.cwd == cfg.project / "scripts" and job.toolkit is None and job.env == {}


@pytest.mark.parametrize("code", ["1+1", VERSION_PROBE, '<< FeynCalc`; Print["FeynCalc loaded"]'])
def test_fixed_probes(cfg, code):
    assert wb.validate(req(cfg, ["-code", code]), cfg).argv == ["-code", code]


@pytest.mark.parametrize("code", [
    "1+2", "1+1;Run[\"id\"]", VERSION_PROBE + ";Quit[]", '<< A`; Print["B loaded"]',
    '<< A`B`; Print["A`B loaded"]', '<< "/etc/passwd"`; Print["x loaded"]', "1+1\n", ""])
def test_other_code_is_refused(cfg, code):
    with pytest.raises(wb.Refused):
        wb.validate(req(cfg, ["-code", code]), cfg)


def test_driver_with_its_arguments(cfg):
    job = wb.validate(req(cfg, driver_argv(cfg)), cfg)
    assert job.argv == ["-f", str(cfg.state / DRIVER), f"ModelPath={cfg.project / 'models/m.fr'}",
                        f"FeynRulesPath={cfg.feynrules}", f"OutputDir={cfg.project / 'ufo'}",
                        "Lagrangian=LSM + LBSM", "LoadSM=true"]
    assert job.toolkit == (cfg.state / DRIVER).parent


def test_driver_without_feynrules_path(cfg):
    assert "FeynRulesPath=" in wb.validate(req(cfg, driver_argv(cfg, fr="")), cfg).argv


@pytest.mark.parametrize("argv", [
    ["-code", "1+1", "extra"], ["-file", "x"], ["-run", "1+1"], ["-f"], ["-script", "a.wl"], ["1+1"],
    ["-f", "relative.wl"], ["-f", "/x\0y"], "-f /x", None, ["-f", 3], ["-f"] + ["a=b"] * 80])
def test_other_shapes_are_refused(cfg, argv):
    with pytest.raises(wb.Refused):
        wb.validate(req(cfg, argv), cfg)


def test_request_must_be_an_object(cfg):
    with pytest.raises(wb.Refused):
        wb.validate(["-f", "x"], cfg)


# ── where files may be ──────────────────────────────────────────────────────

def test_script_outside_the_project(cfg):
    with pytest.raises(wb.Refused, match="inside the project"):
        wb.validate(req(cfg, ["-f", str(cfg.home / "elsewhere/secret.wl")]), cfg)


def test_dotdot_out_of_the_project(cfg):
    with pytest.raises(wb.Refused):
        wb.validate(req(cfg, ["-f", str(cfg.project / "scripts/../../elsewhere/secret.wl")]), cfg)


def test_dotdot_that_stays_inside_is_resolved(cfg):
    job = wb.validate(req(cfg, ["-f", str(cfg.project / "models/../scripts/a.wl")]), cfg)
    assert job.argv == ["-f", str(cfg.project / "scripts/a.wl")]


def test_symlink_out_of_the_project(cfg):
    (cfg.project / "link.wl").symlink_to(cfg.home / "elsewhere/secret.wl")
    (cfg.project / "dir").symlink_to(cfg.home / "elsewhere")
    for path in ("link.wl", "dir/secret.wl"):
        with pytest.raises(wb.Refused):
            wb.validate(req(cfg, ["-f", str(cfg.project / path)]), cfg)


def test_script_must_exist(cfg):
    with pytest.raises(wb.Refused):
        wb.validate(req(cfg, ["-f", str(cfg.project / "scripts/none.wl")]), cfg)


def test_working_directory(cfg):
    script = ["-f", str(cfg.project / "scripts/a.wl")]
    (cfg.project / "out").symlink_to(cfg.home / "elsewhere")
    for cwd in (cfg.home, cfg.home / "elsewhere", cfg.project / "out", cfg.project / "scripts/../..",
                cfg.project / "missing", "relative"):
        with pytest.raises(wb.Refused, match="working directory"):
            wb.validate(req(cfg, script, cwd=cwd), cfg)
    with pytest.raises(wb.Refused, match="working directory"):
        wb.validate({"token": "t", "argv": script}, cfg)


def test_a_script_in_the_project_takes_no_arguments(cfg):
    with pytest.raises(wb.Refused, match="driver"):
        wb.validate(req(cfg, driver_argv(cfg, script=cfg.project / "scripts/a.wl")), cfg)


def test_driver_must_be_a_toolkit_driver(cfg):
    stray = cfg.state / ".toolbase/cache/heptapod/3.14.23/tools/feynrules/sub"
    stray.mkdir()
    (stray / "x.wl").write_text("")
    (cfg.state / DRIVER).with_name("link.wl").symlink_to(cfg.home / "elsewhere/secret.wl")
    (cfg.state / DRIVER).with_name("login.wl").symlink_to(cfg.state / ".claude/login.wl")
    for script in ("/home/phenomaton/.claude/login.wl", stray / "x.wl", cfg.home / "elsewhere/secret.wl",
                   "/home/phenomaton/" + DRIVER.replace("UFO_generator", "link"),
                   "/home/phenomaton/" + DRIVER.replace("UFO_generator", "login"),
                   "/home/phenomaton/" + DRIVER.replace("UFO_generator.wl", "feynrules.py"),
                   "/home/phenomaton/" + DRIVER.replace("UFO_generator", "missing")):
        with pytest.raises(wb.Refused, match="driver"):
            wb.validate(req(cfg, driver_argv(cfg, script=script)), cfg)


def test_driver_paths(cfg):
    (cfg.project / "out").symlink_to(cfg.home / "elsewhere")
    for over in ({"model": cfg.home / "elsewhere/secret.wl"}, {"model": cfg.project / "models/none.fr"},
                 {"model": cfg.project / "models/../../elsewhere/secret.wl"},
                 {"out": cfg.home / "elsewhere/ufo"}, {"out": cfg.project / "out/ufo"}, {"out": "ufo"},
                 {"out": cfg.project / "../elsewhere"}, {"fr": cfg.home / "elsewhere"}, {"fr": cfg.home},
                 {"extras": ["Lagrangian"]}, {"extras": ["-code=1"]}, {"extras": ["ModelPath=/etc/passwd"]},
                 {"extras": ["OutputDir=/tmp/x"]}):
        with pytest.raises(wb.Refused):
            wb.validate(req(cfg, driver_argv(cfg, **over)), cfg)
    argv = driver_argv(cfg)
    for order in ([argv[0], argv[1], argv[3], argv[2], argv[4]], argv[:4], [argv[0], argv[1], *argv[3:]]):
        with pytest.raises(wb.Refused):
            wb.validate(req(cfg, order), cfg)


def test_translation_is_by_prefix_of_the_container_home(cfg):
    assert wb.to_host("/home/phenomaton/.toolbase/x", cfg) == str(cfg.state / ".toolbase/x")
    assert wb.to_host("/home/phenomaton", cfg) == str(cfg.state)
    for same in ("/home/phenomatonx/y", "/home/other/y", str(cfg.project / "a.wl"), "/opt/home/phenomaton/x"):
        assert wb.to_host(same, cfg) == same


# ── the environment ─────────────────────────────────────────────────────────

def test_request_environment(cfg):
    script = ["-f", str(cfg.project / "scripts/a.wl")]
    job = wb.validate(req(cfg, script, env={"FEYNRULES_PATH": str(cfg.feynrules), "LD_PRELOAD": "/x",
                                            "ANTHROPIC_API_KEY": "k", "WOLFRAMSCRIPT_KERNELPATH": "/bin/sh"}), cfg)
    assert job.env == {"FEYNRULES_PATH": str(cfg.feynrules)}
    with pytest.raises(wb.Refused):
        wb.validate(req(cfg, script, env={"FEYNRULES_PATH": str(cfg.home / "elsewhere")}), cfg)
    with pytest.raises(wb.Refused):
        wb.validate(req(cfg, script, env=["FEYNRULES_PATH=/x"]), cfg)


def test_mathematica_gets_a_clean_environment(cfg, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "secret")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent")
    env = wb.clean_env(cfg, {"FEYNRULES_PATH": str(cfg.feynrules)})
    assert set(env) == {"HOME", "USER", "LOGNAME", "SHELL", "PATH", "LANG", "TMPDIR", "FEYNRULES_PATH"}
    assert env["HOME"] == str(cfg.home) and "secret" not in env.values()
    assert env["PATH"] == "/usr/bin:/bin:/usr/sbin:/sbin"


# ── the sandbox profile ─────────────────────────────────────────────────────

def section(profile: str, head: str) -> str:
    """The text of the rule that starts with `head`, to its closing line."""
    start = profile.index(head)
    return profile[start:profile.index("\n\n", start)] if "\n\n" in profile[start:] else profile[start:]


def test_profile_network_is_loopback_only(cfg):
    profile = wb.build_profile(cfg)
    assert "(deny network*)" in profile
    allows = [line for line in profile.splitlines() if line.startswith("(allow network")]
    assert allows == ['(allow network-outbound (remote ip "localhost:*"))',
                      '(allow network-inbound (local ip "localhost:*"))',
                      '(allow network-bind (local ip "localhost:*"))']
    assert "unix-socket" not in profile and "(allow network*" not in profile


def test_profile_writes(cfg):
    writes = section(wb.build_profile(cfg), "(allow file-write*")
    assert f'(subpath "{cfg.project}")' in writes
    assert f'(subpath "{cfg.temp[0]}")' in writes
    assert f'(subpath "{cfg.home}/Library/Caches/Wolfram")' in writes
    assert f'(subpath "{cfg.home}/Library/Mathematica/ApplicationData/ProcessLink")' in writes
    for kept_out in (f'"{cfg.home}")', f'"{cfg.home}/Library/Wolfram")', f'"{cfg.home}/Library/Mathematica")',
                     "Kernel", "Autoload", "Paclets", "Application Support", str(cfg.state), str(cfg.feynrules)):
        assert kept_out not in writes
    assert "(deny file-write*)" in wb.build_profile(cfg)


def test_profile_reads(cfg):
    profile = wb.build_profile(cfg, toolkit=(cfg.state / DRIVER).parent)
    denied = section(profile, "(deny file-read*")
    assert '(subpath "/Users")' in denied and '(subpath "/Volumes")' in denied
    assert f'(subpath "{cfg.state}")' in denied
    allowed = section(profile, "(allow file-read*\n")
    for path in (cfg.project, cfg.feynrules, (cfg.state / DRIVER).parent, cfg.home / "Library/Wolfram"):
        assert f'(subpath "{path}")' in allowed
    assert f'(subpath "{cfg.state}")' not in allowed and f'(subpath "{cfg.home}")' not in allowed
    # the owner's Wolfram account is taken out again, after the allow
    secrets = profile[profile.index("(allow file-read*\n"):]
    secrets = secrets[secrets.index("(deny file-read*"):]
    for path in ("Library/Wolfram/ApplicationData/Credentials", "Library/Mathematica/ApplicationData/CloudObject"):
        assert f'(subpath "{cfg.home}/{path}")' in secrets
    # the deny comes first: in a profile the later rule wins
    assert profile.index("(deny file-read*") < profile.index("(allow file-read*\n")
    assert profile.index("(deny file-write*)") < profile.index("(allow file-write*")
    # without a driver, nothing of the state directory is readable
    assert str(cfg.state / ".toolbase") not in section(wb.build_profile(cfg), "(allow file-read*\n")


def test_profile_closes_the_other_doors(cfg):
    profile = wb.build_profile(cfg)
    for rule in ("(deny appleevent-send)", "(deny lsopen)", "(deny job-creation)", "(deny signal)",
                 "(deny process-info*)", '"com.apple.SecurityServer"'):
        assert rule in profile


def test_profile_names_further_read_directories(cfg, tmp_path):
    extra = wb.Config(project=cfg.project, state=cfg.state, wolframscript=cfg.wolframscript, home=cfg.home,
                      reads=[cfg.home / "elsewhere"])
    assert f'(subpath "{cfg.home}/elsewhere")' in section(wb.build_profile(extra), "(allow file-read*\n")


def test_config_refuses_what_it_cannot_confine(cfg, tmp_path):
    base = dict(state=cfg.state, wolframscript=cfg.wolframscript, home=cfg.home)
    for project in (cfg.home, cfg.home.parent, "/", cfg.state, cfg.state / "inside", cfg.home / 'a"b'):
        with pytest.raises(ValueError):
            wb.Config(project=project, **base)
    with pytest.raises(ValueError):
        wb.Config(project=cfg.project, state=cfg.project / "state", wolframscript=cfg.wolframscript, home=cfg.home)


def test_kernel_choice_is_the_owners(tmp_path, monkeypatch):
    kernel = tmp_path / "WolframKernel"
    kernel.write_text("#!/bin/sh\n")
    kernel.chmod(0o755)
    conf = tmp_path / "Library/Application Support/Wolfram/WolframScript/WolframScript.conf"
    conf.parent.mkdir(parents=True)
    conf.write_text(f"WOLFRAMSCRIPT_CLOUDBASE=https://example.org\nWOLFRAMSCRIPT_KERNELPATH={kernel}\n")
    monkeypatch.delenv("WOLFRAMSCRIPT_KERNELPATH", raising=False)
    assert wb.kernel_choice(tmp_path) == str(kernel)
    assert wb.kernel_choice(tmp_path / "none") is None
    conf.write_text("WOLFRAMSCRIPT_KERNELPATH=/nonexistent/WolframKernel\n")
    assert wb.kernel_choice(tmp_path) is None
    monkeypatch.setenv("WOLFRAMSCRIPT_KERNELPATH", str(kernel))
    assert wb.kernel_choice(tmp_path) == str(kernel)


def test_command_is_an_argument_vector(cfg):
    job = wb.validate(req(cfg, ["-f", str(cfg.project / "scripts/a.wl")]), cfg)
    argv = wb.command(cfg, job)
    assert argv[:2] == ["/usr/bin/sandbox-exec", "-p"] and argv[2] == wb.build_profile(cfg)
    assert argv[3:] == [str(cfg.wolframscript), "-f", str(cfg.project / "scripts/a.wl")]


# ── running jobs, with a Python process in Mathematica's place ──────────────

@pytest.fixture
def bridge(cfg, tmp_path, monkeypatch):
    """A helper whose jobs are `python -c <the script's text>`."""
    monkeypatch.setattr(wb, "command", lambda c, job: [sys.executable, "-c", Path(job.argv[1]).read_text()])
    monkeypatch.setattr(wb, "clean_env", lambda c, env: dict(os.environ))
    cfg.max_seconds = 30
    server = wb.Bridge(cfg, "the-token", log=open(os.devnull, "w"))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    run = tmp_path / "run"
    run.mkdir()
    shutil.copyfile(CONTAINER / "wolframscript-bridge", run / "wolframscript")
    (run / "bridge.json").write_text(json.dumps(
        {"port": server.server_address[1], "token": "the-token", "hosts": ["127.0.0.1"]}))
    server.client = [sys.executable, str(run / "wolframscript")]
    server.run = run
    yield server
    server.stop_jobs()
    server.shutdown()
    server.server_close()


def script(cfg, text: str) -> str:
    path = cfg.project / "scripts" / "job.py"
    path.write_text(text)
    return str(path)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def gone(pid: int, within: float = 10) -> bool:
    end = time.monotonic() + within
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not alive(pid)


def test_listens_on_loopback_only(bridge):
    assert bridge.server_address[0] == "127.0.0.1"


def test_output_and_exit_status_come_back(bridge, cfg):
    text = "import sys; print('to stdout'); print('to stderr', file=sys.stderr); sys.exit(3)"
    done = subprocess.run([*bridge.client, "-f", script(cfg, text)], cwd=cfg.project, capture_output=True, text=True)
    assert (done.returncode, done.stdout, done.stderr) == (3, "to stdout\n", "to stderr\n")


def test_output_arrives_while_the_job_runs(bridge, cfg):
    text = "import time; print('first', flush=True); time.sleep(30)"
    client = subprocess.Popen([*bridge.client, "-f", script(cfg, text)], cwd=cfg.project, stdout=subprocess.PIPE)
    assert client.stdout.readline() == b"first\n"
    client.kill()
    client.wait()


def test_wrong_token_starts_nothing(bridge, cfg):
    (bridge.run / "bridge.json").write_text(json.dumps(
        {"port": bridge.server_address[1], "token": "another", "hosts": ["127.0.0.1"]}))
    marker = cfg.project / "ran"
    done = subprocess.run([*bridge.client, "-f", script(cfg, f"open({str(marker)!r}, 'w')")], cwd=cfg.project,
                          capture_output=True, text=True)
    assert done.returncode == wb.REFUSED and "wrong token" in done.stderr and not marker.exists()


def test_refusal_reaches_the_caller_and_starts_nothing(bridge, cfg):
    done = subprocess.run([*bridge.client, "-code", "Run[\"id\"]"], cwd=cfg.project, capture_output=True, text=True)
    assert done.returncode == wb.REFUSED and "fixed probes" in done.stderr and not bridge.jobs


def test_killing_the_caller_kills_the_job_and_its_children(bridge, cfg):
    pids = cfg.project / "pids"
    text = ("import os, subprocess, sys, time\n"
            "kid = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])\n"
            f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{kid.pid}}')\n"
            "time.sleep(300)\n")
    client = subprocess.Popen([*bridge.client, "-f", script(cfg, text)], cwd=cfg.project)
    end = time.monotonic() + 10
    while not (pids.exists() and len(pids.read_text().split()) == 2) and time.monotonic() < end:
        time.sleep(0.05)
    job, kid = (int(p) for p in pids.read_text().split())
    assert alive(job) and alive(kid)
    client.kill()                                         # SIGKILL: the stand-in cannot clean up itself
    client.wait()
    assert gone(job) and gone(kid)


def test_a_job_that_runs_too_long_is_killed(bridge, cfg):
    bridge.cfg.max_seconds = 1
    done = subprocess.run([*bridge.client, "-f", script(cfg, "import time; time.sleep(300)")], cwd=cfg.project,
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == wb.TIMED_OUT and "ran longer" in done.stderr


def test_shutdown_kills_running_jobs(bridge, cfg):
    pid_file = cfg.project / "pid"
    text = f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(300)"
    client = subprocess.Popen([*bridge.client, "-f", script(cfg, text)], cwd=cfg.project, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 10
    while not (pid_file.exists() and pid_file.read_text()) and time.monotonic() < end:
        time.sleep(0.05)
    pid = int(pid_file.read_text())
    bridge.stop_jobs()
    assert gone(pid)
    assert client.wait(timeout=10) == wb.TIMED_OUT


def test_several_jobs_at_once_and_a_limit(bridge, cfg):
    bridge.cfg.max_jobs = 2
    text = "import time; print('up', flush=True); time.sleep(300)"
    path = script(cfg, text)
    running = [subprocess.Popen([*bridge.client, "-f", path], cwd=cfg.project, stdout=subprocess.PIPE)
               for _ in range(2)]
    assert all(p.stdout.readline() == b"up\n" for p in running)
    extra = subprocess.run([*bridge.client, "-f", path], cwd=cfg.project, capture_output=True, text=True)
    assert extra.returncode == wb.BUSY
    for p in running:
        p.kill()
        p.wait()


def test_the_images_feyncalc_is_readable_and_is_mathematicas_base_directory(cfg):
    base = wb.Config(project=cfg.project, state=cfg.state, wolframscript=cfg.wolframscript, home=cfg.home,
                     base=cfg.home / "elsewhere")
    assert f'(subpath "{cfg.home}/elsewhere")' in section(wb.build_profile(base), "(allow file-read*\n")
    assert f'"{cfg.home}/elsewhere"' not in section(wb.build_profile(base), "(allow file-write*")
    env = wb.clean_env(base, {})
    assert env["MATHEMATICA_BASE"] == env["WOLFRAM_BASE"] == str(cfg.home / "elsewhere")
    assert "MATHEMATICA_BASE" not in wb.clean_env(cfg, {})
