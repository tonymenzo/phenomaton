# Changelog

## phenomaton 0.13.25

Added
- Programmatic tool calling (off by default; "Programmatic tool calling" under Advanced when starting a session).
  With it on, a script an agent runs in its shell can call the agent's tools itself, with
  `tb call <Tool> '<JSON>'` or `from toolbase_client import call`, so a chain of tools over many
  points is one command and one summary for the model. Each call is checked and traced as the
  agent's own, the trace marks it as made by a script, and the chat groups a script's calls under
  the command that ran it. A session caps how many such calls one agent makes and how many run at
  once. The skill `phenomaton__scripted-tools` (when to script, how, and the checks that go with
  it) is served only while the setting is on. In the container only for now.
- HEPTAPOD 3.20.0. `DelphesFromHepMC` takes a seed, so a rerun on the same events gives the same
  output. `PythiaFromRunCard` runs in the image, where it found no usable Python interface to
  Pythia. `SummarizeLHE` reads MadGraph event files whose header holds terminal colour codes.

Changed
- When starting a session, "Tools that ask first" under Advanced shows the preset's choice. It had
  a third "Preset" option.
- The README thanks the open-source software the tools run, with a link to its references.
- hylo 0.4.16, toolbase 0.20.0, tooltrace 0.4.1.

## phenomaton 0.13.24

Added
- A note credits the software its run used. From the tools the trace shows were called, it lists
  each program behind them (MadGraph5_aMC@NLO, Pythia, Delphes, FeynRules, FeynCalc and the rest,
  as HEPTAPOD declares them) with its repository, cites the references each asks for, and writes
  the same entries as `software.bib` beside the PDF. Phenomaton, HEPTAPOD, Hylo, ToolBase and
  ToolTrace are always listed. A paper the note already cites is not printed twice. The entries are INSPIRE's; none is
  written by an agent.
- HEPTAPOD 3.19.0, which declares the software its tools run and adds `SoftwareCitations` (bundle
  `inspire`): the programs, keys and BibTeX owed for a list of tools, for work with no note.
- `CITATION.bib`, with the entries for Phenomaton, HEPTAPOD, Hylo, ToolBase and ToolTrace, and a
  README section on citing them and the software the tools run.

Changed
- `PHENOMATON_SELINUX` is also read from `~/.config/phenomaton/container.env`, so the desktop app
  honours it.

## phenomaton 0.13.23

Fixed
- On a Linux system with SELinux (Fedora, RHEL and their relatives) `phenomaton up` stopped with
  "HOME (/home/phenomaton) is not writable": the project and the state directory carry no container
  label, so the container could not write them. The container now runs without the label
  separation there; your files are not relabelled. `PHENOMATON_SELINUX=keep` leaves it in force.
- The window could not be made smaller than 900 by 600, so on a tiling desktop (Pop!_OS, say) it
  overflowed its tile. The minimum is now 480 by 360, and the start page has a layout for a narrow
  window.

## phenomaton 0.13.22

Added
- Setup shows the installed version of Codex and of Claude Code beside each engine's name, for the
  image and for programs installed on this machine (hylo 0.4.15).
- The README says how to cite the paper (arXiv:2612.24004), with a `CITATION.cff`, and where the
  records of the paper's trials are and how to open one.

Fixed
- After an update that brought a newer Codex, the model selector still showed the list the older
  Codex had cached, so the newer models (`gpt-6.3-astra` and others) were missing. The list now
  comes from the installed Codex.

## phenomaton 0.13.21

Changed
- The image is built with Codex 0.178.0 (was 0.162.1). The service offers its newer models
  (`gpt-6.3-astra`, `gpt-6.2-astra`, `gpt-6.2-sol`) only to newer versions of Codex, so they were
  missing from the model selector.

## phenomaton 0.13.20

Added
- The trace view has a find box in its bar (tooltrace 0.4.0): agents by name or id, tool calls by
  tool name, and any node by its identifier (`ag-`, `m-`, `c-`, `f-`), so an identifier cited in a
  note goes straight to its place. `g` focuses it.
- The agent graph has a Tools layer beside Hierarchy and Messages: each agent's card lists the tools
  it called, with counts and failures, and a tool opens that agent's work filtered to it.
