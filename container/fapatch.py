"""Patch FeynArts for use with FeynCalc: FeynCalc's own FAPatch[], done without Mathematica.

The same files, the same replacements in the same order, the same marker line, so the result is
the tree FAPatch[] writes. python fapatch.py FEYNARTS_DIR
"""
import re, sys
from pathlib import Path

NAMES = ["FourVector", "DiracSpinor", "DiracSlash", "DiracMatrix", "DiracTrace", "MetricTensor", "ScalarProduct",
         "ChiralityProjector", "GS", "SI", "SUNT", "SUNF", "LeviCivita", "Loop", "NonCommutative",
         "PolarizationVector", "FeynAmp", "PropagatorDenominator", "GaugeXi", "FeynAmpDenominator", "FeynAmpList"]
GLOBALS = ["ME", "MM", "ML", "MU", "MD", "MC", "MS", "MT", "MB", "MH", "MZ", "MW", "EL", "CW", "SW"]
MARK = "(* Patched for use with FeynCalc *)\n"
CREDIT = "by Hagen Eck, Sepp Kueblbeck, and Thomas Hahn"


def rules():
    out = [(re.escape(CREDIT), "(patched for use with FeynCalc) " + CREDIT)]
    for old, new in [(n, "FA" + n) for n in NAMES] + [(g, f'FCGV["{g}"]') for g in GLOBALS]:
        out += [(rf"\b{old}\b", new), (rf"_{old}\b", "_" + new), (rf"{old}_\b", new + "_")]
    return out


def patch_text(text: str) -> str:
    rs = rules()
    pattern = re.compile("|".join(f"({p})" for p, _ in rs))
    body = text[:-1] if text.endswith("\n") else text          # Import[..., "Text"] drops the last newline
    return MARK + pattern.sub(lambda m: rs[m.lastindex - 1][1], body + "\n")


def files(root: Path) -> list:
    return sorted({*root.glob("*.m"), *(root / "Models").rglob("*.mod"), *(root / "Models").rglob("*.gen"),
                   *(root / "FeynArts").glob("*.m"), *(root / "FeynArts").glob("*.m-ok")})


def main(argv: list) -> int:
    root = Path(argv[1])
    todo = files(root)
    if not (root / "FeynArts.m").is_file() or not todo:
        print(f"fapatch: {root} is not a FeynArts directory", file=sys.stderr); return 1
    done = 0
    for f in todo:
        if f.is_symlink() or not f.is_file(): continue
        text = f.read_text(encoding="latin-1")
        if "patched for use with feyncalc" in text.lower(): continue
        f.write_text(patch_text(text), encoding="latin-1"); done += 1
    print(f"fapatch: patched {done} files in {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
