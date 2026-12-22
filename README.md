<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo/phenomaton-dark.svg">
    <img src="logo/phenomaton.svg" alt="" height="34" align="absmiddle">
  </picture>
  &nbsp;<strong>Phenomaton</strong>
</h1>

***Phenomaton*** is a research system for agent-driven particle phenomenology.

Its architecture combines high-energy physics tools (built on existing HEP software and served via MCP), domain-specific instructions (via skills), and agent orchestration to form a provider-agnostic *scientific harness*. These components condition agents to reliably compose validated tools into phenomenological investigations, with enough structure to make established calculations predictable and enough freedom to develop approaches that haven't been fully prescribed.

[HEPTAPOD](https://github.com/tonymenzo/heptapod) supplies the scientific toolkit, [ToolBase](https://github.com/alexr314/toolbase) serves tools and skills, and [Hylo](https://github.com/tonymenzo/hylo) provides the higher-order harness through which agents can dynamically acquire and grant tools/skills, spawn other agents, and coordinate their work. [ToolTrace](https://github.com/tonymenzo/tooltrace) records the agent interactions, tool calls, and computational artifacts.

## Quickstart

The default setup runs the physics software in a container, which the application downloads on first use. See [Other ways to run](#other-ways-to-run) for alternative setups. Mathematica must be installed and configured separately.

### macOS

Install [Podman](https://podman.io) with Homebrew, or start Docker Desktop if you already use it:

```bash
brew install podman
```

Download the `.dmg` from the [latest release](../../releases/latest), open it, and install Phenomaton.

### Linux

Download the `.deb` or `.rpm` for your machine from the [latest release](../../releases/latest). From the download directory, install it with your package manager.

On Debian or Ubuntu:

```bash
sudo apt install ./Phenomaton_x.y.z_amd64.deb
```

On Fedora:

```bash
sudo dnf install ./Phenomaton-x.y.z-1.x86_64.rpm
```

These commands normally install Podman too. If you already use Docker, start it before opening Phenomaton. For ARM64, use the `arm64` `.deb` or `aarch64` `.rpm` package.

### Start a session

1. Open Phenomaton, choose a project directory, and select **Set up** (or **Start** if setup is complete). The application prepares the container runtime and downloads the image on first use.
2. On the **setup** tab, sign in to Claude Code or Codex using your account or API key.
3. On the **sessions** tab, configure the session and enter a request, or start the session in idle.

The project directory holds your sessions, records, and working files. Quitting the application stops its backend; you can reopen the project later.

## Other ways to run

The desktop, terminal, and cluster routes use the same container image. You can also use your own physics software through a coding agent or the [native web interface](container/README.md#native-installation).

| Route | For | Needs |
|---|---|---|
| [Desktop application](app/README.md) | A laptop or workstation | Podman or Docker |
| [Terminal](#terminal) | A shell and a browser | Podman or Docker |
| [Cluster](container/README.md#cluster) | Compute nodes | Apptainer and SSH access |
| [Coding agent](container/README.md#coding-agent) | Claude Code or Codex without the web interface | ToolBase and local physics software |

### Terminal

Install Podman or Docker and make sure it is running. On macOS with Podman, initialize a VM once, then start it:

```bash
podman machine init --cpus 6 --memory 12288 --disk-size 80
podman machine start
```

Use the same release for the launcher and image:

```bash
PHENOMATON_VERSION=x.y.z
git clone --branch "v${PHENOMATON_VERSION}" --depth 1 https://github.com/tonymenzo/phenomaton.git phenomaton
export PATH="$PWD/phenomaton/container:$PATH"
export PHENOMATON_IMAGE="ghcr.io/tonymenzo/phenomaton:${PHENOMATON_VERSION}"

mkdir -p ~/my-study
cd ~/my-study
phenomaton up
```

Open the printed address in a browser. The `PATH` and image settings above apply to the current shell. See the [container guide](container/README.md) for sign-in, commands, cluster setup, and configuration.

## Sessions

A session is configured on the **sessions** tab.

| Option | Values |
|---|---|
| Interaction | *Assistant*: a conversation. *Autonomous*: one request carried to a final answer. |
| Organization | *Solo*: one agent. *Duo*: a lead and one worker. *Team*: a lead that creates and reviews workers. |
| Harness, model | Claude Code or Codex, and the models the lead and workers use. |
| Tool curation | *Dynamic*: the lead assigns tools as needed. *Manual*: you select the bundles, tools and skills. |

Each session page has the conversation, the agent graph, the working files, and a trace of every tool call with its arguments and outputs.

## Mathematica

The standard image does not include Mathematica. FeynRules, FeynCalc and FeynArts are included, and they and the other Wolfram-based calculations need a Mathematica installation; FORM-based calculations do not. On macOS, Phenomaton can use your local Mathematica through its bridge. On Linux, it can mount a compatible installation. See [Mathematica setup](container/README.md#mathematica).

## Extending

You can [add toolkits, use local program builds, or select toolkit versions](container/README.md#extending), and [set the authors and figure style](container/README.md#authors-and-figure-style) for generated notes. The [settings files](container/README.md#settings-files) section lists every file you can edit by hand.

## Skills

Scientific procedures are supplied as skills that agents load as needed, covering model construction, rates, constraints, sensitivity, and scientific writing. The `phenomaton__assay` skill connects these into a complete study. See the [skills catalogue](skills/README.md) for each procedure and its instructions.

## Trial records

The trials evaluated in the paper are published as records, one archive per trial, on the [trial records](https://github.com/tonymenzo/phenomaton/releases/tag/paper-records-v1) release.
Each archive is named by the label the paper uses (`CT2`, `XSec-C1`).

To inspect one:

1. Install Phenomaton 0.13.20 or later and open a project.
2. Put the archive, as downloaded, in the project's `records` folder.
3. Open the records tab and select the record.

A record is read-only. It shows each agent's conversation, the messages between agents, the working files and the trace of tool calls.
A citation in the paper gives a trial label and identifiers: `ag-` is an agent, `m-` a message, `c-` a tool call and `f-` a file.
In the trace view, paste an identifier in the find box to go to it.

The trials ran with [phenomaton 0.10.5](https://github.com/tonymenzo/phenomaton/releases/tag/v0.10.5), [heptapod 3.14.23](https://github.com/tonymenzo/heptapod/releases/tag/v3.14.23), hylo 0.3.5 and toolbase 0.17.0.

## Development

From the repository root, using Python 3.12 or 3.13:

```bash
pip install -e '.[test,analysis]'
pytest
python scripts/compose_presets.py --check
```

The Hylo presets are generated from `hylo/blocks/`. See the [desktop build](app/README.md#build), [image build](container/README.md#building-an-image), and [release procedure](container/README.md#releasing) for packaging.

## Citation

If you use Phenomaton in your work, please cite [arXiv:2612.24004](https://arxiv.org/abs/2612.24004).

```bibtex
@article{Menzo:2026enc,
    author = "Menzo, Tony",
    title = "{Phenomaton: an engine for autonomous particle phenomenology}",
    eprint = "2612.24004",
    archivePrefix = "arXiv",
    primaryClass = "hep-ph",
    reportNumber = "FERMILAB-PUB-26-0919-T",
    month = "12",
    year = "2026"
}
```

[CITATION.bib](CITATION.bib) also holds the entries for HEPTAPOD, Hylo, ToolBase and ToolTrace.

Many of the tools Phenomaton uses run open-source software written and maintained by others. Just as early FORTRAN and C routines still form the backbone of modern computing, these packages form the bedrock of agentic phenomenology. If you (or your agent) use a tool that runs one of these, please cite that package along with Phenomaton and HEPTAPOD. See HEPTAPOD's [CITATIONS.md](https://github.com/tonymenzo/heptapod/blob/main/CITATIONS.md#software) for the list and the references.

In a session this is automatic. A note lists the software behind the tools that were called, cites it in its references, and leaves the same entries as `software.bib` beside the PDF. Without a note, the `SoftwareCitations` tool returns the entries for a list of tools.

## License

[GNU General Public License v3.0](LICENSE).
