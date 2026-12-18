# Running Phenomaton

Use a launcher from the same release as the image. The [main README](../README.md#terminal) gives the terminal setup.

## Commands

Run commands from your project directory, with `PHENOMATON_IMAGE` set to the image or `.sif` file you want to use. `phenomaton help` lists the launcher's options.

| Command | Purpose |
|---|---|
| `phenomaton up` | Start the web interface and print its address |
| `phenomaton doctor` | Show configured programs, logins, and toolkit versions |
| `phenomaton check` | Run the image's installation checks without a model call |
| `phenomaton sessions` | List the project's sessions |
| `phenomaton export SESSION` | Export a session record and working files |
| `phenomaton replay RECORD.tar.gz` | Open an exported record read-only |
| `phenomaton shell` | Open a shell inside the container |
| `phenomaton session --mode assistant --agents solo --engine claude` | Open one session without the multi-session hub |

The project directory is mounted as the workspace. A separate state directory, normally `~/.local/share/phenomaton`, retains toolkit installations and sign-ins. See [isolation and limits](#isolation-and-limits) for the other mounts and access rules.

## Sign-in

Use **Sign in** on the web interface's **setup** tab, or use the launcher:

| Command | Purpose |
|---|---|
| `phenomaton login claude` | Sign in to Claude Code interactively |
| `phenomaton login codex` | Sign in to Codex interactively |
| `phenomaton login claude --api-key` | Supply an Anthropic API key |
| `phenomaton login codex --api-key` | Supply an OpenAI API key |
| `phenomaton login codex --from-host` | Copy an existing local Codex login into the container's state |
| `phenomaton login status` | Show which credentials are configured, without printing them |

Follow the sign-in link and prompts. API-key commands read the secret from a prompt or standard input, not a command-line argument. Credentials persist in the state directory or `~/.config/phenomaton/credentials.env`, so an image update does not require signing in again unless the credentials expire.

## Cluster

Install Apptainer using your site's instructions and obtain a compute-node allocation. The example assumes the node can be reached by SSH; use your site's jump-host configuration if required.

On the cluster, install the launcher and prepare the image once:

```bash
PHENOMATON_VERSION=x.y.z
git clone --branch "v${PHENOMATON_VERSION}" --depth 1 https://github.com/tonymenzo/phenomaton.git phenomaton
export PATH="$PWD/phenomaton/container:$PATH"
mkdir -p ~/phenomaton-images
apptainer build "$HOME/phenomaton-images/phenomaton-${PHENOMATON_VERSION}.sif" "docker://ghcr.io/tonymenzo/phenomaton:${PHENOMATON_VERSION}"
```

On the allocated compute node, set the launcher path to that checkout, use the same version number, and start the project:

```bash
export PATH="/path/to/phenomaton/container:$PATH"
export PHENOMATON_RUNTIME=apptainer
PHENOMATON_VERSION=x.y.z
export PHENOMATON_IMAGE="$HOME/phenomaton-images/phenomaton-${PHENOMATON_VERSION}.sif"
mkdir -p ~/my-study
cd ~/my-study
phenomaton up
```

Keep that process running. In a separate terminal on your laptop, replace `COMPUTE_NODE` with the node's SSH address:

```bash
ssh -N -L 8765:127.0.0.1:8765 COMPUTE_NODE
```

Open the address printed by `phenomaton up`, including its token, in your laptop's browser. If you start with `--port PORT`, use that port in both positions in the tunnel command. Apptainer uses the scheduler's resource limits; the launcher uses node-local temporary storage for builds. Follow your site's policies for container builds, scratch storage, and SSH access.

## Coding agent

Install Claude Code or Codex, Python 3.12 or 3.13, and the physics programs needed for your calculations. Download `phenomaton.tar.gz` from the [Phenomaton release](https://github.com/tonymenzo/phenomaton/releases/latest) you want to use and the matching toolkit archive from [HEPTAPOD releases](https://github.com/tonymenzo/heptapod/releases). Use the HEPTAPOD version pinned in that Phenomaton release's `.toolbase/loadouts/`. From the download directory:

```bash
pip install toolbase
tb install heptapod-x.y.z.tar.gz
tb install phenomaton.tar.gz
```

Configure the external-program paths using [HEPTAPOD's installation instructions](https://github.com/tonymenzo/heptapod/tree/v3.18.0#readme). Then, from the project directory, connect the loadout to your agent:

```bash
tb connect claude-code --loadout phenomaton
# For Codex instead:
# tb connect codex --loadout phenomaton
```

Start the corresponding coding agent in that project. This route uses local software and does not start Phenomaton's web interface.

## Native installation

The web interface can also use local software. Install the toolkits and programs as above, plus Hylo with its engine and ToolBase integrations. See [Hylo's installation instructions](https://github.com/tonymenzo/hylo#readme).

With the launcher on `PATH`, run from your project:

```bash
export PHENOMATON_PYTHON=/path/to/venv/bin/python
phenomaton doctor --native
phenomaton up --native
```

The selected Python must import Hylo and ToolBase. Program paths come from `tb config set heptapod ...`, or from `~/.config/phenomaton/paths.yaml`:

```yaml
heptapod:
  mg5_path: /path/to/MG5_aMC
  wolframscript_path: /path/to/wolframscript
  feynrules_path: /path/to/FeynRules
```

The file overrides paths for the session without changing ToolBase's saved configuration. The loadouts' pinned toolkit versions must be installed; `doctor --native` reports missing requirements. The desktop application's **This machine** mode uses this same setup; see its [configuration guide](../app/README.md#native-mode).

Native mode relies on the coding engines' sandboxes, and scientific tools run as your user outside those sandboxes. Replay of imported records requires a container.

## Mathematica

The standard image does not include Mathematica. It does include FeynRules, which needs a Mathematica to run, as do the other Wolfram-based operations; FORM-backed operations do not. Check the **setup** tab or run `phenomaton doctor` to see which capabilities are available.

### macOS

The launcher can send Mathematica jobs to a licensed local `wolframscript` through the macOS bridge. It also needs a working Python 3.9 or later and `sandbox-exec`; the bridge reports missing requirements through `doctor`.

FeynRules, FeynCalc and FeynArts need no setup: on first start the launcher copies the image's own to `~/.cache/phenomaton` for your Mathematica to load. A FeynCalc already installed in your Mathematica is used in place of the image's; `PHENOMATON_FEYNCALC=off` in the same file keeps the image's out altogether. Package-X's library of analytic one-loop results (`OneLoop.m`) is not in the image, because only FeynHelpers has its author's permission to distribute it: the launcher downloads that one file from FeynHelpers' repository on first start, to the same cache. `PHENOMATON_PACKAGEX=off` stops that, and `PHENOMATON_PACKAGEX=/path/to/OneLoopFromPackageX` uses a copy of your own. To use your own copy instead, create `~/.config/phenomaton/container.env` if needed and add:

```text
PHENOMATON_FEYNRULES=/path/to/FeynRules
```

Use the directory containing `FeynRules.m`. An existing `feynrules_path` in the native paths file is also recognized, and takes the image's place. If automatic Mathematica discovery fails, add `PHENOMATON_WOLFRAMSCRIPT=/path/to/wolframscript`. Restart the application or launcher after changing these settings.

Mathematica jobs run in a sandbox with access to the project and required software directories. Loopback networking and certain temporary/cache directories remain accessible. See the [bridge implementation and its limits](REFERENCE.md#mathematica-on-a-mac-the-bridge) for kernel compatibility, additional settings, and validation coverage.

### Linux

To use an existing installation, add its executable path to `~/.config/phenomaton/container.env`:

```text
PHENOMATON_PROGRAM_WOLFRAMSCRIPT_PATH=/opt/Wolfram/Mathematica/14.1/Executables/wolframscript
```

Replace the example with your actual path. The launcher mounts the installation read-only. Its binaries must be compatible with the image, and the licence must be accessible from inside the container; a licence stored only in your host home directory is not mounted.

Alternatively, [build a private image](#building-an-image) with `container/build.sh --wolfram` and activate it through `phenomaton shell`. Do not publish that image with the Wolfram software included.

## QGRAF

The two-loop MaRTIn tools (`martin_run`, `oneloop_martin`) need [QGRAF](http://cefema-gt.tecnico.ulisboa.pt/~paulo/qgraf.html). Its licence says it is "not to be redistributed without explicit permission", and that it may be downloaded, compiled and run for academic research and teaching, so the image does not contain it. At the first start that has a network connection, Phenomaton fetches QGRAF 3.6.10 from its author's site to your machine, checks the archive against a pinned sha256, builds it with the image's Fortran compiler and keeps it in the state directory (`.cache/phenomaton/qgraf-3.6.10`, with its terms beside it as `LICENSE`). The start page says when it does this, and the setup tab has a QGRAF row.

Add `PHENOMATON_QGRAF=off` to `~/.config/phenomaton/container.env` to skip it; the MaRTIn bundles are then not offered. Use it only for work its licence allows. If the download or the build fails (a compute node with no network, say), Phenomaton says so once and tries again a day later.

## Extending

### Add a toolkit

```bash
phenomaton toolkit add /path/to/mykit-0.1.0.tar.gz
phenomaton toolkit list
phenomaton toolkit remove mykit
```

An added toolkit becomes available in the tool picker. Select it using **Manual** tool curation or a loadout of your own; adding it does not change the shipped loadouts. A toolkit with extra dependencies may download packages into its own environment.

### Use a local program build

On Linux:

```bash
phenomaton up --program mg5_path=/opt/my/MG5_aMC
```

For a persistent setting, put `PHENOMATON_PROGRAM_MG5_PATH=/opt/my/MG5_aMC` in `~/.config/phenomaton/container.env`. The program is mounted read-only and must be compatible with the container's architecture and libraries. Programs that need to modify their installation tree require additional preparation. On macOS, use native mode for local program builds; Mathematica uses the bridge above.

### Select toolkit versions

```bash
phenomaton up --toolkit-version heptapod=x.y.z
phenomaton up --toolkit-version heptapod=default
```

Only versions held in the image can be selected; the published image may contain only one version. The choice is remembered per project and applies to sessions started until you stop and restart with another choice. Use `phenomaton doctor` or the **setup** tab to inspect available versions. Native mode selects among locally installed versions.

## Authors and figure style

Copy the templates from the repository root, then edit them:

```bash
mkdir -p ~/.config/phenomaton
cp AUTHORS.example.yaml ~/.config/phenomaton/authors.yaml
cp STYLE.example.mplstyle ~/.config/phenomaton/figures.mplstyle
```

The launcher mounts these settings read-only. `PHENOMATON_AUTHORS` and `PHENOMATON_STYLE` can point to alternative files. They control the authors and plot style of generated notes.

## Settings files

Everything you may edit by hand is in `~/.config/phenomaton/`. Create the directory and a file when you first need one. Each line of an `.env` file is `NAME=value`; a variable of the same name in the environment takes precedence. Restart Phenomaton after a change.

| File | Edit it to | Also written by |
|---|---|---|
| `container.env` | choose an image or runtime, [mount a program of your own](#use-a-local-program-build), point the [Mathematica bridge](#mathematica) at your installation, or turn off the [QGRAF download](#qgraf) | nothing |
| `paths.yaml` | name your physics programs for **This machine** | the **setup** tab |
| `native.env` | name the Python and toolkit for **This machine** when they are not found | the start page's **Python** row |
| `app.env` | keep earlier images (`PHENOMATON_KEEP_IMAGES=1`) | the start page's **Updates** row |
| `authors.yaml`, `figures.mplstyle` | set the [authors and figure style](#authors-and-figure-style) of notes | nothing |
| `credentials.env` | give API keys to the terminal launcher, in place of signing in; keep it at mode 600 | nothing |

A file the application also writes keeps your other settings; `paths.yaml` is written again without its comments.

The rest is kept by Phenomaton and is not meant to be edited:

| Location | Holds |
|---|---|
| `.hylo/` in a project | sessions, records, and the session presets, which are written again at each start |
| `.toolbase/` in a project | the tools served to the project and its toolkit settings. Change a setting with `tb config set`, or on the **setup** tab, not in the file |
| `~/.local/share/phenomaton/` | the container's home: engine sign-ins and installed toolkits |
| `~/.cache/phenomaton/` | copies of what the image ships for the Mathematica bridge; safe to delete |
| `~/.toolbase/` | ToolBase's own toolkits and settings on this machine |

A project's `.toolbase/` settings travel with the project. Program paths set while a project ran on one machine stay in it; in the container, those for programs the image provides are set aside, and the **setup** tab reports any other that the container cannot see.

## Sharing

Export a session with `phenomaton export SESSION` and open it with `phenomaton replay RECORD.tar.gz`. Replay displays the saved record; it does not rerun the calculations. Exports include working files unless `--no-files` is supplied, so review them before sharing.

To share a tool selection, use `phenomaton loadout export NAME`, then `phenomaton loadout import FILE`. Start it with `phenomaton session --loadout NAME`. The required toolkit versions must be available on the receiving installation.

## Building an image

Use the build script from the source release you intend to package. The toolkits and their checksums are pinned in `container/toolkits.lock`; Hylo, ToolTrace, and the HEPTAPOD environment recipe require the source checkouts specified by `container/build.sh`. The script's header lists path and version overrides.

From that release's repository root, after preparing those prerequisites:

```bash
container/build.sh
# Or include Wolfram software for private use:
# container/build.sh --wolfram
# Or also produce an Apptainer image:
# container/build.sh --sif
```

The build prints the image name. Set `PHENOMATON_IMAGE` to it, change to a project directory, and run `phenomaton check`. See the [build reference](REFERENCE.md#toolkits-in-the-image) for source layout, toolkit compatibility, and staging unreleased packages.

## Releasing

Follow the [release procedure](REFERENCE.md#releasing) and the release workflow. It covers version changes, packing toolkit archives, recording their checksums, tagging, and publishing the image and desktop packages.

## Isolation and limits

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
