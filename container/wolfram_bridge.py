#!/usr/bin/env python3
"""The Mathematica bridge's helper, on the host (macOS).

The image holds no Mathematica. With the bridge on, the container's
`wolframscript` is a stand-in (`wolframscript-bridge`) that hands each call to
this helper, and the helper runs the Mac's own `wolframscript` under
`sandbox-exec`. Nearly every call carries Wolfram Language an agent wrote, so
nothing here tries to tell safe code from unsafe: a request is accepted by the
shape of its argument vector and by where its files are, and the protection
is the sandbox the Mathematica process runs in.

    wolfram_bridge.py serve --project DIR --state DIR --run-dir DIR
                            --wolframscript FILE [--feynrules DIR] [--base DIR] [--read DIR]...
                            [--max-seconds N] [--max-jobs N] [--parent PID]
    wolfram_bridge.py profile  (same options)    print the sandbox profile and exit

`serve` listens on 127.0.0.1 only, on a port of the system's choosing, and
writes `bridge.json` (port and a per-run token) and the stand-in into the run
directory, which the launcher mounts read-only in the container.

Requires: macOS with `/usr/bin/sandbox-exec`, Python 3.9 or later (standard
library only), and a licensed `wolframscript`.

One connection is one job:

    client  -> one JSON line: {"token", "argv", "cwd", "env"}
    helper  -> frames: 1 byte kind, 4 bytes length (big endian), payload
               o stdout   e stderr   x exit status (4 bytes, signed)
               r refused, or ended by the helper (payload: status, then why)

The client closing the connection ends the job: its process group is killed.
"""
from __future__ import annotations

import argparse
import fnmatch
import hmac
import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import socketserver
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
CONTAINER_HOME = "/home/phenomaton"
MAX_REQUEST_BYTES = 256 * 1024
MAX_ARGS, MAX_ARG_CHARS = 64, 16384
REFUSED, TIMED_OUT, BUSY = 126, 124, 125             # exit statuses the stand-in reports

# The three fixed `-code` probes heptapod's checks use. The third names a
# package: a context name and nothing else.
PROBES = (
    re.compile(r"\A1\+1\Z"),
    re.compile(r'\APrint\["WolframScript " <> ToString\[\$VersionNumber\]\]\Z'),
    re.compile(r'\A<< ([A-Za-z][A-Za-z0-9]{0,63})`; Print\["\1 loaded"\]\Z'),
)
# The toolkit's own driver scripts, relative to the state directory (the
# container's HOME). One path segment per pattern segment.
DRIVERS = (".toolbase/cache/heptapod/*/tools/feynrules/*.wl",)
DRIVER_ARGS = ("ModelPath", "FeynRulesPath", "OutputDir")     # first three, in this order
KEY_VALUE = re.compile(r"\A[A-Za-z][A-Za-z0-9]{0,63}=")
# The only variables a request may set for Mathematica, each with a checked value.
REQUEST_ENV = ("FEYNRULES_PATH",)
# Of the user's home, what Mathematica itself keeps. Read-only: see build_profile.
WOLFRAM_HOME_DIRS = ("Library/Wolfram", "Library/Mathematica", "Library/WolframEngine",
                     "Library/Application Support/Wolfram", "Library/Caches/Wolfram")
# The user base directories among them, one per installed version.
WOLFRAM_USER_BASES = WOLFRAM_HOME_DIRS[:3]
# What it must write there: wolframscript keeps its temporary files in the
# cache and prints nothing without it; RunProcess keeps its streams in
# ApplicationData/ProcessLink and starts no program without it.
WOLFRAM_WRITES = ("Library/Caches/Wolfram", *(f"{b}/ApplicationData/ProcessLink" for b in WOLFRAM_USER_BASES))
# And what it must not read: the owner's Wolfram account.
WOLFRAM_SECRETS = tuple(f"{b}/ApplicationData/{d}" for b in WOLFRAM_USER_BASES for d in ("Credentials", "CloudObject"))


class Refused(Exception):
    """A request the helper will not run. Mathematica is not started."""


