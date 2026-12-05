"""The example's records: the benchmark (widths, branching fractions, cross sections from the MadGraph runs of
the calibration, read from their param cards and tool-call logs), the NDA estimate of the width of N (HEPTAPOD, saved in nda_tool.json)
against MadGraph, and where the benchmark crosses the CMS limits. Run from this directory with the calibration runs at
RUNS (default ~/code/research/bl-reference/calibration/runs)."""
import glob
import json
import math
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path(os.environ.get('RUNS', Path.home() / 'code/research/bl-reference/calibration/runs'))


def benchmark():
    pts = []
    for d in sorted(RUNS.glob('mzr*')):
        mz, mn = map(int, re.search(r'mzr(\d+)_mn(\d+)', d.name).groups())
        calls = [json.loads(l) for l in open(d / 'tool_calls.jsonl')]
        mg = [c for c in calls if c['tool'] == 'MadGraphFromRunCardTool']
        chain = [c['result'] for c in mg if c['args']['command_card'].endswith('zp_nn_mu.mg5')][-1]
        nn = [c['result'] for c in mg if c['args']['command_card'].endswith('zp_nn.mg5')][-1]
        card = open(glob.glob(str(d / 'mg5_nn/*/Cards/param_card.dat'))[0]).read()
        block = card[card.index('DECAY 32'):].split('\nDECAY')[0]
        br = lambda a, b: sum(float(l.split()[0]) for l in block.splitlines()[1:] if l.split()[1:4] == ['2', a, b])
        pts.append({'m_Zp_gev': mz, 'm_N_gev': mn,
                    'sigma_chain_pb': chain['cross_section_pb'], 'sigma_chain_unc_pb': chain['cross_section_pb_error'],
                    'sigma_NN_pb': nn['cross_section_pb'],
                    'width_Zp_gev': float(re.search(r'^DECAY\s+32\s+(\S+)', card, re.M).group(1)),
                    'br_Zp_NN': br('9900014', '9900014'), 'br_Zp_mumu': br('-13', '13'),
                    'width_N_gev': float(re.search(r'^DECAY\s+9900014\s+(\S+)', card, re.M).group(1))})
    return {'kind': 'benchmark', 'model': 'EffLRSM_NLO (Mattelaer, Mitra, Ruiz), m_WR = 5 TeV, g_R = g_L, '
            'N_e and N_tau decoupled', 'source': 'MadGraph5_aMC@NLO LO runs of the CMS-EXO-20-006 calibration, '
            'widths computed by MadGraph (auto)', 'unit': {'sigma': 'pb', 'width': 'GeV'},
            'sigma_chain': 'sigma(pp > Z\', Z\' > N N, N > mu j j), all decays forced',
            'sigma_NN': 'sigma(pp > Z\' > N N)', 'points': pts}


def nda(bench):
    """The width of N from HEPTAPOD's EstimateDecayWidthNDA (requests and responses in nda_tool.json), summed
    over both charges of the muon (N is Majorana) and the channels u dbar, c sbar (equal to u dbar) and t bbar,
    against MadGraph."""
    tool = json.loads((HERE / 'nda_tool.json').read_text())
    mg = {}
    for p in bench['points']:
        mg.setdefault(p['m_N_gev'], p['width_N_gev'])
    out = []
    for p in tool['points']:
        ud = p['result']['width_gev']
        tb = p['tb']['result']['width_gev'] if p.get('tb') else 0.0
        est = 2 * (2 * ud + tb)
        out.append({'m_N_gev': p['m_N_gev'], 'width_nda_gev': est, 'width_madgraph_gev': mg[p['m_N_gev']],
                    'ratio': mg[p['m_N_gev']] / est, 'ctau_m': 1.973269804e-16 / mg[p['m_N_gev']],
                    'per_channel_gev': {'u dbar': ud, 't bbar': tb}})
    return {'kind': 'estimate', 'tool': 'EstimateDecayWidthNDA (heptapod 3.4.0), method ' + tool['points'][0]['result']['method'],
            'scaling': tool['formula'].get('formula'), 'sum': '2 x (2 Gamma(u dbar) + Gamma(t bbar))',
            'inputs': {'g_R': 0.6517, 'M_WR_gev': 5000.0, 'm_t_gev': 172.0}, 'points': out}


def crossings(bench):
    """Where the benchmark rate equals a limit, along each mass plane, interpolating log(limit/rate) in m_Z'."""
    rate = {(p['m_Zp_gev'], p['m_N_gev']): p['sigma_chain_pb'] for p in bench['points']}
    out = {}
    for name, f in (('138fb', 'limits_138fb.json'), ('3000fb', 'limits_3000fb.json')):
        lim = json.loads((HERE / f).read_text())
        for plane, sel in (('m_N = 100 GeV', lambda k: k['m_X'] == 100), ("m_N = m_Z'/4", lambda k: 4 * k['m_X'] == k['m_V'])):
            for which in ('expected', 'observed'):
                pts = sorted((p['k']['m_V'], p[which] / rate[(p['k']['m_V'], p['k']['m_X'])])
                             for p in lim['points'] if sel(p['k']) and p.get(which) and p['k']['m_V'] >= 1000)
                if not pts:
                    continue
                cross = None
                for (m1, r1), (m2, r2) in zip(pts, pts[1:]):
                    if r1 < 1 <= r2:
                        cross = m1 + (m2 - m1) * math.log(1 / r1) / math.log(r2 / r1)
                        break
                out[f'{name} {which} {plane}'] = {'excluded_below_gev': round(cross) if cross else None,
                                                  'beyond_grid': cross is None and all(r < 1 for _, r in pts),
                                                  'ratios': pts}
    return {'kind': 'exclusion', 'rate': 'sigma_chain of the benchmark', 'interpolation': "log(limit/rate), linear in m_Z'",
            'grid_edge_gev': 4400, 'crossings': out}


if __name__ == '__main__':
    b = benchmark()
    (HERE / 'benchmark.json').write_text(json.dumps(b, indent=1) + '\n')
    (HERE / 'nda.json').write_text(json.dumps(nda(b), indent=1) + '\n')
    (HERE / 'exclusion.json').write_text(json.dumps(crossings(b), indent=1) + '\n')