- An exported record carries the trace toolbase captured for the session, in `capture/`, so its
  trace can be built again from the record alone (hylo 0.4.14).
- `hylo export --sandbox <dir> --trace-dir <dir>` exports a session that was moved since it ran.

Changed
- An export also scrubs the home path written with dashes for slashes, as in the name of a
  temporary folder.

Fixed
- A session's trace, in the trace view and in an export, lacked the calls a tool made inside a
  background job (a MadGraph run started by a job, say). They are now included. An export built
  without them says how many are missing.

## phenomaton 0.13.19

Added
- A stopped session stays open (hylo 0.4.13). It could only be replayed. Its page keeps the message
  box, and writing to an agent continues the session and delivers the message; `continue` in the top
  bar, and Continue in the session's menu, do it without a message. Codex and Claude Code agents pick
  up their conversations. An agent whose turn was cut off starts again; an idle one waits to be
  written to.
- `SketchDiagram` (heptapod 3.18.0, bundle `diagrams`) draws one Feynman diagram from a description
  of its lines, with no model and no generator.
- The core prompt gives the working directory's layout: a directory per investigation at the top,
  named for its subject, with `scripts/`, tool outputs, `records/` and `note/` inside, files named
  for what they hold, and a line per investigation at the top of `LOG.md`. An assay's directory is
  that directory (was `assays/<name>/`).

Changed
- A note directory shows a reader `note.pdf`, `note.tex` and `figs/`. `note.json`, the sections,
  `figures.py` and its notebook, the class, the logo, LaTeX's files, the preview and the author's
  working files are in its `meta/`. `note.tex` holds the sections' text, and a LaTeX error in a
  section is reported at that file's own line. A note in the earlier layout builds as it is.
- heptapod 3.18.0: the tools keep their own records under `research/` (`research/findings.md`,
  `research/nda/<name>.md` with a plain ASCII name), not at the top of the working directory.

Fixed
- Notes cited scripts and no tool calls. No preset traced the session's tool calls, so `BuildNote`
  found no trace and a `\cite{call:<id>}` or `\cite{file:<path>}` could not resolve. Every preset
  now sets `toolbase.trace`, and the write-up skill asks for the tool call behind a result even when
  a script worked on its output.
