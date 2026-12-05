# %% [markdown]
# # Figures of the example note
# Each figure reads the records in `../records` and is saved to `figures/`; nothing here simulates.

# %%
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, NullFormatter, ScalarFormatter

from phenomaton import figures
figures.use()
REC = Path('../records')

# %% [markdown]
# ## Figure 1: the width over the mass, and the width against its estimate
# It shows that $\Gamma/m_S$ rises to $\lambda^2/16\pi$ away from the top threshold, and that the computed width
# meets the dimensional estimate there: the ratio is 0.065 at 200 GeV and 0.94 at 1 TeV (lower panel).
# Reads `records/widths.json`.

# %%
pts = json.loads((REC / 'widths.json').read_text())['points']
m = [p['m_gev'] for p in pts]
fig, (ax, rx) = plt.subplots(2, 1, figsize=(6.0, 4.0), sharex=True, gridspec_kw={'height_ratios': [3, 1]})
ax.plot(m, [p['width_over_mass_per_lambda2'] for p in pts], color='k')
ax.set(xscale='log', yscale='log', ylabel=r'$\Gamma/m_S$')
ax.text(0.97, 0.10, r"$\lambda = 1$, $S \to \bar{t}\mu^+$", transform=ax.transAxes, ha='right')
rx.plot(m, [p['ratio'] for p in pts], color='k')
rx.axhline(1, color='0.6', lw=0.8, ls='--')
rx.set(xscale='log', xlabel=r'$m_S$ [GeV]', ylabel=r'$\Gamma/\Gamma_{\rm NDA}$', ylim=(0, 1.1))
rx.xaxis.set_major_locator(FixedLocator([200, 500, 1000, 2000, 3000]))
rx.xaxis.set_major_formatter(ScalarFormatter())
rx.xaxis.set_minor_formatter(NullFormatter())
figures.save(fig, 'figures/width')
