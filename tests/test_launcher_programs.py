"""container/phenomaton: a program of the user's own (`--program KEY=PATH`,
or PHENOMATON_PROGRAM_<KEY> in container.env) is checked on the host, mounted
read-only at its own path, and named to the session script; and
`phenomaton toolkit` hands a source the user gave to the image. A stand-in
`podman` records what would be run, and a stand-in `uname` says which
platform this is."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[1] / "container" / "phenomaton"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="the launcher is a bash script")

PODMAN = """#!/bin/sh
case "$1 $2" in
  "image inspect") printf '<no value>\\n' ;;
  *) [ "$1" = run ] && printf '%s\\n' "$*" >> "$STUB_RUNS"; exit 0 ;;
esac
"""


class Host:
    def __init__(self, tmp: Path, system: str = "Linux"):
        self.tmp, self.system = tmp.resolve(), system
        for d in ("bin", "project", "home", "config/phenomaton", "progs"):
            (self.tmp / d).mkdir(parents=True, exist_ok=True)
        for name, text in (("podman", PODMAN), ("uname", '#!/bin/sh\nprintf \'%s\\n\' "$STUB_UNAME"\n')):
            f = self.tmp / "bin" / name
            f.write_text(text)
            f.chmod(f.stat().st_mode | stat.S_IXUSR)
        self.project, self.progs = self.tmp / "project", self.tmp / "progs"
        self.env: dict[str, str] = {}                 # added to the launcher's environment

    def program(self, rel: str, file: bool = False) -> Path:
        p = self.progs / rel
        (p.parent if file else p).mkdir(parents=True, exist_ok=True)
        if file:
            p.write_text("#!/bin/sh\n")
        return p

    def settings(self, text: str) -> None:
        (self.tmp / "config" / "phenomaton" / "container.env").write_text(text)

    def run(self, *args: str) -> tuple[subprocess.CompletedProcess, list[str]]:
        runs = self.tmp / "runs"
        runs.unlink(missing_ok=True)
        env = {"PATH": f"{self.tmp / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": str(self.tmp / "home"),
               "XDG_CONFIG_HOME": str(self.tmp / "config"), "PHENOMATON_RUNTIME": "podman", "PHENOMATON_IMAGE": "phenomaton:test",
               "PHENOMATON_WOLFRAM": "off", "PHENOMATON_STATE": str(self.tmp / "state"), "PHENOMATON_PROJECT": str(self.project),
               "PHENOMATON_CREDENTIALS": str(self.tmp / "none.env"), "STUB_RUNS": str(runs), "STUB_UNAME": self.system, **self.env}
        proc = subprocess.run(["bash", str(LAUNCHER), *args], env=env, cwd=self.project, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)
        return proc, runs.read_text().splitlines() if runs.is_file() else []


def mounts(run: str) -> list[str]:
    words = run.split(" ")
    return [words[i + 1] for i, w in enumerate(words) if w == "-v"]


def test_a_program_of_your_own_is_mounted_read_only_and_named_to_the_session(tmp_path):
    host = Host(tmp_path)
    mg5 = host.program("MG5_aMC")
    proc, runs = host.run("doctor", "--program", f"mg5_path={mg5}")
    assert proc.returncode == 0, proc.stderr
    assert f"{mg5}:{mg5}:ro" in mounts(runs[0]) and f"-e PHENOMATON_PROGRAMS=mg5_path={mg5} " in runs[0]
    # anywhere on the line, in either form, and for the page as for one command
    proc, runs = host.run(f"--program=mg5_path={mg5}", "up", "--port", "18999")
    assert proc.returncode == 0 and f"{mg5}:{mg5}:ro" in mounts(runs[0]) and runs[0].endswith("phenomaton-session hub")
    # nothing named: nothing mounted, nothing said
    proc, runs = host.run("doctor")
    assert "PHENOMATON_PROGRAMS" not in runs[0] and not any(str(host.progs) in m for m in mounts(runs[0]))


def test_programs_kept_in_the_settings_file_and_one_run_overriding_one(tmp_path):
    host = Host(tmp_path)
    mg5, other, pythia = host.program("MG5_aMC"), host.program("MG5_dev"), host.program("pythia8")
    host.settings(f"PHENOMATON_PROGRAM_MG5_PATH={mg5}\nPHENOMATON_PROGRAM_PYTHIA_PATH=\"{pythia}\"\nPHENOMATON_PROGRAM_NOT_A_KEY=/x\n")
    proc, runs = host.run("doctor")
    assert proc.returncode == 0, proc.stderr
    assert f"-e PHENOMATON_PROGRAMS=mg5_path={mg5};pythia_path={pythia} " in runs[0]
    assert {f"{mg5}:{mg5}:ro", f"{pythia}:{pythia}:ro"} <= set(mounts(runs[0]))
    proc, runs = host.run("doctor", "--program", f"mg5_path={other}")
    assert f"-e PHENOMATON_PROGRAMS=pythia_path={pythia};mg5_path={other} " in runs[0]
    assert f"{other}:{other}:ro" in mounts(runs[0]) and f"{mg5}:{mg5}:ro" not in mounts(runs[0])


def test_what_is_mounted_for_a_program_that_is_one_file(tmp_path):
    host = Host(tmp_path)
    form = host.program("form-5/form", file=True)
    ws = host.program("Wolfram/14.1/Executables/wolframscript", file=True)
    proc, runs = host.run("doctor", "--program", f"form_path={form}", "--program", f"wolframscript_path={ws}")
    assert proc.returncode == 0, proc.stderr
    assert f"{form.parent}:{form.parent}:ro" in mounts(runs[0])                    # the directory holding it
    assert f"{ws.parent.parent}:{ws.parent.parent}:ro" in mounts(runs[0])          # the installation, not Executables alone
    assert f"form_path={form};wolframscript_path={ws}" in runs[0]


def test_a_path_that_must_not_be_mounted_is_refused_before_anything_runs(tmp_path):
    host = Host(tmp_path)
    mg5 = host.program("MG5_aMC")
    inside = host.project / "mg5"
    inside.mkdir()
    (host.tmp / "state").mkdir()
    for option, says in (
        (f"mg5={mg5}", "not one of HEPTAPOD's program settings"),
        ("mg5_path=relative/MG5", "give the full path"),
        (f"mg5_path={host.progs / 'absent'}", "does not exist"),
        ("mg5_path", "KEY=PATH"),
        (f"mg5_path={host.tmp / 'home'}", "your home directory"),
        (f"mg5_path={host.tmp}", "your home directory"),               # it holds the home, the project and the state
        (f"mg5_path={inside}", "inside the project or the state directory"),
        (f"mg5_path={host.project}", "this project"),
        ("mg5_path=/", "top-level directory"),
        ("mg5_path=/usr", "top-level directory"),
        ("mg5_path=/usr/bin", "would hide the image's own files"),
        ("form_path=/usr/bin/env", "would hide the image's own files"),
    ):
        proc, runs = host.run("doctor", "--program", option)
        assert proc.returncode == 1 and runs == [], (option, proc.stderr)
        assert says in proc.stderr, (option, proc.stderr)
    proc, runs = host.run("doctor", "--program")
    assert proc.returncode == 1 and "KEY=PATH" in proc.stderr
    host.settings(f"PHENOMATON_PROGRAM_MG5_PATH={host.progs / 'absent'}\n")
    proc, runs = host.run("up")
    assert proc.returncode == 1 and runs == [] and "PHENOMATON_PROGRAM_MG5_PATH" in proc.stderr and "does not exist" in proc.stderr


def test_on_a_mac_only_data_can_be_yours(tmp_path):
    host = Host(tmp_path, system="Darwin")
    store = host.program("backgrounds")
    proc, runs = host.run("doctor", "--program", f"background_store={store}")
    assert proc.returncode == 0, proc.stderr
    assert f"{store}:{store}:ro" in mounts(runs[0]) and f"PHENOMATON_PROGRAMS=background_store={store}" in runs[0]
    for key, says in (("mg5_path", "MadGraph compiles into its own tree"), ("pythia_path", "built for macOS"),
                      ("delphes_path", "built for macOS"), ("form_path", "built for macOS"), ("looptools_path", "built for macOS"),
                      ("rivet_path", "built for macOS"), ("sherpa_path", "built for macOS"),
                      ("wolframscript_path", "through the bridge"), ("feynrules_path", "through the bridge")):
        proc, runs = host.run("doctor", "--program", f"{key}={host.program(key)}")
        assert proc.returncode == 1 and runs == [] and says in proc.stderr, (key, proc.stderr)


def test_natively_a_program_is_not_mounted(tmp_path):
    host = Host(tmp_path)
    proc, runs = host.run("doctor", "--native", "--program", f"mg5_path={host.program('MG5_aMC')}")
    assert proc.returncode == 1 and runs == []


def test_a_toolkit_of_your_own_is_handed_to_the_image_read_only(tmp_path):
    host = Host(tmp_path)
    kit = host.tmp / "kits" / "mykit"
    kit.mkdir(parents=True)
    tarball = host.tmp / "kits" / "mykit-0.1.0.tar.gz"
    tarball.write_bytes(b"")
    proc, runs = host.run("toolkit", "add", str(tarball))
    assert proc.returncode == 0, proc.stderr
    assert f"{tarball}:/import:ro" in mounts(runs[0])
    assert runs[0].endswith("phenomaton-session toolkit add --source-name mykit-0.1.0.tar.gz")
    proc, runs = host.run("toolkit", "add", str(kit))
    assert f"{kit}:/import:ro" in mounts(runs[0]) and runs[0].endswith("toolkit add --source-name mykit")
    proc, runs = host.run("toolkit", "list")
    assert runs[0].endswith("phenomaton-session toolkit list")
    proc, runs = host.run("toolkit", "remove", "mykit@0.1.0")
    assert runs[0].endswith("phenomaton-session toolkit remove mykit@0.1.0")
    for args, says in ((("toolkit", "add", str(host.tmp / "kits" / "absent.tar.gz")), "not found"),
                       (("toolkit", "add", str(host.tmp / "bin" / "podman")), "not a directory or a .tar.gz"),
                       (("toolkit", "add"), "TARBALL-OR-DIRECTORY"), (("toolkit", "add", str(kit), str(kit)), "one tarball or directory"),
                       (("toolkit", "remove"), "NAME"), (("toolkit", "install", "x"), "toolkit list | add")):
        proc, runs = host.run(*args)
        assert proc.returncode != 0 and runs == [] and says in proc.stderr, (args, proc.stderr)


def test_the_page_lists_added_toolkits_from_a_copy_the_agents_cannot_write(tmp_path):
    host = Host(tmp_path)
    proc, runs = host.run("up", "--port", "18999")
    assert len(runs) == 1 and "/opt/phenomaton-ext" not in runs[0]             # nothing added: the image's own extension
    record = host.tmp / "state" / ".phenomaton" / "toolkits.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text('[{"name": "mykit"}]')
    proc, runs = host.run("up", "--port", "18999")
    assert proc.returncode == 0, proc.stderr
    assert len(runs) == 2 and runs[0].endswith("phenomaton-session extension") and runs[1].endswith("phenomaton-session hub")
    written = [m for m in mounts(runs[0]) if m.endswith(":/opt/phenomaton-ext")]
    given = [m for m in mounts(runs[1]) if m.endswith(":/opt/phenomaton-ext:ro")]
    assert len(written) == 1 and given == [written[0] + ":ro"]
    where = Path(written[0].split(":")[0])
    assert not str(where).startswith((str(host.project), str(host.tmp / "state")))   # on the host, outside what agents write
    assert not where.exists()                                                       # and gone when the launcher ends


def test_with_podman_on_linux_the_user_is_named_as_well_as_kept(tmp_path):
    """Podman on Linux keeps the image's own user (root) under --userns=keep-id alone, and the image then
    refuses to start; on a Mac the ids inside are the Podman machine's, so none is named there."""
    me = f"--user {os.getuid()}:{os.getgid()}"
    _, runs = Host(tmp_path / "linux").run("doctor")
    assert "--userns=keep-id" in runs[0] and me in runs[0]
    _, runs = Host(tmp_path / "mac", system="Darwin").run("doctor")
    assert "--userns=keep-id" in runs[0] and "--user " not in runs[0]