- After the computer changed network, every name lookup in a running container waited 5 s on a name
  server that no longer answered, and Codex gave up ("failed to refresh available models: request
  timed out"). A lookup now waits 1 s per server. Restarting Phenomaton picks up the new servers.

## phenomaton 0.13.18

Added
- The `diagrams` and `qgraf` bundles of heptapod 3.16.0, in both loadouts. `DrawDiagrams` typesets
  the Feynman diagrams of a process with TikZ-Feynman (PDF, SVG and editable TikZ source), from
  QGRAF, from MadGraph's own diagrams with MadGraph's numbering, or from FeynGraph;
  `RandomDiagram` draws one at random from a seed; `GenerateDiagrams` and `CountDiagrams` run QGRAF
  on any UFO model at any number of loops. Existing projects pick the bundles up at their next
  start.

Fixed
- MaRTIn could not run in the image: its makefile times FORM with the shell's `time`, which the
  image's `/bin/sh` (dash) does not have, so every diagram failed with "Error 127". heptapod 3.16.0
  runs the makefile under bash. FORM was in the image all along.

Changed
- heptapod 3.16.0. `VisualizeDiagramsTool` is gone from the `nda` bundle; `DrawDiagrams` does its
  work.


Fixed
- A project used earlier on the machine itself could hold that machine's `qgraf_path`, which does
  not exist in the container, and it hid the QGRAF built there: the MaRTIn bundles stayed
  unavailable in that project. Such a path is now set aside (kept in `.phenomaton-host-paths.json`)
  for the one built in the container.
- A flaky test of the app's Python probe: starting a program written a moment earlier could be
  refused as "text file busy"; the probe now tries again briefly.

Changed
- The HEPTAPOD skill `pythia_forward_run_cards` is on in both loadouts, now that they hold the
  `llp` bundle it serves.
- Shorter wording on the setup tab's program rows and in the QGRAF start notice, which the start
  page had cut off at 90 characters.

## phenomaton 0.13.16

Added
- QGRAF, for the two-loop MaRTIn bundles (`martin_run`, `oneloop_martin`), which had no way to run
  in the image. Its licence forbids redistribution and allows each user to download, compile and
  run it for academic research and teaching, so it is not in the image: at the first start with a
  network connection the image fetches QGRAF 3.6.10 from its author's site, checks it against a
  pinned sha256 and builds it in the state directory (about five seconds), where it stays. The
  start page says so, with its terms of use; the setup tab has a QGRAF row and a MaRTIn row.
  `PHENOMATON_QGRAF=off` in `container.env` skips it. A failure is said once and tried again a day
  later.

Changed
- The agent holds every HEPTAPOD bundle. The loadout was a chosen subset, which left out ten
  bundles: `eft` (Wilson coefficients and SMEFTsim cards), `llp` (forward fluxes and
  decay-in-volume yields), `bsm`, `units`, `frgen`, `reverse`, `sherpa`, `sherpa_cpp`, and `arxiv`
  and `figures`, whose tools it already had through `literature`. An agent is still shown only the
  bundles that can run where it is.

## phenomaton 0.13.15

Changed
- The system prompt and the tools skill, so that an agent reaches for the tools and sizes its work to
  the request. The first estimate is of the quantities the request needs, made with the estimation
  tools where they cover it, and simulation is for when the request needs it. Every input comes
  from a source: a recalled number, labelled, is no longer allowed. Rule 4 reads "use a validated
  tool wherever it covers the required calculation, and check independent derivations with it".
  The unattended mode no longer gives a full study as its example. The tools skill says to look in
  the bundle descriptions before working by hand, to grant what the request needs, and to wait a
  turn for a grant instead of doing the calculation by hand; its table of bundles by stage is gone.

Fixed
- The top bar's tabs (`chat`, `graph`, `sessions`, ...): the selected tab's word sits in the middle of
  its pill, at every zoom. Its tall letters stood a pixel and a half above the middle.
- The live/replay badge's text sits in the middle of its outline; "replay" sat toward the bottom
  (hylo 0.4.12).

## phenomaton 0.13.14

Fixed (hylo 0.4.11)
- A session ends when its root agent is terminated: the hub then lists it as finished, to replay. It
  stayed listed as running.
- A document opened beside the chat keeps its distance from it at every width; the two could meet
  and overlap.
- The `run` button and the live/replay badge in a session's top bar keep their text in the middle of
  the outline when the window is zoomed.

## phenomaton 0.13.13

Changed
- An update downloads what changed, not the whole image. Every release was built from nothing, so
  its 3 GB arrived as new layers although nearly all of it, the physics programs above all, was
  the same files as before (3.00 of 3.05 GB fetched again from 0.13.11 to 0.13.12). The image is now
  built on heptapod's own published image, whose layers a release of Phenomaton leaves alone, and
  each layer of its own is reused from the last release where nothing in it changed; the harness's
  dependencies are a layer apart from hylo itself for that reason. The first update to this
  version still fetches Phenomaton's own layers once.

## phenomaton 0.13.12

Added
- The application zooms: Command or Control with `+`, `-` and `0`, in a browser's steps from 50% to
  200%, on the start page and in sessions. It starts at the size you left it.
- In a session, the side panel folds away, and its lower pane shows the activity feed or the files of
  the selected agent's workspace; a file there opens beside the chat. The document panel's left edge
  drags to resize it (hylo 0.4.10).

Changed
- A session's conversation is easier to read (hylo 0.4.10): the agent's text has room around it; a
  tool shows by its own name, with its toolkit small beside it (`MadGraphFromRunCard heptapod`, not
  `mcp__toolbase__heptapod__MadGraphFromRunCard`); six or more tool calls in a row fold to one line
  that opens; and a change of the agent's tools says what changed, not the whole list again.
- The hub's list of sessions folds with the same control as a session's side panel, and its records
  tab is shown only when the project's `records` folder holds one.
- The system prompt asks for mathematics in LaTeX (`$...$`, `$$...$$`), in replies and in messages
  between agents, and not in Unicode symbols: the page typesets LaTeX.

Fixed
- The "live" and "replay" badges in a session's top bar: the text sat above the middle of its outline.
- In a session, the chat and the files view are level with the panes beside them, and math in a short
  field of a message between agents is typeset (hylo 0.4.10).

## phenomaton 0.13.11

Changed
- A new image installs only the toolkits that changed. Every release reinstalled all of them at its
  first start (about a minute), HEPTAPOD included when only Phenomaton's own toolkit differed. A
  toolkit version is now left as it is when its files, the image's program paths and its Python are
  the ones it was installed with. The first start after this update still installs everything once,
  since earlier versions kept no record. The start page says "new image: installing ..." for these,
  and "first start" only in a new state directory.

## phenomaton 0.13.10

Changed
- One loadout where there were two: the one-loop and MaRTIn bundles are in the default loadout, and
  `phenomaton-oneloop` is gone. The bundles are served where Mathematica is set up, and the lead is
  shown only those that can run. A project's copies of the shipped loadouts now follow the toolkit
  from release to release (before, they stayed as first written, so an older project lacked the
  `screen` bundle); a loadout you changed or made yourself is never touched.
- The model menus list every model the Claude account offers, earlier versions included, after the
  current ones, and say "Loading models" until the account's own list is known. Before, the menu
  opened on a fixed list without Fable and filled in a few seconds later (hylo 0.4.9).
- Setup tab: a program's name leads to its home page; what is not set up reads "not configured",
  and a path that is on this machine and not in the container says so in one short line.
- hylo 0.4.9.

## phenomaton 0.13.9

Added
- On a Mac the application updates itself. When a newer release is out the top bar offers **Update**:
  it downloads the release's signed bundle, checks it against the application's updater key and
  installs it in place, then offers **Restart**. Nothing is downloaded before you ask, and the
  application restarts only when you say. Releases carry the bundle
  (`Phenomaton-<version>-<arch>.app.tar.gz`) and `latest.json`, written by `scripts/sign_macos.sh`.
  This version must still be installed from the `.dmg`; later ones update from it. On Linux the bar
  links to the release as before.

Changed
- A release on GitHub carries its section of this changelog as its notes
  (`scripts/release_notes.sh`); they were empty.

## phenomaton 0.13.8

Changed
- Every session's system prompt opens by saying the agent works in a scientific harness: look in the
  bundles it holds for a validated tool before working by hand, use its own reasoning and scripts as
  needed, keep results traceable, and cite sources (`hylo/blocks/harness.md`).
- The lead is shown the tool bundles it holds, one line each, from the start of a session (hylo 0.4.8,
  with the bundle descriptions of heptapod 3.15.1). Before, it learned a bundle existed only by calling
  `ToolCatalog` or reading the tools skill.
- heptapod 3.15.1, hylo 0.4.8, toolbase 0.18.1. The `writeup` and `figures` bundles carry descriptions.

## phenomaton 0.13.7

Fixed
- Linux with Podman (seen on Pop!_OS 22.04 with 3.4.4 and Debian with 5.4.2): the backend did not start,
  the image refusing to run as root. Podman kept the image's own user under `--userns=keep-id` alone; the
  launcher now names the user as well.

## phenomaton 0.13.6

With heptapod 3.15.0, taken from its public release.

Added
- Package-X's `OneLoop.m`, for the `packagex` bundle, with no setup on a Mac: the launcher downloads the one
  file from FeynHelpers' repository on first start (it is not in the image, since only FeynHelpers has its
  author's permission to distribute it), checks it against a pinned sha256 and hands it to the Mathematica
  bridge. `PHENOMATON_PACKAGEX=off` stops the download; a directory uses a copy of your own. The setup tab
  has a Package-X row.

Changed
- heptapod 3.15.0 (was 3.14.23), from `tonymenzo/heptapod`. `ScreenExperiment` is now in its own bundle,
  `screen`, which heptapod serves only when `background_store` names the background libraries' event files;
  the loadouts, the bundle picker and the tools skill list it beside `experiment`.
- Tests and fixtures no longer name private projects; `scripts/public_snapshot.sh` writes the tree for the
  public repository.