@dataclass
class Config:
    project: Path
    state: Path
    wolframscript: Path
    feynrules: Path | None = None
    base: Path | None = None                             # Mathematica's base directory: the image's FeynCalc, in Applications/
    reads: list = field(default_factory=list)            # further read-only directories (add-on packages)
    home: Path = field(default_factory=lambda: Path(os.path.realpath(Path.home())))
    container_home: str = CONTAINER_HOME
    temp: list = field(default_factory=list)             # where temporary files may be written
    max_seconds: int = 1800
    max_jobs: int = 8
    kernel: str | None = None                            # WOLFRAMSCRIPT_KERNELPATH, the owner's choice

    def __post_init__(self) -> None:
        real = lambda p: Path(os.path.realpath(p))
        self.project, self.state, self.home = real(self.project), real(self.state), real(self.home)
        self.wolframscript = Path(self.wolframscript)
        self.feynrules = real(self.feynrules) if self.feynrules else None
        self.base = real(self.base) if self.base else None
        self.reads = [real(p) for p in self.reads]
        self.temp = [real(p) for p in self.temp]
        for p in [self.project, self.state, self.home, self.wolframscript, self.feynrules, self.base, *self.reads, *self.temp]:
            if p is not None and (not p.is_absolute() or re.search(r'[\x00-\x1f"\\]', str(p))):
                raise ValueError(f"{p!r}: not a path the sandbox profile can name")
        if self.project in (Path("/"), self.home) or inside(self.home, self.project):
            raise ValueError(f"{self.project} is not a directory of the project's own")
        if inside(self.state, self.project) or inside(self.project, self.state):
            raise ValueError("the state directory and the project must be apart")


@dataclass
class Job:
    argv: list            # for the real wolframscript, after its own name
    cwd: Path
    env: dict
    toolkit: Path | None  # the driver's directory, readable for this job only


def front_end_rule(ws: Path) -> list:
    """Keep the kernel from starting Mathematica's front end (the application itself), which it
    does for graphics export and notebook functions. Under this profile the front end cannot
    register with the window server and aborts: the user gets a crash report each time and the
    job hangs until it is killed. Refused, there is no crash report; the kernel still waits for a
    front end that will not come, so such a call ends at the caller's time limit: graphics are
    made with the figure tools, not exported from Mathematica here. The front end is the
    application bundle's own executable."""
    import plistlib

    out = []
    for app in [a for a in ws.parents if a.suffix == ".app"]:
        try:
            name = plistlib.loads((app / "Contents" / "Info.plist").read_bytes()).get("CFBundleExecutable")
        except (OSError, ValueError):
            continue
        if isinstance(name, str) and name and "/" not in name:
            out.append(f"(deny process-exec (literal {quote(app / 'Contents' / 'MacOS' / name)}))")
    return out


def inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def real_path(value: object, what: str) -> Path:
    """An absolute path with every link and `..` resolved, as the file system
    has it now. Containment is always checked on this, never on the text."""
    if not isinstance(value, str) or not value.startswith("/") or "\0" in value:
        raise Refused(f"{what} is not an absolute path")
    return Path(os.path.realpath(value))


def to_host(path: str, cfg: Config) -> str:
    """The one translation: a path under the container's HOME is the same
    file under the state directory here. Every other path is the same on both
    sides, since the project and FeynRules are mounted at their host paths."""
    home = cfg.container_home.rstrip("/")
    if path == home or path.startswith(home + "/"):
        return str(cfg.state) + path[len(home):]
    return path


def is_driver(path: Path, cfg: Config) -> bool:
    if not inside(path, cfg.state) or not path.is_file():
        return False
    parts = path.relative_to(cfg.state).parts
    return any(len(parts) == len(pat) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts, pat))
               for pat in (tuple(d.split("/")) for d in DRIVERS))


