"""The launcher hands the image's FeynRules to the Mac's Mathematica bridge."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

LAUNCHER = Path(__file__).resolve().parents[1] / "container" / "phenomaton"


def _fn(tmp_path: Path, runtime: str, cache: Path, dry: str = "0", call: str = "image_feynrules",
        env: dict | None = None) -> subprocess.CompletedProcess:
    """Run only `image_feynrules`, cut out of the launcher, with a stand-in runtime."""
    text = LAUNCHER.read_text()
    body = text[text.index("image_copy() {"):text.index("find_bridge() {")]
    script = tmp_path / "fn.sh"
    setting = """setting() { printf '%s' "${!1:-}"; }"""
    script.write_text(f"set -euo pipefail\nruntime={runtime}\nimage=img:1\n{setting}\n{body}\n{call}\n")
    env = {**os.environ, "XDG_CACHE_HOME": str(cache), "PHENOMATON_DRY_RUN": dry, **(env or {})}
    return subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env)


def _runtime(tmp_path: Path, label: str, files: bool = True) -> str:
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    (src / "FeynRules.m").unlink(missing_ok=True)
    (src / "other.m").write_text("")
    if files:
        (src / "FeynRules.m").write_text("(* FeynRules *)")
    exe = tmp_path / "rt"
    exe.write_text(f"""#!/bin/bash
