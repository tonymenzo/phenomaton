"""container/phenomaton: `--toolkit-version` is checked against what the image
says it holds (its label) before a container is started, and handed on to the
session script. A stand-in `podman` answers the inspection and records a run."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[1] / "container" / "phenomaton"
LABEL = "heptapod=3.14.23,3.14.22;phenomaton=0.12.0"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="the launcher is a bash script")

PODMAN = """#!/bin/sh
case "$1 $2" in
  "image inspect") if [ -n "$STUB_LABEL" ]; then printf '%s\\n' "$STUB_LABEL"; else printf '<no value>\\n'; fi ;;
  *) [ "$1" = run ] && printf '%s\\n' "$*" >> "$STUB_RUNS"; exit 0 ;;
esac
"""


def launch(tmp_path: Path, *args: str, label: str = LABEL) -> tuple[subprocess.CompletedProcess, list[str]]:
    bin_dir, project = tmp_path / "bin", tmp_path / "project"
    bin_dir.mkdir(exist_ok=True)
    project.mkdir(exist_ok=True)
    stub = bin_dir / "podman"
    stub.write_text(PODMAN)
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    runs = tmp_path / "runs"
    runs.unlink(missing_ok=True)
    env = {"PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": str(tmp_path / "home"),
           "PHENOMATON_RUNTIME": "podman", "PHENOMATON_IMAGE": "phenomaton:test", "PHENOMATON_WOLFRAM": "off",
           "PHENOMATON_STATE": str(tmp_path / "state"), "PHENOMATON_PROJECT": str(project),
           "PHENOMATON_CREDENTIALS": str(tmp_path / "no-credentials.env"), "STUB_LABEL": label, "STUB_RUNS": str(runs)}
    (tmp_path / "home").mkdir(exist_ok=True)
    proc = subprocess.run(["bash", str(LAUNCHER), *args], env=env, cwd=project, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)
    return proc, runs.read_text().splitlines() if runs.is_file() else []


def test_a_version_the_image_does_not_hold_starts_no_container(tmp_path):
    proc, runs = launch(tmp_path, "up", "--toolkit-version", "heptapod=3.14.21")
    assert proc.returncode == 1 and runs == []
    assert "heptapod 3.14.21 is not held by phenomaton:test (held: 3.14.23, 3.14.22)" in proc.stderr
    proc, runs = launch(tmp_path, "up", "--toolkit-version", "sherpa=3.0.0")
    assert proc.returncode == 1 and runs == [] and "holds no toolkit named sherpa" in proc.stderr
    proc, runs = launch(tmp_path, "session", "--toolkit-version", "heptapod=3.14.21")
    assert proc.returncode == 1 and runs == [] and "is not held by" in proc.stderr


@pytest.mark.parametrize("bad", ["heptapod", "heptapod=", "=3.14.22", "heptapod=3.14.22 --privileged", "heptapod=$(id)", "a=b=c"])
def test_an_option_that_is_not_a_name_and_a_version_is_refused(tmp_path, bad):
    proc, runs = launch(tmp_path, "up", "--toolkit-version", bad)
    assert proc.returncode == 1 and runs == [] and "NAME=VERSION" in proc.stderr


def test_a_held_version_reaches_the_session_script(tmp_path):
    proc, runs = launch(tmp_path, "up", "--port", "18999", "--toolkit-version", "heptapod=3.14.22",
                        "--toolkit-version", "phenomaton=default")
    assert proc.returncode == 0, proc.stderr
    assert len(runs) == 1 and runs[0].endswith(
        "phenomaton:test phenomaton-session hub --toolkit-version heptapod=3.14.22 --toolkit-version phenomaton=default")
    proc, runs = launch(tmp_path, "up", "--port", "18999")
    assert proc.returncode == 0 and runs[0].endswith("phenomaton:test phenomaton-session hub")
    proc, runs = launch(tmp_path, "session", "--toolkit-version", "heptapod=3.14.22")
    assert proc.returncode == 0, proc.stderr
    assert runs[0].endswith("phenomaton-session provision --toolkit-version heptapod=3.14.22") and runs[1].endswith("phenomaton-session serve")


def test_an_image_without_the_label_leaves_the_check_to_the_session_script(tmp_path):
    proc, runs = launch(tmp_path, "up", "--port", "18999", "--toolkit-version", "heptapod=3.14.21", label="")
    assert proc.returncode == 0 and runs[0].endswith("hub --toolkit-version heptapod=3.14.21")
