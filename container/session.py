"""What the launcher runs: inside the container (`phenomaton-session <command>`),
or on the host itself with `phenomaton ... --native`, where the tools are the
ones installed here and the agents are held to the project by their engines'
own sandboxes instead of by a container.

    provision   write the project's control files: loadouts, the toolbase
                project and the hylo configuration for this mode and engine
    serve       the session, behind hylo's browser UI
    replay      a shared record, read-only, in the same UI
    export      a finished session as a record others can replay
    loadout     export or import a curated loadout
    doctor      what works here and what is missing

The project directory is /work, or on a Mac its own path on the host
(PHENOMATON_WORK), where the Mathematica bridge needs it. Its control files (.toolbase/loadouts and
.hylo/config.yaml) are written by `provision` and then mounted read-only for
`serve`, so the agents work under a loadout and limits they cannot edit.

This script does what no tool does yet: toolbase has no packages (pinned
toolkits plus shipped loadouts) and hylo has no launcher, so the wiring between
them is written here. It should shrink as those land.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

NATIVE = os.environ.get("PHENOMATON_NATIVE") == "1"
IMAGE = Path(os.environ.get("PHENOMATON_ROOT", "/opt/phenomaton"))   # overridden only by the tests


def _image_kit() -> Path:
    """The image's default phenomaton, unpacked from its release tarball: the
    presets, the hub's extension and the shipped loadouts are read from it."""
    base = IMAGE / "toolkits" / "phenomaton"
    try:
        return base / str(json.loads((IMAGE / "image.json").read_text())["defaults"]["phenomaton"])
    except (OSError, ValueError, KeyError, TypeError):
        return base


# Native: the phenomaton checkout or installed toolkit, and the engine settings beside this file.
KIT = Path(os.environ["PHENOMATON_KIT"]) if NATIVE else _image_kit()
ENGINES = Path(os.environ["PHENOMATON_ENGINES"]) if NATIVE else IMAGE / "engines"
WORK = Path(os.environ.get("PHENOMATON_WORK", "/work")).resolve() if NATIVE else Path(os.environ.get("PHENOMATON_WORK", "/work"))
LOADOUTS = WORK / ".toolbase" / "loadouts"
CONFIG = WORK / ".hylo" / "config.yaml"
STORE = WORK / ".hylo" / "store"
# The Mathematica bridge (README, "Mathematica on a Mac"): the launcher mounts a
# stand-in wolframscript here, which hands each job to the host's Mathematica.
BRIDGE = not NATIVE and os.environ.get("PHENOMATON_WOLFRAM") == "host"
BRIDGE_DIR = Path("/opt/phenomaton-bridge")
MODES = {"autonomous": ("phenomaton", "study"), "assistant": ("phenomaton-assistant", "assistant")}
AGENTS = {"team": None, "duo": ("pair", 1), "solo": ("solo", 0)}
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
MAX_LOADOUT_BYTES = 256 * 1024


def die(msg: str) -> "None":
    sys.exit(f"phenomaton: {msg}")


def image_info() -> dict:
    """What is held here: the image's record (per toolkit, the versions it
    holds, the default first), or natively every toolkit version toolbase has
    installed on this machine."""
    if not NATIVE:
        return json.loads((IMAGE / "image.json").read_text())     # the user's own are apart: added_toolkits()
    from toolbase.envs import walk_cache

    held: dict[str, list[str]] = {}
    for entry in walk_cache():
        held.setdefault(entry.name, []).append(str(entry.version))
    return {"image": "this machine's installs", "toolkits": held}


# ── versions: a project runs on one version of each toolkit ─────────────────
#
# toolbase serves a toolkit at the version the project's active loadout pins
# (serve.yaml's `default.loadout`), not at the pins of a loadout a session is
# handed, and every session of a hub shares the project. So the version is the
# project's: chosen before the hub or a single session starts
# (`--toolkit-version NAME=VERSION`), remembered in the project, and the same
# for every session until the next start chooses otherwise. Each loadout a
# session runs under is then a copy with those pins, so its record names the
# versions it was served.

# What this project was set to and what it last ran on. It is in the project,
# which the agents of a container can write, so it is read as data: a version
# in it is used only if it is one held here, exactly as one given on the
# command line, and it can name nothing but a version.
VERSIONS_FILE = WORK / ".hylo" / "toolkit-versions.json"


def version_key(version: str) -> tuple:
    """Order versions as numbers where they are numbers: 3.14.9 before 3.14.23."""
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"[.-]", str(version)))


def held_versions() -> dict[str, list[str]]:
    """Per toolkit, every version held here, newest first."""
    held = image_info()["toolkits"]
    return {kit: sorted({str(v) for v in (have if isinstance(have, list) else [have])}, key=version_key, reverse=True)
            for kit, have in held.items()}


def default_versions() -> dict[str, str]:
    """Per toolkit, the version a project runs unless it chooses another: the
    image's defaults, which are the shipped loadouts' pins (the build checks
    it); natively those pins themselves."""
    if not NATIVE:
        info = image_info()
        return dict(info.get("defaults") or {k: v[0] for k, v in held_versions().items()})
    shipped = KIT / ".toolbase" / "loadouts" / "phenomaton.yaml"
    pins = (yaml.safe_load(shipped.read_text()) or {}).get("versions") or {} if shipped.is_file() else {}
    return {str(k): str(v) for k, v in pins.items()}


def serves_loadouts(kit: str, version: str) -> bool:
    """Natively: whether an installed version of a toolkit has every bundle
    the shipped loadouts name for it. In the image, a version is held because
    its maintainer listed it in the lock; here nobody has said so, and this is
    the part of "could the loadouts use it" that can be read off the install."""
    try:
        have = (yaml.safe_load((Path.home() / ".toolbase" / "cache" / kit / version / "toolkit.yaml").read_text())
                or {}).get("bundles") or {}
    except (OSError, yaml.YAMLError):
        return False
    need: set[str] = set()
    for f in (KIT / ".toolbase" / "loadouts").glob("*.yaml"):
        need |= set((((yaml.safe_load(f.read_text()) or {}).get("toolkits") or {}).get(kit) or {}).get("bundles") or [])
    return need <= set(have)


def version_choices() -> dict[str, list[str]]:
    """Per toolkit, the versions a project may run on, the default first:
    every toolkit the loadouts pin, with the versions held (natively, those
    installed that the shipped loadouts could use)."""
    out: dict[str, list[str]] = {}
    held = held_versions()
    for kit, default in default_versions().items():
        usable = [v for v in held.get(kit, []) if v == default or not NATIVE or serves_loadouts(kit, v)]
        if default in usable:
            out[kit] = [default, *(v for v in usable if v != default)]
    return out


def refuse_version(kit: object, version: object) -> str | None:
    """Why a project cannot run on this version of this toolkit, or None."""
    choices = version_choices()
    if NATIVE and isinstance(kit, str) and kit not in choices and kit in default_versions():
        # The usual way here: the toolkit's loadouts pin a version that was never installed.
        want = default_versions()[kit]
        return (f"{kit} {want} is not installed on this machine, and the sessions here run on it: "
                f"install it with `tb install {kit}-{want}.tar.gz` (the file is on that version's release page)")
    if not isinstance(kit, str) or kit not in choices:
        return f"{kit!r} is not a toolkit a project here can choose a version of ({', '.join(sorted(choices)) or 'none'})"
    if not isinstance(version, str) or version not in choices[kit]:
        if NATIVE and isinstance(version, str) and version in held_versions().get(kit, []):
            return f"{kit} {version} lacks a bundle the phenomaton loadouts name"
        return f"{kit} {version} is not held here (held: {', '.join(choices[kit])})"
    return None


def read_versions_file() -> dict:
    """The project's versions file: `chosen`, `ran` and `before`, each a
    mapping of toolkit to version. Anything else in it is dropped."""
    try:
        data = json.loads(VERSIONS_FILE.read_text()) if VERSIONS_FILE.stat().st_size < 65536 else {}
    except (OSError, ValueError):
        data = {}
    out = {}
    for key in ("chosen", "ran", "before"):
        block = data.get(key) if isinstance(data, dict) else None
        out[key] = ({k: v for k, v in block.items() if isinstance(k, str) and isinstance(v, str) and NAME.match(k) and NAME.match(v)}
                    if isinstance(block, dict) else {})
    return out