def validate(request: object, cfg: Config) -> Job:
    """Accept a request by its shape, or raise Refused.

      -code PROBE                               one of the three fixed probes
      -f SCRIPT                                 a script inside the project
      -f DRIVER ModelPath=.. FeynRulesPath=.. OutputDir=.. [Key=value ...]
                                                a toolkit driver; the model and the
                                                output directory inside the project
    """
    if not isinstance(request, dict):
        raise Refused("the request is not an object")
    argv, env = request.get("argv"), request.get("env") or {}
    if (not isinstance(argv, list) or not 2 <= len(argv) <= MAX_ARGS
            or not all(isinstance(a, str) and len(a) <= MAX_ARG_CHARS and "\0" not in a for a in argv)):
        raise Refused("the arguments are not a short list of strings")
    cwd = real_path(request.get("cwd"), "the working directory")
    if not inside(cwd, cfg.project) or not cwd.is_dir():
        raise Refused("the working directory is not inside the project")
    if not isinstance(env, dict):
        raise Refused("the environment is not an object")
    out_env = {}
    for name in REQUEST_ENV:
        if name in env:
            if cfg.feynrules is None or real_path(env[name], name) != cfg.feynrules:
                raise Refused(f"{name} is not the FeynRules directory this bridge was started with")
            out_env[name] = str(cfg.feynrules)

    if argv[0] == "-code":
        if len(argv) != 2 or not any(p.match(argv[1]) for p in PROBES):
            raise Refused("-code runs only the fixed probes; put the code in a script inside the project")
        return Job(["-code", argv[1]], cwd, out_env, None)
    if argv[0] != "-f":
        raise Refused(f"only `-f SCRIPT` and the fixed `-code` probes are run, not {argv[0][:40]!r}")

    script = real_path(to_host(argv[1], cfg) if isinstance(argv[1], str) else argv[1], "the script")
    if len(argv) == 2:
        if not inside(script, cfg.project) or not script.is_file():
            raise Refused("the script is not a file inside the project")
        return Job(["-f", str(script)], cwd, out_env, None)

    if not is_driver(script, cfg):
        raise Refused("only a toolkit driver takes arguments, and the script is not one")
    rest = argv[2:]
    if len(rest) < 3 or [a.split("=", 1)[0] for a in rest[:3]] != list(DRIVER_ARGS) or not all("=" in a for a in rest[:3]):
        raise Refused("a driver's first arguments are ModelPath=, FeynRulesPath= and OutputDir=")
    model = real_path(rest[0].split("=", 1)[1], "ModelPath")
    if not inside(model, cfg.project) or not model.is_file():
        raise Refused("ModelPath is not a file inside the project")
    fr = rest[1].split("=", 1)[1]
    if fr and (cfg.feynrules is None or real_path(fr, "FeynRulesPath") != cfg.feynrules):
        raise Refused("FeynRulesPath is not the FeynRules directory this bridge was started with")
    out = real_path(rest[2].split("=", 1)[1], "OutputDir")
    if not inside(out, cfg.project):
        raise Refused("OutputDir is not inside the project")
    extras = rest[3:]
    if not all(KEY_VALUE.match(a) for a in extras):
        raise Refused("a driver's further arguments are Key=value")
    if {a.split("=", 1)[0] for a in extras} & set(DRIVER_ARGS):
        raise Refused("a driver's path arguments are given once")
    return Job(["-f", str(script), f"ModelPath={model}", f"FeynRulesPath={cfg.feynrules if fr else ''}",
                f"OutputDir={out}", *extras], cwd, out_env, script.parent)


# ── the sandbox ─────────────────────────────────────────────────────────────

def quote(path: object) -> str:
    return '"' + str(path) + '"'                          # Config refuses a path with a quote or backslash


