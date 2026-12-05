# %% [markdown]
# # Figures of the example note
# Each figure reads the records in `../records` and is saved to `figures/`; nothing here simulates.

# %%
import json
from pathlib import Path

import matplotlib.pyplot as plt

from phenomaton import figures
figures.use()
REC = Path('../records')
load = lambda f: json.loads((REC / f).read_text())
bench, l138, l3000, cal = load('benchmark.json'), load('limits_138fb.json'), load('limits_3000fb.json'), load('calibration.json')
PLANES = (('$m_N = 100$ GeV', lambda mz, mn: mn == 100), ("$m_N = m_{Z'}/4$", lambda mz, mn: 4 * mn == mz))

# %% [markdown]
# ## Figure 1: the benchmark rate against the CMS limits, in both planes
# Reads `records/benchmark.json`, `records/limits_138fb.json` and `records/limits_3000fb.json`.

# %%
fig, axes = plt.subplots(1, 2, figsize=(6.0, 3.4), sharey=True)
for ax, (label, sel) in zip(axes, PLANES):
    th = sorted((p['m_Zp_gev'] / 1e3, p['sigma_chain_pb'] * 1e3) for p in bench['points'] if sel(p['m_Zp_gev'], p['m_N_gev']))
    pick = lambda t, key: sorted((p['k']['m_V'] / 1e3, p[key] * 1e3) for p in t['points']
                                 if sel(p['k']['m_V'], p['k']['m_X']) and p.get(key))
    ax.plot(*zip(*th), color='k', label='benchmark (LO)')
    ax.plot(*zip(*pick(l138, 'observed')), color='C0', label=r'obs., 138 fb$^{-1}$')
    ax.plot(*zip(*pick(l138, 'expected')), color='C0', ls='--', label=r'exp., 138 fb$^{-1}$')
    ax.plot(*zip(*pick(l3000, 'expected')), color='C1', ls=':', label=r'exp., 3 ab$^{-1}$')
    ax.axvspan(0.55, 1.0, color='0.93', zorder=0)
    ax.set_yscale('log')
    ax.set_xlabel("$m_{Z'}$ [TeV]")
    ax.set_title(label)
axes[0].set_ylabel(r"$\sigma\,\mathrm{BR}\,\mathrm{BR}^2$ [fb]")
axes[1].legend(loc='upper right')
fig.tight_layout()
figures.save(fig, 'figures/exclusion')

# %% [markdown]
# ## Figure 2: the calibration, reproduced over published expected limit
# Reads `records/calibration.json`.

# %%
fig, ax = plt.subplots(figsize=(6.0, 3.2))
for (label, sel), marker in zip(PLANES, 'os'):
    pts = sorted((p['mZp_gev'] / 1e3, p['ratio']) for p in cal['points'] if sel(p['mZp_gev'], p['mN_gev']))
    ax.plot(*zip(*pts), marker=marker, label=label)
ax.axhspan(0.5, 2.0, color='0.93', zorder=0)
ax.axhline(1.0, color='0.3', lw=0.8)
ax.axvspan(0.55, 1.0, color='0.85', zorder=0)
ax.set_xlabel("$m_{Z'}$ [TeV]")
ax.set_ylabel('this work / CMS, expected')
ax.set_ylim(0.3, 2.2)
ax.legend(loc='upper center', ncol=2)
fig.tight_layout()
figures.save(fig, 'figures/calibration')