def write_versions_file(data: dict) -> None:
    VERSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = VERSIONS_FILE.with_name(f".{VERSIONS_FILE.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({k: v for k, v in data.items() if v}, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, VERSIONS_FILE)


def project_versions() -> tuple[dict[str, str], list[str]]:
    """The version of each toolkit this project runs on: the defaults, with
    the project's remembered choices where they are still versions held here.
    Also returns what to say about a choice that no longer is."""
    versions, notes = default_versions(), []
    for kit, version in read_versions_file()["chosen"].items():
        if refuse_version(kit, version) is None:
            versions[kit] = version
        elif kit in versions:
            notes.append(f"this project was set to {kit} {version}, which is not held here; it runs on {versions[kit]}")
    return versions, notes


def choose_versions(options: dict[str, str]) -> None:
    """Apply `--toolkit-version NAME=VERSION` to the project's remembered
    choice, before anything starts. `default`, or the default version itself,
    clears a choice. A version not held here ends the command."""
    if not options:
        return
    defaults = default_versions()
    for kit, version in options.items():
        refused = refuse_version(kit, defaults.get(kit, "") if version == "default" else version)
        if refused:
            die(refused)
    data = read_versions_file()
    for kit, version in options.items():
        if version in ("default", defaults[kit]):
            data["chosen"].pop(kit, None)
        else:
            data["chosen"][kit] = version
    write_versions_file(data)


def start_versions() -> dict[str, str]:
    """As the hub or a single session starts: the versions this project runs
    on now. A remembered choice that is no longer held is dropped, with a
    line saying so. If the project has sessions and last ran on other
    versions, that is said once, here and on the setup page (`before`, kept
    until the next start), and not asked about: the earlier sessions' records
    name the versions they ran on."""
    versions, notes = project_versions()
    data = read_versions_file()
    data["chosen"] = {k: v for k, v in data["chosen"].items() if versions.get(k) == v}
    sessions = STORE / "sessions"
    earlier = {k: v for k, v in data["ran"].items() if k in versions and versions[k] != v}
    data["before"] = earlier if earlier and sessions.is_dir() and any(sessions.iterdir()) else {}
    for kit, was in data["before"].items():
        notes.append(f"this project's earlier sessions ran on {kit} {was}; from now it runs on {kit} {versions[kit]}")
    data["ran"] = dict(versions)
    write_versions_file(data)
    for note in notes:
        print(f"phenomaton: {note}", file=sys.stderr, flush=True)
    return versions


DERIVED = "# phenomaton: this project runs on another version than the loadout pins; made again from"


def base_of(name: str) -> str:
    """The loadout a pinned copy was made from; any other loadout, itself."""
    try:
        first = (LOADOUTS / f"{name}.yaml").read_text().split("\n", 1)[0]
    except OSError:
        return name
    m = re.match(re.escape(DERIVED) + r" ([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\.yaml", first)
    return m.group(1) if m else name


def pin_versions(base: str, versions: dict | None) -> str:
    """The loadout to run under for a project on these versions: `base` itself
    when they are the ones it pins, else a copy of it with those pins, written
    beside it (a loadout's `versions:` block is how toolbase and hylo are told
    which version to serve). Raises ValueError for a version not held here:
    the versions come from a file or a command line, and are checked against
    the image, not trusted."""
    base = base_of(base)
    src = LOADOUTS / f"{base}.yaml"
    if not NAME.match(base) or not src.is_file():
        raise ValueError(f"no loadout {base!r} in this project")
    data = yaml.safe_load(src.read_text()) or {}
    pins = {str(k): str(v) for k, v in (data.get("versions") or {}).items()}
    changed = {k: v for k, v in sorted((versions or {}).items())
               if k in (data.get("toolkits") or {}) and pins.get(k) != v}
    if not changed:
        return base
    for kit, version in changed.items():
        refused = refuse_version(kit, version)
        if refused:
            raise ValueError(refused)
    name = base + "".join(f"-{kit}-{re.sub(r'[^A-Za-z0-9]', '-', v)}" for kit, v in changed.items())
    if not NAME.match(name):
        raise ValueError(f"the loadout name for these versions is too long ({name})")
    data["versions"] = {**pins, **changed}
    try:
        check_loadout(data, where=f"{name}.yaml")
    except SystemExit as exc:                              # die(): here a refusal, not the end of the hub
        raise ValueError(str(exc)) from None
    text = f"{DERIVED} {base}.yaml each time.\n" + yaml.safe_dump(data, sort_keys=False)
    dst = LOADOUTS / f"{name}.yaml"
    if not dst.is_file() or dst.read_text() != text:
        dst.write_text(text)
    return name


# What each loadout this toolkit has shipped granted, release by release: the sha256 (first
# 16 hex digits) of its `toolkits:` block, as `grant_digest` reads it. A project's copy with
# one of these grants is a copy an earlier start wrote and nobody changed, so it follows the
# toolkit; with any other grant it is the user's and is never touched. A loadout that is no
# longer shipped stays listed, so its copies can be told and removed. Every shipped loadout's
# present grant must be here (tests/test_assay_profiles.py).
SHIPPED_GRANTS = {
    "phenomaton.yaml": {"ddb6db83b01b96f7", "e8c8d4d1d8e2be42", "44d6297e302d96e6", "25b13145c8a9912b",
                        "af6cea174f4a98df", "5c7d9c0d7f8f8b39", "680c334bbb3655e9", "54f5a8d735844df7",
                        "c32adc6c4fb7324b"},
    "phenomaton-solo.yaml": {"69992fcc861ba5e9", "49061d30fe7efb8c", "568cc2f1d3ac1aaf", "4bc86cf7eb80eaf0"},
    "phenomaton-oneloop.yaml": {"bc0624af2dc19716", "54f5a8d735844df7"},      # retired in 0.13.10: its bundles are in the default
}


def grant_digest(text: str) -> str | None:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    if not isinstance(data, dict):
        return None
    return hashlib.sha256(json.dumps(data.get("toolkits"), sort_keys=True, default=str).encode()).hexdigest()[:16]


def refresh_shipped() -> None:
    """Bring the project's copies of this toolkit's loadouts up to this release:
    a copy whose grant is one an earlier release shipped is replaced by the
    present loadout, or removed when the loadout is no longer shipped. A copy
    the user changed, a loadout of their own and a pinned copy are left alone."""
    shipped = KIT / ".toolbase" / "loadouts"
    for name, grants in SHIPPED_GRANTS.items():
        dst = LOADOUTS / name
        try:
            text = dst.read_text()
        except OSError:
            continue
        if text.startswith(DERIVED) or grant_digest(text) not in grants:
            continue
        src = shipped / name
        if not src.is_file():
            dst.unlink()
        elif src.read_text() != text:
            shutil.copyfile(src, dst)


def sweep_derived() -> None:
    """Remove the copies pin_versions wrote whose versions are no longer held
    (another image, an uninstall): they are ours, and one left behind would
    fail the check every loadout of a project must pass."""
    held = held_toolkits()
    for f in LOADOUTS.glob("*.yaml"):
        text = f.read_text()
        if text.startswith(DERIVED):
            pins = (yaml.safe_load(text) or {}).get("versions") or {}
            if any(str(v) not in held.get(k, []) for k, v in pins.items()):
                f.unlink()


def activate(versions: dict[str, str]) -> str:
    """Make the project's active loadout (serve.yaml's `default.loadout`,
    whose pins are the versions toolbase serves every session here) one with
    these versions, and return its name. The loadout it was is kept as the
    base, `phenomaton` if there was none."""
    serve = WORK / ".toolbase" / "serve.yaml"
    try:
        data = yaml.safe_load(serve.read_text()) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    if not isinstance(data, dict) or not isinstance(data.get("default") or {}, dict):
        data = {}
    current = str((data.get("default") or {}).get("loadout") or "phenomaton")
    base = base_of(current) if NAME.match(current) else "phenomaton"
    sweep_derived()
    if not (LOADOUTS / f"{base}.yaml").is_file():
        base = "phenomaton"
    try:
        active = pin_versions(base, versions)
    except ValueError as exc:
        die(str(exc))
    if (data.get("default") or {}).get("loadout") != active:
        data["default"] = {**(data.get("default") or {}), "loadout": active}
        serve.parent.mkdir(parents=True, exist_ok=True)
        serve.write_text(yaml.safe_dump(data, sort_keys=False))
    return active


def toolkit_rows() -> list[tuple[str, bool, str]]:
    """The setup page's Toolkits rows, read-only: per toolkit, the version
    this project runs on, the others held here, and, once, that its earlier
    sessions ran on another. A row fails if that version is not installed
    for this user (in the image, if any version it holds is not)."""
    versions, _notes = project_versions()
    held, cache = held_versions(), Path.home() / ".toolbase" / "cache"
    before = read_versions_file()["before"]
    rows = []
    for kit, version in versions.items():
        others = [v for v in held.get(kit, []) if v != version]
        absent = ([version] if version not in held.get(kit, []) else []) if NATIVE else [
            v for v in [version, *others] if not (cache / kit / v).exists()]
        detail = version + (f" · also held: {', '.join(others)}" if others else "")
        if before.get(kit) and before[kit] != version:
            detail += f" · this project's earlier sessions ran on {before[kit]}"
        if absent:
            detail += f" · not installed: {', '.join(absent)}"
        rows.append((kit, not absent, detail))
    for name, entries in added_toolkits().items():           # the user's own, as a class apart
        for version, entry in entries.items():
            rows.append((name, not entry["problem"], f"yours \u00b7 {version}" + (f" \u00b7 it {entry['problem']}" if entry["problem"] else "")))
    return rows


def parse_versions(items: list[str] | None) -> dict[str, str]:
    """`--toolkit-version NAME=VERSION`, as a mapping. VERSION may be `default`."""
    out: dict[str, str] = {}
    for item in items or []:
        kit, sep, version = item.partition("=")
        if not sep or not NAME.match(kit) or not NAME.match(version):
            die(f"--toolkit-version takes NAME=VERSION, not {item!r}")
        out[kit] = version
    return out


PROGRAM_PATHS = ("wolframscript_path", "feynrules_path", "mg5_path", "pythia_path", "delphes_path", "rivet_path",
                 "form_path", "sherpa_path", "looptools_path", "packagex_path", "background_store")


def paths_file() -> Path:
    return Path(os.environ.get("PHENOMATON_PATHS") or Path.home() / ".config" / "phenomaton" / "paths.yaml").expanduser()


def set_native_path(key: str, value: str) -> str | None:
    """Set, or with an empty value clear, one of heptapod's program paths in
    the native paths file. Returns why it was refused, or None when written.
    The value is a path on this machine and is stored as given: it is never
    run, expanded by a shell, or created."""
    if not NATIVE:
        return "paths are fixed in the container image"
    if key not in PROGRAM_PATHS:
        return "not a path that can be set here"
    value = value.strip()
    if value:
        if any(ord(c) < 32 or ord(c) == 127 for c in value) or len(value) > 4096:
            return "not a usable path"
        target = Path(value).expanduser()
        if not target.is_absolute():
            return "give the full path"
        if not target.exists():
            return "not found"
        value = str(target)
    f = paths_file()
    try:
        data = (yaml.safe_load(f.read_text()) or {}) if f.is_file() else {}
    except (OSError, yaml.YAMLError) as exc:
        return f"{f.name} could not be read: {str(exc).splitlines()[0][:120]}"
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        return f"{f.name} is not a mapping of toolkit to its settings"
    kit = data.setdefault("heptapod", {})
    if value:
        kit[key] = value
    else:
        kit.pop(key, None)
    f.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(f.parent, 0o700)
    tmp = f.with_name(f".{f.name}.{os.getpid()}.tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=True, default_flow_style=False, width=10**6))
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)
    return None


def native_paths() -> dict:
    """Where the external programs are on this machine, per toolkit, for a
    native session: `{heptapod: {mg5_path: ..., pythia_path: ...}}` in
    PHENOMATON_PATHS (default ~/.config/phenomaton/paths.yaml). It is passed
    to toolbase for the session and leaves `tb config` as it is; without it
    the paths are whatever `tb config set` holds."""
    if not NATIVE:
        return {}
    f = paths_file()
    if not f.is_file():
        return {}
    data = yaml.safe_load(f.read_text()) or {}
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        die(f"{f}: expected a mapping of toolkit to its settings")
    return data


def bridge_paths() -> dict:
    """With the Mathematica bridge on, where heptapod finds Mathematica and
    FeynRules: the stand-in the launcher mounted, and the host's FeynRules
    directory, mounted read-only at its own path."""
    if not BRIDGE:
        return {}
    paths = {"wolframscript_path": str(BRIDGE_DIR / "wolframscript")}
    if os.environ.get("PHENOMATON_WOLFRAM_FEYNRULES"):
        paths["feynrules_path"] = os.environ["PHENOMATON_WOLFRAM_FEYNRULES"]
    if os.environ.get("PHENOMATON_WOLFRAM_PACKAGEX"):
        paths["packagex_path"] = os.environ["PHENOMATON_WOLFRAM_PACKAGEX"]
    return {"heptapod": paths}


def own_programs() -> dict[str, str]:
    """Programs of the user's own that the launcher mounted into this
    container, read-only and at their own paths, to be used in place of the
    image's: `key=path;key=path` in PHENOMATON_PROGRAMS. The launcher sets it
    from the user's settings on the host and its own command line; it is not
    read from the project or the state directory."""
    out: dict[str, str] = {}
    for item in ([] if NATIVE else os.environ.get("PHENOMATON_PROGRAMS", "").split(";")):
        key, sep, value = item.partition("=")
        if sep and key in PROGRAM_PATHS and value.startswith("/") and not any(ord(c) < 32 or ord(c) == 127 for c in value):
            out[key] = value
    return out


# What each program's directory must hold for heptapod to use it: looked for, never run.
EXPECTED = {"mg5_path": ("bin/mg5_aMC",), "feynrules_path": ("FeynRules.m",), "pythia_path": ("bin/pythia8-config",),
            "delphes_path": ("DelphesHepMC3",), "rivet_path": ("bin/rivet",), "sherpa_path": ("bin/Sherpa",),
            "form_path": ("", "form"), "looptools_path": ("lib64/libooptools.a", "lib/libooptools.a", "include/looptools.h"),
            "wolframscript_path": ("",), "packagex_path": ("OneLoop.m",), "background_store": (".",)}


# What an empty path field shows on the setup tab: the folder (or file) to point at, by a usual name.
FEYNCALC = Path("/opt/wolfram/Applications/FeynCalc")


def program_version(field: str, path: str) -> str:
    """A program's version, read from a file of its installation; "" where none says."""
    root = Path(path)
    try:
        if field == "mg5_path":
            return (root / "VERSION").read_text().splitlines()[0].replace("version = ", "").strip()
        if field == "pythia_path":
            found = re.search(r"#define PYTHIA_VERSION\s+([0-9.]+)", (root / "include/Pythia8/Pythia.h").read_text(errors="replace"))
            return found.group(1) if found else ""
        if field == "delphes_path":
            found = re.match(r"([0-9]+(?:\.[0-9]+)+):?\s*$", (root / "CHANGELOG").read_text(errors="replace").splitlines()[0])
            return found.group(1) if found else ""
        if field in ("rivet_path", "sherpa_path"):
            name = field.split("_")[0]
            for meta in sorted((root / "conda-meta").glob(f"{name}-[0-9]*.json")):
                return meta.name[len(name) + 1:].split("-")[0]
    except (OSError, IndexError):
        pass
    return ""


def image_feyncalc() -> tuple:
    """(offered, what to say): the FeynCalc this image ships for the Mathematica in use. Through
    the bridge it is offered only when the launcher gave it to the Mac's Mathematica."""
    found = re.search(r'Version\s*->\s*"([0-9.]+)"', (FEYNCALC / "PacletInfo.m").read_text(errors="replace")) \
        if (FEYNCALC / "PacletInfo.m").is_file() else None
    if not found:
        return False, "not in this image; install FeynCalc in your Mathematica for the eda and one-loop bundles"
    if BRIDGE and os.environ.get("PHENOMATON_WOLFRAM_FEYNCALC") != "image":
        return False, ("the image's is not offered to this Mac's Mathematica (PHENOMATON_FEYNCALC=off, or packages "
                       "installed for all users); a FeynCalc of your own is used")
    return True, f"{found.group(1)} \u00b7 in the image; one installed in your Mathematica takes its place"


HINTS = {"mg5_path": "path/to/MG5_aMC_vx_y_z", "feynrules_path": "path/to/FeynRules", "pythia_path": "path/to/pythia8xyz",
         "delphes_path": "path/to/Delphes-x.y.z", "rivet_path": "path/to/rivet", "sherpa_path": "path/to/sherpa",
         "form_path": "path/to/form", "looptools_path": "path/to/LoopTools/<system>",
         "wolframscript_path": "path/to/wolframscript", "packagex_path": "path/to/OneLoopFromPackageX",
         "background_store": "path/to/folder"}


def path_hint(key: str) -> str:
    """The hint for a path field: a usual name, and the file that must be in it."""
    inside = [r for r in EXPECTED.get(key, ()) if r not in ("", ".")]
    hint = HINTS.get(key, "path")
    return f"{hint}  (has {inside[0]})" if inside and "" not in EXPECTED.get(key, ()) else hint


def program_found(key: str, value: str) -> str | None:
    """What a program path lacks, or None: the file heptapod expects is there
    ('' is the path itself being a file, '.' its being a directory)."""
    p = Path(value)
    for rel in EXPECTED.get(key, ()):
        if (p.is_file() if rel == "" else p.is_dir() if rel == "." else (p / rel).is_file()):
            return None
    wanted = [r for r in EXPECTED.get(key, ()) if r not in ("", ".")]
    return ("no " + " or ".join(wanted) + " in it") if wanted else ("not a directory" if "." in EXPECTED.get(key, ()) else "not a file")


def program_paths() -> dict:
    """The programs' paths this session adds to toolbase's own configuration."""
    if NATIVE:
        return native_paths()
    mine = own_programs()
    return merge(bridge_paths(), {"heptapod": mine} if mine else {})


def image_programs() -> dict:
    """The settings the image itself provides for heptapod (where its programs are), as toolbase
    recorded them when it installed the toolkit here; {} where that cannot be read."""
    out: dict = {}
    try:
        from toolbase.envs.container import image_config_for_slot

        for slot in sorted((Path.home() / ".toolbase" / "cache" / "heptapod").iterdir()):
            out.update(image_config_for_slot(slot))
    except Exception:
        return out
    return out


# QGRAF, which MaRTIn generates its diagrams with (the martin_run and oneloop_martin bundles). Its
# licence (the header of its source file) reads "not to be redistributed without explicit
# permission", and allows it to be "downloaded, compiled, and then executed" for academic research
# and teaching. So it is not in the image: at the first start that has the network, this fetches
# the one release named here from its author's own address onto the user's machine, checks the
# archive against the sha256 below, and builds it with the image's Fortran compiler into the state
# directory, where it stays. PHENOMATON_QGRAF=off skips it. A copy of the user's own, named as a
# program path, is used in its place and nothing is fetched.
QGRAF_VERSION = "3.6.10"
QGRAF_SHA256 = "6d4b5c6eb97de1942b824d80b8cb454dd77667492d0001e3bf21e761c5702194"
QGRAF_URL = "http://qgraf.tecnico.ulisboa.pt/links/qgraf-{version}.tgz"       # served to the user "anonymous"
QGRAF_RETRY_S = 24 * 3600


def qgraf_dir() -> Path:
    return Path.home() / ".cache" / "phenomaton" / f"qgraf-{QGRAF_VERSION}"


def qgraf_built() -> Path | None:
    exe = qgraf_dir() / "qgraf"
    return exe if exe.is_file() and os.access(exe, os.X_OK) else None


def qgraf_wanted() -> bool:
    """Whether this start may fetch QGRAF: in a container, not turned off, MaRTIn in the image to
    use it, and no QGRAF already set for it."""
    if NATIVE or os.environ.get("PHENOMATON_QGRAF", "").strip().lower() in ("off", "0", "no", "false"):
        return False
    image = image_programs()
    return bool(image.get("martin_path")) and not image.get("qgraf_path") and "qgraf_path" not in own_programs()


def fortran() -> str | None:
    found = shutil.which("gfortran")
    if found:
        return found
    for cand in sorted(Path("/opt/conda/bin").glob("*-conda-linux-gnu-gfortran")):
        return str(cand)
    return None


def fetch_qgraf(*, url: str | None = None, compiler: str | None = None, say=lambda line: print(line, file=sys.stderr, flush=True)) -> Path | None:
    """QGRAF built in the state directory, fetching and building it if it is not there yet; None
    where it is not wanted or could not be had. A failure is said once and not tried again for a day:
    a start must not wait on a network that is not there."""
    done = qgraf_built()
    if done or not qgraf_wanted():
        return done
    home, mark = qgraf_dir(), qgraf_dir().with_name(f"qgraf-{QGRAF_VERSION}.failed")
    try:
        if time.time() - mark.stat().st_mtime < QGRAF_RETRY_S:
            return None
    except OSError:
        pass
    compiler = compiler or fortran()

    def failed(why: str) -> None:
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(why + "\n")
        say(f"phenomaton: QGRAF was not set up ({why}); the MaRTIn bundles stay unavailable. It is tried again tomorrow.")

    if not compiler:
        return failed("no Fortran compiler in this image")
    say(f"phenomaton: first start: fetching QGRAF {QGRAF_VERSION} from its author's site and building it here, for the MaRTIn "
        "bundles. Its licence allows academic research and teaching use only; PHENOMATON_QGRAF=off skips this.")
    import base64
    import tarfile
    import tempfile
    import urllib.request

    name = f"qgraf-{QGRAF_VERSION}.f08"
    home.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="qgraf-", dir=str(home.parent)))      # beside its place: the last step is a rename
    try:
        req = urllib.request.Request((url or QGRAF_URL).format(version=QGRAF_VERSION),
                                     headers={"Authorization": "Basic " + base64.b64encode(b"anonymous:anonymous").decode()})
        with urllib.request.urlopen(req, timeout=20) as answer:
            data = answer.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            return failed("the download is larger than QGRAF is")
        if hashlib.sha256(data).hexdigest() != QGRAF_SHA256:
            return failed("the download is not the release this version was checked with")
        (work / "qgraf.tgz").write_bytes(data)
        with tarfile.open(work / "qgraf.tgz") as tar:
            member = next((m for m in tar.getmembers() if m.name == name and m.isfile()), None)
            if member is None:
                return failed("the archive holds no source file")
            source = tar.extractfile(member).read()
        (work / name).write_bytes(source)
        # Its terms, kept beside the program: the commented header of the source.
        head = source.decode("utf-8", errors="replace").splitlines()[:60]
        (work / "LICENSE").write_text("\n".join(line[1:] for line in head if line.startswith("!")) + "\n")
        built = subprocess.run([compiler, "-O2", "-o", "qgraf", name], cwd=work, capture_output=True, text=True, timeout=900)
        if built.returncode != 0 or not (work / "qgraf").is_file():
            return failed("it did not compile: " + (built.stderr.strip().splitlines() or ["no message"])[-1][:160])
        (work / "qgraf.tgz").unlink()
        for extra in work.glob("*.mod"):
            extra.unlink()
        os.chmod(work, 0o755)
        if home.exists():
            shutil.rmtree(home)
        os.replace(work, home)
        mark.unlink(missing_ok=True)
        say(f"phenomaton: QGRAF {QGRAF_VERSION} is built in the state directory")
        return qgraf_built()
    except Exception as exc:
        return failed(str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__)
    finally:
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)


