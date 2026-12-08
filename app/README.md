# Desktop application

The desktop application opens Phenomaton's web interface in a native window. It starts the backend for a project and stops it when you quit. Sessions and working files remain in the project directory so you can return to them later.

Use the application and bundled launcher from the same release.

## Installation

Download a package from the [latest release](../../../releases/latest). Linux packages are available for ARM64 (`arm64` or `aarch64`) and x86-64 (`amd64` or `x86_64`). Choose the package matching your machine and distribution.

For Debian or Ubuntu, from the download directory:

```bash
sudo apt install ./Phenomaton_x.y.z_amd64.deb
```

For Fedora:

```bash
sudo dnf install ./Phenomaton-x.y.z-1.x86_64.rpm
```

Use the ARM64 filename on an ARM machine. These packages recommend Podman, which `apt` and `dnf` normally install with the application. Installing with `dpkg -i` or `rpm -i`, or disabling recommended packages, does not install a runtime for you. If you already use Docker, start it before opening Phenomaton.

On macOS, install Podman (`brew install podman`) or Docker Desktop. Use the `.dmg` when one is listed in the release. If a `.dmg` is not listed, [build the macOS application](#build) from the corresponding release tag or use the [terminal route](../README.md#terminal).

## First run

1. Open Phenomaton and keep **Container** selected.
2. Choose a project directory for sessions and working files.
3. Read the runtime and image checks. Select **Set up** to create or start Podman's VM if needed and download the image. If everything is ready, the button reads **Start**.
4. On the **setup** tab, sign in to Claude Code or Codex. Start a session from the **sessions** tab.

A missing runtime produces **Get Podman**, which opens the installation instructions. Install it, then select **Check again**. If Docker is stopped, start it yourself and check again. A failed setup step shows its error; retrying continues the remaining setup. **Cancel** stops setup in progress.

The application uses the image matching its version. You can choose a different image or runtime by adding `PHENOMATON_IMAGE=...` or `PHENOMATON_RUNTIME=...` to `~/.config/phenomaton/container.env`. Restart the application after changing these settings. The [settings files](../container/README.md#settings-files) section lists every file you can edit. For Mathematica and FeynRules, see the [container guide](../container/README.md#mathematica).

## Text size

Command (Control on Linux) with `+` and `-` makes everything in the window larger or smaller, in the steps a browser uses from 50% to 200%, and with `0` puts it back to 100%. It works on the start page and in a session alike, and the application starts at the size you left it (`PHENOMATON_ZOOM=<percent>` in `~/.config/phenomaton/app.env`).

## Updates and problem reports

The **Updates** row on the start page says whether the application looks for a newer release on its own. With **Automatic** it asks GitHub's public releases API once a day; with **Manual** it asks nothing until you select **Check now**, which asks at once (at most once every 30 seconds). The request carries no account, token, name or path. The row says what was last learned: up to date, a newer version, or that a check you asked for could not reach GitHub. When a newer release is out, the top bar shows its version and **What's new** (the changelog at that release, in your browser); a release is offered only once it holds a package for your system. On a Mac, **Update** downloads the release, checks its signature and installs it in place of the running application, showing how far the download is; nothing is downloaded before you select it. **Restart** then starts the new version, which stops the backend as quitting does. If the update cannot be installed (the application is on a read-only volume, or the release holds no update bundle), the bar says so and offers **Download**, the release page. On Linux the bar offers **Download**: installing a package needs your package manager, so the application does not replace itself.

The row's choice is kept as `PHENOMATON_UPDATE_CHECK=on` or `off` in `~/.config/phenomaton/app.env`. Setting the variable in the environment fixes the choice, and the row shows it as set there.

After an update, once the new version has started, the application removes the images of earlier versions of Phenomaton (about 9 GB each) in the background: only images named as this application names its own, with a plain `X.Y.Z` tag older than its version, never one named by `PHENOMATON_IMAGE`, and never one a container still uses (the runtime refuses those; they are tried again at a later start). The start page says once what it removed. Layers an earlier image shares with the current one stay. To keep earlier images, add `PHENOMATON_KEEP_IMAGES=1` to `~/.config/phenomaton/app.env`.

**Report a problem**, in the top bar and under an error, opens a new GitHub issue in your browser with a template to fill in and a collapsed list of versions, the system, the container runtime and any setup step that is not done. An error shown on the page is included under the link beside it. File paths, user and machine names, e-mail addresses, keys and tokens are removed first. Nothing is sent until you submit the issue on GitHub; read it there first. The hub has the same link in its top bar and beside a session that could not start.

When an image holds multiple versions of a toolkit, the start page offers a version selector. The choice applies to the project; see [toolkit versions](../container/README.md#select-toolkit-versions).

## Native mode

**This machine** starts the web interface using your locally installed physics programs and toolkits. Complete the [native installation](../container/README.md#native-installation) first.

In this mode the start page shows two rows. **Python** is the interpreter the web interface runs on, with what it holds (`hylo 0.4.12 · toolbase 0.18.1`) or what it lacks. The application uses the interpreter of the `hylo` command on `PATH`, or, when there is none, the one Python on this machine that can run the web interface if exactly one can (nothing is written for it). **Choose…** lists the Pythons on this machine: those on `PATH`, conda environments (from `~/.conda/environments.txt` and the usual installation folders), pyenv, uv, virtual environments in the usual homes (`~/.venvs`, `~/.virtualenvs`, `$WORKON_HOME`, pipx, Poetry, Hatch), a `.venv` or `venv` in the project folder or the home folder, Homebrew, the system's and python.org's. Those that can run the web interface come first, then those that only lack the packages, then older ones; the one in use is marked. The list is made once, by asking each interpreter which Python it is and what it holds (at most 64 interpreters, 8 at a time, 15 seconds in all); **Look again** makes it again, and **Browse…** opens the file dialog at the current environment's folder (in it, Command-Shift-. shows hidden folders such as `.venv`). **Detect** gives up a chosen Python for the one found automatically, and is offered only when there is one. **Toolkit** is the installed Phenomaton toolkit. When either lacks something, a **To fix** row shows the one command that fixes it, with **Copy**: for a Python without Hylo or ToolBase, or with a Hylo older than this release's, a `pip install` of the versions this release's image uses; for a Python older than the toolkit supports, a new environment and the same install; for a missing toolkit, `tb install` of this release's `phenomaton-x.y.z.tar.gz`, which the row links to. The application runs none of these for you. **Start** stays unavailable, with the reason beside it, until both rows are ready.

The choice is kept in `~/.config/phenomaton/native.env`, which also takes the following settings when automatic discovery is not enough:

```text
PHENOMATON_PYTHON=/path/to/venv/bin/python
PHENOMATON_KIT=/path/to/installed/phenomaton
PHENOMATON_PATHS=/path/to/paths.yaml
```

The Python must have Hylo and ToolBase installed. The toolkit directory must contain Phenomaton's web extension. Settings in the environment take precedence over this file, and the start page shows them as set there. An application opened from the Dock does not inherit your interactive shell configuration.

**Remote host** is not implemented in this release. Use the [SSH tunnel instructions](../container/README.md#cluster) and a browser for a cluster session.

## Build

Build from the release tag you want to use:

```bash
PHENOMATON_VERSION=x.y.z
git clone --branch "v${PHENOMATON_VERSION}" --depth 1 https://github.com/tonymenzo/phenomaton.git phenomaton
cd phenomaton/app
```

Install Rust and Node.js first. Linux also needs the WebKitGTK 4.1 and GTK 3 development packages. From the `app` directory:

```bash
npm install
npx tauri build --bundles app          # macOS .app
# On Linux instead:
# npx tauri build --bundles deb,rpm
```

The macOS application is written to `src-tauri/target/release/bundle/macos/Phenomaton.app`; Linux packages are under the corresponding `deb` and `rpm` bundle directories. A local macOS build is not a signed and notarized distribution.

For development in an existing checkout:

```bash
cd app
npm install
npx tauri dev
```

Run the Rust tests from `app` with `cargo test --manifest-path src-tauri/Cargo.toml`. Building the desktop application does not build the physics container; it uses the image matching the application's version.

## Implementation

The application uses Tauri. The bundled start page chooses the runtime and project, then launches `container/phenomaton` as a child process. Sessions, scientific tools, and engine sign-in are handled by the backend.

| Path | Purpose |
|---|---|
| `src/` | Start page HTML, CSS, and JavaScript |
| `src-tauri/src/lib.rs` | Runtime discovery, launcher lifecycle, and navigation checks |
| `src-tauri/src/update.rs` | The daily check for a newer release |
| `src-tauri/src/zoom.rs` | The zoom keys and the level they keep |
| `src-tauri/src/selfupdate.rs` | Installing a newer release in place, on a Mac |
| `src-tauri/src/report.rs` | Problem-report links and the scrubbing of what they hold |
| `src-tauri/tauri.conf.json` | Packaging and bundled resources |
| `src-tauri/capabilities/default.json` | Commands available to the bundled start page |
| `icon-source.png` | Source for the generated application icons |

The GitHub repository for releases and reports is one setting: `report.url` in `hylo/web/manifest.json`, read at build time (`tonymenzo/phenomaton` without it).

The backend page cannot call the desktop application's privileged commands. Links outside the local backend open in the system browser. The app accepts only a loopback backend address and launches commands with argument arrays rather than a shell. The app itself stores no engine credentials; those belong to the backend's state. See the [container isolation model](../container/README.md#isolation-and-limits).
