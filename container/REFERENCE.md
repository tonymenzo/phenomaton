# Container reference

The full reference for the image, the launcher and the Mathematica bridge: how the image is built from the toolkit lock, the release procedure, the security model, and the checks that were run. The [container guide](README.md) is the shorter document for using them.

One image holding the whole system (heptapod's external programs, toolbase, hylo, tooltrace, the Claude Code and Codex CLIs, and the heptapod and phenomaton toolkits), so a machine needs a container runtime and a browser and nothing else.
The same image runs under Podman or Docker on a laptop and under Apptainer on a cluster.

**Status: built for linux/arm64, checked under Podman and under Apptainer (nested in a VM, not on a cluster), and run end to end once with a Claude subscription.** `Checks` lists what has passed and what is still owed.

| File | What it is |
|---|---|
| `build.sh` | fetches and verifies the toolkits' release tarballs, stages the harness from pinned releases, and builds the image |
| `toolkits.lock` | which toolkits the image holds: each version, where its tarball is, and its sha256 |
| `toolkits.py` | reads the lock, and fetches, verifies and unpacks the tarballs (`build.sh` and the image build call it) |
| `Dockerfile` | the appliance, on top of heptapod's environment image |
| `entrypoint.sh` | first-run install of the toolkits, every version held, into the state directory |
| `session.py` | inside the container: provision, serve, replay, export, loadouts, doctor |
| `check.sh` | inside the container: everything the image promises, with no model call |
| `phenomaton` | on the host: the launcher, and the one place that decides what the container gets |
| `wolfram_bridge.py` | on a Mac: the Mathematica bridge's helper, which runs the Mac's own `wolframscript` in a sandbox |
| `wolframscript-bridge` | inside the container: the stand-in `wolframscript` that hands each job to the helper |
| `check-bridge.sh`, `bridge-check/` | on a Mac: the bridge against a real Mathematica, with the escape probe |
| `engines/` | hylo engine settings for Claude Code and Codex |

The launcher's commands are listed by `phenomaton help`. Beyond the ones below: `phenomaton toolkit add|list|remove` and `--program KEY=PATH` ([Toolkits and programs of your own](#toolkits-and-programs-of-your-own)).

## Use

```sh
container/build.sh                       # podman or docker; add --sif for Apptainer
export PHENOMATON_IMAGE=phenomaton:0.13.24    # or /path/to/phenomaton-0.13.2.sif
mkdir ~/hbb-study && cd ~/hbb-study
phenomaton check                         # the image's promises, no model call
phenomaton doctor                        # this machine: keys, Mathematica, network
phenomaton up                            # prints the address; open it in a browser
```

`phenomaton up` starts the page (hylo's hub with the phenomaton extension, `hylo/web/`): choose how the session works with you and how the work is divided, choose Dynamic or Manual tool curation and, for Manual, pick the bundles, tools and skills; watch, stop and replay sessions; and read on the setup tab which programs and logins this installation has. Each session works in its own directory, `workspace/<session>/`. `phenomaton session --mode ... --agents ...` runs one session without the page, for a batch job.
Where the image holds a toolkit in more than one version, `phenomaton up --toolkit-version heptapod=<version>` starts the project on another one (see [Choosing a project's versions](#choosing-a-projects-versions)).

On a cluster, run `phenomaton up` on the node and `ssh -N -L 8765:127.0.0.1:8765 <node>` on the laptop.

The simplest way to sign in is on the page: the setup tab has a Sign in control for Claude Code (subscription or Console billing) and for Codex (ChatGPT account or API key). It runs the engine's own login command inside the container, shows the link, and takes the code you paste; the page never reads or stores the credential. From a terminal the same can be done with the launcher. Both an API key and a subscription work, for either engine. The launcher writes the credentials file (`~/.config/phenomaton/credentials.env`, mode 600) itself, reading the secret without echo or from a pipe, never from an argument.

| You have | Command |
|---|---|
| a Claude subscription | `phenomaton login claude`: it prints a link, you sign in there and paste back the code it shows |
| a Claude subscription, without a terminal prompt | `claude setup-token` on your machine, then `phenomaton login claude --token` with the token piped in |
| an Anthropic API key | `phenomaton login claude --api-key` |
| Codex signed in on this machine | `phenomaton login codex --from-host` |
| an OpenAI API key | `phenomaton login codex --api-key` |

A sign-in is needed once because the container is Linux: Claude Code keeps its login on a Mac in the Keychain, which the container cannot read. The interactive sign-in is kept in the state directory, so it lasts across sessions and images. `phenomaton login codex` does the same for Codex, and `phenomaton login status` shows what is set without showing any value.

A loadout the toolkit ships is offered only where it can run: the default always, another only if every bundle it adds to the default can be served on this installation. The default holds the one-loop and MaRTIn bundles, which are served where Mathematica is set up. A project's copy of a shipped loadout follows the toolkit from release to release as long as nobody changed what it grants; one you changed, and a loadout of your own, are never touched.

Mathematica cannot be redistributed. On a Mac, use the Mac's own Mathematica through the bridge (next section). Otherwise either build with `--wolfram` (your own image, linux/amd64, never pushed) and activate once with `phenomaton shell`, or on Linux point at the site's install with `PHENOMATON_PROGRAM_WOLFRAMSCRIPT_PATH` ([Your own build of a program](#your-own-build-of-a-program)). Without it the `feynrules`, `eda` and `wolfram` bundles are unavailable and `phenomaton doctor` says so.

## Toolkits in the image

The image is built from release tarballs, the files `tb install` takes, and from nothing else of a toolkit: no checkout of heptapod or phenomaton is read for it.
`toolkits.lock` lists them.

```yaml
schema: 1
toolkits:
  heptapod:
    - version: "3.14.23"
      default: true
      repo: tonymenzo/heptapod            # a GitHub release asset: repo, tag, asset
      tag: v3.14.23
      asset: heptapod-3.14.23.tar.gz
      sha256: eaf62a80...                 # of exactly that file, all 64 digits
    - version: "3.14.22"                  # a second version, held beside the first
      url: https://example.org/heptapod-3.14.22.tar.gz     # or an https address
      sha256: 6f5c1e03...
  phenomaton:
    - version: "0.12.0"
      default: true
      repo: tonymenzo/phenomaton
      tag: v0.12.0
      asset: phenomaton-0.12.0.tar.gz
      sha256: e625f1c7...
```

`build.sh` does this with it, and stops at the first thing that is not as the lock says.

1. It reads the lock strictly. A toolkit name or version that is not a plain one, a version listed twice, no default or two, an unknown key, an address that is not https, and a sha256 that is not 64 hex digits are all errors.
2. It finds each tarball: in the cache (`TOOLKIT_CACHE`, default `~/.cache/phenomaton/toolkits`, one directory per sha256); else in a directory named in `TOOLKIT_TARBALLS`, as `<toolkit>-<version>.tar.gz`; else from its release with `gh release download` (which reads a private repository with your `gh` login or `GH_TOKEN`), or from its `url`.
3. It compares the file's sha256 with the lock's and refuses a file that differs, wherever it came from. A file in `TOOLKIT_TARBALLS` that is not the lock's is an error, not a reason to download the released one.
4. It checks that the tarball's own `toolkit.yaml` says the name and version the lock lists it under, and that it holds regular files only.
5. It checks that the defaults are the versions the default phenomaton's loadouts pin. A session that names no version runs under those loadouts, so the default is whatever they say.
6. It unpacks every tarball for the credential scan, which reads the whole build context as before.
7. It writes `image.json`: per toolkit every version held (the default first), the default, and each tarball's file name, sha256 and source. The versions are also put on the image as a label, `org.phenomaton.toolkits` (`heptapod=3.14.23,3.14.22;phenomaton=0.12.0`, each default first), which the launcher and the desktop application read with `image inspect`, without starting a container.

The image build checks each tarball against `image.json` once more and unpacks it to `/opt/phenomaton/toolkits/<toolkit>/<version>`.
At the first run in a state directory the entrypoint installs every version with `tb install <that directory> --container`, the default last. At the first run of another image it installs only what changed: a version is left as it is when its tarball's sha256, the image's program paths (`/etc/toolbase/config.yaml`) and its Python are those it was installed with (kept in `.phenomaton/installs.json` in the state directory) and toolbase still holds it. toolbase's own record of such an install names the image it was made under; `image.json` says which image is running.
The versions sit side by side in toolbase's cache (`~/.toolbase/cache/<toolkit>/<version>` in the state directory), and a loadout's `versions:` pin says which one serves.
This is looked at again whenever `image.json` changes, so an image with another set of versions installs its own.
Nothing is downloaded at run time.

The toolkits are unpacked at build time and installed at first run, rather than installed into the image, because toolbase keeps installs in the user's home, which here is the state directory: a directory of the user's own that does not exist when the image is built.
They are installed from the unpacked directory and not from the tarball because toolbase 0.18.0 drops `--container` when it is handed a tarball and builds a virtual environment instead (checked in the image: the same package, unpacked, installs with none).

### Building before an asset is uploaded

```sh
scripts/pack_release.sh v0.12.0                  # build/phenomaton-0.12.0.tar.gz and build/phenomaton.tar.gz
scripts/pack_toolkit.py --repo ../heptapod --ref v3.19.0      # build/heptapod-3.19.0.tar.gz
TOOLKIT_TARBALLS=build BASE_IMAGE=heptapod-env:3.14.23-full container/build.sh
```

`BASE_IMAGE=toolkit` builds on the image the default heptapod's own `toolkit.yaml` offers (`environment.container.image`), which is what a release does: the environment's layers are then the published ones, the same from one release of Phenomaton to the next. With docker, `BUILD_CACHE_FROM=<the last release's image>` reuses each layer whose inputs did not change, so an update fetches only the layers after the first one that did. The recipe is in that order: programs and tools, the harness's dependencies (`harness-requirements.txt`, which `build.sh` writes from hylo's and tooltrace's metadata), hylo and tooltrace themselves, then the toolkits and the release's own files.

`scripts/pack_toolkit.py` follows HEPTAPOD's recipe: the tag's tracked files (`git archive`, which honours a repository's `export-ignore` lines), packed by `tb export` (toolbase 0.18 on `PATH`, or `TB=<its path>`).
It then rewrites the archive so that it depends on those files and nothing else: members sorted, no owner name, one fixed time, no time in the gzip header.
Packing the same tag twice gives the same bytes, and the script prints the sha256 to put in the lock.
`scripts/pack_release.sh` is the same for this repository, with the shipped loadouts kept: `tb export` leaves `.toolbase/` out as a project's own state, and the image needs them.

The tar stream is the same on any machine. The gzip bytes are the same wherever zlib compresses alike, which is not promised for every zlib, so the file attached to a release is the reference; the `tar sha256` the script also prints says whether a rebuild elsewhere holds the same content.

### Adding a version, or another toolkit

Add an entry to the lock with the tarball's sha256, and build.
For another toolkit, add its name with one version marked `default: true`. A loadout must name it, pinned at that version, for a session to use it, and the hub's tool picker shows the toolkits listed in `hylo/web/manifest.json`.

To change a default, change the pins in `.toolbase/loadouts/*.yaml`, release phenomaton with them, and move `default: true` in the lock to match. The build refuses a lock and loadouts that disagree.

### Compatible with this image

The image's environment (the programs, the Python and its packages) is built for the default version of heptapod: its `requirements.txt` and the LoopTools driver it compiles are what the environment image is made from.
Another version runs in that same environment.
It works only if it needs nothing the image lacks: no Python package or newer version of one, no program, no compiled file that the default does not have.
The build cannot decide that, so **listing a version in the lock is the maintainer's claim that it is compatible**, made by comparing the two releases' `requirements.txt`, `environment.yml`, `toolkit.yaml` (the configuration and what the bundles require) and the files the environment image compiles.
`phenomaton check` then verifies what can be verified: every version is installed without an environment of its own, and a project set to each one is served from that version's install.

A version other than the default also runs under the default's loadouts and presets, which were written for the default. That a bundle or skill they name exists in the other version, and means the same, is part of the same claim.

### Choosing a project's versions

A project runs on one version of each toolkit. The version is chosen before the page or a session starts, holds for every session started until the next start, and is remembered in the project.

```sh
phenomaton up --toolkit-version heptapod=3.14.22        # this project now runs on 3.14.22
phenomaton up                                           # and still does
phenomaton up --toolkit-version heptapod=default        # back to the image's default
phenomaton session --toolkit-version heptapod=3.14.22   # the same choice, for one session without the page
```

The option is repeatable, one per toolkit. Changing a version means stopping the page and starting it again.

It is per project and not per session because that is what toolbase does: it serves a toolkit at the version the project's active loadout pins (`default.loadout` in `.toolbase/serve.yaml`), whatever loadout a session is handed, and every session of the page shares the project.
So the launcher makes the project's active loadout a copy of the one it was with the chosen pin (`phenomaton-heptapod-3-14-22.yaml`, written beside it; the shipped loadouts are not changed), and every session is given the matching copy of its own loadout, so that its configuration names the versions it is served.

- **Checked before anything starts.** The launcher compares the option with the image's label and refuses a version the image does not hold before a container is started. `session.py` checks again, against `image.json` (and is the only check for an image without the label, a `.sif`, and `--native`), before it writes or starts anything.
- **Remembered** in `.hylo/toolkit-versions.json` in the project: `chosen` (what the project was set to, absent for the defaults) and `ran` (what it last started on). The file is in the project, which the agents of a container can write, so it is read as data: a version in it is used only if it is one the image holds, exactly as one on the command line, and it can name nothing else. A remembered version that the image no longer holds is dropped with a line saying so, and the project runs on the default.
- **A project that already has sessions** and is started on other versions than it last ran on is allowed, and told once: a line on the launcher's output and on the setup page's row ("this project's earlier sessions ran on 3.14.22"), gone at the next start. Each session's record states the versions it ran on (`toolbase.toolkits` in its `manifest.json`, which an exported record carries), so earlier sessions stay attributable.
- **The setup page** has a Toolkits group: each toolkit with the version this project is running and the others the image holds ("3.14.22 · also held: 3.14.23"). It is read-only; `phenomaton doctor` prints the same.
- **The desktop application** asks on its start page, beneath the Image row, for each toolkit the image holds in more than one version (`app/README.md`).
- **Natively** (`--native`) the option takes a version installed in this machine's toolbase cache that has every bundle the shipped loadouts name. Nobody has claimed such a version compatible with the programs installed here.

The presets, the page and the shipped loadouts always come from the default phenomaton. Another phenomaton version therefore changes the tools and skills the sessions are served, and not their role prompts.

toolbase could serve a session its own version if `Orchestrator(loadout=...)` chose each toolkit's install from that loadout's `versions` instead of from the active project's pins alone (`discover_toolkits()` in `toolbase/serve/orchestrator.py`); hylo already hands each session's pins over. Until then a version is the project's.

### Releasing

The lock lists this repository's own package by its sha256, so the lock is not inside that package (`.gitattributes` leaves it out), and the package does not depend on the commit it is packed from.

1. Bump the version: `toolkit.yaml`, `pyproject.toml`, the loadouts' pins, `app/src-tauri/Cargo.toml` and `app/package.json` (the application's build stops if those two are not `toolkit.yaml`'s), `CHANGELOG.md`. Commit.
2. Run `scripts/pack_release.sh` and put the version and the sha256 it prints in the lock's phenomaton entry. If heptapod's pin moved, attach its tarball to its release and update its entry too. Commit. This commit does not change the package.
3. Tag. The release workflow packs the toolkit again, stops if the result is not the file the lock lists, attaches `phenomaton-<version>.tar.gz` and `phenomaton.tar.gz` to the release, and builds the image from the lock.
4. On a Mac, at the tag: `scripts/sign_macos.sh <directory>` builds, signs and notarizes the application and writes the disk image, the update bundle (`Phenomaton-<version>-<arch>.app.tar.gz`) and `latest.json`. Attach the bundle and `latest.json` to the release first and the disk image last: installed applications offer a release once it holds the disk image, and update from the other two. The update bundle is signed with the updater's private key (`~/.tauri/phenomaton-updater.key`, or `UPDATER_KEY`), whose public half is `plugins.updater.pubkey` in `app/src-tauri/tauri.conf.json`. Installed applications accept updates signed with that key only, so it is kept and backed up outside the repository.

If the workflow's sha256 differs from the one packed on your machine (a different zlib), run the workflow by hand before tagging. It prints the sha256 it builds, which is the one to put in the lock.

### The harness

toolbase is installed from PyPI at the version `build.sh` pins (`TOOLBASE_VERSION`; `TOOLBASE_REF` builds from a checkout instead, for an unreleased toolbase). The package on PyPI was compared with the tag `v0.18.0`: the same files.
hylo and tooltrace still come from checkouts beside this repository, at pinned tags, with `git archive`. Neither publishes a release artefact. With a wheel or sdist attached to each release, or on PyPI, they would be pinned by version and sha256 like the toolkits, and the image would need no checkout but heptapod's, for the environment image's recipe.

## Toolkits and programs of your own

The image is the default for everyone: everything works with nothing installed. Two things let someone with their own tools or builds use them in the same place, without rebuilding the image.

### A toolkit of your own

```sh
phenomaton toolkit add ~/work/mykit-0.1.0.tar.gz     # a `tb export` tarball, or a toolkit's directory
phenomaton toolkit list                              # the image's toolkits, and yours
phenomaton toolkit remove mykit                      # or mykit@0.1.0
```

`add` installs the toolkit with toolbase into the state directory, beside the image's toolkits, and records it (`.phenomaton/toolkits.json` in the state directory: name, version, the source's file name and sha256, the date). With `--native` it is `tb install` on this machine, recorded in `~/.config/phenomaton/toolkits.json`.

- **Its environment.** A toolkit that asks for Python packages (a `requirements.txt` with anything but `orchestral-ai`, `mcp` or `toolbase` in it, a bundle with `deps`, an `environment.yml`) gets an environment of its own from toolbase: a virtual environment in the state directory, with its requirements downloaded. That is the one command here that needs the network for something other than the model and the literature, and only when the toolkit has requirements. A toolkit with none runs on the image's Python and is added offline.
- **Using it.** The shipped loadouts and presets do not change: they are what was tested, and an added toolkit does not join their ceiling by itself. It reaches a session through Manual tool curation on the page (the tool picker lists your toolkits beside heptapod and phenomaton), through "Restrict available tools", or through a loadout of your own that names it (`phenomaton session --loadout mine`).
- **Loadouts.** A loadout may name a toolkit held here: the image's, or one you have added, at a version you have added. A loadout someone shares that names a toolkit you have not added is refused, and the message says what to add. Nothing is ever added because a loadout or a record asks for it.
- **The setup page** lists yours in its Toolkits group ("yours · 0.1.0"), and says when one no longer checks out.

**A toolkit is code.** Its tools run inside the container with the agents' reach: the project and the state directory, and the network. Natively they run as you. Adding one is your decision and nobody else's.

- `toolkit add` is a launcher command. It takes a path you give on the command line, mounted read-only for the one command. No agent, loadout, record or page can run it.
- The name and version are the toolkit's own (`toolkit.yaml`) and must be plain; a name that is one of phenomaton's own toolkits is refused; a tarball must hold regular files only.
- The record is in the state directory, not the project, and it is not taken at its word: an entry counts only while toolbase has that version installed and a checksum of its files is the one taken when it was added. One that fails is shown as not usable and no loadout may name it.
- The tool picker learns of your toolkits from a copy of the page's extension that lists them. For a container the launcher has the image write that copy into a directory on the host and gives it to the page read-only, since it holds the page's own files.
- What remains: in a container the agents can write the state directory, which holds every installed toolkit, the image's included. An agent that set out to could change an installed toolkit and its record together, as it already could change heptapod's files there. That predates this and is bounded by the container, not by these checks. Natively the agents' sandbox does not let them write there.

### Your own build of a program

On Linux, a build of one of HEPTAPOD's external programs on the host can replace the image's:

```sh
phenomaton up --program mg5_path=/opt/my/MG5_aMC            # for this run
```

or, to keep it, a line in `~/.config/phenomaton/container.env`:

```
PHENOMATON_PROGRAM_MG5_PATH=/opt/my/MG5_aMC
```

The keys are HEPTAPOD's own settings: `mg5_path`, `pythia_path`, `delphes_path`, `rivet_path`, `sherpa_path`, `form_path`, `looptools_path`, `feynrules_path`, `wolframscript_path`, `background_store` (in the file, `PHENOMATON_PROGRAM_` and the key in capitals). `--program` is repeatable, works on any command, and wins over the file for the same key.

- **Read on the host.** The launcher reads the file and the option; nothing in the project or the state directory, which the agents can write, can name a program.
- **Checked before anything starts.** The path must be a full path that exists, in a directory of its own: not a top-level or system directory (mounting `/usr/local/bin` would hide the image's), and not your home, the project or the state directory, or anything holding or inside them.
- **Mounted read-only at its own path**, and HEPTAPOD is configured to use it for every session of that start. A program that is one file (`form_path`, `wolframscript_path`) has the directory holding it mounted; a `wolframscript` inside an installation's `Executables` has the installation mounted. The next start without it uses the image's again.
- **The setup page** says which are yours ("yours, mounted read-only") and whether the file HEPTAPOD expects is there (`bin/mg5_aMC`, `bin/pythia8-config`, `FeynRules.m`, ...). The doctor looks; it does not run your program.

**What can work.** The program runs inside the container, on the image's Linux and its libraries. A host build works only if it is compatible with them: the same architecture, a C library no newer than the image's, and every library it links either inside its own directory or in the image. That is yours to establish; nothing here can check it beyond the file being present. MadGraph also writes into its own tree (compiled pieces, caches), which a read-only mount refuses: use a tree that has already been run once, for the processes and options you need.

**On a Mac the container is still Linux**, so a program built on the Mac cannot run in it, and the launcher says so and stops for every key but one. `background_store` is data and is accepted. Mathematica and FeynRules go through the bridge (next section), not `wolframscript_path` and `feynrules_path`. MadGraph is refused although it is mostly Python: a tree used on the Mac holds macOS binaries, and a fresh one would have to compile into a read-only mount. To use a Mac's own builds, run on this machine (`--native`).

For Mathematica on Linux this replaces binding the installation by hand: `PHENOMATON_PROGRAM_WOLFRAMSCRIPT_PATH=/opt/Wolfram/Mathematica/14.1/Executables/wolframscript`. Its licence must be one the container can use (a network licence, or one inside the installation); a licence in your home directory is not mounted. This case has not been run.

## Mathematica on a Mac (the bridge)

The image has no Mathematica, and on Apple silicon there is no Linux engine to put in it. On a Mac that has Mathematica, the tools in the container hand each Mathematica job to the Mac's own `wolframscript`, which runs confined by the macOS sandbox. Nothing needs setting: `phenomaton doctor` says "this Mac's own Mathematica, sandboxed, through the bridge", and the `wolfram` and `eda` bundles and the loop tools that need only FeynCalc become available.

FeynRules (GPL-3.0) is in the image at `/opt/feynrules`, from its release archive, which `build.sh` checks against a pinned sha256 (`FEYNRULES_VERSION`, `FEYNRULES_SHA256`, `FEYNRULES_TARBALL` for a build without the network). The bridge's Mathematica runs on the Mac, so the launcher copies that directory out of the image once for each version, to `~/.cache/phenomaton/feynrules-<version>` (which no container can write), and mounts it back read-only at the same path. FeynCalc 10.2.0 (GPL-3.0) and FeynArts 3.12 (LGPL), which FeynCalc loads as an add-on, are in the image under `/opt/wolfram/Applications/FeynCalc`, each from the GitHub archive of one pinned commit (`FEYNCALC_COMMIT`, `FEYNARTS_COMMIT`, their `_SHA256` and `_TARBALL`); `container/fapatch.py` patches FeynArts at build as FeynCalc's `FAPatch[]` would on first load, which gives the same files. `/opt/wolfram` is Mathematica's base directory (`MATHEMATICA_BASE`, `WOLFRAM_BASE`), so `<< FeynCalc` finds it after the user's own `Applications`: a FeynCalc installed in your Mathematica is the one loaded. For the bridge the launcher copies `/opt/wolfram` out as it does FeynRules, to `~/.cache/phenomaton/wolfram-feyncalc-<version>`, and the helper starts Mathematica with it as base directory. It does not when the Mac's own base directory (`/Library/Mathematica`, `/Library/Wolfram`) holds a licence, packages or start-up files, which Mathematica would then miss, or with `PHENOMATON_FEYNCALC=off`; the setup page says which FeynCalc is offered. Package-X's `OneLoop.m` is not shipped: Package-X is no longer distributed, and FeynHelpers carries that one encoded file by its author's permission. For the bridge the launcher fetches it once from FeynHelpers' repository at a pinned commit (`raw.githubusercontent.com`, about 370 kB), checks its sha256, and keeps it in `~/.cache/phenomaton/packagex-oneloop-<version>`, mounted read-only and readable in the sandbox; `packagex_path` is then set for the project while the bridge is on. A start without the network leaves the `packagex` bundle unavailable and tries again at the next. A Mathematica mounted into the container on Linux gets no download: set `packagex_path` yourself.

To use a FeynRules of your own instead, add one line to `~/.config/phenomaton/container.env` (or set it in the environment):

```sh
PHENOMATON_FEYNRULES=/path/to/FeynRules
```

Without it the image's own is used. A FeynRules directory already named in the native paths file (`~/.config/phenomaton/paths.yaml`, `feynrules_path`) is used without it. The setup page cannot set this for the container: the page runs inside the container, and the mounts are decided by the launcher on the Mac before the container starts.

| Setting | What it does |
|---|---|
| `PHENOMATON_WOLFRAM` | unset: the bridge is used when it can be, and nothing is said when it cannot. `off`: not used. `host`: used, and the launcher stops with the reason if it cannot start |
| `PHENOMATON_WOLFRAMSCRIPT` | the `wolframscript` to run. Otherwise the one on `PATH`, else `/usr/local/bin/wolframscript`, else the one inside `Mathematica.app`, `Wolfram.app`, `Wolfram Engine.app` or `WolframScript.app` in `/Applications` |
| `PHENOMATON_FEYNRULES` | the FeynRules directory (the one holding `FeynRules.m`) |
| `PHENOMATON_FEYNCALC` | `off`: do not offer the image's FeynCalc and FeynArts to this Mac's Mathematica |
| `PHENOMATON_PACKAGEX` | a directory holding Package-X's `OneLoop.m` to use, or `off`: do not download it |
| `PHENOMATON_WOLFRAM_READ` | further directories Mathematica may read, colon separated: add-on packages kept outside Mathematica's own folders |
| `PHENOMATON_WOLFRAM_MAX_SECONDS` | the longest a job may run (1800) |
| `PHENOMATON_WOLFRAM_PYTHON` | the Python for the helper |

Each is read from the environment, else from a `KEY=value` line in `~/.config/phenomaton/container.env`, the file the desktop app reads too. The file is read as text and never run.

The bridge needs `/usr/bin/sandbox-exec`, a licensed `wolframscript`, and a Python 3.9 or later for the helper (standard library only): `/usr/bin/python3` where the Xcode command line tools are installed, else Homebrew's. Without the tools `/usr/bin/python3` is a stub that offers to install them, so it is not run. It is for macOS under Podman or Docker only. The kernel is the one your `wolframscript` is configured to start (`WOLFRAMSCRIPT_KERNELPATH`, else `WolframScript.conf`); FeynRules 2.3.49 needs a kernel older than 14.

How it works:

- The launcher starts the helper (`wolfram_bridge.py`) for `up`, `session`, `doctor` and `shell`, and stops it when it exits; the helper also stops by itself if the launcher is killed, and kills every job it started. Each launcher has a helper of its own, for its project.
- The helper listens on `127.0.0.1` only, on a port the system picks. The container reaches it as `host.containers.internal` (Podman) or `host.docker.internal` (Docker), which the runtime forwards to the Mac's loopback. Each connection carries a token made for that run, compared in constant time.
- The container's `wolframscript` is a stand-in, mounted read-only at `/opt/phenomaton-bridge` with the port and the token. It forwards the arguments, the working directory and `FEYNRULES_PATH`, relays the output as it arrives and exits with Mathematica's status. If it is killed, the connection closes and the helper kills the job's process group.
- Scripts carry absolute paths, so a file must have one path on both sides. On a Mac the project is therefore mounted at its own path instead of `/work`, whether or not the bridge is on, so that a project's records do not depend on it; Linux keeps `/work`. FeynRules is mounted read-only at its own path. Only the toolkit's driver script, which lives in the state directory, is translated (`/home/phenomaton/...` to the state directory). `replay` opens a record in an empty project at `/work`.
- heptapod is given the two paths for each session and in the project's `.toolbase/config/heptapod.yaml`, which is taken out again when the bridge is off.

Almost every job is Wolfram Language an agent wrote, so the helper does not try to tell safe code from unsafe. It accepts a request by its shape, and the sandbox is the boundary.

| Protection | How |
|---|---|
| Only three kinds of call run | `-f SCRIPT` with the script inside the project; `-f DRIVER ModelPath=.. FeynRulesPath=.. OutputDir=.. Key=value...` with a toolkit driver, the model and the output directory inside the project and FeynRules the configured directory; `-code` with one of heptapod's three fixed probes. Paths are resolved (links and `..`) before they are checked. Anything else is refused and Mathematica is not started. Nothing from a request reaches a shell |
| No network but loopback | the sandbox profile denies all network except this machine's loopback, which `wolframscript` and its kernels use to talk to each other |
| Writes only in the project | the profile allows writing to the project, temporary directories, `~/Library/Caches/Wolfram` and RunProcess's stream directory, and nothing else. Mathematica's own folders (`~/Library/Wolfram`, `~/Library/Mathematica`) are read-only, so a job cannot leave a start-up file or a paclet for your next Mathematica to run |
| No front end | the kernel may not start Mathematica's application (it does for `Export` of graphics and for notebook functions); under the sandbox that aborted and left a crash report each time. Such a call now waits and ends at the caller's time limit, so figures are made with the figure tools. |
| Your files are not readable | the profile denies reading `/Users`, `/Volumes` and the state directory (where the engine logins are), then allows the project, FeynRules, the toolkit driver's directory, Mathematica's own folders (where FeynCalc lives) without your Wolfram account's sign-in, and `PHENOMATON_WOLFRAM_READ` |
| No other way out | no Apple events, no launching through LaunchServices or launchd, no keychain, no signals to or inspection of processes outside the sandbox |
| A clean environment | Mathematica gets `HOME`, `USER`, a fixed `PATH`, `TMPDIR` and the kernel choice; none of your keys or tokens |
| Nothing left running | each job is its own process group, killed when the caller goes away, when it runs too long, and when the launcher exits |

What it does not protect:

- **The project is fully exposed to Mathematica**, to read, change and delete, exactly as it is to the agents.
- **The token is readable by the agents**, and by anything else running as you. It keeps strangers on a shared machine out; it is not what confines a job. An agent with the token can only ask for what the stand-in asks for.
- **Loopback is open to a job.** It can reach services listening on this Mac's `127.0.0.1` (the phenomaton page, a local database, a development server). Those need their own authentication.
- **Temporary directories are shared.** A job can read and write `/private/tmp` and your user's temporary and cache directories, where other programs of yours keep temporary files; the kernel does not start without them.
- **System locations stay readable** (`/Applications`, `/usr`, `/etc`, `/private/var`), as do Mathematica's own folders: your licence file, kernel history and persistent objects.
- **`sandbox-exec` is deprecated by Apple.** It works on current macOS and is what Apple's own tools use, but it could go in a later release; the helper refuses to start without it.
- **A network licence server is not reachable**: its address would have to be allowed in the profile, which is not built. A licence on this machine works.
- **A session recorded at `/work` keeps that path.** A project made on a Mac before this (when it was mounted at `/work`) still opens: its sessions are listed, shown, exported and replayed. Their working files are no longer listed in the page's file browser, which looks for them at `/work/workspace/...`; they are in the project's `workspace/` as before.

`container/check-bridge.sh` runs all of this against a real Mathematica (see Checks); `--tools` adds more of heptapod's tools.

## Without the container (`--native`)

`phenomaton up --native` (and `doctor`, `sessions`, `export`, `loadout`) runs on this machine itself, with the programs you installed and the toolkits `tb install` put here. It is the way to use a Mac's own Mathematica at full speed, and the way to use builds you maintain.

```sh
export PHENOMATON_PYTHON=/path/to/venv/bin/python      # a Python with hylo and toolbase
phenomaton doctor --native                             # every program's path, and what is missing
phenomaton up --native
```

The programs' paths are whatever `tb config set heptapod ...` holds, or a file `~/.config/phenomaton/paths.yaml` (`PHENOMATON_PATHS`) of the form `heptapod: {mg5_path: ..., pythia_path: ...}`, which applies to the session and leaves `tb config` alone. The loadouts' pinned toolkit versions must be installed; `doctor` says which are not.

Nothing isolates a native session but the engines' own sandboxes, set up as the evaluation runner sets them:

- the agents write only in the project's `workspace/`;
- of your home directory they can read only the workspace, the session store, the toolkit installs and the programs' own directories (every other entry is denied by name for the file tools, and by the sandbox for the shell);
- their shell has no network unless `PHENOMATON_NATIVE_NETWORK=1` (the tools, which the sandbox does not cover, reach the literature and the PDG);
- their Python is heptapod's, and your shell startup files are not read;
- a project below a `CLAUDE.md` or `AGENTS.md` is refused, since the engines would load it.

This is weaker than the container: it rests on each engine's sandbox, the tools themselves run unconfined as you, and the versions are whatever is installed. `replay` is not offered natively, because a record from someone else is opened only in a container of its own.

## Sharing

| To share | Command | What the other person does |
|---|---|---|
| a curated loadout | `phenomaton loadout export NAME` | `phenomaton loadout import FILE`, then `phenomaton up --loadout NAME` |
| a conversation | `phenomaton export SESSION` | `phenomaton replay FILE.tar.gz` |

A loadout is a small YAML file of toolkits, bundles and version pins.
An exported conversation is hylo's record of the session (every prompt, reply, tool call and result, and unless `--no-files` the working files, each up to 50 MB), with machine paths scrubbed in the record and no engine login. The working files are copied as they are.
Both print a sha256 to send alongside.

What is shared is data from someone else and is treated that way.

- An imported loadout is parsed by toolbase's own loader with a safe YAML reader, may name only toolkits this image holds at the versions it holds, and may contain only plain names. It cannot install anything, and it is refused rather than adjusted. A loadout pinned to other versions needs the matching image.
- A replayed record is mounted read-only into an empty project with an empty state directory, so no key or login is in the container. hylo unpacks an archive with tarfile's `data` filter, serves it under a content security policy that runs no script from the record, and refuses every write. hylo's replay does trust file paths written in a record, follows links in a record given as a folder, and puts no limit on an archive's size; here that reaches only the container's own files, never yours, and is the reason replay always runs in a container of its own.
- An export contains whatever the agents read and wrote. Read it before sending it; `--no-files` leaves the working files out.

## What protects what

The launcher gives the container two directories and one port.

| Protection | How | Covers |
|---|---|---|
| The agents see only the project | mounts are the project (`/work`; on a Mac its own path) and a state directory (`HOME`); the launcher refuses a home directory as the project; Apptainer runs with `--containall` | your files, SSH keys, other projects, other logins |
| No privilege inside | runs as your uid, `--cap-drop=ALL`, `no-new-privileges` (OCI); `--no-privs` (Apptainer); the entrypoint refuses root | escaping to root in the container, setuid programs |
| SELinux | on a system with SELinux the container runs with `--security-opt label=disable`, because the project and the state directory carry no container label and relabelling would change your files; `PHENOMATON_SELINUX=keep` leaves the labels in force for folders you have labelled yourself | nothing more: the label separation between this container and the host is given up, and the rows above still hold |
| The agents cannot widen their own tools | `phenomaton session`: the loadouts and the hylo configuration are written by a first container run and mounted read-only for the session. `phenomaton up`: a Manual selection, or a restricted ceiling, is written into the session's configuration when it starts | an agent editing its loadout or limits (but see below for `up` with a named loadout as the ceiling) |
| The UI is not on the network | published on `127.0.0.1` only (OCI); bound to loopback (Apptainer); every API call needs the session token, checked in constant time, with a Host check against DNS rebinding | other machines; other users on a shared node only by the token |
| Keys are not in the image or on a command line | an env file of mode 600 passed with `--env-file`; the build takes the harness with `git archive`, unpacks every toolkit tarball to read it, and refuses a context holding anything that looks like a key | image layers, registries, `ps` |
| Runaway jobs | `--pids-limit`, and `PHENOMATON_MEMORY` and `PHENOMATON_CPUS` (OCI) | the host running out of processes or memory |
| A known image | `image.json` records every toolkit version held with its tarball's sha256, and the commit or release of every other source; toolbase records the image in each install | "which code answered this" |

## What it does not protect

- **A toolkit you add is code you chose to run**, with the agents' reach, and a program of yours runs as the image's would. The checks on both keep anyone else from adding or naming one; they say nothing about what yours does.
- **The key is visible to the agents.** An agent's shell can read the environment and the state directory, and the container has outbound network (the model API, INSPIRE, HEPData). A page an agent reads could instruct it to send the key somewhere. Use a key with a spending limit, kept for this purpose. Closing this needs an outbound allowlist, which is not built.
- **Under `phenomaton up` a ceiling that is a named loadout is a file the agents can reach.** The page saves loadouts into the project, so they cannot be mounted read-only, and a Dynamic session whose ceiling is "the loadout phenomaton" reads that file. Whether hylo reads it once at the start or again at each grant has not been checked. Use Manual, or Dynamic with a restricted ceiling, where the ceiling must hold against the agents.
- **Approvals bound the container, not the work.** With `--auto-approve`, or an engine set to allow its shell, an agent can delete or overwrite anything in the project. Keep the project under version control or a copy elsewhere.
- **On a shared node the token is the whole gate.** Apptainer uses the host's network, so another user on the node can reach the port. Treat the address as a password and prefer a compute node of your own to a login node.
- **Resource limits do not apply under Apptainer.** Use the scheduler's.
- **The image is not signed and its base is pinned by tag, not digest.** Publishing it needs both.

## Checks

Run on 2026-11-30 with the image built from the refs in `image.json`, on an Apple-silicon Mac (Podman 6.2.1 machine, linux/arm64).

On 2026-12-02 the image was built from the release tarballs instead (Podman 6.2.1, linux/arm64, on the 3.14.23 environment image; the tarballs from a local directory, since they were not yet attached to their releases), and `phenomaton check` passed on it.
An image holding heptapod 3.14.23 and 3.14.22 was built the same way: `phenomaton doctor` lists both, both install with no environment of their own, `phenomaton check` passed, and a state directory first used with the one-version image installed 3.14.22 at its first run with the other.
With that image, `phenomaton up --toolkit-version heptapod=3.14.22` started the page with the setup row "3.14.22 · also held: 3.14.23"; a session started there with no request is recorded on heptapod 3.14.22, and an Orchestrator given its loadout's pins, as hylo gives them, served heptapod from the 3.14.22 install. A restart without the option kept 3.14.22; `heptapod=default` returned to 3.14.23, said once that the earlier session ran on 3.14.22, and the next session is recorded on 3.14.23; `heptapod=3.14.21` was refused with no container started. The desktop application, built unsigned and started on a project remembering 3.14.22, ran the launcher with `--toolkit-version heptapod=3.14.22`.
The two releases have the same `requirements.txt`, `environment.yml` and LoopTools driver, and their `toolkit.yaml` differ in the version line only.
On 2026-12-02, with an image built from this branch: two small toolkits were added in the container, one with no requirements (run on the image's Python, added offline) and one needing `toolz` (given its own environment by toolbase, which took a few minutes to download). `toolkit list` and the setup page showed both as yours; a loadout naming them was imported and a project provisioned with it; toolbase served both and a tool of each was called directly (`add_numbers(2, 3)` gave 5; the other reported its own `toolz`); the page's catalogue listed all four toolkits; a session started with no request and its tools chosen by hand ran a host process for each; a loadout naming a toolkit not added was refused; both were removed. A `background_store` directory was mounted read-only and reported as yours; on this Mac `mg5_path` and `pythia_path` were refused with the reason. A host build of a program replacing the image's was not run: that needs a Linux host, and its path through the launcher is covered by tests with a stand-in runtime only.

Not run with these images: an agent session, Apptainer, `--wolfram`, linux/amd64, `--native` with `--toolkit-version`, and a tool call made by an agent on the other version (no model was called).

| Check | Podman | Apptainer 1.5.5 |
|---|---|---|
| The image builds; heptapod's own check passes in the build | passed | (same image, converted to a 2.8 GB `.sif` in 5 min) |
| `phenomaton check`: runs as the caller, first-run install with no venv, the three loadouts resolve, hylo accepts the configuration, the external programs run, MG5 computes the Z width (0.08396 GeV) | passed, 49 s | passed, 14 s |
| The toolkits serve: heptapod 149 tools and phenomaton 4 with the image's configuration, and a PDG tool call returns | passed | not run |
| No capabilities, `NoNewPrivs`, no host files or environment visible | passed | passed |
| Read-only image: nothing under `/opt` or `/etc` can be written, and MG5 still generates, compiles and runs | passed (now the default) | passed |
| MG5 event generation (200 Drell-Yan events) | not run | passed, 18 s |
| A curated loadout exported from one project and imported into a fresh one, which then provisions with it; a loadout naming an unknown toolkit refused | passed | not run |

Apptainer was run inside a privileged Fedora container in the Podman machine, as an ordinary user with the project and state on the container's own disk. That exercises the launcher's flags and the read-only image, not a site's Apptainer version, user-namespace policy or filesystems.

Two things these runs taught:

- `/tmp` must be node-local. A parallel `make` coordinates through a named pipe in `/tmp`, and a filesystem shared from macOS cannot hold one, so MG5's compile hung. Under Apptainer the launcher now backs `/tmp` with `$PHENOMATON_TMP`, `$TMPDIR` or `/tmp` on the node, never with the state directory.
- On a Mac the project is shared into the Podman machine, which is slow for the many small files a build writes (49 s against 14 s on a local disk).

One request end to end, under Podman with the read-only image, signed in with a Claude subscription (`phenomaton login claude`), assistant mode with one agent:

| Check | Result |
|---|---|
| The session starts, the UI answers only with its token, and the port is on loopback | passed |
| The root, starting with the phenomaton toolkit, grants itself what the question needs (the `mg5`, `ufo`, `pdg` and `jobs` bundles) with the loadouts mounted read-only, and the loadout file is unchanged afterwards | passed |
| The engine's own tools (shell, file writes, skills) work with no capabilities and no new privileges | passed |
| MadGraph, through heptapod's tool, gives the leading-order width of Z to e+ e- as 83.96 MeV; the agent checks it against the tree formula (83.965 MeV) and the PDG tool (83.93 +- 0.13 MeV) | passed, in about 70 s |
| `phenomaton export`, then `phenomaton replay` of the archive in a clean container: the same 77 events and the same answer, a write refused (403), no login or key in that container | passed |
| The exported archive holds no token, credentials file, UI token or home path | passed |

That run also showed a gap, since fixed: the exported record held the conversation but not the working files, because hylo's export copied only sandboxes kept in its store and the root works in the project's `workspace/`. With the fix (hylo branch `fix/export-sandbox-dir`, which `build.sh` now takes) the same session exports with its 474 working files, 8.4 MB.

The same request natively (`--native`, the Mac's own MG5_aMC 3.8.1 and heptapod 3.14.23 from toolbase's cache, Claude subscription from the Keychain):

| Check | Result |
|---|---|
| `doctor --native` finds every configured program and the pinned toolkit versions | passed |
| The agent's shell cannot read `~/.zshrc`, `~/.ssh` or a keys directory, cannot write outside the workspace, and has no network; it can write inside the workspace | passed |
| The agent's `python` is heptapod's, with numpy, scipy and sympy | passed, after letting the sandbox read the Python installation the venv links to |
| MadGraph through heptapod's tool gives 0.08396 GeV, checked against the PDG tool | passed, in about 60 s |

The page, from an empty project (`phenomaton up`), in the container and natively:

| Check | Container | Native |
|---|---|---|
| The hub starts and names itself phenomaton; the six presets are two choices; the picker offers only heptapod and phenomaton | passed (also asserted by `phenomaton check`) | passed |
| The picker marks as unavailable exactly what this installation lacks | passed: the seven bundles that need Mathematica, QGRAF or Package-X | passed: none, with the programs' paths given |
| The setup tab lists each program with its path, the logins and the pinned versions | passed | passed |
| A session started from the page runs on the chosen engine in its own workspace and answers | passed: Manual selection of five bundles, MadGraph width in about 30 s | passed: Dynamic, PDG lookup in about 25 s |
| A Manual selection is the session's ceiling as well as its starting tools | passed | not run |
| Stop from the page, then replay through the page; a write to the stopped session is refused | passed (403) | stop passed |
| Sign-in from the setup tab: each method produces its link on the engine's own host (claude.ai, platform.claude.com, auth.openai.com); cancel leaves no login process behind | passed, in a container with a fresh state, as far as the link | signed-in state shown for both engines |

Completing a sign-in from the page with a real account has not been done.

The Mathematica bridge, run on 2026-12-01 with `container/check-bridge.sh` on the same Mac (macOS 15.1, Podman 6.2, the image `phenomaton:0.12.0` with this checkout's `session.py` mounted over the image's, Mathematica 13.3 chosen by `WolframScript.conf`, FeynRules 2.3.49). Everything inside the container was heptapod's own Python called directly, with no agent and no model call.

| Check | Result |
|---|---|
| `doctor` reports Mathematica as the Mac's own, sandboxed, and FeynRules as mounted from the host; the `eda`, `feynrules`, `oneloop` and `wolfram` bundles become available, and unavailable again with the bridge off | passed |
| heptapod's probes (`wl_probe`, `WolframRunner.check_available`), a script through `WolframRunner.run_script` that writes a result file, four jobs at once | passed |
| `FeynRulesToUFOTool` on heptapod's test model `S1_LQ_RR.fr` (the Standard Model plus a scalar leptoquark) writes a complete UFO into the project | passed, in 44 s (45 s for the same driver run directly on the Mac, with the same 174 vertices) |
| Eleven requests refused without Mathematica starting: a script outside the project and in the state directory, other `-code`, a working directory outside, a wrong token, a `..` path, a symlink out, a driver with its model or output outside, a project script with arguments, another option | passed |
| The escape probe, run as a script through the bridge: 23 attempts from Mathematica and from a shell it starts (write outside the project, in the home directory and a kernel start-up file; read `~/.ssh`, `~/.config`, a file beside the project, the state directory, the Wolfram account; fetch a URL from Mathematica, with `curl` and by raw TCP; an Apple event, launching an application, a launchd job, a keychain item, another process's environment, a signal to another process) | all denied; both controls (writing in the project) worked |
| Killing the stand-in ends the job on the host; no kernel and no helper left after the launcher exits | passed |
| The cost of a call | `-code 1+1` takes 1.05 to 1.10 s from the container against 0.85 s directly on the Mac: about 0.2 s a call |

Run on 2026-12-02 through the launcher itself, with a scratch state directory and no model call:

| Check | Result |
|---|---|
| With nothing set the bridge is on; a FeynRules directory comes from `container.env` or the native paths file, and without one the setup check says which line to add; `off` in the file turns it off and the environment overrides the file; `host` with no `wolframscript` stops with the reason; unset with none says nothing | passed |
| `phenomaton up` and `phenomaton session`: the project is mounted at its host path and is the working directory, nothing is at `/work`, the bridge's directory is read-only, and under `session` the loadouts and the configuration are read-only at the host path; a job answers | passed |
| The launcher interrupted mid-job (SIGINT to its process group): launcher, container, helper and kernel gone | passed |
| The launcher killed mid-job (SIGKILL): the helper notices and stops, with its kernel, within seconds. The container the dead launcher started runs on, as it did before the bridge | passed |
| `podman kill` of the container mid-job: the job's kernel is killed, the launcher exits, the helper stops | passed |
| Two launchers at once on two projects: a helper each, with its own port and token; one refuses a script of the other's project; killing one container leaves the other's helper | passed |
| `phenomaton check` with the project at its host path (this checkout's `check.sh` mounted over the image's) | passed |
| A project whose sessions were recorded at `/work`: `sessions`, the hub's list and each session's page data, `export`, and `replay` of that export (a write refused, 403) | passed; its working files are not listed by the file browser (above) |
| `check-bridge.sh --tools`, heptapod's own code in the container: `ValidateLagrangianTool` (33 s, 5 checks passed); `WriteFeynArtsModel` (26 s: the FeynArts driver, its UFO comparison with 174 vertices each side, and the load in FeynCalc's FeynArts); `RunWolframScriptBatch` with four scripts (3.2 s for four that each pause 2 s); `ComputeDecayRate` for V to f fbar (11.91595787261221 GeV, heptapod's reference value); `OneLoopAmplitude` for the QED vacuum polarisation in FeynArts' SM (one bubble, UV pole -e^2 (pp g - p p)/(12 pi^2); FeynCalc 10.2.0, FeynArts 3.12) | passed, with no change to the sandbox profile |

Not checked for the bridge: Docker (only Podman was run); a network licence; the tools that need Package-X; a Mac without the Xcode command line tools; an agent session using it.

Still owed:

1. A run on a real cluster under its own Apptainer.
2. A linux/amd64 build, and with it `--wolfram`. Docker Hub lists Wolfram's image for amd64 only, so on Apple silicon the `--wolfram` image runs under emulation.
3. A team run (workers, grants to them) and a full study; a Codex run; the provenance trace switched on.
4. A native Codex run (its permission profile is written but untested), and a native run of model building with Mathematica.

## Versions

`build.sh` serves the toolkits `toolkits.lock` lists (heptapod 3.19.0 with phenomaton 0.13.24, the versions the loadouts pin) and takes the environment image's recipe from heptapod's `feat/container-image-3.14.23` branch.
That recipe was brought to the current releases on 2026-11-30, each looked up at its source that day.

| Program | Version | Note |
|---|---|---|
| MG5_aMC | 3.8.1 | sha256 checked |
| Pythia 8 | 8.318 | built from source, sha256 checked; the campaign ran 8.317 |
| FORM | 5.0.2 | sha256 checked; built with mpfr, zstd and flint |
| Rivet, YODA | 4.1.5, 2.1.5 | conda-forge |
| ROOT | 6.40.04 | conda-forge, already current |
| Delphes | 3.5.1 | built from source against that ROOT, sha256 checked |
| LHAPDF, HepMC3, FastJet | 6.5.6, 3.3.1, 3.5.3 | conda-forge |
| Sherpa | 3.0.0 | the newest on conda-forge; 3.0.2 exists upstream |
| LoopTools | 2.16 | sha256 checked, already current |
| FeynRules | 2.3.49 | sha256 checked (`--wolfram` only) |
| Wolfram Engine | 15.0.0 | linux/amd64 only (`--wolfram` only) |
| Python, GCC | 3.13.18, 15.3 | Python is the newest heptapod allows; GCC 16 exists and was not taken, since 15 is what MG5 3.8.1 is known to compile under here |
| Node, Claude Code, Codex | 26, and the CLI versions on the building machine | |

Pythia and Delphes are built from source, because conda-forge's ROOT and Delphes are built against Pythia 8.312 and would hold it back. The full image therefore also holds conda-forge's Pythia 8.312, which its ROOT links; heptapod is pointed at 8.318 and the image check confirms a compiled program loads it.

## What this is a stand-in for

toolbase has no packages yet (pinned toolkits with shipped loadouts and a lock) and no export of one as an image, and hylo has no launcher or session list. `build.sh`, `toolkits.lock`, `session.py` and the launcher do that wiring by hand for this one system. As those land in toolbase and hylo, these files shrink to configuration.