def bridge_config() -> None:
    """Keep the project's heptapod configuration in step with the bridge, so
    the page's tool picker offers the Mathematica bundles while it is on and
    not after: the two paths are written when it is on, and taken out again
    when it is off and they are still the bridge's."""
    target = WORK / ".toolbase" / "config" / "heptapod.yaml"
    held = (yaml.safe_load(target.read_text()) or {}) if target.is_file() else {}
    new = dict(held)
    # A project used earlier on the machine itself can hold that machine's program paths, which
    # here would hide the image's own programs behind directories that do not exist in the
    # container. Those are taken out (and kept beside the file, so nothing is lost); a path that
    # exists here, the bridge's, a mounted program of the user's own, and a setting the image has
    # no program for are left alone.
    if not NATIVE:
        keep = {**(bridge_paths().get("heptapod") or {}), **own_programs()}
        image = image_programs()
        gone = {k: v for k, v in held.items()
                if (k in image or k == "packagex_path" and k in keep) and isinstance(v, str) and keep.get(k) != v and not Path(v).exists()
                and v != str(BRIDGE_DIR / "wolframscript")}          # the bridge's own is handled below
        if gone:
            aside = target.with_name(".phenomaton-host-paths.json")
            try:
                was = json.loads(aside.read_text())
            except (OSError, ValueError):
                was = {}
            aside.write_text(json.dumps({**(was if isinstance(was, dict) else {}), **gone}, sort_keys=True, indent=1))
            for k in gone:
                new.pop(k)
            print(f"phenomaton: {len(gone)} program path(s) of another machine set aside in this project; the image's own are used",
                  file=sys.stderr)
    if not BRIDGE and held.get("wolframscript_path") == str(BRIDGE_DIR / "wolframscript"):
        new.pop("wolframscript_path")
        new.pop("feynrules_path", None)
    if not BRIDGE and re.search(r"/phenomaton/packagex-oneloop-[0-9.]+$", str(held.get("packagex_path", ""))):
        new.pop("packagex_path")                         # the launcher's download, for the bridge alone
    # The user's own programs, mounted for this start: written, and noted beside the file, so that
    # one written at an earlier start and not mounted now is taken out again (the image's own is
    # then used), while a path someone set here themselves is left alone.
    mine, note = own_programs(), target.with_name(".phenomaton-programs.json")
    try:
        wrote = json.loads(note.read_text())
    except (OSError, ValueError):
        wrote = {}
    for key, value in (wrote.items() if isinstance(wrote, dict) else []):
        if key in PROGRAM_PATHS and key not in mine and new.get(key) == value:
            new.pop(key)
    new.update(bridge_paths().get("heptapod") or {})
    # QGRAF built here (fetch_qgraf): written while it is there and wanted, and taken out again
    # when it is not and the path is still this one. One the user set is left alone.
    ours = str(qgraf_dir() / "qgraf")
    if not NATIVE:
        if qgraf_built() and qgraf_wanted() and not new.get("qgraf_path"):
            new["qgraf_path"] = ours
        elif new.get("qgraf_path") == ours and not (qgraf_built() and qgraf_wanted()):
            new.pop("qgraf_path")
    new.update(mine)
    if mine:
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(json.dumps(mine, sort_keys=True))
    elif note.is_file():
        note.unlink()
    if new == held:
        return
    if new:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump(new, sort_keys=True))
    else:
        target.unlink()


