"""FeynArts is patched for FeynCalc as FeynCalc's own FAPatch[] patches it."""
from __future__ import annotations

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("fapatch", Path(__file__).resolve().parents[1] / "container" / "fapatch.py")
fapatch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fapatch)


def test_names_are_renamed_at_word_and_pattern_boundaries_only():
    out = fapatch.patch_text("FourVector[p_, mu_] := Loop[x_FeynAmp, MyLoop, Loops, ME, MEX, SW_]\n")
    assert out == ("(* Patched for use with FeynCalc *)\n"
                   'FAFourVector[p_, mu_] := FALoop[x_FAFeynAmp, MyLoop, Loops, FCGV["ME"], MEX, FCGV["SW"]_]\n')


def test_the_credit_line_is_marked_and_the_text_ends_with_one_newline():
    out = fapatch.patch_text("by Hagen Eck, Sepp Kueblbeck, and Thomas Hahn")
    assert out.endswith("(patched for use with FeynCalc) by Hagen Eck, Sepp Kueblbeck, and Thomas Hahn\n")
    assert fapatch.patch_text("a\n") == fapatch.MARK + "a\n"


def test_a_tree_is_patched_once(tmp_path, capsys):
    for sub in ("FeynArts", "Models/sub"):
        (tmp_path / sub).mkdir(parents=True)
    (tmp_path / "FeynArts.m").write_text("Loop\n")
    (tmp_path / "FeynArts" / "Insert.m").write_text("DiracSlash\n")
    (tmp_path / "Models" / "sub" / "SM.mod").write_text("MW\n")
    (tmp_path / "Models" / "README").write_text("Loop\n")
    assert fapatch.main(["fapatch", str(tmp_path)]) == 0 and "patched 3 files" in capsys.readouterr().out
    assert (tmp_path / "Models" / "sub" / "SM.mod").read_text() == fapatch.MARK + 'FCGV["MW"]\n'
    assert (tmp_path / "Models" / "README").read_text() == "Loop\n"
    assert fapatch.main(["fapatch", str(tmp_path)]) == 0 and "patched 0 files" in capsys.readouterr().out
    assert fapatch.main(["fapatch", str(tmp_path / "Models")]) == 1
