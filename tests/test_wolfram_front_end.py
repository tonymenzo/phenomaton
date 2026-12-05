"""The bridge's sandbox keeps the kernel from starting Mathematica's front end."""
from __future__ import annotations

import importlib.util
import plistlib
from pathlib import Path

spec = importlib.util.spec_from_file_location("wolfram_bridge", Path(__file__).resolve().parents[1] / "container" / "wolfram_bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


def test_the_applications_own_executable_is_refused(tmp_path):
    app = tmp_path / "Some Math.app" / "Contents"
    (app / "MacOS").mkdir(parents=True)
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Some Math"}))
    rules = bridge.front_end_rule(app / "MacOS" / "wolframscript")
    assert rules == [f'(deny process-exec (literal "{app / "MacOS" / "Some Math"}"))']


def test_nothing_where_there_is_no_application_or_its_name_is_odd(tmp_path):
    assert bridge.front_end_rule(tmp_path / "bin" / "wolframscript") == []
    app = tmp_path / "X.app" / "Contents"
    (app / "MacOS").mkdir(parents=True)
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "../../bin/sh"}))
    assert bridge.front_end_rule(app / "MacOS" / "wolframscript") == []
    (app / "Info.plist").write_text("not a plist")
    assert bridge.front_end_rule(app / "MacOS" / "wolframscript") == []