def build_profile(cfg: Config, toolkit: Path | None = None) -> str:
    """The `sandbox-exec` profile one Mathematica job runs under.

    Network: loopback only (wolframscript and its kernel talk over it).
    Writing: the project, temporary files, wolframscript's cache and
    RunProcess's streams, nothing else. Mathematica's own folders in the home
    (`~/Library/Wolfram`, `~/Library/Mathematica`) are otherwise read-only: a
    kernel start-up file or an autoloaded paclet written there would run,
    unconfined, the next time the owner opens Mathematica.
    Reading: nothing under /Users or /Volumes, or of the state directory (the
    engine logins are there), but the project, FeynRules, the toolkit driver's
    directory, Mathematica's own folders, and the directories named with
    --read. System locations stay readable.
    Leaving by another door: no Apple events, no launching through
    LaunchServices or launchd, no keychain, no signals to or inspection of
    processes outside the sandbox.
    """
    wolfram = [cfg.home / d for d in WOLFRAM_HOME_DIRS]
    reads = [cfg.project, *([cfg.feynrules] if cfg.feynrules else []), *([cfg.base] if cfg.base else []),
             *([toolkit] if toolkit else []),
             *wolfram, *cfg.reads]
    ws = Path(os.path.realpath(cfg.wolframscript))
    denied = [Path("/Users"), Path("/Volumes"), cfg.state]
    if any(inside(ws, d) for d in denied):                # an install in the home directory
        reads.append(ws.parent)
    # Reaching an allowed directory means looking up each directory above it.
    above = sorted({a for r in reads for a in r.parents if any(inside(a, d) for d in denied)}
                   | {d for d in denied[:2]})
    lines = [
        "(version 1)",
        "(allow default)",
        "",
        "; network: loopback only",
        "(deny network*)",
        '(allow network-outbound (remote ip "localhost:*"))',
        '(allow network-inbound (local ip "localhost:*"))',
        '(allow network-bind (local ip "localhost:*"))',
        "",
        "; writing: the project, temporary files, wolframscript's cache and RunProcess's streams",
        "(deny file-write*)",
        "(allow file-write*",
        f"  (subpath {quote(cfg.project)})",
        *[f"  (subpath {quote(t)})" for t in cfg.temp],
        *[f"  (subpath {quote(cfg.home / w)})" for w in WOLFRAM_WRITES],
        '  (literal "/dev/null") (literal "/dev/zero") (literal "/dev/tty") (literal "/dev/dtracehelper")',
        '  (regex #"^/dev/ttys[0-9]+$") (regex #"^/dev/fd/[0-9]+$"))',
        "",
        "; reading: not the home directories, other volumes or the state directory ...",
        "(deny file-read*",
        *[f"  (subpath {quote(d)})" for d in denied],
        ")",
        "; ... but the way to, and the contents of, what Mathematica needs",
        "(allow file-read-metadata",
        *[f"  (literal {quote(a)})" for a in above],
        ")",
        "(allow file-read*",
        *[f"  (subpath {quote(r)})" for r in reads],
        ")",
        "; ... and not the owner's Wolfram account",
        "(deny file-read*",
        *[f"  (subpath {quote(cfg.home / w)})" for w in WOLFRAM_SECRETS],
        ")",
        "",
        "; no other way out",
        "(deny appleevent-send)",
        "(deny lsopen)",
        "(deny job-creation)",
        "(deny mach-lookup",
        '  (global-name "com.apple.SecurityServer")',
        '  (global-name "com.apple.securityd.xpc")',
        '  (global-name "com.apple.secd")',
        '  (global-name "com.apple.coreservices.appleevents")',
        '  (global-name "com.apple.coreservices.launchservicesd")',
        '  (global-name "com.apple.coreservices.quarantine-resolver")',
        '  (global-name "com.apple.pasteboard.1")',
        '  (global-name "com.apple.tccd")',
        '  (global-name "com.apple.tccd.system"))',
        *front_end_rule(ws),
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        "(deny process-info*)",
        "(allow process-info* (target same-sandbox))",
        "",
    ]
    return "\n".join(lines)


def clean_env(cfg: Config, job_env: dict) -> dict:
    """What Mathematica is started with: nothing of the helper's own
    environment (no keys, no tokens), only what it needs to find its licence
    and its temporary directory."""
    import pwd

    user = pwd.getpwuid(os.getuid()).pw_name
    env = {"HOME": str(cfg.home), "USER": user, "LOGNAME": user, "SHELL": "/bin/sh",
           "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
           "TMPDIR": str(cfg.temp[-1]) + "/" if cfg.temp else "/tmp"}
    if cfg.kernel:
        env["WOLFRAMSCRIPT_KERNELPATH"] = cfg.kernel
    if cfg.base:
        # Its Applications/ joins $Path after the owner's own, so a FeynCalc they installed is the one loaded.
        env["MATHEMATICA_BASE"] = env["WOLFRAM_BASE"] = str(cfg.base)
    env.update(job_env)
    return env


def command(cfg: Config, job: Job) -> list:
    return [SANDBOX_EXEC, "-p", build_profile(cfg, job.toolkit), str(cfg.wolframscript), *job.argv]


# ── running jobs ────────────────────────────────────────────────────────────