def test_with_selinux_the_container_runs_without_the_label_separation(tmp_path):
    """Under SELinux a container cannot write a project or a state directory in a home directory,
    and the image stops with "HOME is not writable". Nothing is relabelled: the mounts are as before."""
    fs = tmp_path / "selinuxfs"
    fs.mkdir()

    def run(name, system="Linux", **env):
        host = Host(tmp_path / name, system=system)
        host.env = {"PHENOMATON_SELINUX_FS": str(fs), **env}
        return host.run("doctor")

    _, runs = run("none")
    assert "label=disable" not in runs[0]                      # no SELinux here
    (fs / "enforce").write_text("1")
    _, runs = run("linux")
    assert "--security-opt label=disable" in runs[0]
    assert not any(m.endswith((":z", ":Z")) for m in mounts(runs[0]))
    _, runs = run("mac", system="Darwin")
    assert "label=disable" not in runs[0]                      # the Podman machine's, not this Mac's
    _, runs = run("keep", PHENOMATON_SELINUX="keep")
    assert "label=disable" not in runs[0]
    proc, runs = run("bad", PHENOMATON_SELINUX="sometimes")
    assert proc.returncode != 0 and "PHENOMATON_SELINUX" in proc.stderr
    # The settings file says it too: the desktop app has no shell environment to read it from.
    host = Host(tmp_path / "file")
    host.env = {"PHENOMATON_SELINUX_FS": str(fs)}
    host.settings("PHENOMATON_SELINUX=keep\n")
    _, runs = host.run("doctor")
    assert "label=disable" not in runs[0]
