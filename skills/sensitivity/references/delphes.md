# Delphes cards

First decide whether to use Delphes at all (`phenomaton__sensitivity`, Routes).
Truth-level objects with the experiment's efficiencies answer most yield questions.
A calibrated card answers what a search excludes.

Delphes ships cards for ATLAS, CMS (with Phase II and a muon-system variant), LHCb, the future colliders and the LEP detectors.
HEPTAPOD's `DelphesFromHepMC` finds a stock card by name, and takes a custom card by path.
A card gives tracking, calorimetry, object identification in ($p_T$, $\eta$), isolation, jets, tagging and missing energy.
It gives no trigger, no selection, no exposure and no background.
Its object efficiencies are generic, good to about 10-20%.

## Defaults that change a result

| Default (stock CMS card) | Effect | Change |
|---|---|---|
| `ElectronIsolation` and `MuonIsolation` drop leptons above `PTRatioMax` (0.12, 0.25) | the lepton of a boosted decay, inside its jet, never reaches the output | set `PTRatioMax 1e9`; apply the analysis's isolation in the selection from `IsolationVar` or `SumPtCharged` |
| `UniqueObjectFinder` removes jets that share constituents with a lepton or photon | jets near leptons vanish before the analysis sees them | write the `Jet` branch from `JetEnergyScale/jets`; apply the analysis's overlap removal |
| `FastJetFinder` uses R = 0.5 | Run 2 analyses use R = 0.4 | set `ParameterR 0.4` |
| no trigger | every event fires | apply the analysis's trigger efficiency as a weight |
| no pileup | isolation and jet mass are optimistic | state it; the PileUp card variant exists |

For large-radius jets, `FatJet` (R = 0.8) stores the soft-drop groomed four-momentum as `SoftDroppedP4[0]`; its mass is the soft-drop mass.

## Using a card

- Copy the stock card into the entry's `response/` and make each change. List each change in the entry with the reason, and record the card's hash.
- Before a scan, check the output on a few events. Look at the object multiplicities, a lepton inside a jet, and the mass of a reconstructed resonance.
- Keep the HepMC file beside its sample, because a check of the detector response reruns Delphes on it.
- Keep each sample only as large as its question needs.