echo "$@" >> {tmp_path}/calls
if [ "$1 $2" = "image inspect" ]; then echo '{label}'; exit 0; fi
if [ "$1" = run ]; then tar -C {src} -cf - .; exit 0; fi
exit 1
""")
    exe.chmod(0o755)
    return str(exe)


def test_copied_out_once_for_a_version(tmp_path):
    cache = tmp_path / "cache"
    done = _fn(tmp_path, _runtime(tmp_path, "2.3.49"), cache)
    want = cache / "phenomaton" / "feynrules-2.3.49"
    assert done.returncode == 0 and Path(done.stdout.strip()) == want.resolve() and (want / "FeynRules.m").is_file()
    assert "copying FeynRules 2.3.49" in done.stderr
    again = _fn(tmp_path, _runtime(tmp_path, "2.3.49"), cache)
    assert again.returncode == 0 and "copying" not in again.stderr
    assert (tmp_path / "calls").read_text().count("run --rm --network none") == 1


def test_nothing_for_an_image_without_it_a_bad_label_a_failed_copy_or_a_dry_run(tmp_path):
    cache = tmp_path / "cache"
    for label in ("", "<no value>", "2.3.49; rm -rf x", "../../etc"):
        done = _fn(tmp_path, _runtime(tmp_path, label), cache)
        assert done.returncode != 0 and done.stdout == ""
    assert _fn(tmp_path, _runtime(tmp_path, "2.3.49", files=False), cache).returncode != 0
    assert _fn(tmp_path, _runtime(tmp_path, "2.3.49"), cache, dry="1").returncode != 0
    assert not list(cache.rglob("FeynRules.m")) and not [p for p in cache.rglob("feynrules-*")]


def _base_runtime(tmp_path: Path) -> str:
    src = tmp_path / "src"
    (src / "Applications" / "FeynCalc").mkdir(parents=True, exist_ok=True)
    (src / "Applications" / "FeynCalc" / "FeynCalc.m").write_text("(* FeynCalc *)")
    return _runtime(tmp_path, "10.2.0")


def test_the_images_feyncalc_is_copied_out_as_a_base_directory(tmp_path):
    cache, none = tmp_path / "cache", {"PHENOMATON_WOLFRAM_SYSTEM_BASES": str(tmp_path / "nothing")}
    done = _fn(tmp_path, _base_runtime(tmp_path), cache, call="image_base", env=none)
    want = cache / "phenomaton" / "wolfram-feyncalc-10.2.0"
    assert done.returncode == 0 and Path(done.stdout.strip()) == want.resolve()
    assert (want / "Applications" / "FeynCalc" / "FeynCalc.m").is_file() and "copying FeynCalc 10.2.0" in done.stderr


def test_not_when_turned_off_or_when_the_macs_own_base_directory_holds_something(tmp_path):
    cache, rt = tmp_path / "cache", _base_runtime(tmp_path)
    off = _fn(tmp_path, rt, cache, call="image_base",
              env={"PHENOMATON_FEYNCALC": "off", "PHENOMATON_WOLFRAM_SYSTEM_BASES": str(tmp_path / "nothing")})
    assert off.returncode != 0 and off.stdout == ""
    system = tmp_path / "Library" / "Mathematica"
    (system / "Documentation").mkdir(parents=True)                  # documentation alone does not count
    env = {"PHENOMATON_WOLFRAM_SYSTEM_BASES": f"{tmp_path / 'nothing'} {system}"}
    assert _fn(tmp_path, rt, tmp_path / "c1", call="image_base", env=env).returncode == 0
    (system / "Licensing").mkdir()
    (system / "Licensing" / "mathpass").write_text("x")
    held = _fn(tmp_path, rt, tmp_path / "c2", call="image_base", env=env)
    assert held.returncode != 0 and held.stdout == "" and not (tmp_path / "c2").exists()


def _px(tmp_path: Path, cache: Path, env: dict) -> subprocess.CompletedProcess:
    """Run only `packagex_oneloop`, cut out of the launcher."""
    text = LAUNCHER.read_text()
    body = text[text.index("PACKAGEX_VERSION="):text.index("find_bridge() {")]
    setting = """setting() { printf '%s' "${!1:-}"; }\ndie() { echo "$*" >&2; exit 1; }"""
    script = tmp_path / "px.sh"
    script.write_text(f"set -euo pipefail\n{setting}\n{body}\npackagex_oneloop\n")
    return subprocess.run(["bash", str(script)], capture_output=True, text=True,
                          env={**os.environ, "XDG_CACHE_HOME": str(cache), "PHENOMATON_DRY_RUN": "0", **env})


def test_packagex_is_downloaded_once_and_only_the_pinned_file_is_kept(tmp_path):
    src = tmp_path / "upstream"
    src.mkdir()
    (src / "OneLoop.m").write_text("(* not the pinned file *)")
    (src / "Readme.md").write_text("by permission")
    wrong = _px(tmp_path, tmp_path / "c1", {"PHENOMATON_PACKAGEX_URL": f"file://{src}"})
    assert wrong.returncode != 0 and wrong.stdout == "" and "not the pinned file" in wrong.stderr
    assert not list((tmp_path / "c1").rglob("OneLoop.m"))
    gone = _px(tmp_path, tmp_path / "c2", {"PHENOMATON_PACKAGEX_URL": f"file://{tmp_path / 'nowhere'}"})
    assert gone.returncode != 0 and "could not be downloaded" in gone.stderr and not list((tmp_path / "c2").rglob("*.m"))
    assert _px(tmp_path, tmp_path / "c3", {"PHENOMATON_PACKAGEX": "off"}).returncode != 0
    assert _px(tmp_path, tmp_path / "c4", {"PHENOMATON_DRY_RUN": "1"}).returncode != 0
    assert not (tmp_path / "c3").exists() and not (tmp_path / "c4").exists()


def test_a_packagex_directory_of_ones_own_is_used_as_it_is(tmp_path):
    own = tmp_path / "mine"
    own.mkdir()
    (own / "OneLoop.m").write_text("(* mine *)")
    done = _px(tmp_path, tmp_path / "cache", {"PHENOMATON_PACKAGEX": str(own)})
    assert done.returncode == 0 and Path(done.stdout.strip()) == own.resolve() and not (tmp_path / "cache").exists()
    bad = _px(tmp_path, tmp_path / "cache", {"PHENOMATON_PACKAGEX": str(tmp_path)})
    assert bad.returncode != 0 and "not a directory holding OneLoop.m" in bad.stderr
