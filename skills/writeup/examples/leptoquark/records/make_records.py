"""The records of the example note: the width of a scalar leptoquark to a top quark and a muon.

The width is the tree-level two-body result for a chiral Yukawa coupling lambda between the leptoquark, the
top quark and the muon, with the muon massless; the estimate is its leading term, lambda^2 m/(16 pi). Both are
evaluated per unit lambda^2 on a grid in the mass.
"""
import json
import math
from pathlib import Path

M_T = 172.57      # GeV, PDG top-quark mass from direct measurements

HERE = Path(__file__).resolve().parent


def width(m, lam=1.0):
    x = (M_T / m) ** 2
    return lam**2 * m / (16 * math.pi) * (1 - x) ** 2


def estimate(m, lam=1.0):
    return lam**2 * m / (16 * math.pi)


masses = [175, 180, 190, 200, 225, 250, 300, 350, 400, 500, 600, 700, 850, 1000, 1250, 1500, 2000, 2500, 3000]
points = [{'m_gev': m,
           'width_per_lambda2_gev': width(m),
           'estimate_per_lambda2_gev': estimate(m),
           'ratio': width(m) / estimate(m),
           'width_over_mass_per_lambda2': width(m) / m} for m in masses]
record = {
    'id': 'leptoquark/t-mu-width',
    'process': 'S -> tbar mu+',
    'method': 'tree-level two-body width with a massless muon; estimate lambda^2 m/(16 pi)',
    'inputs': {'m_t_gev': M_T},
    'scope': 'from the t mu threshold to 3 TeV, with tbar mu+ the only channel the coupling opens',
    'points': points,
}
(HERE / 'widths.json').write_text(json.dumps(record, indent=1) + '\n')
for p in points:
    print(f"{p['m_gev']:6.0f} GeV  ratio {p['ratio']:.4f}  Gamma/m {p['width_over_mass_per_lambda2']:.3g}")