def bridge_reachable() -> bool:
    """Whether the helper on the host answers. No Mathematica job is started."""
    import socket

    try:
        info = json.loads((BRIDGE_DIR / "bridge.json").read_text())
    except (OSError, ValueError):
        return False
    for host in info.get("hosts") or []:
        try:
            socket.create_connection((host, int(info["port"])), timeout=5).close()
            return True
        except OSError:
            continue
    return False


def holds(held: dict, name: str, version: object) -> bool:
    have = held.get(name)
    return str(version) in have if isinstance(have, list) else str(version) == str(have)


def merge(base: dict, over: dict | None) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


# ── toolkits of the user's own ──────────────────────────────────────────────
#
# A user may add a toolbase toolkit of their own to their installation
# (`phenomaton toolkit add`, a launcher command; never an agent's, and never
# something a loadout or a record can cause). It is installed by toolbase
# beside the image's toolkits and recorded here, so that a loadout may name
# it. The record is in the state directory (natively, the user's settings),
# not in the project. In a container the agents can write the state
# directory, as they can the installs themselves, so the record is not taken
# at its word: an entry counts only while toolbase has that version installed
# and its files are the ones that were added.

ADDED_FILE = Path(os.environ.get("PHENOMATON_ADDED") or (
    Path.home() / ".config" / "phenomaton" / "toolkits.json" if NATIVE else Path.home() / ".phenomaton" / "toolkits.json"))
KIT_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
KIT_VERSION = re.compile(r"^[0-9]+(\.[0-9]+){1,3}([.-]?[a-z0-9]+)*\Z")
MAX_TOOLKIT_BYTES = 1024**3
_added: dict | None = None


def dotted_entries(root: Path) -> list[str]:
    """The entries at the top of a toolkit whose names start with a dot (.gitignore, .env.example)."""
    return sorted(p.name for p in root.iterdir() if p.name.startswith(".") and p.name != ".venv")


def tree_sha256(root: Path, dotted: list[str] | None = None) -> str:
    """One checksum for a toolkit's files: every regular file's path and
    content. In an install toolbase keeps notes of its own, and the
    environment, as entries at the top whose names start with a dot (.venv,
    .tb_meta.json, .last_used, ...): given `dotted`, the dotted entries the
    toolkit itself came with, only those are counted, so that an install's
    checksum is its source's. Python's caches are left out."""
    h = hashlib.sha256()
    for f in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = f.relative_to(root)
        if rel.parts[0] == ".venv" or (dotted is not None and rel.parts[0].startswith(".") and rel.parts[0] not in dotted):
            continue
        if "__pycache__" in rel.parts or f.suffix in (".pyc", ".pyo"):
            continue
        h.update(rel.as_posix().encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def shipped_toolkits() -> set[str]:
    """The toolkits that are phenomaton's own: a user's toolkit cannot take one of these names."""
    return {"heptapod", "phenomaton", *default_versions(), *(() if NATIVE else image_info()["toolkits"])}


def read_added() -> list[dict]:
    """The record of added toolkits, as entries with plain values; anything else in the file is dropped."""
    try:
        data = json.loads(ADDED_FILE.read_text()) if ADDED_FILE.stat().st_size < 1 << 20 else []
    except (OSError, ValueError):
        return []
    out = []
    for e in data if isinstance(data, list) else []:
        if (isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("name", "version", "sha256", "tree"))
                and KIT_NAME.match(e["name"]) and KIT_VERSION.match(e["version"])):
            out.append({**{k: str(e.get(k, "")) for k in ("name", "version", "file", "sha256", "added", "environment", "tree")},
                        "dotted": [d for d in e.get("dotted") or [] if isinstance(d, str)] if isinstance(e.get("dotted"), list) else []})
    return out