def descendants(pid: int) -> list:
    try:
        out = subprocess.run(["/bin/ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    children: dict = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    found, stack = [], [pid]
    while stack:
        for kid in children.get(stack.pop(), []):
            found.append(kid)
            stack.append(kid)
    return found


def kill_tree(proc: subprocess.Popen) -> None:
    """Kill the job's process group, and anything descended from it that left
    the group. The job is its own session, so the group is exactly the job."""
    kids = descendants(proc.pid) if proc.poll() is None else []
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except OSError:
            pass
        if sig == signal.SIGTERM:
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
    for pid in kids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


class Bridge(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, cfg: Config, token: str, log=sys.stderr) -> None:
        self.cfg, self.token, self.log = cfg, token, log
        self.jobs: set = set()
        self.lock = threading.Lock()
        self.closing = threading.Event()
        super().__init__(("127.0.0.1", 0), Handler)       # loopback, never another interface

    def say(self, text: str) -> None:
        print(f"wolfram-bridge: {text}", file=self.log, flush=True)

    def stop_jobs(self) -> None:
        self.closing.set()
        with self.lock:
            jobs = list(self.jobs)
        for proc in jobs:                                  # all at once first: whoever stops the helper
            try:                                           # may not wait for one job after another
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
        for proc in jobs:
            kill_tree(proc)


class Handler(socketserver.BaseRequestHandler):
    server: Bridge

    def frame(self, kind: bytes, payload: bytes) -> None:
        with self.send_lock:
            try:
                self.request.sendall(kind + struct.pack(">I", len(payload)) + payload)
            except OSError:
                self.gone.set()

    def end(self, status: int, why: str) -> None:
        self.frame(b"r", struct.pack(">i", status) + why.encode())

    def read_request(self) -> object:
        self.request.settimeout(10)
        data = b""
        while b"\n" not in data:
            chunk = self.request.recv(65536)
            if not chunk or len(data) + len(chunk) > MAX_REQUEST_BYTES:
                raise Refused("no request, or one too large")
            data += chunk
        try:
            return json.loads(data.split(b"\n", 1)[0])
        except ValueError:
            raise Refused("the request is not JSON") from None

    def handle(self) -> None:
        srv = self.server
        self.send_lock, self.gone = threading.Lock(), threading.Event()
        try:
            request = self.read_request()
            token = request.get("token") if isinstance(request, dict) else None
            if not isinstance(token, str) or not hmac.compare_digest(token.encode(), srv.token.encode()):
                srv.say("refused: wrong token")
                return self.end(REFUSED, "wrong token")
            job = validate(request, srv.cfg)
        except Refused as exc:
            srv.say(f"refused: {exc}")
            return self.end(REFUSED, str(exc))
        except (OSError, socket.timeout):
            return
        with srv.lock:
            if srv.closing.is_set() or len(srv.jobs) >= srv.cfg.max_jobs:
                return self.end(BUSY, f"{srv.cfg.max_jobs} Mathematica jobs are already running")
            try:
                # Its own session: the process group is then exactly this job,
                # and killing the group cannot reach the helper or the launcher.
                proc = subprocess.Popen(command(srv.cfg, job), cwd=job.cwd, env=clean_env(srv.cfg, job.env),
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        start_new_session=True, close_fds=True)
            except OSError as exc:
                srv.say(f"could not start Mathematica: {exc}")
                return self.end(REFUSED, f"could not start Mathematica: {exc}")
            srv.jobs.add(proc)
        started = time.monotonic()
        srv.say(f"job {proc.pid}: {' '.join(job.argv[:2])[:200]}")
        pumps = [threading.Thread(target=self.pump, args=(stream, kind), daemon=True)
                 for stream, kind in ((proc.stdout, b"o"), (proc.stderr, b"e"))]
        for t in pumps:
            t.start()
        why = None
        try:
            self.request.settimeout(None)
            while proc.poll() is None:
                if self.gone.is_set() or self.client_closed():
                    why = "the caller went away"
                elif time.monotonic() - started > srv.cfg.max_seconds:
                    why = f"ran longer than {srv.cfg.max_seconds} s"
                elif srv.closing.is_set():
                    why = "the bridge is shutting down"
                if why:
                    break
        finally:
            kill_tree(proc)                               # also sweeps a kernel that outlived a normal exit
            with srv.lock:
                srv.jobs.discard(proc)
        for t in pumps:
            t.join(timeout=5)
        took = time.monotonic() - started
        if why:
            srv.say(f"job {proc.pid}: killed, {why} ({took:.1f} s)")
            return self.end(TIMED_OUT, f"killed: {why}")
        srv.say(f"job {proc.pid}: exit {proc.returncode} ({took:.1f} s)")
        code = proc.returncode if proc.returncode >= 0 else 128 - proc.returncode
        self.frame(b"x", struct.pack(">i", code))

    def client_closed(self) -> bool:
        """Wait a moment for the client; true once it has closed or reset."""
        try:
            ready, _, _ = select.select([self.request], [], [], 0.05)
            return bool(ready) and self.request.recv(4096) == b""
        except (OSError, ValueError):
            return True

    def pump(self, stream, kind: bytes) -> None:
        while True:
            chunk = stream.read1(65536)
            if not chunk:
                return
            self.frame(kind, chunk)


# ── command line ────────────────────────────────────────────────────────────

def temp_dirs() -> list:
    """Where a macOS process writes temporary files: /private/tmp (the kernel
    does not start without it) and this user's own temporary and cache
    directories."""
    dirs = ["/private/tmp"]
    for name in ("DARWIN_USER_CACHE_DIR", "DARWIN_USER_TEMP_DIR"):
        try:
            value = subprocess.run(["/usr/bin/getconf", name], capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            value = ""
        if value.startswith("/"):
            dirs.append(value)
    return dirs


def kernel_choice(home: Path) -> str | None:
    """The kernel the owner's wolframscript is set to start: the environment's
    WOLFRAMSCRIPT_KERNELPATH, else the one in WolframScript.conf. It is read
    here and handed to the job, because wolframscript ignores a configuration
    file it cannot write, and would silently start another installed version;
    and that file is not made writable, since it names the program every later
    wolframscript of the owner's runs."""
    named = os.environ.get("WOLFRAMSCRIPT_KERNELPATH")
    if not named:
        try:
            conf = (home / "Library/Application Support/Wolfram/WolframScript/WolframScript.conf").read_text()
        except OSError:
            conf = ""
        for line in conf.splitlines():
            if line.startswith("WOLFRAMSCRIPT_KERNELPATH="):
                named = line.split("=", 1)[1].strip()
    return named if named and os.access(named, os.X_OK) else None


def watch_parent(pid: int, server: Bridge) -> None:
    """Stop when the launcher is gone, however it went."""
    while not server.closing.is_set():
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            server.say("the launcher is gone; stopping")
            os.kill(os.getpid(), signal.SIGTERM)
            return
        except PermissionError:
            pass
        time.sleep(1)


def main(argv: list | None = None) -> int:
    p = argparse.ArgumentParser(prog="wolfram_bridge.py")
    p.add_argument("action", choices=["serve", "profile"])
    p.add_argument("--project", required=True)
    p.add_argument("--state", required=True)
    p.add_argument("--wolframscript", required=True)
    p.add_argument("--feynrules")
    p.add_argument("--base")
    p.add_argument("--read", action="append", default=[])
    p.add_argument("--run-dir")
    p.add_argument("--max-seconds", type=int, default=1800)
    p.add_argument("--max-jobs", type=int, default=8)
    p.add_argument("--parent", type=int)
    args = p.parse_args(argv)

    if sys.platform != "darwin" or not os.access(SANDBOX_EXEC, os.X_OK):
        print("wolfram-bridge: the Mathematica bridge runs on macOS only (it confines Mathematica with sandbox-exec)",
              file=sys.stderr)
        return 2
    try:
        cfg = Config(project=args.project, state=args.state, wolframscript=args.wolframscript,
                     feynrules=args.feynrules, base=args.base, reads=args.read, temp=temp_dirs(),
                     max_seconds=args.max_seconds, max_jobs=args.max_jobs,
                     kernel=kernel_choice(Path(os.path.realpath(Path.home()))))
    except ValueError as exc:
        print(f"wolfram-bridge: {exc}", file=sys.stderr)
        return 2
    if not (cfg.wolframscript.is_file() and os.access(cfg.wolframscript, os.X_OK)):
        print(f"wolfram-bridge: {cfg.wolframscript} is not an executable wolframscript", file=sys.stderr)
        return 2
    for d in (cfg.feynrules, cfg.base):
        if d and not d.is_dir():
            print(f"wolfram-bridge: {d} is not a directory", file=sys.stderr)
            return 2
    if args.action == "profile":
        print(build_profile(cfg))
        return 0

    if not args.run_dir:
        p.error("serve needs --run-dir")
    run = Path(args.run_dir)
    run.mkdir(parents=True, exist_ok=True)
    os.chmod(run, 0o700)
    token = secrets.token_urlsafe(32)
    server = Bridge(cfg, token)
    port = server.server_address[1]
    shutil.copyfile(Path(__file__).resolve().parent / "wolframscript-bridge", run / "wolframscript")
    os.chmod(run / "wolframscript", 0o755)
    tmp = run / "bridge.json.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"port": port, "token": token,
                   "hosts": ["host.containers.internal", "host.docker.internal"]}, f)
    os.replace(tmp, run / "bridge.json")                  # its appearance says the helper is listening

    def stop(*_: object) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGHUP, stop)
    if args.parent:
        threading.Thread(target=watch_parent, args=(args.parent, server), daemon=True).start()
    server.say(f"listening on 127.0.0.1:{port} for {cfg.project}"
               + (f"; kernel {cfg.kernel}" if cfg.kernel else ""))
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.stop_jobs()
        server.server_close()
        # The run directory is this helper's own: nothing of it outlives the helper,
        # also when the launcher that made it was killed and cannot remove it.
        shutil.rmtree(run, ignore_errors=True)
        server.say("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