def write_added(entries: list[dict]) -> None:
    global _added
    ADDED_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ADDED_FILE.with_name(f".{ADDED_FILE.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(entries, indent=1, sort_keys=True) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ADDED_FILE)
    _added = None


def added_toolkits() -> dict[str, dict[str, dict]]:
    """The user's added toolkits, by name and version, each with `problem`:
    empty when toolbase has it installed and its files are the ones added,
    else why it does not count."""
    global _added
    if _added is None:
        _added, shipped, cache = {}, shipped_toolkits(), Path.home() / ".toolbase" / "cache"
        for e in read_added():
            slot = cache / e["name"] / e["version"]
            if e["name"] in shipped:
                problem = "has the name of one of phenomaton's own toolkits"
            elif not (slot / "toolkit.yaml").is_file():
                problem = "is not installed"
            elif tree_sha256(slot, e["dotted"]) != e["tree"]:
                problem = "has changed since it was added (add it again if the change is yours)"
            else:
                problem = ""
            _added.setdefault(e["name"], {})[e["version"]] = {**e, "problem": problem}
    return _added


def held_toolkits() -> dict[str, list[str]]:
    """Every toolkit a loadout here may name, with the versions held: the
    image's (natively, this machine's installs), and the user's added ones
    that still check out."""
    held = {k: [str(x) for x in (v if isinstance(v, list) else [v])] for k, v in image_info()["toolkits"].items()}
    for name, versions in added_toolkits().items():
        for version, entry in versions.items():
            if not entry["problem"] and version not in held.setdefault(name, []):
                held[name].append(version)
    return {k: v for k, v in held.items() if v}


def unpack_toolkit(src: Path, dest: Path) -> None:
    """Unpack a `tb export` tarball: regular files only, inside `dest`."""
    import tarfile

    dest.mkdir(parents=True)
    root, total = dest.resolve(), 0
    try:
        with tarfile.open(src, "r:gz") as tar:
            for m in tar:
                if m.isdir():
                    continue
                target = (root / m.name).resolve()
                if not m.isfile() or root not in target.parents:
                    die(f"{m.name!r} in that tarball is not a plain file inside it; not a toolkit package")
                total += m.size
                if total > MAX_TOOLKIT_BYTES:
                    die("that tarball unpacks to more than 1 GiB")
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as fh, open(target, "wb") as out:
                    shutil.copyfileobj(fh, out)
                target.chmod(0o755 if m.mode & 0o100 else 0o644)
    except (tarfile.TarError, OSError, EOFError) as exc:
        die(f"that file is not a toolkit tarball: {str(exc).splitlines()[0][:120]}")


def needs_environment(tree: Path, meta: dict) -> bool:
    """Whether a toolkit asks for Python packages of its own: a requirements
    file with anything in it, a conda environment, or a bundle with `deps`."""
    req = tree / "requirements.txt"
    lines = [l for l in req.read_text().splitlines() if l.strip() and not l.strip().startswith("#")] if req.is_file() else []
    # What every toolkit runs on, and the image's Python already has: not a reason for an environment.
    lines = [l for l in lines if re.split(r"[^A-Za-z0-9_.-]", l.strip(), maxsplit=1)[0].lower().replace("_", "-")
             not in ("orchestral-ai", "mcp", "toolbase")]
    bundles = meta.get("bundles") if isinstance(meta.get("bundles"), dict) else {}
    return bool(lines or (tree / "environment.yml").is_file()
                or any(isinstance(b, dict) and b.get("deps") for b in bundles.values()))


def cmd_toolkit(args: argparse.Namespace) -> None:
    import datetime
    import tempfile

    if args.action == "list":
        held = image_info()["toolkits"]
        if not NATIVE:
            for name, versions in held.items():
                print(f"  image  {name:<20} {', '.join(versions if isinstance(versions, list) else [versions])}")
        rows = [e for versions in added_toolkits().values() for e in versions.values()]
        for e in rows:
            print(f"  yours  {e['name']:<20} {e['version']:<10} added {e['added'] or '?'} from {e['file'] or '?'}  "
                  f"sha256 {e['sha256'][:16]}  runs on {e['environment'] or '?'}"
                  + (f"  NOT USABLE: it {e['problem']}" if e["problem"] else ""))
        if not rows:
            print("  yours  none (add one with: phenomaton toolkit add <tarball or directory>)")
        return

    if args.action == "remove":
        name, _, version = args.name.partition("@")
        if name in shipped_toolkits():
            die(f"{name} is one of phenomaton's own toolkits; it is part of the image")
        entries = read_added()
        gone = [e for e in entries if e["name"] == name and version in ("", e["version"])]
        if not gone:
            die(f"no toolkit of yours named {args.name} (see: phenomaton toolkit list)")
        for e in gone:
            slot = Path.home() / ".toolbase" / "cache" / e["name"] / e["version"]
            subprocess.run(["tb", "uninstall", f"{e['name']}@{e['version']}", "--yes"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
            if slot.exists() or slot.is_symlink():          # toolbase declined, or does not know it: the files are ours to remove
                shutil.rmtree(slot, ignore_errors=True) if slot.is_dir() and not slot.is_symlink() else slot.unlink()
            if slot.parent.is_dir() and not any(slot.parent.iterdir()):
                slot.parent.rmdir()
            print(f"removed {e['name']} {e['version']}")
        write_added([e for e in entries if e not in gone])
        return

    # add: the source is what the launcher was given on its command line, mounted read-only at
    # /import (natively, named in PHENOMATON_IMPORT). Nothing in a project or a record leads here.
    src = Path(os.environ.get("PHENOMATON_IMPORT", "/import"))
    if not src.exists():
        die("nothing to add")
    with tempfile.TemporaryDirectory(prefix="phenomaton-toolkit-") as tmp:
        if src.is_dir():
            tree, digest = src, tree_sha256(src)
        else:
            if src.stat().st_size > MAX_TOOLKIT_BYTES:
                die("that file is too large to be a toolkit")
            digest = hashlib.sha256(src.read_bytes()).hexdigest()
            tree = Path(tmp) / "kit"
            unpack_toolkit(src, tree)
            inner = [d for d in tree.iterdir() if d.is_dir()]
            if not (tree / "toolkit.yaml").is_file() and len(inner) == 1:
                tree = inner[0]                              # one directory wrapping the toolkit
        try:
            meta = yaml.safe_load((tree / "toolkit.yaml").read_text())
        except (OSError, yaml.YAMLError, UnicodeDecodeError):
            die("no readable toolkit.yaml at its root; a toolkit is a directory with one, or a `tb export` tarball of it")
        if not isinstance(meta, dict):
            die("its toolkit.yaml is not a mapping")
        name, version = meta.get("name"), meta.get("version")
        if not isinstance(name, str) or not KIT_NAME.match(name):
            die(f"its toolkit.yaml names it {name!r}; a toolkit's name is lowercase letters, digits, - and _")
        if not isinstance(version, str) or not KIT_VERSION.match(version):
            die(f"its toolkit.yaml gives the version {version!r}; quote it, and use the form 1.2.3")
        if name in shipped_toolkits():
            die(f"{name} is the name of one of phenomaton's own toolkits; a toolkit of yours needs another name")
        own_env = NATIVE or needs_environment(tree, meta)
        # With nothing to install it runs on the image's Python, and adding it needs no network. With
        # requirements, toolbase builds it an environment of its own here, in the state directory.
        cmd = ["tb", "install", str(tree), "--no-input", *([] if own_env else ["--container"])]
        dotted = dotted_entries(tree)                        # its own; any other dotted entry in the install is toolbase's
        slot = Path.home() / ".toolbase" / "cache" / name / version
        if not NATIVE and slot.is_dir() and not slot.is_symlink():
            shutil.rmtree(slot)                              # added again: the new files replace the old
        done = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=tmp)
        if done.returncode or not (slot / "toolkit.yaml").is_file():
            die(f"toolbase could not install {name} {version}"
                + (" (its requirements are downloaded, which needs the network)" if own_env and not NATIVE else "")
                + ":\n" + "\n".join((done.stdout + done.stderr).strip().splitlines()[-15:]))
        entry = {"name": name, "version": version, "file": re.sub(r"[^A-Za-z0-9_.@+-]", "_", Path(args.source_name or src.name).name)[:120],
                 "sha256": digest, "added": datetime.date.today().isoformat(),
                 "environment": ("its own environment" if own_env else "the image's Python"),
                 "dotted": dotted, "tree": tree_sha256(slot, dotted)}
    write_added([e for e in read_added() if (e["name"], e["version"]) != (name, version)] + [entry])
    print(f"added {name} {version} (sha256 {digest[:16]}; runs on {entry['environment']})\n"
          "Its tools run with the agents' reach. Use it through Manual tool curation on the page, or a loadout of your own.")


# ── the hub's extension, with the user's toolkits in the tool picker ────────

EXT_MOUNT = Path("/opt/phenomaton-ext")


def write_extension(dst: Path) -> bool:
    """hylo offers in the tool picker the toolkits its extension's manifest
    lists, which are phenomaton's two. Where the user has added toolkits,
    write to `dst` a copy of the extension that lists those as well, after the
    two, and report True; otherwise leave `dst` empty. For a container the
    launcher has this written into a directory on the host and mounts it
    read-only for the hub, since the extension holds the page's own files and
    its hook; natively it is written in the project's .hylo, which the agents'
    sandbox does not let them write."""
    names = sorted(n for n, versions in added_toolkits().items() if any(not e["problem"] for e in versions.values()))
    dst.mkdir(parents=True, exist_ok=True)
    for child in dst.iterdir():
        shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
    if not names:
        return False
    shutil.copytree(KIT / "hylo" / "web", dst, dirs_exist_ok=True)
    manifest = json.loads((dst / "manifest.json").read_text())
    listed = [str(n) for n in manifest.get("toolkits") or ["heptapod", "phenomaton"]]
    manifest["toolkits"] = listed + [n for n in names if n not in listed]
    (dst / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return True


def hub_extension() -> Path:
    """The extension the hub is started with: the toolkit's own, or the copy
    that also lists the user's toolkits."""
    own = KIT / "hylo" / "web"
    if not NATIVE:
        return EXT_MOUNT if (EXT_MOUNT / "manifest.json").is_file() else own
    dst = WORK / ".hylo" / "ext" / "phenomaton"
    return dst if write_extension(dst) else own


def cmd_extension(_args: argparse.Namespace) -> None:
    """The launcher's step before a container's hub: write the copy into the directory it mounted."""
    if NATIVE or not EXT_MOUNT.is_dir():
        die("extension is the launcher's own step, for a container")
    print("the tool picker also lists your toolkits" if write_extension(EXT_MOUNT) else "no toolkits of yours: the toolkit's own extension is used")


# ── loadouts ────────────────────────────────────────────────────────────────

def check_loadout(data: object, *, where: str) -> dict:
    """A loadout is data, and one from someone else is untrusted data. Its
    shape is checked by toolbase's own parser; beyond that it may name only
    toolkits held here (the image's, and the ones the user added), at the
    versions held, and every name in it must be a plain name. Anything else is refused, since a loadout decides
    what the agents can run."""
    from toolbase.serve.config import ServeConfigError
    from toolbase.serve.loadouts import parse_loadout

    try:
        loadout = parse_loadout(data, "loadout", Path(where), "project")
    except ServeConfigError as exc:
        die(str(exc))
    if not loadout.toolkits:
        die(f"{where}: names no toolkits")
    held = held_toolkits()

    def absent(name: str) -> str:
        broken = [f"{name} {v} {e['problem']}" for v, e in added_toolkits().get(name, {}).items() if e["problem"]]
        return (f"the toolkit {name!r}, which is not held here (held: {', '.join(sorted(held))})"
                + (f"; {'; '.join(broken)}" if broken else "")
                + ". If it is a toolkit of yours or of whoever shared this, add it first: "
                  f"phenomaton toolkit add <the tarball of {name}>")

    for name in loadout.toolkits:
        if name not in held:
            die(f"{where}: names {absent(name)}")
    for name, version in loadout.versions.items():
        if name not in held:
            die(f"{where}: pins {absent(name)}")
        if not holds(held, name, version):
            if NATIVE:
                die(f"{where}: pins {name} {version}, which is not installed here (tb install {name}@{version})")
            have = ", ".join(held[name]) if isinstance(held[name], list) else held[name]
            if name in added_toolkits():
                die(f"{where}: pins {name} {version}; you have added {name} {have}. Add that version "
                    f"(phenomaton toolkit add <the tarball of {name} {version}>), or re-pin the loadout.")
            die(f"{where}: pins {name} {version}; this image holds {name} {have}. "
                "Use the image that matches, or re-pin the loadout and check it still does what you want.")

    def names(node: object) -> None:                       # every leaf under toolkits: is a plain name
        if isinstance(node, dict):
            for key, value in node.items():
                if not isinstance(key, str) or not NAME.match(key):
                    die(f"{where}: {key!r} is not a plain name")
                names(value)
        elif isinstance(node, list):
            for item in node:
                names(item)
        elif node is not None and not (isinstance(node, str) and NAME.match(node)):
            die(f"{where}: {node!r} is not a plain name")

    names(data.get("toolkits"))
    return data


def cmd_loadout(args: argparse.Namespace) -> None:
    if args.action == "list":
        for f in sorted(LOADOUTS.glob("*.yaml")):
            print(f.stem)
        return
    if not NAME.match(args.name):
        die(f"bad loadout name {args.name!r}")
    if args.action == "export":
        src = LOADOUTS / f"{args.name}.yaml"
        if not src.is_file():
            die(f"no loadout {args.name!r} in this project (see `loadout list`)")
        data = check_loadout(yaml.safe_load(src.read_text()), where=src.name)
        out = WORK / "exports" / f"{args.name}.loadout.yaml"
        out.parent.mkdir(parents=True, exist_ok=True)
        header = (f"# phenomaton loadout {args.name!r}, exported from {image_info()['image']}.\n"
                  "# Import with: phenomaton loadout import <this file>\n")
        out.write_text(header + yaml.safe_dump(data, sort_keys=False))
        print(f"{out}\nsha256 {hashlib.sha256(out.read_bytes()).hexdigest()}")
        return
    # import: the file is mounted read-only at /import
    src = Path(os.environ.get("PHENOMATON_IMPORT", "/import"))
    if not src.is_file():
        die("nothing to import")
    if src.stat().st_size > MAX_LOADOUT_BYTES:
        die("that file is too large to be a loadout")
    try:
        data = yaml.safe_load(src.read_text())
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        die(f"not a loadout: {exc}")
    data = check_loadout(data, where="the imported file")
    dst = LOADOUTS / f"{args.name}.yaml"
    if dst.exists() and not args.replace:
        die(f"a loadout named {args.name!r} exists here; choose another name or pass --replace")
    LOADOUTS.mkdir(parents=True, exist_ok=True)
    dst.write_text(yaml.safe_dump(data, sort_keys=False))
    print(f"imported as {args.name!r}: " + ", ".join(
        f"{k} ({len((v or {}).get('bundles') or []) or 'all'} bundles)" for k, v in data["toolkits"].items()))


# ── provision ───────────────────────────────────────────────────────────────

def build_config(mode: str, agents: str, engine: str, loadout: str | None,
                 versions: dict | None = None) -> tuple[dict, str]:
    """The hylo configuration and the name of its ceiling loadout: phenomaton's
    preset for this mode and division of work, with the engine's models. A
    preset's limits are never widened. `versions` (toolkit to version) are
    the versions the project runs on, where they are not the loadout's pins."""
    engine_file = ENGINES / f"{engine}.yaml"
    if not engine_file.is_file():
        die(f"no engine {engine!r} (have: {', '.join(p.stem for p in ENGINES.glob('*.yaml'))})")
    engine_cfg = yaml.safe_load(engine_file.read_text()) or {}
    root_loadout, legacy_prompt = MODES[mode]
    preset = KIT / "hylo" / f"{mode}-{agents}.yaml"
    if preset.is_file():                                   # phenomaton 0.10 and later
        base = yaml.safe_load(preset.read_text())
        root_loadout = (base.get("toolbase") or {}).get("loadout") or "phenomaton"
    root_loadout = loadout or root_loadout
    if not (LOADOUTS / f"{root_loadout}.yaml").is_file():
        die(f"no loadout {root_loadout!r} in this project")
    try:
        root_loadout = pin_versions(root_loadout, versions)
    except ValueError as exc:
        die(str(exc))
    if preset.is_file():
        data = merge(base, engine_cfg)
        data["root"]["role_prompt"] = base["root"]["role_prompt"]
        data["root"]["toolkits"] = base["root"].get("toolkits")
        data["runtime"] = dict(base.get("runtime") or {})
        data["root"]["toolbase_loadout"] = None
    else:                                                  # runtime.yaml and system prompts
        data = merge(yaml.safe_load((KIT / "hylo" / "runtime.yaml").read_text()), engine_cfg)
        prompt = KIT / "hylo" / f"system-{legacy_prompt}.md"
        if AGENTS[agents]:
            if mode != "autonomous":
                die(f"--agents {agents} needs --mode autonomous with this phenomaton release")
            name, depth = AGENTS[agents]
            prompt = KIT / "hylo" / f"system-autonomous-{name}.md"
            data.setdefault("runtime", {}).update(max_workers=1, max_depth=depth)
        data.setdefault("root", {})["role_prompt"] = prompt.read_text()
        data["root"]["toolbase_loadout"] = root_loadout
    data.setdefault("toolbase", {}).update(loadout=root_loadout, authority="loadout")
    # Approvals: asked in the UI unless the operator chose otherwise. The
    # container bounds what an approved command can reach, not what it does.
    data.setdefault("runtime", {})["auto_approve"] = os.environ.get("PHENOMATON_AUTO_APPROVE") == "1"
    place(data, WORK / "workspace", root_loadout)
    return data, root_loadout


def place(data: dict, workspace: Path, root_loadout: str, web: str = "off") -> None:
    """What every session here gets, whoever chose its preset and tools: where
    it works, where it is recorded, the toolbase project, and natively the
    engines' sandboxes."""
    workspace.mkdir(parents=True, exist_ok=True)
    data.setdefault("root", {})["sandbox_dir"] = str(workspace)
    data.setdefault("runtime", {})["store_dir"] = str(STORE)
    if os.environ.get("PHENOMATON_AUTO_APPROVE") == "1":       # `up --auto-approve`: for every session
        data["runtime"]["auto_approve"] = True
    data.setdefault("toolbase", {}).update(enabled=True, project_root=str(WORK))
    if program_paths():
        data["toolbase"]["config"] = merge(program_paths(), data["toolbase"].get("config") or {})
    if NATIVE:
        confine_native(data, root_loadout, workspace, web)
    elif (data.get("root") or {}).get("engine") == "codex":
        # Codex's own sandbox (bubblewrap) cannot be set up inside the container, which holds no
        # capabilities: every shell command would fail with "bwrap: Can't mount devpts". The
        # container is the confinement here, as it is for Claude Code's shell, so Codex's is off.
        data.setdefault("codex", {})["sandbox"] = "danger-full-access"
        data["codex"].pop("permissions", None)
    elif (data.get("root") or {}).get("engine") == "claude_agent":
        # In the container nothing else restricts Claude Code's own tools:
        # the workspace's settings deny fetching, and searching when it is off,
        # for every agent that works there.
        settings = workspace / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps(
            {"permissions": {"deny": ["WebFetch"] + ([] if web == "search" else ["WebSearch"])}}, indent=1))


def web_search(data: dict, web: str) -> None:
    """The engine's own web search, on or off. On is search only: Codex's
    search over its provider's index (`cached`), and Claude Code's WebSearch.
    Neither fetches a page the agent names, so a page read this way cannot
    have the agent carry something out in an address. Fetching an arbitrary
    address (Claude Code's WebFetch, Codex's `live`) stays off; papers and
    data come through the INSPIRE, arXiv, HEPData and PDG tools, which keep a
    record of what was read."""
    if web not in ("off", "search"):
        raise ValueError(f"web search is 'off' or 'search', not {web!r}")
    root = data.setdefault("root", {})
    if root.get("engine") == "codex":
        data.setdefault("codex", {})["web_search"] = "cached" if web == "search" else "disabled"
    elif root.get("engine") == "claude_agent":
        # Claude Code's built-in tools are reachable unless denied, so off is
        # a denial, for the root here and for every agent in the workspace's
        # settings (place, confine_native).
        perms = root.setdefault("permissions", {})
        perms["WebFetch"] = "deny"
        perms["WebSearch"] = "allow" if web == "search" else "deny"
        if web == "search":
            root["tools"] = [*(t for t in root.get("tools") or [] if t != "WebSearch"), "WebSearch"]


HARNESS_FILES = {"claude_agent": "claude", "codex": "codex"}     # hylo's engine name -> engines/<file>.yaml


def hub_session(config: dict, session: str, web: str = "off") -> dict:
    """A session started from the hub's page (hylo/web/hook.py calls this). The
    hub has already applied what was chosen on the page: the preset, the
    harness (`root.engine`), the models, the Advanced settings and the tool
    curation. This adds the harness's own settings (its tools, its sandbox)
    and this installation's placement, and leaves the page's choices standing.
    The session runs on the project's toolkit versions, as every session of
    this hub does: where they are not the ones its ceiling loadout pins, it is
    given the copy of that loadout that pins them, so its configuration and
    its record name the versions toolbase serves it."""
    if not NAME.match(session):
        raise ValueError(f"bad session name {session!r}")
    root = config.get("root") or {}
    name = HARNESS_FILES.get(str(root.get("engine")))
    settings = yaml.safe_load((ENGINES / f"{name}.yaml").read_text()) or {} if name else {}
    data = merge(config, settings)
    # The page's choices win over the harness file's defaults: the prompt, the
    # tools granted, the models (root and workers), the limits, the ceiling.
    for key in ("role_prompt", "toolkits", "toolbase_loadout", "model", "llm"):
        if key in root:
            data["root"][key] = root[key]
    for block in ("runtime", "toolbase", "models"):
        if isinstance(config.get(block), dict):
            data[block] = dict(config[block])
    for key in ("child_model", "reasoning_effort"):
        if (config.get("codex") or {}).get(key) is not None:
            data.setdefault("codex", {})[key] = config["codex"][key]
    toolbase = data.get("toolbase") or {}
    ceiling = toolbase.get("loadout") if isinstance(toolbase.get("loadout"), str) else "phenomaton"
    pinned = pin_versions(ceiling, project_versions()[0])  # ValueError: the hub shows it and starts nothing
    if pinned != ceiling:
        ceiling = data.setdefault("toolbase", {})["loadout"] = pinned
    web_search(data, web)
    place(data, WORK / "workspace" / session, ceiling, web)
    return data


# ── native: the engines' own sandboxes stand in for the container ───────────

def tool_reads(root_loadout: str) -> list[Path]:
    """Read-only places the agents' shell needs outside the project: the
    toolkit installs, and the external programs heptapod is configured with."""
    from toolbase.envs.config import resolve_toolkit_config

    paths = [Path.home() / ".toolbase" / "cache", Path("/opt/homebrew")]
    pins = (yaml.safe_load((LOADOUTS / f"{root_loadout}.yaml").read_text()) or {}).get("toolkits") or {}
    for kit in pins:
        try:
            values = list(resolve_toolkit_config(kit, WORK).values())
        except Exception:
            values = []
        values += list((native_paths().get(kit) or {}).values())
        # The toolkit's venv is a set of links into the Python it was built
        # from; without that installation readable, the agents have no python.
        version = ((yaml.safe_load((LOADOUTS / f"{root_loadout}.yaml").read_text()) or {}).get("versions") or {}).get(kit)
        cfg = Path.home() / ".toolbase" / "cache" / kit / str(version) / ".venv" / "pyvenv.cfg"
        if cfg.is_file():
            for line in cfg.read_text().splitlines():
                if line.split("=", 1)[0].strip() == "home":
                    paths.append(Path(line.split("=", 1)[1].strip()).parent)
        for value in values:
            p = Path(str(value)).expanduser()
            if p.is_absolute() and p.exists():
                paths.append(p if p.is_dir() else p.parent)
    paths = sorted({p.resolve() for p in paths if p.exists()})
    home = Path.home().resolve()
    for p in paths:
        if p == home or home.is_relative_to(p) or WORK.is_relative_to(p):
            die(f"{p} is a tool path the agents would read, but it contains your home or this project; "
                "point the toolkit's configuration at the program's own directory")
    return [p for p in paths if not any(p != q and p.is_relative_to(q) for q in paths)]


def off_path(home: Path, keep: list[Path]) -> list[Path]:
    """Every entry under `home` not on the way to, or inside, a kept path."""
    keep = [k for k in keep if k == home or k.is_relative_to(home)]
    out, todo = [], [home]
    while todo:
        d = todo.pop()
        try:
            children = sorted(d.iterdir()) if d.is_dir() else []
        except OSError:
            children = []
        for child in children:
            if any(child == k or (k.is_relative_to(child) and child != k) for k in keep):
                if not any(child == k for k in keep):
                    todo.append(child)
            elif not any(child.is_relative_to(k) for k in keep):
                out.append(child)
    return out


def user_style() -> list[Path]:
    """The user's figure style (PHENOMATON_STYLE, else
    ~/.config/phenomaton/figures.mplstyle), if there is one: the one file of
    the user's settings an agent's own Python reads, when it draws a figure.
    The author file is read by the note tool, outside the agents' sandbox."""
    named = os.environ.get("PHENOMATON_STYLE")
    f = (Path(named).expanduser() if named
         else Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "phenomaton" / "figures.mplstyle")
    return [f.resolve()] if f.is_file() else []


def confine_native(data: dict, root_loadout: str, workspace: Path | None = None, web: str = "off") -> None:
    """Hold the agents to the project with the engine's own sandbox, as the
    evaluation runner does. They write only in the workspace; of your home
    they read only the workspace, the session store and the tool installs;
    their shell has no network unless PHENOMATON_NATIVE_NETWORK=1 (the tools,
    which the sandbox does not cover, reach the literature and the PDG)."""
    workspace, home = (workspace or WORK / "workspace").resolve(), Path.home().resolve()
    reads = [STORE.resolve(), *tool_reads(root_loadout), *user_style()]
    engine = (data.get("root") or {}).get("engine")
    if engine == "codex":
        perms = {":minimal": "read", ":tmpdir": "write", ":project_roots": "write", str(workspace): "write"}
        perms.update({str(p): "read" for p in reads})
        codex = data.setdefault("codex", {})
        codex["permissions"] = perms
        codex.pop("sandbox", None)
        return
    keep = [workspace, *reads]
    denied = off_path(home, keep)
    network = ({} if os.environ.get("PHENOMATON_NATIVE_NETWORK") == "1"
               else {"network": {"allowedDomains": [], "deniedDomains": ["*"]}})
    settings = {
        "sandbox": {"enabled": True, "allowUnsandboxedCommands": False, **network,
                    "filesystem": {"denyRead": ["~/"], "allowRead": [str(k) for k in keep]}},
        "permissions": {"deny": ([] if network == {} else ["WebFetch"] + ([] if web == "search" else ["WebSearch"]))
                        + [f"Read(/{p}/**)" if p.is_dir() else f"Read(/{p})" for p in denied]},
    }
    target = workspace / ".claude" / "settings.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(settings, indent=1))


def refuse_instruction_files() -> None:
    """Claude Code loads CLAUDE.md from the directories above the workspace
    and Codex loads AGENTS.md from the git root; either would steer the
    agents with instructions written for something else."""
    home = Path.home().resolve()
    for d in [WORK, *WORK.parents]:
        for name in ("CLAUDE.md", "AGENTS.md"):
            if d != home and (d / name).is_file():
                die(f"{d / name} would be loaded by the agents of this project; "
                    "use a project directory that is not below one")


def cmd_provision(args: argparse.Namespace) -> None:
    if NATIVE:
        refuse_instruction_files()
    LOADOUTS.mkdir(parents=True, exist_ok=True)
    refresh_shipped()
    for f in sorted((KIT / ".toolbase" / "loadouts").glob("*.yaml")):
        if not (LOADOUTS / f.name).exists():               # never over a curated one
            shutil.copyfile(f, LOADOUTS / f.name)
    tb = WORK / ".toolbase"
    (WORK / "workspace").mkdir(exist_ok=True)
    choose_versions(parse_versions(args.toolkit_version))  # refused here, before anything is written or started
    if not NATIVE:
        fetch_qgraf()
        bridge_config()
    sweep_derived()
    data, root_loadout = build_config(args.mode, args.agents, args.engine, args.loadout, start_versions())
    (tb / "serve.yaml").write_text(f"default:\n  loadout: {root_loadout}\n")
    if not (tb / "manifest.yaml").exists():
        (tb / "manifest.yaml").write_text("schema_version: 1\ntoolkits: []\n")
    for f in LOADOUTS.glob("*.yaml"):
        check_loadout(yaml.safe_load(f.read_text()), where=f.name)
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(yaml.safe_dump(data, sort_keys=False))
    print(f"mode {args.mode}, agents {args.agents}, engine {args.engine}, loadout {root_loadout}")


# ── serve, replay, export ───────────────────────────────────────────────────

def web_args() -> list[str]:
    # 127.0.0.1 under Apptainer (the host's network); 0.0.0.0 under an OCI
    # runtime, whose published port the launcher binds to the host's loopback.
    return ["--host", os.environ.get("PHENOMATON_BIND", "127.0.0.1"),
            "--port", os.environ.get("PHENOMATON_PORT", "8765"), "--no-browser"]


def cmd_serve(_args: argparse.Namespace) -> None:
    if not CONFIG.is_file():
        die("this project is not provisioned; start it with container/phenomaton up")
    os.chdir(WORK)
    if NATIVE:
        native_shell()
    os.execvp("hylo", ["hylo", "web", str(CONFIG), *web_args()])


def native_shell() -> None:
    """The agents' shell on this machine: heptapod's own Python first on PATH
    (numpy, scipy and sympy at the versions the tools use), and none of your
    shell startup files, which would reset PATH and run whatever they hold."""
    import shlex

    venv = Path.home() / ".toolbase" / "cache" / "heptapod" / str(project_versions()[0].get("heptapod")) / ".venv" / "bin"
    if venv.is_dir():
        os.environ["PATH"] = f"{venv}{os.pathsep}{os.environ.get('PATH', '')}"
    zdot = STORE / "zdotdir"
    zdot.mkdir(parents=True, exist_ok=True)
    (zdot / ".zshenv").write_text("# phenomaton: the agents' shell; your startup files are not read\n")
    for name in (".zprofile", ".zshrc"):
        (zdot / name).write_text(f"export PATH={shlex.quote(os.environ['PATH'])}\n")
    os.environ["ZDOTDIR"] = str(zdot.resolve())


def unavailable_bundles() -> dict[str, set[str]]:
    """Per toolkit, the bundles this installation cannot serve (a program they
    need is not set up), as hylo's catalogue of the project reports them."""
    try:
        from hylo.web.curation import Curation

        kits = Curation(WORK).payload().get("toolkits") or []
    except Exception:
        return {}
    return {k["name"]: {b["name"] for b in k.get("bundles") or [] if b.get("unavailable")} for k in kits}


# Where each program lives on the web: on the setup page a row's name leads there.
HOME_PAGES = {
    "Toolbase": "https://github.com/alexr314/toolbase",
    "Mathematica": "https://www.wolfram.com/mathematica/",
    "FeynRules": "https://feynrules.irmp.ucl.ac.be/",
    "FeynCalc, FeynArts": "https://feyncalc.github.io/",
    "MadGraph5_aMC@NLO": "https://launchpad.net/mg5amcnlo",
    "Pythia 8": "https://pythia.org/",
    "Delphes": "https://github.com/delphes/delphes",
    "Rivet": "https://rivet.hepforge.org/",
    "FORM": "https://github.com/form-dev/form",
    "Sherpa": "https://sherpa-team.gitlab.io/",
    "LoopTools": "https://feynarts.de/looptools/",
    "Package-X": "https://packagex.hepforge.org/",
    "MaRTIn": "https://gitlab.com/manstam/martin",
}


def offer_loadouts() -> None:
    """Put the toolkit's loadouts in the project, leaving out one that cannot
    run here. The default loadout is always offered. Another is offered only
    if every bundle it adds to the default can be served on this installation:
    listing one that cannot do its work would only invite a session that
    fails. A loadout the user made or changed is never touched."""
    shipped = {f.name: f for f in sorted((KIT / ".toolbase" / "loadouts").glob("*.yaml"))}
    default = shipped.get("phenomaton.yaml")
    base = (yaml.safe_load(default.read_text()) or {}).get("toolkits") or {} if default else {}
    off = unavailable_bundles()
    for name, src in shipped.items():
        kits = (yaml.safe_load(src.read_text()) or {}).get("toolkits") or {}
        blocked = sorted(
            f"{kit}/{b}" for kit, sel in kits.items()
            for b in set((sel or {}).get("bundles") or []) - set((base.get(kit) or {}).get("bundles") or [])
            if b in off.get(kit, set()))
        dst = LOADOUTS / name
        if name == "phenomaton.yaml" or not blocked:
            if not dst.exists():
                shutil.copyfile(src, dst)
        elif dst.exists() and dst.read_bytes() == src.read_bytes():
            dst.unlink()                                   # our own copy, from a start where it could run


def cmd_hub(args: argparse.Namespace) -> None:
    """Every session of this project behind one page: start, watch, stop and
    replay them, with the setup checks and the tool picker. The project's
    toolkit versions are settled first, and hold for every session until the
    hub is started again."""
    refuse_instruction_files() if NATIVE else None
    choose_versions(parse_versions(args.toolkit_version))  # refused here, before anything is written or started
    LOADOUTS.mkdir(parents=True, exist_ok=True)
    tb = WORK / ".toolbase"
    if not (tb / "serve.yaml").exists():
        (tb / "serve.yaml").write_text("default:\n  loadout: phenomaton\n")
    if not (tb / "manifest.yaml").exists():
        (tb / "manifest.yaml").write_text("schema_version: 1\ntoolkits: []\n")
    for d in (WORK / "workspace", WORK / "records", STORE):
        d.mkdir(parents=True, exist_ok=True)
    # Natively, the programs' paths from the paths file become this project's
    # toolbase configuration (never the user-wide one), so the page's tool
    # picker and the sessions agree on what is available.
    for kit, values in native_paths().items():
        target = tb / "config" / f"{kit}.yaml"
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(yaml.safe_dump(values, sort_keys=True))
    if not NATIVE:
        fetch_qgraf()
        bridge_config()
    os.chdir(WORK)
    versions = start_versions()
    refresh_shipped()
    if not (LOADOUTS / "phenomaton.yaml").exists():        # the base of the active loadout, before the catalogue is read
        shutil.copyfile(KIT / ".toolbase" / "loadouts" / "phenomaton.yaml", LOADOUTS / "phenomaton.yaml")
    activate(versions)
    offer_loadouts()
    if NATIVE:
        native_shell()
    os.environ["PHENOMATON_SESSION_PY"] = str(Path(__file__).resolve())
    doctor = f"{sys.executable} {Path(__file__).resolve()} doctor --json"
    # On this machine's own installs the programs' paths can be set from the setup page; in the
    # image they are fixed. An older hylo has no --doctor-set and is not given one.
    setter = (["--doctor-set", f"{sys.executable} {Path(__file__).resolve()} doctor --set"]
              if NATIVE and "--doctor-set" in subprocess.run(["hylo", "web", "--help"], capture_output=True, text=True).stdout
              else [])
    os.execvp("hylo", ["hylo", "web", "--hub", "--store", str(STORE), "--presets", str(KIT / "hylo"),
                       "--records", str(WORK / "records"), "--project", str(WORK),
                       "--ext", str(hub_extension()), "--doctor", doctor, *setter, *web_args()])


def cmd_replay(_args: argparse.Namespace) -> None:
    record = Path("/record")
    if not record.exists():
        die("nothing to replay")
    # hylo unpacks an archive with tarfile's `data` filter (no absolute paths,
    # links or devices) and refuses every write on a replayed session.
    os.chdir(os.environ.get("TMPDIR", "/tmp"))
    os.execvp("hylo", ["hylo", "web", "--replay", str(record), *web_args()])


def cmd_export(args: argparse.Namespace) -> None:
    if not NAME.match(args.session):
        die(f"bad session name {args.session!r}")
    out = WORK / "exports" / args.session
    cmd = ["hylo", "export", args.session, "--store", str(STORE), "-o", str(out), "--archive"]
    if args.no_files:
        cmd.append("--no-sandboxes")
    if subprocess.run(cmd, cwd=WORK).returncode:
        die("export failed")
    archive = Path(f"{out}.tar.gz")
    print(f"{archive}\nsha256 {hashlib.sha256(archive.read_bytes()).hexdigest()}\n"
          "Paths are scrubbed and engine logins are never included, but the record holds every "
          "prompt, reply, tool result and (unless --no-files) working file. Read it before sharing.")


def cmd_sessions(_args: argparse.Namespace) -> None:
    for d in sorted((STORE / "sessions").glob("*")) if (STORE / "sessions").is_dir() else []:
        print(d.name)


# ── doctor ──────────────────────────────────────────────────────────────────

def cmd_doctor(args: argparse.Namespace) -> None:
    if getattr(args, "set", None):                          # the hub's --doctor-set: one JSON object, exit 0 if applied
        refused = set_native_path(*args.set)
        print(json.dumps({"ok": True} if refused is None else {"ok": False, "error": refused}))
        sys.exit(0 if refused is None else 1)
    info, ok = image_info(), True
    as_json, rows = getattr(args, "json", False), []       # --json: rows for the hub's setup page

    group = "Installation"                                  # the heading the rows that follow are shown under

    def row(name: str, good: bool, detail: str, required: bool = True, edit: dict | None = None) -> None:
        nonlocal ok
        ok = ok and (good or not required)
        rows.append({"name": name, "ok": bool(good), "detail": detail, "required": required, "group": group,
                     **({"edit": edit} if edit else {}), **({"url": HOME_PAGES[name]} if name in HOME_PAGES else {})})
        if not as_json:
            print(f"  {'ok ' if good else ('NO ' if required else '-- ')} {name:<22} {detail}")

    if as_json:
        row("Mode", True, "this machine's own installs" if NATIVE else f"container image {info['image']}")
    elif NATIVE:
        print("native: this machine's own installs, agents held to the project by their engines' sandboxes")
    else:
        print(f"{info['image']}  ({', '.join(f'{k} {v}' for k, v in project_versions()[0].items())})")
    row("User", os.getuid() != 0, f"uid {os.getuid()}")
    row("State directory", os.access(Path.home(), os.W_OK), str(Path.home()))
    row("Project directory", os.access(WORK, os.W_OK), str(WORK))
    tb = subprocess.run(["tb", "status"], capture_output=True, text=True, cwd=WORK)
    row("Toolbase", tb.returncode == 0, (tb.stdout.strip().splitlines() or [tb.stderr.strip()[-80:]])[0])
    net = subprocess.run([sys.executable, "-c", "import urllib.request as u; u.urlopen('https://inspirehep.net', timeout=10)"],
                         capture_output=True)
    row("Network", net.returncode == 0, "INSPIRE reachable" if net.returncode == 0 else "INSPIRE unreachable", required=False)

    group = "Toolkits"
    for name, good, detail in toolkit_rows():
        row(name if as_json else f"Toolkit {name}", good, detail, required=not detail.startswith("yours"))

    group = "Loadouts"
    for f in sorted((KIT / ".toolbase" / "loadouts").glob("*.yaml")):
        pins = (yaml.safe_load(f.read_text()) or {}).get("versions") or {}
        missing = [f"{k} {v}" for k, v in pins.items() if not holds(info["toolkits"], k, v)]
        row(f.stem if as_json else f"Loadout {f.stem}", not missing, ", ".join(f"{k} {v}" for k, v in pins.items())
            + (f"; not installed: {', '.join(missing)}" if missing else ""), required=f.stem == "phenomaton")

    group = "Harnesses"
    key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"))
    logged = (Path.home() / ".claude" / ".credentials.json").is_file()
    if not logged and shutil.which("claude"):                    # a Mac keeps the login in the Keychain
        st = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True)
        logged = '"loggedIn": true' in st.stdout
    import importlib.util
    sdk = importlib.util.find_spec("claude_agent_sdk") is not None
    row("Harness: Claude Code", (key or logged) and sdk,
        ("key in the environment" if key else ("logged in" if logged else "no login and no key"))
        + ("" if sdk else "; its package is missing here (pip install 'hylo[claude_agent]')"), required=False)
    okey, codex = bool(os.environ.get("OPENAI_API_KEY")), (Path.home() / ".codex" / "auth.json").is_file()
    row("Harness: Codex", okey or codex,
        "key in the environment" if okey else ("logged in" if codex else "no login and no key"), required=False)
    if not (key or logged or okey or codex):
        row("A harness signed in", False, "none: add a key or sign in (README)")

    # The external programs, as heptapod is configured to find them here. None is required to start a
    # session: a missing one costs the bundles that need it, which the detail names.
    group = "Programs"
    try:
        from toolbase.serve import orchestrator as orch

        cwd = os.getcwd()
        os.chdir(WORK)
        disc = next((d for d in orch.discover_toolkits() if d.name == "heptapod"), None)
        state, reason = orch._resolve_state_config(disc) if disc else ({}, "heptapod is not installed")
        os.chdir(cwd)
        state = {**(state or {}), **(program_paths().get("heptapod") or {})}
        if reason and not program_paths():
            row("heptapod configuration", False, str(reason)[:120])
        needs = {"wolframscript_path": "the feynrules, eda and wolfram bundles", "feynrules_path": "the feynrules bundle",
                 "mg5_path": "MadGraph", "pythia_path": "Pythia", "delphes_path": "Delphes", "rivet_path": "Rivet",
                 "form_path": "FORM", "sherpa_path": "Sherpa", "looptools_path": "the loop bundles",
                 "packagex_path": "the packagex bundle", "martin_path": "the MaRTIn bundles",
                 "qgraf_path": "the MaRTIn bundles", "background_store": "the background libraries"}
        for field, what in needs.items():
            value = (state or {}).get(field)
            present = bool(value) and Path(str(value)).exists()
            detail = str(value) if present else (f"{value} is missing" if value else "not configured")
            version = program_version(field, str(value)) if present else ""
            if present and not NATIVE and field not in own_programs() and image_programs().get(field) == value:
                detail = f"{version} \u00b7 in the image" if version else "in the image"       # its path there says nothing
            elif version:
                detail += f"  ({version})"
            label = {"wolframscript_path": "Mathematica", "feynrules_path": "FeynRules", "mg5_path": "MadGraph5_aMC@NLO",
                     "pythia_path": "Pythia 8", "delphes_path": "Delphes", "rivet_path": "Rivet", "form_path": "FORM",
                     "sherpa_path": "Sherpa", "looptools_path": "LoopTools", "packagex_path": "Package-X",
                     "martin_path": "MaRTIn", "qgraf_path": "QGRAF", "background_store": "Background libraries"}[field]
            if BRIDGE and field in bridge_paths()["heptapod"]:
                # Say what is really there: not a Mathematica in the container.
                if field == "wolframscript_path":
                    present = present and bridge_reachable()
                    detail = ("this Mac's own Mathematica, sandboxed, through the bridge" if present
                              else "the bridge is on, but its helper on the host does not answer")
                else:
                    ours = (re.fullmatch(r"(feynrules|packagex-oneloop)-([0-9.]+)", Path(str(value)).name)
                            if Path(str(value)).parent.name == "phenomaton" else None)
                    said = {"feynrules": "{} \u00b7 the image's, copied to this Mac for its Mathematica",
                            "packagex-oneloop": "OneLoop.m from FeynHelpers {} \u00b7 downloaded to this Mac for its Mathematica"}
                    detail = ((said[ours.group(1)].format(ours.group(2)) if ours
                               else f"{value} (on the host, mounted read-only)") if present
                              else f"{value} is not mounted; {what} unavailable")
            elif field in own_programs():
                lacks = program_found(field, str(value)) if present else "not mounted"
                present = lacks is None
                detail = f"{value} \u00b7 yours, mounted read-only" + (f" \u00b7 {lacks}; {what} unavailable" if lacks else "")
            elif not NATIVE and value and not present and str(value).startswith("/") and field not in image_programs():
                # Set in this project on the machine itself: that directory is not in the container.
                name = "PHENOMATON_PROGRAM_" + field.upper()
                detail = f"on this machine, not in the container; set {name} in container.env"
            elif BRIDGE and field == "feynrules_path" and not value:
                # The launcher on the Mac decides the mounts, so that is where it is set.
                detail = "not configured; set PHENOMATON_FEYNRULES in container.env on this Mac"
            if field == "qgraf_path" and not NATIVE:
                if present and str(value) == str(qgraf_dir() / "qgraf"):
                    detail = f"{QGRAF_VERSION} \u00b7 fetched from its author's site and built here \u00b7 academic research and teaching use only"
                elif not present and os.environ.get("PHENOMATON_QGRAF", "").strip().lower() in ("off", "0", "no", "false"):
                    detail = "not fetched (PHENOMATON_QGRAF=off)"
                elif not present:
                    detail = "not set up yet; it is fetched and built at a start that has the network"
            if field == "background_store":
                group = "Data"
            # "pick" is what the hub's Choose… opens: a program is a file, an installation a folder.
            edit = ({"key": field, "value": str(value or ""), "kind": "path",
                     "pick": "file" if "" in EXPECTED.get(field, ()) else "folder", "hint": path_hint(field)} if NATIVE and as_json else None)
            if edit and present and "(" not in detail:
                detail = ""                              # the field shows the path; say it once
            elif edit and present:
                detail = detail[len(str(value)):].strip()
            elif edit:
                detail = f"{what} unavailable" if not value else "missing"
            row(label, present, detail, required=False, edit=edit)
            if field == "wolframscript_path" and present and not NATIVE:
                row("FeynCalc, FeynArts", *image_feyncalc(), required=False)
    except Exception as exc:                                     # doctor reports; it does not crash
        row("heptapod configuration", False, f"could not be read: {exc}")
    if as_json:
        # The hub's page has a sign-in section of its own: a harness is listed here only when none is usable.
        rows = [r for r in rows if r["group"] != "Harnesses" or (r["required"] and not r["ok"])]
        print(json.dumps(rows))
        return
    sys.exit(0 if ok else 1)


def main() -> None:
    p = argparse.ArgumentParser(prog="phenomaton-session")
    sub = p.add_subparsers(dest="command", required=True)
    pr = sub.add_parser("provision")
    pr.add_argument("--mode", choices=sorted(MODES), default="assistant")
    pr.add_argument("--agents", choices=sorted(AGENTS), default="team")
    pr.add_argument("--engine", default="claude")
    pr.add_argument("--loadout", default=None)
    pr.add_argument("--toolkit-version", action="append", metavar="NAME=VERSION",
                    help="run this project on this version of a toolkit (one held here; `default` clears the choice)")
    pr.set_defaults(func=cmd_provision)
    sub.add_parser("serve").set_defaults(func=cmd_serve)
    hb = sub.add_parser("hub")
    hb.add_argument("--toolkit-version", action="append", metavar="NAME=VERSION",
                    help="run this project on this version of a toolkit (one held here; `default` clears the choice)")
    hb.set_defaults(func=cmd_hub)
    sub.add_parser("replay").set_defaults(func=cmd_replay)
    sub.add_parser("sessions").set_defaults(func=cmd_sessions)
    sub.add_parser("extension").set_defaults(func=cmd_extension)
    tk = sub.add_parser("toolkit")
    tk.add_argument("action", choices=["list", "add", "remove"])
    tk.add_argument("name", nargs="?", default="")
    tk.add_argument("--source-name", default="")
    tk.set_defaults(func=cmd_toolkit)
    dr = sub.add_parser("doctor")
    dr.add_argument("--json", action="store_true")
    dr.add_argument("--set", nargs=2, metavar=("KEY", "PATH"), help="set one program's path (native; an empty PATH clears it)")
    dr.set_defaults(func=cmd_doctor)
    ex = sub.add_parser("export")
    ex.add_argument("session")
    ex.add_argument("--no-files", action="store_true")
    ex.set_defaults(func=cmd_export)
    lo = sub.add_parser("loadout")
    lo.add_argument("action", choices=["list", "export", "import"])
    lo.add_argument("name", nargs="?", default="")
    lo.add_argument("--replace", action="store_true")
    lo.set_defaults(func=cmd_loadout)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
