//! The phenomaton desktop app.
//!
//! It is a window around the hub. The app's own start page says what this
//! machine has and starts the backend; the backend is the launcher
//! (`container/phenomaton`), run as a child process; once the hub answers, the
//! window shows the hub's page from 127.0.0.1.
//!
//! What the app guards:
//!
//! - The hub's page is remote content. No capability names it, so it cannot
//!   call any of the commands below; only the bundled start page can.
//! - The window stays on the start page or on the hub this app started. A
//!   link anywhere else opens in the system browser instead.
//! - Nothing from the start page reaches a shell: the launcher is run with an
//!   argument vector, the mode is one of two words, and the project is a
//!   directory that is checked.
//!   The first-run steps take no argument but the step's name: the commands
//!   are built here (`setup.rs`), and an image reference is checked against a
//!   strict pattern before a runtime sees it.
//! - A download or a machine being started is one process group, stopped on
//!   Cancel and when the app quits.
//! - The app keeps no credentials. Signing in happens on the hub's page, and
//!   a registry that asks for a sign-in is reported, not answered.
//! - The app asks one thing of the network on its own: once a day, GitHub's
//!   public releases API for the latest release (`update.rs`), which can be
//!   turned off. A problem report is an address the user's browser opens
//!   (`report.rs`); the app posts nothing.

mod report;
mod images;
mod native;
mod scan;
mod settings;
mod setup;
mod selfupdate;
mod update;
mod zoom;

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Read};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use tauri::path::BaseDirectory;
use tauri::{AppHandle, Manager, RunEvent, State, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;

/// A desktop app is not started from a shell, so PATH is the system's bare
/// one. These are where a container runtime and the tools usually are.
/// (`/opt/podman/bin` is where Podman's own macOS installer puts it.)
const EXTRA_PATH: &[&str] =
    &["/opt/homebrew/bin", "/usr/local/bin", "/opt/podman/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"];
const RUNTIMES: &[&str] = &["podman", "docker", "apptainer", "singularity"];
const START_TIMEOUT: Duration = Duration::from_secs(300);
/// Where the start page sends someone with no container runtime: Podman's own
/// pages. The app downloads and runs no installer.
const INSTALL_PAGE: &str = if cfg!(target_os = "macos") {
    "https://podman-desktop.io/downloads/macos"
} else if cfg!(target_os = "windows") {
    "https://podman-desktop.io/downloads/windows"
} else {
    "https://podman.io/docs/installation#installing-on-linux"
};
/// macOS and Windows run containers in a virtual machine; Linux needs none.
const MACHINES: bool = cfg!(any(target_os = "macos", target_os = "windows"));

#[derive(Default)]
struct Backend {
    child: Option<Child>,
    /// The port of the hub this app started; the only remote origin the
    /// window may show.
    port: Option<u16>,
    log: Vec<String>,
    /// What registries said about images not on this machine, kept so that
    /// Check again does not ask twice.
    probes: HashMap<String, Probe>,
    /// What the image in use says it holds, as last read by `status`.
    toolkits: Vec<setup::Toolkit>,
}

struct Shared(Mutex<Backend>);

/// A first-run step being carried out: a download, or a machine being set up.
#[derive(Default)]
struct Job {
    step: &'static str,
    running: bool,
    cancelled: bool,
    /// The running command, which leads its own process group.
    pid: Option<u32>,
    lines: Vec<String>,
    progress: setup::Progress,
    ok: bool,
    error: Option<String>,
}

#[derive(Clone, Default)]
struct Jobs(Arc<Mutex<Job>>);

/// What the start page is told about the step being carried out.
#[derive(Serialize)]
struct JobView {
    step: &'static str,
    running: bool,
    cancelled: bool,
    ok: bool,
    error: Option<String>,
    /// The runtime's latest line.
    line: String,
    progress: setup::Progress,
}

/// What a registry said about an image.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Probe {
    Size { layers: u32, bytes: u64 },
    NoBuild,
}

#[derive(Serialize)]
struct Status {
    /// This app's version (the toolkit's, `toolkit.yaml`).
    version: &'static str,
    os: &'static str,
    runtime: Option<String>,
    /// The container checklist, in order; `ready` when every row is done.
    steps: Vec<setup::Step>,
    ready: bool,
    /// The toolkits the image holds in more than one version, each with its
    /// versions, the default first: the rows beneath Image. Empty for an
    /// image with one version of each.
    toolkits: Vec<setup::Toolkit>,
    native_kit: Option<String>,
    native_python: Option<String>,
    project: String,
    running: bool,
    /// `container` or `native` when PHENOMATON_AUTOSTART asks the start page
    /// to go straight to the hub (used by the app's own smoke test).
    autostart: Option<String>,
}

fn search_path() -> String {
    let mut dirs: Vec<String> = std::env::var("PATH")
        .unwrap_or_default()
        .split(':')
        .filter(|d| !d.is_empty())
        .map(str::to_string)
        .collect();
    if let Some(home) = std::env::var_os("HOME") {
        for extra in [".local/bin", ".cargo/bin"] {
            dirs.push(Path::new(&home).join(extra).to_string_lossy().into_owned());
        }
    }
    for extra in EXTRA_PATH {
        if !dirs.iter().any(|d| d == extra) {
            dirs.push((*extra).to_string());
        }
    }
    dirs.join(":")
}

fn which(name: &str) -> Option<PathBuf> {
    search_path().split(':').map(|d| Path::new(d).join(name)).find(|p| p.is_file())
}

/// Run a short command for its output. Never a shell.
fn capture(program: &Path, args: &[&str]) -> Option<String> {
    let out = Command::new(program)
        .args(args)
        .env("PATH", search_path())
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .ok()?;
    out.status.success().then(|| String::from_utf8_lossy(&out.stdout).trim().to_string())
}

fn runtime() -> Option<(String, PathBuf)> {
    if let Some(name) = setting(CONTAINER_ENV, "PHENOMATON_RUNTIME") {
        if RUNTIMES.contains(&name.as_str()) {
            return which(&name).map(|p| (name, p));
        }
    }
    RUNTIMES.iter().find_map(|name| which(name).map(|p| ((*name).to_string(), p)))
}

fn is_oci(name: &str) -> bool {
    name == "podman" || name == "docker"
}

/// The architecture containers run on, if the runtime answers.
fn host_arch(rt: &(String, PathBuf)) -> Option<String> {
    capture(&rt.1, &["info", "--format", "{{.Host.Arch}}"])
        .or_else(|| capture(&rt.1, &["info", "--format", "{{.Architecture}}"]))
        .filter(|a| !a.is_empty())
        .map(|a| setup::arch_name(&a))
}

/// Run a short command for whatever it printed, with or without success.
fn output(program: &Path, args: &[&str]) -> Option<String> {
    let out =
        Command::new(program).args(args).env("PATH", search_path()).stdin(Stdio::null()).stderr(Stdio::null()).output().ok()?;
    Some(String::from_utf8_lossy(&out.stdout).into_owned())
}

/// One request to a registry, by `curl` with an argument vector: https only,
/// no redirects followed, a few seconds at most. The answer's status, headers and body.
fn fetch(curl: &Path, url: &str, token: Option<&str>) -> Option<(u16, String, String)> {
    const ACCEPT: &str = "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json";
    let auth = token.map(|t| format!("Authorization: Bearer {t}"));
    let mut args =
        vec!["-q", "-sS", "--proto", "=https", "--connect-timeout", "4", "--max-time", "6", "--max-filesize", "4000000", "-D", "-", "-H", ACCEPT];
    if let Some(auth) = &auth {
        args.extend(["-H", auth.as_str()]);
    }
    args.extend(["--", url]);
    let raw = output(curl, &args)?;
    let (status, head, body) = setup::split_response(&raw)?;
    Some((status, head.to_string(), body.to_string()))
}

/// Ask the registry what the image is: the size of the build for this
/// architecture, or that there is none. A public registry hands an anonymous
/// client a pull token first; that token is the only thing sent, and nothing
/// of the user's is. Any failure is "not known", and the page says "about".
fn probe(reference: &setup::Reference, arch: &str) -> Option<Probe> {
    let curl = which("curl")?;
    let url = setup::manifest_url(reference, None)?;
    let mut token = None;
    let (mut status, head, mut body) = fetch(&curl, &url, None)?;
    if status == 401 {
        let (_, _, answer) = fetch(&curl, &setup::token_url(&head)?, None)?;
        token = Some(setup::token_of(&answer)?);
        (status, _, body) = fetch(&curl, &url, token.as_deref())?;
    }
    if status != 200 {
        return None;
    }
    match setup::read_manifest(&body, arch)? {
        setup::Manifest::Image { layers, bytes } => Some(Probe::Size { layers, bytes }),
        setup::Manifest::Index { digest: None, archs } => (!archs.is_empty()).then_some(Probe::NoBuild),
        setup::Manifest::Index { digest: Some(digest), .. } => {
            let (status, _, body) = fetch(&curl, &setup::manifest_url(reference, Some(&digest))?, token.as_deref())?;
            match setup::read_manifest(&body, arch)? {
                setup::Manifest::Image { layers, bytes } if status == 200 => Some(Probe::Size { layers, bytes }),
                _ => None,
            }
        }
    }
}

/// The image to run and whether it is here. `PHENOMATON_IMAGE` (the
/// environment, else `container.env`) names it; otherwise it is this
/// version's published image, and an image of this version built on this
/// machine (`phenomaton:<version>`) serves as well.
fn image_facts(rt: &(String, PathBuf), arch: Option<&str>, shared: &Mutex<Backend>) -> (setup::Image, Option<Probe>) {
    use setup::Image;
    let named = setting(CONTAINER_ENV, "PHENOMATON_IMAGE");
    if !is_oci(&rt.0) {
        return (Image::Sif(named.filter(|p| Path::new(p).is_absolute() && Path::new(p).is_file())), None);
    }
    let candidates = match &named {
        Some(reference) => vec![reference.clone()],
        None => vec![setup::DEFAULT_IMAGE.to_string(), setup::LOCAL_IMAGE.to_string()],
    };
    let wanted = match setup::parse_reference(&candidates[0]) {
        Ok(parsed) => parsed,
        Err(why) => return (Image::Invalid(why), None),
    };
    let host = arch.unwrap_or("").to_string();
    let mut wrong = None;
    for reference in &candidates {
        if let Some(built) = capture(&rt.1, &["image", "inspect", "--format", "{{.Architecture}}", reference]) {
            let built = setup::arch_name(built.lines().next().unwrap_or(""));
            if host.is_empty() || built == host {
                return (Image::Local(reference.clone()), None);
            }
            wrong.get_or_insert(Image::WrongArch { reference: reference.clone(), built, host: host.clone() });
        }
    }
    if let Some(wrong) = wrong {
        return (wrong, None);
    }
    let reference = candidates[0].clone();
    if wanted.host.is_none() {
        return (Image::Missing { reference, bytes: None, remote: false }, None);
    }
    let known = shared.lock().unwrap().probes.get(&reference).cloned();
    let found = known.or_else(|| {
        let found = probe(&wanted, &host)?;
        shared.lock().unwrap().probes.insert(reference.clone(), found.clone());
        Some(found)
    });
    match found {
        Some(Probe::NoBuild) => (Image::NoBuild { reference, arch: host }, found),
        Some(Probe::Size { bytes, .. }) => (Image::Missing { reference, bytes: Some(bytes), remote: true }, found),
        None => (Image::Missing { reference, bytes: None, remote: true }, None),
    }
}

/// This machine's memory, for sizing a new Podman machine.
fn physical_memory() -> Option<u64> {
    #[cfg(target_os = "macos")]
    unsafe {
        let mut bytes: u64 = 0;
        let mut len = std::mem::size_of::<u64>();
        let rc = libc::sysctlbyname(c"hw.memsize".as_ptr(), (&mut bytes as *mut u64).cast(), &mut len, std::ptr::null_mut(), 0);
        return (rc == 0 && bytes > 0).then_some(bytes);
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    unsafe {
        let (pages, size) = (libc::sysconf(libc::_SC_PHYS_PAGES), libc::sysconf(libc::_SC_PAGESIZE));
        return (pages > 0 && size > 0).then(|| pages as u64 * size as u64);
    }
    #[allow(unreachable_code)]
    None
}

/// Which toolkit versions an image on this machine holds: its label, read
/// with `image inspect`. Nothing of the image is run. An Apptainer file has
/// no such label to read, and offers no choice here.
fn image_toolkits(rt: &(String, PathBuf), reference: &str) -> Vec<setup::Toolkit> {
    if !is_oci(&rt.0) {
        return Vec::new();
    }
    let format = format!("{{{{ index .Config.Labels \"{}\" }}}}", setup::TOOLKITS_LABEL);
    capture(&rt.1, &["image", "inspect", "--format", &format, reference]).map(|label| setup::parse_toolkits(&label)).unwrap_or_default()
}

/// Everything the container checklist is drawn from, found by asking the runtime.
struct Found {
    runtime: Option<(String, PathBuf)>,
    arch: Option<String>,
    facts: setup::Facts,
    probe: Option<Probe>,
    /// What the image holds, when it is here.
    toolkits: Vec<setup::Toolkit>,
}

fn find(shared: &Mutex<Backend>) -> Found {
    let runtime = runtime();
    let cores = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1);
    let mut facts = setup::Facts {
        machines: MACHINES,
        runtime: runtime.as_ref().map(|r| r.0.clone()),
        answers: false,
        machine: setup::Machine::Unknown,
        plan: setup::machine_plan(cores, physical_memory()),
        image: setup::Image::Sif(None),
    };
    let (mut arch, mut probe, mut toolkits) = (None, None, Vec::new());
    if let Some(rt) = &runtime {
        if is_oci(&rt.0) {
            arch = host_arch(rt);
            facts.answers = arch.is_some();
            if !facts.answers && MACHINES && rt.0 == "podman" {
                facts.machine = capture(&rt.1, &["machine", "list", "--format", "json"])
                    .map(|listing| setup::machine_state(&listing))
                    .unwrap_or(setup::Machine::Unknown);
            }
        }
        if facts.answers || !is_oci(&rt.0) {
            (facts.image, probe) = image_facts(rt, arch.as_deref(), shared);
            if let setup::Image::Local(reference) = &facts.image {
                toolkits = image_toolkits(rt, reference);
            }
        }
    }
    Found { runtime, arch, facts, probe, toolkits }
}

/// Settings an app started from the Dock has no shell environment to carry:
/// `KEY=value` lines in a file under `~/.config/phenomaton`, one file per
/// mode. Only the names listed for a file are read from it, and a value
/// already in the environment wins.
type EnvFile = (&'static str, &'static [&'static str]);
/// Running on this machine's own installs.
const NATIVE_ENV: EnvFile =
    ("native.env", &["PHENOMATON_PYTHON", "PHENOMATON_KIT", "PHENOMATON_PATHS", "PHENOMATON_NATIVE_NETWORK"]);
/// Running in the container: another image than this version's, another runtime than the first found.
const CONTAINER_ENV: EnvFile = ("container.env", &["PHENOMATON_IMAGE", "PHENOMATON_RUNTIME"]);
/// The app itself, in either mode: `PHENOMATON_UPDATE_CHECK=off` stops the daily look for a newer release.
/// `PHENOMATON_KEEP_IMAGES=1` keeps earlier versions' images after an update (`images.rs`).
const APP_ENV: EnvFile = ("app.env", &["PHENOMATON_UPDATE_CHECK", "PHENOMATON_KEEP_IMAGES", "PHENOMATON_ZOOM"]);

fn config_dir() -> Option<PathBuf> {
    if let Some(dir) = std::env::var_os("XDG_CONFIG_HOME").filter(|d| !d.is_empty()) {
        return Some(PathBuf::from(dir).join("phenomaton"));
    }
    std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".config").join("phenomaton"))
}

fn settings(file: EnvFile) -> Vec<(String, String)> {
    let (file, keys) = file;
    let mut out = Vec::new();
    let Some(file) = config_dir().map(|d| d.join(file)) else { return out };
    let Ok(text) = std::fs::read_to_string(file) else { return out };
    for line in text.lines() {
        let line = line.trim();
        let Some((key, value)) = line.split_once('=') else { continue };
        let (key, value) = (key.trim(), value.trim().trim_matches('"'));
        if line.starts_with('#') || value.is_empty() || value.chars().any(|c| c.is_control()) {
            continue;
        }
        if keys.contains(&key) && std::env::var_os(key).is_none() {
            out.push((key.to_string(), value.to_string()));
        }
    }
    out
}

fn setting(file: EnvFile, key: &str) -> Option<String> {
    std::env::var(key)
        .ok()
        .filter(|v| !v.is_empty())
        .or_else(|| settings(file).into_iter().find(|(k, _)| k == key).map(|(_, v)| v))
}

fn native_value(key: &str) -> Option<String> {
    setting(NATIVE_ENV, key)
}

/// The Python for "This machine", and where it came from: `environment`
/// (PHENOMATON_PYTHON set outside the app), `chosen` (in native.env, which the
/// start page's Python row writes), else `found`: the one the `hylo` command on
/// PATH starts with.
fn python_choice() -> Option<(String, &'static str)> {
    if let Some(python) = std::env::var("PHENOMATON_PYTHON").ok().filter(|v| !v.is_empty()) {
        return Some((python, "environment"));
    }
    if let Some(python) = settings(NATIVE_ENV).into_iter().find(|(k, _)| k == "PHENOMATON_PYTHON").map(|(_, v)| v) {
        return Some((python, "chosen"));
    }
    found_python().map(|p| (p, "found"))
}

/// The Python found without being told: the interpreter of the `hylo` command on
/// PATH; else, once the machine's Pythons have been looked for, the one that can
/// run the hub when exactly one can (with several, the choice is the person's).
/// Found, not chosen: nothing is written.
fn found_python() -> Option<String> {
    let on_path = (|| {
        let script = std::fs::read_to_string(which("hylo")?).ok()?;
        let first = script.lines().next()?.strip_prefix("#!")?.trim().to_string();
        Path::new(&first).is_file().then_some(first)
    })();
    on_path.or_else(|| {
        let scanned = SCANNED.lock().unwrap();
        let ready: Vec<&scan::Found> = scanned.as_ref()?.found.iter().filter(|f| f.group == 0).collect();
        (ready.len() == 1).then(|| ready[0].path.clone()).filter(|p| Path::new(p).is_file())
    })
}

/// The machine's Pythons, as last looked for: kept for the app's life, looked for again on request.
static SCANNED: Mutex<Option<scan::Scan>> = Mutex::new(None);

/// The list's entries: what the scan found, and which one is in use.
#[derive(Serialize)]
struct PythonsView {
    found: Vec<scan::Found>,
    /// The index of the one in use, if it is listed.
    in_use: Option<usize>,
    unanswered: usize,
    skipped: usize,
    took_ms: u64,
    caps: (usize, u64),
}

fn pythons_view(scanned: &scan::Scan) -> PythonsView {
    let current = python_choice().and_then(|(p, _)| scan::identity(Path::new(&p)));
    let in_use = current.and_then(|id| scanned.found.iter().position(|f| scan::identity(Path::new(&f.path)).as_ref() == Some(&id)));
    PythonsView {
        found: scanned.found.clone(),
        in_use,
        unanswered: scanned.unanswered,
        skipped: scanned.skipped,
        took_ms: scanned.took_ms,
        caps: (scan::MAX_PROBED, scan::TOTAL.as_secs()),
    }
}

/// The Pythons on this machine for the Choose list (`scan.rs`): looked for once
/// and kept; `again` looks again. `project` is the project folder the page
/// shows, for a `.venv` in it.
#[tauri::command]
async fn pythons(project: Option<String>, again: Option<bool>) -> Result<PythonsView, String> {
    tauri::async_runtime::spawn_blocking(move || {
        if again != Some(true) {
            if let Some(kept) = SCANNED.lock().unwrap().as_ref() {
                return pythons_view(kept);
            }
        }
        let project = project.map(PathBuf::from).filter(|p| p.is_absolute() && p.is_dir());
        let chosen = python_choice().map(|(p, _)| PathBuf::from(p));
        let found = scan::scan(&scan::Places::from_env(project, chosen), |p| native::probe(p));
        let view = pythons_view(&found);
        *SCANNED.lock().unwrap() = Some(found);
        view
    })
    .await
    .map_err(|e| e.to_string())
}

/// Use a Python from the list: one the scan found, checked and kept as `choose_python` keeps one.
#[tauri::command]
async fn use_python(path: String) -> Result<NativeState, String> {
    if std::env::var("PHENOMATON_PYTHON").is_ok_and(|v| !v.is_empty()) {
        return Err("PHENOMATON_PYTHON is set in the environment, which decides this".into());
    }
    let listed = SCANNED.lock().unwrap().as_ref().is_some_and(|s| s.found.iter().any(|f| f.path == path));
    if !listed {
        return Err("that Python is not in the list".into());
    }
    tauri::async_runtime::spawn_blocking(move || keep_python(&path)).await.map_err(|e| e.to_string())?
}

/// The Python the launcher is given: the one in use, when it is there.
fn native_python() -> Option<String> {
    python_choice().map(|(p, _)| p).filter(|p| Path::new(p).is_file())
}

/// The phenomaton toolkit with its hub extension: the one named in the
/// settings, else the newest installed release that has it.
fn native_kit() -> Option<String> {
    let has = |dir: &Path| dir.join("hylo").join("web").join("manifest.json").is_file();
    if let Some(kit) = native_value("PHENOMATON_KIT").filter(|k| has(Path::new(k))) {
        return Some(kit);
    }
    let cache = PathBuf::from(std::env::var_os("HOME")?).join(".toolbase").join("cache").join("phenomaton");
    let mut versions: Vec<PathBuf> = std::fs::read_dir(cache).ok()?.flatten().map(|e| e.path()).filter(|p| has(p)).collect();
    versions.sort_by_key(|p| {
        p.file_name().and_then(|n| n.to_str()).unwrap_or("").split('.').map(|x| x.parse::<u32>().unwrap_or(0)).collect::<Vec<_>>()
    });
    versions.pop().map(|p| p.to_string_lossy().into_owned())
}

fn default_project() -> PathBuf {
    if let Some(dir) = std::env::var_os("PHENOMATON_PROJECT").filter(|d| !d.is_empty()) {
        return PathBuf::from(dir);
    }
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("/"));
    home.join("phenomaton")
}

fn launcher(app: &AppHandle) -> Result<PathBuf, String> {
    if let Ok(path) = std::env::var("PHENOMATON_LAUNCHER") {
        return Ok(PathBuf::from(path));
    }
    let path = app
        .path()
        .resolve("launcher/phenomaton", BaseDirectory::Resource)
        .map_err(|e| format!("the launcher is missing from the app: {e}"))?;
    if path.is_file() {
        Ok(path)
    } else {
        Err(format!("the launcher is missing from the app ({})", path.display()))
    }
}

/// A directory of its own for the work: absolute, not a home directory or a
/// filesystem root, created if it is not there.
fn check_project(raw: &str) -> Result<PathBuf, String> {
    let path = PathBuf::from(raw.trim());
    if !path.is_absolute() {
        return Err("the project folder must be a full path".into());
    }
    if raw.chars().any(|c| c.is_control()) {
        return Err("the project folder's name has a control character in it".into());
    }
    let home = std::env::var_os("HOME").map(PathBuf::from);
    if path.parent().is_none() || Some(&path) == home.as_ref() {
        return Err("choose a folder for this work, not your home folder or the disk itself".into());
    }
    std::fs::create_dir_all(&path).map_err(|e| format!("cannot create {}: {e}", path.display()))?;
    path.canonicalize().map_err(|e| format!("cannot use {}: {e}", path.display()))
}

#[tauri::command]
async fn status(shared: State<'_, Shared>) -> Result<Status, String> {
    let found = find(&shared.0);
    let steps = setup::steps(&found.facts);
    let ready = steps.iter().all(|s| s.mark == "ok" || (s.id == "machine" && s.text == "not needed"));
    let (kit, python) = (native_kit(), native_python());
    let mut backend = shared.0.lock().unwrap();
    backend.toolkits = found.toolkits.clone();
    Ok(Status {
        version: env!("PHENOMATON_VERSION"),
        os: std::env::consts::OS,
        runtime: found.runtime.map(|r| r.0),
        steps,
        ready,
        toolkits: setup::choices(&found.toolkits),
        native_kit: kit,
        native_python: python,
        project: default_project().to_string_lossy().into_owned(),
        running: backend.child.is_some(),
        autostart: std::env::var("PHENOMATON_AUTOSTART").ok().filter(|m| m == "container" || m == "native"),
    })
}

/// The toolkit versions a project folder was last set to, for the start page
/// to preselect: read from the project's own file, and kept only where the
/// image in use holds them. A folder that is not there yet has none; nothing
/// is created.
#[tauri::command]
fn remembered(shared: State<Shared>, project: String) -> HashMap<String, String> {
    let toolkits = shared.0.lock().unwrap().toolkits.clone();
    remembered_in(&project, &toolkits)
}

fn remembered_in(project: &str, toolkits: &[setup::Toolkit]) -> HashMap<String, String> {
    let path = PathBuf::from(project.trim());
    if !path.is_absolute() || project.chars().any(|c| c.is_control()) {
        return HashMap::new();
    }
    let file = path.join(setup::VERSIONS_FILE);
    match std::fs::metadata(&file) {
        Ok(meta) if meta.is_file() && meta.len() < 65536 => {}
        _ => return HashMap::new(),
    }
    std::fs::read_to_string(&file).map(|text| setup::remembered(&text, toolkits)).unwrap_or_default()
}

/// The Updates row: whether the app asks on its own, whether that is fixed by the
/// environment, and the last answer.
#[derive(Serialize)]
struct UpdateView {
    automatic: bool,
    /// PHENOMATON_UPDATE_CHECK is set in the environment, which wins over the row.
    fixed: bool,
    state: update::State,
}

fn update_view(app: &AppHandle, who: Option<update::Who>) -> UpdateView {
    let fixed = std::env::var("PHENOMATON_UPDATE_CHECK").is_ok_and(|v| !v.is_empty());
    let automatic = update::wanted(setting(APP_ENV, "PHENOMATON_UPDATE_CHECK").as_deref());
    let dir = app.path().app_config_dir().ok();
    let current = env!("PHENOMATON_VERSION");
    // The app's own smoke test never asks; with automatic checking off, nothing is asked until "Check now".
    let who = who.filter(|w| *w == update::Who::Manual || (automatic && std::env::var_os("PHENOMATON_AUTOSTART").is_none()));
    let state = match who {
        None => update::known(dir.as_deref(), update::REPOSITORY, current),
        Some(who) => {
            let now = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
            update::check(dir.as_deref(), now, update::REPOSITORY, current, who, || {
                which("curl").ok_or(()).and_then(|curl| update::ask(&curl, update::API, update::REPOSITORY))
            })
        }
    };
    UpdateView { automatic, fixed, state }
}

/// The Updates row's state. `check`: `auto` asks if a day has passed and asking
/// on its own is on (the page, when it opens); `now` asks whatever the setting,
/// at most once every 30 s ("Check now"); anything else asks nothing. Asked
/// apart from `status`, on a thread of its own: Start never waits for it.
#[tauri::command]
async fn update(app: AppHandle, check: Option<String>) -> UpdateView {
    let who = match check.as_deref() {
        Some("auto") => Some(update::Who::Automatic),
        Some("now") => Some(update::Who::Manual),
        _ => None,
    };
    let handle = app.clone();
    tauri::async_runtime::spawn_blocking(move || update_view(&handle, who))
        .await
        .unwrap_or_else(|_| UpdateView { automatic: true, fixed: false, state: update::State::default() })
}

/// Turn asking on its own on or off: `PHENOMATON_UPDATE_CHECK=on|off` in
/// app.env. Refused when the environment sets it. Turned on, it asks at once
/// if a day has passed.
#[tauri::command]
async fn set_updates(app: AppHandle, automatic: bool) -> Result<UpdateView, String> {
    if std::env::var("PHENOMATON_UPDATE_CHECK").is_ok_and(|v| !v.is_empty()) {
        return Err("PHENOMATON_UPDATE_CHECK is set in the environment, which decides this".into());
    }
    let dir = config_dir().ok_or("there is no home folder to keep the setting in")?;
    settings::write(&dir, APP_ENV.0, "PHENOMATON_UPDATE_CHECK", Some(if automatic { "on" } else { "off" }))?;
    let handle = app.clone();
    tauri::async_runtime::spawn_blocking(move || update_view(&handle, automatic.then_some(update::Who::Automatic)))
        .await
        .map_err(|e| e.to_string())
}

/// The earlier versions' images removed at the last start, said once by the start page.
#[tauri::command]
fn removed_images(app: AppHandle) -> Option<images::Removed> {
    images::take(&app.path().app_config_dir().ok()?)
}

/// The phenomaton toolkit for "This machine", as its row shows it.
#[derive(Serialize)]
struct KitView {
    path: Option<String>,
    shown: String,
    version: Option<String>,
    ok: bool,
    text: String,
    /// How to install it, when it is missing: the release page to download it from, and the command.
    release: Option<String>,
    fix: Option<String>,
}

/// The Python and toolkit rows of "This machine", and whether Start can go.
#[derive(Serialize)]
struct NativeState {
    python: Option<native::PythonView>,
    kit: KitView,
    ready: bool,
    /// Why Start cannot go, in a few words.
    reason: Option<String>,
    /// Whether a Python is found without the chosen one: only then can the choice be given up.
    found: bool,
}

fn home() -> Option<String> {
    std::env::var("HOME").ok().filter(|h| !h.is_empty())
}

fn python_view() -> Option<native::PythonView> {
    let (path, source) = python_choice()?;
    let shown = native::shorten(&path, home().as_deref());
    let (probe, (ok, text, fix)) = match native::interpreter(&path) {
        Ok(interp) => {
            let probe = native::probe(&interp);
            let judged = native::judge(&path, probe.as_ref());
            (probe, judged)
        }
        Err(why) => (None, (false, why, None)),
    };
    Some(native::PythonView { path, shown, source, probe, ok, text, fix })
}

/// The toolkit versions the toolkit's default loadout pins (`versions:` in
/// `.toolbase/loadouts/phenomaton.yaml`): plain names and plain versions only.
fn pinned_versions(kit: &Path) -> Vec<(String, String)> {
    let Ok(text) = std::fs::read_to_string(kit.join(".toolbase").join("loadouts").join("phenomaton.yaml")) else { return Vec::new() };
    let plain = |s: &str, extra: &[char]| !s.is_empty() && s.len() <= 40 && s.chars().all(|c| c.is_ascii_alphanumeric() || extra.contains(&c));
    let mut out = Vec::new();
    let mut inside = false;
    for line in text.lines().take(400) {
        if !line.starts_with([' ', '\t']) {
            inside = line.trim_end() == "versions:";
            continue;
        }
        if !inside {
            continue;
        }
        if let Some((name, version)) = line.trim().split_once(':') {
            let (name, version) = (name.trim(), version.trim().trim_matches(['"', '\'']));
            if plain(name, &['_', '-']) && plain(version, &['.']) && version.contains('.') {
                out.push((name.to_string(), version.to_string()));
            }
        }
    }
    out
}

fn kit_view(python: Option<&native::PythonView>) -> KitView {
    let version_of = |dir: &str| {
        std::fs::read_to_string(Path::new(dir).join("toolkit.yaml")).ok().and_then(|t| {
            t.lines()
                .find_map(|l| l.strip_prefix("version:"))
                .map(|v| v.trim().trim_matches(['"', '\'']).to_string())
                .filter(|v| !v.is_empty() && v.len() <= 32 && v.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '-'))
        })
    };
    let ours = env!("PHENOMATON_VERSION");
    // `tb` beside the Python in use, as the launcher puts that folder first on PATH.
    let tb = python
        .and_then(|p| Path::new(&p.path).parent().map(|d| d.join("tb")))
        .filter(|t| t.is_file())
        .map(|t| format!("\"{}\"", t.to_string_lossy().replace('"', "\\\"")))
        .unwrap_or_else(|| "tb".into());
    match native_kit() {
        Some(path) => {
            let version = version_of(&path);
            // The toolkit's loadouts pin a version of each toolkit a session runs on; one that is
            // not installed stops the hub at start with a message that does not say what to do.
            let cache = home().map(|h| PathBuf::from(h).join(".toolbase").join("cache"));
            let missing = cache.as_deref().and_then(|c| pinned_versions(Path::new(&path)).into_iter().find(|(kit, v)| !c.join(kit).join(v).join("toolkit.yaml").is_file()));
            if let Some((kit, v)) = missing {
                return KitView {
                    shown: native::shorten(&path, home().as_deref()),
                    path: Some(path),
                    version,
                    ok: false,
                    text: format!("{kit} {v} is not installed"),
                    release: (kit == "phenomaton").then(|| format!("https://github.com/{}/releases/tag/v{v}", update::REPOSITORY)),
                    fix: Some(format!("{tb} install \"$HOME/Downloads/{kit}-{v}.tar.gz\"")),
                };
            }
            let text = match version.as_deref() {
                Some(v) if v == ours => format!("phenomaton {v}"),
                Some(v) => format!("phenomaton {v} (this app is {ours})"),
                None => "phenomaton".to_string(),
            };
            KitView { shown: native::shorten(&path, home().as_deref()), path: Some(path), version, ok: true, text, release: None, fix: None }
        }
        None => {
            KitView {
                path: None,
                shown: String::new(),
                version: None,
                ok: false,
                text: "not installed".into(),
                release: Some(format!("https://github.com/{}/releases/tag/v{ours}", update::REPOSITORY)),
                fix: Some(format!("{tb} install \"$HOME/Downloads/phenomaton-{ours}.tar.gz\"")),
            }
        }
    }
}

fn native_state() -> NativeState {
    let python = python_view();
    let kit = kit_view(python.as_ref());
    let reason = match &python {
        None => Some("Choose a Python with hylo and toolbase".to_string()),
        Some(p) if !p.ok => Some("The Python cannot run the hub yet".to_string()),
        _ if !kit.ok && kit.path.is_some() => Some(format!("{}{}", kit.text[..1].to_uppercase(), &kit.text[1..])),
        _ if !kit.ok => Some("The phenomaton toolkit is not installed".to_string()),
        _ => None,
    };
    NativeState { ready: reason.is_none(), python, kit, reason, found: found_python().is_some() }
}

/// The Python and toolkit rows of "This machine". The interpreter is asked what
/// it holds each time (an install since is seen at once), on a thread of its own.
#[tauri::command]
async fn native(_shared: State<'_, Shared>) -> Result<NativeState, String> {
    tauri::async_runtime::spawn_blocking(native_state).await.map_err(|e| e.to_string())
}

/// Choose the Python with the system's file dialog. The file is checked (a full
/// path to an executable python, python3 or python3.N) and asked what it is
/// before it is kept, as PHENOMATON_PYTHON in native.env; one that does not
/// answer as a Python is refused. Cancelling changes nothing.
#[tauri::command]
async fn choose_python(app: AppHandle) -> Result<NativeState, String> {
    if std::env::var("PHENOMATON_PYTHON").is_ok_and(|v| !v.is_empty()) {
        return Err("PHENOMATON_PYTHON is set in the environment, which decides this".into());
    }
    // The file dialog opens at the environment of the Python in use (the folder above its bin/), else the home folder.
    let start = python_choice()
        .and_then(|(p, _)| {
            let bin = Path::new(&p).parent()?;
            Some(if bin.file_name()? == "bin" { bin.parent()?.to_path_buf() } else { bin.to_path_buf() })
        })
        .filter(|d| d.is_dir())
        .or_else(|| home().map(PathBuf::from));
    let mut dialog = app.dialog().file().set_title("Choose the Python with hylo and toolbase");
    if let Some(dir) = start {
        dialog = dialog.set_directory(dir);
    }
    let picked = tauri::async_runtime::spawn_blocking(move || dialog.blocking_pick_file()).await.map_err(|e| e.to_string())?;
    let Some(picked) = picked.and_then(|p| p.into_path().ok()) else {
        return tauri::async_runtime::spawn_blocking(native_state).await.map_err(|e| e.to_string());
    };
    let chosen = picked.to_string_lossy().into_owned();
    tauri::async_runtime::spawn_blocking(move || keep_python(&chosen)).await.map_err(|e| e.to_string())?
}

fn keep_python(raw: &str) -> Result<NativeState, String> {
    let interp = native::interpreter(raw)?;
    if native::probe(&interp).is_none() {
        return Err(format!("{} did not answer as a Python does", native::shorten(&interp.to_string_lossy(), home().as_deref())));
    }
    let dir = config_dir().ok_or("there is no home folder to keep the setting in")?;
    settings::write(&dir, NATIVE_ENV.0, "PHENOMATON_PYTHON", Some(&interp.to_string_lossy()))?;
    Ok(native_state())
}

/// Go back to the Python found on its own: PHENOMATON_PYTHON leaves native.env.
#[tauri::command]
async fn reset_python() -> Result<NativeState, String> {
    if std::env::var("PHENOMATON_PYTHON").is_ok_and(|v| !v.is_empty()) {
        return Err("PHENOMATON_PYTHON is set in the environment, which decides this".into());
    }
    // Giving up the chosen Python with none to fall back on would leave the mode unusable.
    if found_python().is_none() {
        return Err("no other Python with hylo was found on this machine; choose another to change it".into());
    }
    let dir = config_dir().ok_or("there is no home folder")?;
    tauri::async_runtime::spawn_blocking(move || {
        settings::write(&dir, NATIVE_ENV.0, "PHENOMATON_PYTHON", None)?;
        Ok(native_state())
    })
    .await
    .map_err(|e| e.to_string())?
}

/// What the start page says about a problem to report: the mode, the step that
/// failed, the error it shows, and the checklist's rows that are not done.
/// Each is read as data, checked, and scrubbed before it goes in the address.
#[derive(Deserialize, Default)]
struct ReportAsk {
    mode: Option<String>,
    step: Option<String>,
    error: Option<String>,
    rows: Option<Vec<ReportRow>>,
}

#[derive(Deserialize)]
struct ReportRow {
    name: String,
    text: String,
}

/// The address of a new issue about this app, filled in (`report.rs`). The page
/// opens it in the system browser; nothing is sent from here.
#[tauri::command]
async fn report_link(ask: Option<ReportAsk>) -> String {
    let ask = ask.unwrap_or_default();
    tauri::async_runtime::spawn_blocking(move || report_url(&ask, runtime().as_ref())).await.unwrap_or_default()
}

/// This machine's name, which may hold its owner's.
fn hostname() -> Option<String> {
    let mut buf = [0u8; 256];
    let rc = unsafe { libc::gethostname(buf.as_mut_ptr().cast(), buf.len()) };
    if rc != 0 {
        return None;
    }
    let end = buf.iter().position(|b| *b == 0).unwrap_or(buf.len());
    Some(String::from_utf8_lossy(&buf[..end]).into_owned()).filter(|h| !h.is_empty())
}

/// The system, as a name and a version: `macOS 15.1 (aarch64)`.
fn system_name() -> String {
    let arch = std::env::consts::ARCH;
    let named = if cfg!(target_os = "macos") {
        capture(Path::new("/usr/bin/sw_vers"), &["-productVersion"]).map(|v| format!("macOS {v}"))
    } else {
        std::fs::read_to_string("/etc/os-release").ok().and_then(|text| {
            text.lines().find_map(|l| l.strip_prefix("PRETTY_NAME=")).map(|v| v.trim().trim_matches('"').to_string())
        })
    };
    format!("{} ({arch})", named.filter(|n| !n.is_empty()).unwrap_or_else(|| std::env::consts::OS.to_string()))
}

fn report_url(ask: &ReportAsk, rt: Option<&(String, PathBuf)>) -> String {
    let home = std::env::var("HOME").unwrap_or_default();
    let host = hostname().unwrap_or_default();
    let user = std::env::var("USER").or_else(|_| std::env::var("LOGNAME")).unwrap_or_default();
    let short = host.split('.').next().unwrap_or("").to_string();
    let own = ["phenomaton", "root", "user", "admin", "localhost", "podman", "docker"];
    let words: Vec<&str> = [user.as_str(), host.as_str(), short.as_str()]
        .into_iter()
        .filter(|w| !w.is_empty() && !own.contains(&w.to_ascii_lowercase().as_str()))
        .collect();
    let secrets = [home.as_str()];
    let clean = |text: &str, limit: Option<usize>| report::scrub(text, &secrets, &words, limit);
    let one_line = |text: &str| clean(text.lines().next().unwrap_or(""), Some(60)).trim().to_string();

    let mut env = vec![format!("Phenomaton app {}", env!("PHENOMATON_VERSION")), format!("System: {}", one_line(&system_name()))];
    match rt {
        Some((name, path)) => {
            let version = capture(path, &["--version"]).map(|v| one_line(&v)).filter(|v| !v.is_empty());
            env.push(format!("Container runtime: {}", report::code_span(&version.unwrap_or_else(|| name.clone()))));
        }
        None => env.push("Container runtime: none found".into()),
    }
    match ask.mode.as_deref() {
        Some("container") => {
            let named = setting(CONTAINER_ENV, "PHENOMATON_IMAGE").is_some();
            env.push(format!("Mode: container, {}", if named { "an image named in the settings" } else { "this version's image" }));
        }
        Some("native") => env.push("Mode: this machine".into()),
        _ => {}
    }
    let rows: Vec<String> = ask
        .rows
        .iter()
        .flatten()
        .take(12)
        .map(|r| report::row(&r.name, &r.text, &clean))
        .collect();
    let step = match ask.step.as_deref() {
        Some("machine") => "Setting up the Podman machine",
        Some("image") => "Downloading the image",
        Some("start") => "Starting",
        Some("check") => "Checking this machine",
        _ => "",
    };
    let error = ask.error.as_deref().map(|e| clean(&e.chars().take(20_000).collect::<String>(), Some(report::MAX_ERROR))).unwrap_or_default();
    let error = error.trim();
    let first = error.lines().map(str::trim).find(|l| !l.is_empty()).unwrap_or("");
    let title = match (step, first) {
        ("", first) => first.to_string(),
        (step, "") => step.to_string(),
        (step, first) => format!("{step}: {first}"),
    };
    let base = format!("https://github.com/{}/issues/new", update::REPOSITORY);
    report::build(&base, "the Phenomaton app", &title, error, &env, &rows, report::MAX_URL)
}

/// Open Podman's install page in the system browser. The address is fixed.
#[tauri::command]
fn open_installer(app: AppHandle) -> Result<(), String> {
    app.opener().open_url(INSTALL_PAGE, None::<&str>).map_err(|e| e.to_string())
}

fn kill_group(pid: u32, hard: bool) {
    #[cfg(unix)]
    unsafe {
        libc::killpg(pid as libc::pid_t, if hard { libc::SIGKILL } else { libc::SIGTERM });
    }
    #[cfg(not(unix))]
    let _ = (pid, hard);
}

/// Read a stream line by line, where a carriage return ends a line too (a
/// runtime redraws its progress with them). Control characters are dropped.
fn read_lines(mut stream: impl Read, mut each: impl FnMut(String)) {
    let (mut buf, mut line) = ([0u8; 4096], Vec::new());
    let mut flush = |line: &mut Vec<u8>| {
        let text: String = String::from_utf8_lossy(line).chars().filter(|c| !c.is_control()).take(400).collect();
        if !text.trim().is_empty() {
            each(text);
        }
        line.clear();
    };
    while let Ok(n) = stream.read(&mut buf) {
        if n == 0 {
            break;
        }
        for &b in &buf[..n] {
            if b == b'\n' || b == b'\r' {
                flush(&mut line);
            } else if line.len() < 4000 {
                line.push(b);
            }
        }
    }
    flush(&mut line);
}

/// Run the commands one after another, each leading a process group of its
/// own, reading what they print into the job. Stops at the first that fails
/// and when the job is cancelled; a cancelled command gets SIGTERM, then
/// SIGKILL three seconds later.
fn run_commands(jobs: &Jobs, runtime: &str, program: &Path, commands: &[Vec<String>]) -> Result<(), String> {
    for args in commands {
        let mut cmd = Command::new(program);
        cmd.args(args).env("PATH", search_path()).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            cmd.process_group(0);
        }
        let mut child = {
            // Spawned under the lock, so a cancel cannot fall between two commands.
            let mut job = jobs.0.lock().unwrap();
            if job.cancelled {
                return Err("cancelled".into());
            }
            let child = cmd.spawn().map_err(|e| format!("could not run {runtime}: {e}"))?;
            job.pid = Some(child.id());
            child
        };
        // The readers are not waited for beyond a moment: a machine's helpers
        // outlive `podman machine start` and may hold its pipes open.
        let (done_tx, done_rx) = mpsc::channel::<()>();
        let streams: Vec<Box<dyn Read + Send>> =
            vec![Box::new(child.stdout.take().unwrap()), Box::new(child.stderr.take().unwrap())];
        for stream in streams {
            let (jobs, runtime, done) = (jobs.clone(), runtime.to_string(), done_tx.clone());
            std::thread::spawn(move || {
                read_lines(stream, |line| {
                    let mut job = jobs.0.lock().unwrap();
                    setup::parse_progress(&runtime, &line, &mut job.progress);
                    if job.lines.len() >= 60 {
                        job.lines.remove(0);
                    }
                    job.lines.push(line);
                });
                let _ = done.send(());
            });
        }
        drop(done_tx);
        let mut killed_at: Option<Instant> = None;
        let status = loop {
            {
                let mut job = jobs.0.lock().unwrap();
                match child.try_wait() {
                    Ok(Some(status)) => {
                        // Whatever it left in its group goes with it, unless it
                        // ended well (a started machine's helpers stay).
                        if job.cancelled || !status.success() {
                            kill_group(child.id(), true);
                        }
                        job.pid = None;
                        break status;
                    }
                    Ok(None) => {}
                    Err(e) => {
                        kill_group(child.id(), true);
                        job.pid = None;
                        return Err(format!("{runtime} could not be waited for: {e}"));
                    }
                }
                if job.cancelled {
                    match killed_at {
                        None => {
                            kill_group(child.id(), false);
                            killed_at = Some(Instant::now());
                        }
                        Some(at) if at.elapsed() > Duration::from_secs(3) => kill_group(child.id(), true),
                        Some(_) => {}
                    }
                }
            }
            std::thread::sleep(Duration::from_millis(100));
        };
        for _ in 0..2 {
            let _ = done_rx.recv_timeout(Duration::from_millis(500));
        }
        if jobs.0.lock().unwrap().cancelled {
            return Err("cancelled".into());
        }
        if !status.success() {
            return Err(String::new());
        }
    }
    Ok(())
}

/// Carry out a step in the background. `after` checks the result once the
/// commands have succeeded.
fn begin(
    jobs: &Jobs,
    step: &'static str,
    runtime: (String, PathBuf),
    arch: String,
    commands: Vec<Vec<String>>,
    progress: setup::Progress,
    after: impl FnOnce() -> Result<(), String> + Send + 'static,
) -> Result<(), String> {
    {
        let mut job = jobs.0.lock().unwrap();
        if job.running {
            return Err("a step is already running".into());
        }
        *job = Job { step, running: true, progress, ..Default::default() };
    }
    let jobs = jobs.clone();
    std::thread::spawn(move || {
        let result = run_commands(&jobs, &runtime.0, &runtime.1, &commands).and_then(|()| after());
        let mut job = jobs.0.lock().unwrap();
        job.running = false;
        job.pid = None;
        match result {
            Ok(()) => job.ok = true,
            Err(_) if job.cancelled => {}
            Err(why) if why.is_empty() => job.error = Some(setup::explain(step, &job.lines, &arch)),
            Err(why) => job.error = Some(why),
        }
    });
    Ok(())
}

/// Stop the step being carried out, if any, and wait until it is gone.
fn stop_job(jobs: &Jobs) {
    {
        let mut job = jobs.0.lock().unwrap();
        if !job.running {
            return;
        }
        job.cancelled = true;
        if let Some(pid) = job.pid {
            kill_group(pid, false);
        }
    }
    for _ in 0..50 {
        if !jobs.0.lock().unwrap().running {
            return;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    if let Some(pid) = jobs.0.lock().unwrap().pid {
        kill_group(pid, true);
    }
}

/// Carry out a first-run step: `machine` (create and start a Podman machine,
/// or start a stopped one) or `image` (download the image). The page names
/// the step and nothing else; what is run is decided here from what is found.
#[tauri::command]
async fn setup_step(shared: State<'_, Shared>, jobs: State<'_, Jobs>, step: String) -> Result<(), String> {
    do_step(&shared.0, &jobs, &step)
}

fn do_step(shared: &Mutex<Backend>, jobs: &Jobs, step: &str) -> Result<(), String> {
    let found = find(shared);
    let rt = found.runtime.clone().ok_or("no container runtime was found")?;
    let steps = setup::steps(&found.facts);
    let offered = |id: &str| steps.iter().any(|s| s.action == Some(id));
    let arch = found.arch.clone().unwrap_or_default();
    match step {
        "machine" if offered("machine") && rt.0 == "podman" => {
            let commands = setup::machine_commands(&found.facts.machine, found.facts.plan);
            begin(jobs, "machine", rt, arch, commands, setup::Progress::default(), || Ok(()))
        }
        "image" if offered("image") => {
            let setup::Image::Missing { reference, .. } = &found.facts.image else { return Err("nothing to download".into()) };
            let reference = reference.clone();
            setup::parse_reference(&reference)?;
            let progress = match found.probe {
                Some(Probe::Size { layers, bytes }) => setup::Progress::expecting(layers, bytes),
                _ => setup::Progress::default(),
            };
            let (check, pulled, host) = (rt.clone(), reference.clone(), arch.clone());
            begin(jobs, "image", rt, arch, vec![vec!["pull".into(), reference]], progress, move || {
                pulled_for(&check, &pulled, &host)
            })
        }
        _ => Err("that step is not waiting to be done".into()),
    }
}

/// A downloaded image must be one this machine runs: a registry with a single
/// build hands it over whatever the architecture.
fn pulled_for(rt: &(String, PathBuf), reference: &str, host: &str) -> Result<(), String> {
    let built = capture(&rt.1, &["image", "inspect", "--format", "{{.Architecture}}", reference])
        .map(|a| setup::arch_name(a.lines().next().unwrap_or("")))
        .ok_or("the image was downloaded but is not on this machine")?;
    if !host.is_empty() && built != host {
        return Err(format!("This image has no build for {host}: it is built for {built}."));
    }
    Ok(())
}

#[tauri::command]
fn job(jobs: State<Jobs>) -> JobView {
    view(&jobs)
}

fn view(jobs: &Jobs) -> JobView {
    let job = jobs.0.lock().unwrap();
    JobView {
        step: job.step,
        running: job.running,
        cancelled: job.cancelled,
        ok: job.ok,
        error: job.error.clone(),
        line: job.lines.last().cloned().unwrap_or_default(),
        progress: job.progress.clone(),
    }
}

/// Cancel the step being carried out. The runtime keeps the layers it
/// finished, so a download taken up again goes on from there.
#[tauri::command]
fn cancel(jobs: State<Jobs>) {
    request_cancel(&jobs);
}

fn request_cancel(jobs: &Jobs) {
    let mut job = jobs.0.lock().unwrap();
    if job.running {
        job.cancelled = true;
        if let Some(pid) = job.pid {
            kill_group(pid, false);
        }
    }
}

#[tauri::command]
fn choose_folder(app: AppHandle) -> Option<String> {
    app.dialog().file().blocking_pick_folder().map(|p| p.to_string())
}

fn free_port() -> Result<u16, String> {
    let listener = TcpListener::bind(("127.0.0.1", 0)).map_err(|e| e.to_string())?;
    listener.local_addr().map(|a| a.port()).map_err(|e| e.to_string())
}

/// The hub's address in a line the launcher printed, if this is that line.
/// It must be this machine's loopback, on the port asked for, with a token.
fn hub_url(line: &str, port: u16) -> Option<String> {
    let start = line.find("http://127.0.0.1:")?;
    let candidate: String = line[start..].chars().take_while(|c| !c.is_whitespace()).collect();
    let url = url::Url::parse(&candidate).ok()?;
    let token_ok = url.query_pairs().any(|(k, v)| {
        k == "token" && v.len() >= 16 && v.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
    });
    (url.host_str() == Some("127.0.0.1") && url.port() == Some(port) && token_ok).then(|| url.to_string())
}

/// What the launcher last said it was doing while the hub is starting, for the start page: its
/// own lines only ("phenomaton: ..."), never one that could hold the hub's address or its token.
fn progress_line(log: &[String]) -> Option<String> {
    log.iter().rev().find_map(|line| {
        let text = line.trim().strip_prefix("phenomaton: ")?;
        let lower = text.to_ascii_lowercase();
        if text.is_empty() || lower.contains("http") || lower.contains("token") || lower.contains('?') {
            return None;
        }
        Some(text.chars().filter(|c| !c.is_control()).take(90).collect())
    })
}

#[tauri::command]
fn progress(shared: State<'_, Shared>) -> Option<String> {
    progress_line(&shared.0.lock().unwrap().log)
}

fn stop_backend(backend: &mut Backend) {
    if let Some(mut child) = backend.child.take() {
        // The launcher leads its own process group: the container client (or,
        // natively, the hub and its sessions' parents) goes with it.
        #[cfg(unix)]
        unsafe {
            libc::killpg(child.id() as libc::pid_t, libc::SIGTERM);
        }
        #[cfg(not(unix))]
        let _ = child.kill();
        for _ in 0..50 {
            if matches!(child.try_wait(), Ok(Some(_))) {
                break;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        #[cfg(unix)]
        unsafe {
            libc::killpg(child.id() as libc::pid_t, libc::SIGKILL);
        }
        let _ = child.wait();
    }
    backend.port = None;
}

/// Start the backend and return the hub's address. `mode` is `container` or
/// `native`; `project` is the folder the work is kept in; `versions` is the
/// toolkit version chosen on the page for each toolkit the image holds in
/// more than one, by name. They become launcher arguments only after being
/// found in the list read from the image.
#[tauri::command]
async fn start(
    app: AppHandle,
    shared: State<'_, Shared>,
    jobs: State<'_, Jobs>,
    mode: String,
    project: String,
    versions: Option<HashMap<String, String>>,
) -> Result<String, String> {
    if mode != "container" && mode != "native" {
        return Err("unknown mode".into());
    }
    let versions = versions.unwrap_or_default();
    let project = check_project(&project)?;
    let launcher = launcher(&app)?;
    let port = free_port()?;
    let bash = which("bash").ok_or("bash was not found")?;
    // The runtime whose earlier images go once this version's hub is up.
    let mut tidy: Option<PathBuf> = None;

    let mut cmd = Command::new(bash);
    cmd.arg(&launcher).arg("up").arg("--port").arg(port.to_string());
    if mode == "native" {
        if !versions.is_empty() {
            return Err("toolkit versions are chosen for a container image; on this machine use the launcher's --toolkit-version".into());
        }
        cmd.arg("--native");
        let python = native_python().ok_or("no Python with hylo was found")?;
        let kit = native_kit().ok_or("no phenomaton toolkit with the hub extension was found")?;
        cmd.env("PHENOMATON_PYTHON", python).env("PHENOMATON_KIT", kit);
        for key in ["PHENOMATON_PATHS", "PHENOMATON_NATIVE_NETWORK"] {
            if let Some(value) = native_value(key) {
                cmd.env(key, value);
            }
        }
    } else {
        let found = find(&shared.0);
        let rt = found.runtime.ok_or("no container runtime was found")?;
        let img = match found.facts.image {
            setup::Image::Local(reference) => reference,
            setup::Image::Sif(Some(path)) => path,
            _ => return Err("the image is not on this machine".into()),
        };
        cmd.args(setup::version_args(&found.toolkits, &versions)?);
        cmd.env("PHENOMATON_RUNTIME", &rt.0).env("PHENOMATON_IMAGE", img);
        if is_oci(&rt.0) {
            tidy = Some(rt.1.clone());
        }
    }
    // The launcher watches for this process: if the app is killed rather than
    // quit, the launcher stops its own process group (the container, and on a
    // Mac the Mathematica helper) instead of running on with no window.
    cmd.env("PATH", search_path())
        .env("PHENOMATON_WATCH_PID", std::process::id().to_string())
        .env("PHENOMATON_PROJECT", &project)
        .current_dir(&project)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }

    {
        let mut backend = shared.0.lock().unwrap();
        if backend.child.is_some() {
            return Err("a session backend is already running".into());
        }
        backend.log.clear();
    }
    let mut child = cmd.spawn().map_err(|e| format!("could not start the launcher: {e}"))?;

    // Both streams are read for the life of the child, so it never blocks on
    // a full pipe; the first line that is the hub's address is sent back.
    let (found_tx, found_rx) = mpsc::channel::<String>();
    let streams: Vec<Box<dyn Read + Send>> =
        vec![Box::new(child.stdout.take().unwrap()), Box::new(child.stderr.take().unwrap())];
    for stream in streams {
        let (tx, handle) = (found_tx.clone(), app.clone());
        std::thread::spawn(move || {
            for line in BufReader::new(stream).lines().map_while(Result::ok) {
                if let Some(url) = hub_url(&line, port) {
                    let _ = tx.send(url);
                    continue; // the address carries the token: it is not kept in the log
                }
                let shared = handle.state::<Shared>();
                let mut backend = shared.0.lock().unwrap();
                if backend.log.len() < 400 {
                    backend.log.push(line);
                }
            }
        });
    }
    drop(found_tx);
    {
        let mut backend = shared.0.lock().unwrap();
        backend.child = Some(child);
        backend.port = Some(port);
    }

    match found_rx.recv_timeout(START_TIMEOUT) {
        Ok(url) => {
            // The new version runs: the earlier ones' images go, in the background, unless a setup step
            // is under way or they are to be kept. The window does not wait for it.
            let keep_all = setting(APP_ENV, "PHENOMATON_KEEP_IMAGES").is_some_and(|v| !matches!(v.trim(), "0" | "" | "off" | "no" | "false"));
            if let Some(runtime) = tidy.filter(|_| !keep_all && !jobs.0.lock().unwrap().running) {
                let keep: Vec<String> = setting(CONTAINER_ENV, "PHENOMATON_IMAGE").into_iter().collect();
                let dir = app.path().app_config_dir().ok();
                std::thread::spawn(move || {
                    let removed = images::remove_old(&runtime, env!("PHENOMATON_VERSION"), &keep);
                    if let Some(dir) = dir {
                        images::remember(&dir, &removed);
                    }
                });
            }
            Ok(url)
        }
        Err(_) => {
            let mut backend = shared.0.lock().unwrap();
            stop_backend(&mut backend);
            let tail: Vec<String> = backend.log.iter().rev().take(12).rev().cloned().collect();
            Err(if tail.is_empty() {
                "the backend did not start".to_string()
            } else {
                format!("the backend did not start:\n{}", tail.join("\n"))
            })
        }
    }
}

#[tauri::command]
fn stop(shared: State<Shared>) {
    stop_backend(&mut shared.0.lock().unwrap());
}

/// Download and install the offered release in place (a Mac only). Returns when the new
/// application is in place; it runs from the next start (`restart_app`).
#[tauri::command]
async fn install_update(app: AppHandle, version: String) -> Result<(), String> {
    selfupdate::install(&app, &version).await
}

#[tauri::command]
fn update_progress(progress: State<selfupdate::Progress>) -> selfupdate::Seen {
    progress.seen()
}

/// Stop the backend, as quitting does, and start the app again: after an update, the new version.
#[tauri::command]
fn restart_app(app: AppHandle, shared: State<Shared>) {
    stop_backend(&mut shared.0.lock().unwrap());
    app.restart();
}

/// The window's zoom, in percent.
struct Zoom(Mutex<u32>);

/// One press of a zoom key: the next level, applied to the window and kept for the next start.
fn set_zoom(app: &AppHandle, how: &str) {
    let state = app.state::<Zoom>();
    let mut now = state.0.lock().unwrap();
    let Some(next) = zoom::step(*now, how) else { return };
    if next == *now {
        return;
    }
    if let Some(window) = app.get_webview_window("main") {
        if window.set_zoom(f64::from(next) / 100.0).is_ok() {
            *now = next;
            eprintln!("zoom {next}%");
            if let Some(dir) = config_dir() {
                let _ = settings::write(&dir, APP_ENV.0, "PHENOMATON_ZOOM", (next != 100).then(|| next.to_string()).as_deref());
            }
        }
    }
}

/// Where the window may go: the app's own pages, and the hub this app started.
fn allowed(url: &url::Url, port: Option<u16>) -> bool {
    match url.scheme() {
        "tauri" | "about" | "blob" | "data" => true,
        "http" => {
            url.host_str() == Some("tauri.localhost")
                || (url.host_str() == Some("127.0.0.1") && port.is_some() && url.port() == port)
        }
        _ => false,
    }
}

/// Links that would open a new window (the sign-in pages, a paper) are sent
/// through the navigation check instead, which hands them to the system
/// browser. Injected by the webview, so the page's own script policy stands.
const NEW_WINDOW_LINKS: &str = r#"
document.addEventListener('click', function (event) {
  var link = event.target && event.target.closest ? event.target.closest('a[target="_blank"]') : null;
  if (link && link.href) { event.preventDefault(); window.location.href = link.href; }
}, true);
"#;

/// The window's own colour, shown through the title bar: the page's top bar, black in the dark
/// theme and white in the light one (the system's theme, which the pages follow by default).
fn paint_bar(window: &tauri::WebviewWindow, theme: tauri::Theme) {
    let c = if theme == tauri::Theme::Light { 255 } else { 0 };
    let _ = window.set_background_color(Some(tauri::window::Color(c, c, c, 255)));
}

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init());
    #[cfg(target_os = "macos")]
    let app = app.plugin(tauri_plugin_updater::Builder::new().build());
    let app = app
        .manage(Shared(Mutex::new(Backend::default())))
        .manage(Jobs::default())
        .manage(selfupdate::Progress::default())
        .manage(Zoom(Mutex::new(100)))
        .invoke_handler(tauri::generate_handler![status, remembered, choose_folder, start, stop, open_installer, setup_step, job, cancel, progress, update, set_updates, install_update, update_progress, restart_app, native, choose_python, reset_python, pythons, use_python, removed_images, report_link])
        .setup(|app| {
            let handle = app.handle().clone();
            // A debug build started with PHENOMATON_ZOOM_TRY=<in|out|reset> asks for that zoom from the page,
            // as a key would, once the page is up, and exits: the page-to-app request, tried without a keyboard.
            #[cfg(debug_assertions)]
            if let Ok(how) = std::env::var("PHENOMATON_ZOOM_TRY") {
                let h = handle.clone();
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_secs(3));
                    if let Some(w) = h.get_webview_window("main") {
                        let _ = w.eval(format!("window.location.href = 'phenomaton-app://zoom/{how}'"));
                    }
                    std::thread::sleep(Duration::from_secs(2));
                    eprintln!("zoom try: now {}%, page at {:?}", *h.state::<Zoom>().0.lock().unwrap(), h.get_webview_window("main").and_then(|w| w.url().ok()).map(|u| u.scheme().to_string()));
                    h.exit(0);
                });
            }
            // A debug build started with PHENOMATON_UPDATE_TRY=<version> installs that update and
            // exits, saying how it went: the in-place install, tried without the page.
            #[cfg(debug_assertions)]
            if let Ok(version) = std::env::var("PHENOMATON_UPDATE_TRY") {
                let h = handle.clone();
                tauri::async_runtime::spawn(async move {
                    let result = selfupdate::install(&h, &version).await;
                    eprintln!("update try: {result:?} {:?}", h.state::<selfupdate::Progress>().seen());
                    h.exit(if result.is_ok() { 0 } else { 1 });
                });
            }
            let builder = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("Phenomaton")
                .inner_size(1280.0, 860.0)
                // Small enough for a tile of a tiling desktop or half a small screen (the pages lay out
                // down to this); a larger minimum made the window overflow its tile.
                .min_inner_size(480.0, 360.0);
            // On a Mac the title bar shows no title and takes the window's colour, which is set to the
            // page's top bar below, so the window reads as one surface. It stays a native bar: it drags
            // the window and holds the buttons, and the page beneath needs no say in it.
            #[cfg(target_os = "macos")]
            let builder = builder.title_bar_style(tauri::TitleBarStyle::Transparent).hidden_title(true);
            let window = builder
                .initialization_script(NEW_WINDOW_LINKS)
                .initialization_script(zoom::KEYS)
                .on_navigation(move |url| {
                    // A page's zoom keys ask this way (zoom.rs): the request is taken, the navigation refused.
                    if url.scheme() == "phenomaton-app" {
                        if url.host_str() == Some("zoom") {
                            set_zoom(&handle, url.path().trim_start_matches('/'));
                        }
                        return false;
                    }
                    let port = handle.state::<Shared>().0.lock().unwrap().port;
                    let ok = allowed(url, port);
                    // Where the window went, without the query (it holds the token).
                    eprintln!("navigation {} {}://{}{}{}", if ok { "allowed" } else { "refused" }, url.scheme(),
                        url.host_str().unwrap_or(""), url.port().map(|p| format!(":{p}")).unwrap_or_default(), url.path());
                    if ok {
                        return true;
                    }
                    if url.scheme() == "https" {
                        let _ = handle.opener().open_url(url.as_str(), None::<&str>);
                    }
                    false
                })
                .build()?;
            let level = zoom::kept(setting(APP_ENV, "PHENOMATON_ZOOM").as_deref());
            *app.state::<Zoom>().0.lock().unwrap() = level;
            if level != 100 {
                let _ = window.set_zoom(f64::from(level) / 100.0);
            }
            paint_bar(&window, window.theme().unwrap_or(tauri::Theme::Dark));
            let painted = window.clone();
            window.on_window_event(move |event| {
                if let tauri::WindowEvent::ThemeChanged(theme) = event {
                    paint_bar(&painted, *theme);
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the app could not start");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            stop_job(&handle.state::<Jobs>());
            stop_backend(&mut handle.state::<Shared>().0.lock().unwrap());
        }
    });
}

#[cfg(test)]
mod tests {
    #[test]
    fn the_loadouts_pinned_versions_are_read_and_nothing_else() {
        let dir = std::env::temp_dir().join(format!("phenomaton-pins-{}", std::process::id()));
        let loadouts = dir.join(".toolbase").join("loadouts");
        std::fs::create_dir_all(&loadouts).unwrap();
        std::fs::write(loadouts.join("phenomaton.yaml"),
            "# a comment\nversions:\n  heptapod: 3.14.23\n  phenomaton: \"0.13.2\"\n  ../evil: 1.0.0\n  odd: latest\ntoolkits:\n  heptapod:\n    bundles: 1.2.3\n").unwrap();
        assert_eq!(super::pinned_versions(&dir), vec![("heptapod".to_string(), "3.14.23".to_string()), ("phenomaton".to_string(), "0.13.2".to_string())]);
        assert!(super::pinned_versions(&dir.join("nothing")).is_empty());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn progress_shows_the_launchers_own_lines_and_never_an_address() {
        let log = |lines: &[&str]| lines.iter().map(|l| l.to_string()).collect::<Vec<_>>();
        assert_eq!(super::progress_line(&log(&["noise", "phenomaton: first start: installing heptapod 3.14.23"])).as_deref(),
            Some("first start: installing heptapod 3.14.23"));
        assert_eq!(super::progress_line(&log(&["phenomaton: installing", "  http://127.0.0.1:1/?token=abc"])).as_deref(), Some("installing"));
        assert_eq!(super::progress_line(&log(&["phenomaton: hub at http://127.0.0.1:1/?token=abc"])), None);
        assert_eq!(super::progress_line(&log(&["phenomaton: the token is abc"])), None);
        assert_eq!(super::progress_line(&log(&["podman: pulling"])), None);
        assert_eq!(super::progress_line(&log(&[])), None);
    }

    use super::*;

    #[test]
    fn the_hub_address_must_be_loopback_on_our_port_with_a_token() {
        let good = "  http://127.0.0.1:8765/?token=abcdefghijklmnopqrstuvwx";
        assert_eq!(hub_url(good, 8765).as_deref(), Some("http://127.0.0.1:8765/?token=abcdefghijklmnopqrstuvwx"));
        for bad in [
            "http://127.0.0.1:9999/?token=abcdefghijklmnopqrstuvwx",   // another port
            "http://127.0.0.1:8765/",                                  // no token
            "http://127.0.0.1:8765/?token=short",
            "http://127.0.0.1:8765/?token=abcdefghijklmnop<script>",
            "http://127.0.0.1:8765@evil.example/?token=abcdefghijklmnopqrstuvwx",
            "http://127.0.0.1.evil.example:8765/?token=abcdefghijklmnopqrstuvwx",
            "https://evil.example/?next=http://127.0.0.1:8765/&token=abcdefghijklmnopqrstuvwx",
            "http://localhost:8765/?token=abcdefghijklmnopqrstuvwx",
        ] {
            assert!(hub_url(bad, 8765).is_none(), "{bad}");
        }
    }

    #[test]
    fn the_window_stays_on_the_app_and_its_hub() {
        let u = |s: &str| url::Url::parse(s).unwrap();
        assert!(allowed(&u("tauri://localhost/index.html"), None));
        assert!(allowed(&u("http://tauri.localhost/index.html"), None));
        assert!(allowed(&u("http://127.0.0.1:8765/s/x/"), Some(8765)));
        assert!(!allowed(&u("http://127.0.0.1:8765/"), None));          // nothing started
        assert!(!allowed(&u("http://127.0.0.1:9000/"), Some(8765)));    // another local server
        assert!(!allowed(&u("http://localhost:8765/"), Some(8765)));
        assert!(!allowed(&u("https://claude.ai/oauth/authorize"), Some(8765)));
        assert!(!allowed(&u("file:///etc/passwd"), Some(8765)));
        assert!(!allowed(&u("javascript:alert(1)"), Some(8765)));
    }

    #[test]
    fn a_project_is_a_folder_of_its_own() {
        assert!(check_project("relative/dir").is_err());
        assert!(check_project("/").is_err());
        if let Some(home) = std::env::var_os("HOME") {
            assert!(check_project(&home.to_string_lossy()).is_err());
        }
        assert!(check_project("/tmp/x\ny").is_err());
        let dir = std::env::temp_dir().join(format!("phenomaton-app-test-{}", std::process::id()));
        let made = check_project(&dir.to_string_lossy()).unwrap();
        assert!(made.is_dir());
        let _ = std::fs::remove_dir_all(made);
    }

    // ---- first run, against a stand-in runtime ----
    //
    // `fake-podman.sh` answers `info`, `machine list|init|start`, `image inspect`
    // and `pull` from a state file and records how it was called. The real
    // `podman machine init` is never run by these tests.

    static ENV: Mutex<()> = Mutex::new(());

    struct Fake {
        dir: PathBuf,
        saved: Vec<(&'static str, Option<std::ffi::OsString>)>,
        _guard: std::sync::MutexGuard<'static, ()>,
    }

    impl Fake {
        fn new(state: &str, image: Option<&str>) -> Fake {
            let guard = ENV.lock().unwrap_or_else(|e| e.into_inner());
            static N: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
            let n = N.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            let dir = std::env::temp_dir().join(format!("phenomaton-fake-{}-{n}", std::process::id()));
            std::fs::create_dir_all(&dir).unwrap();
            let script = dir.join("podman");
            std::fs::write(&script, include_str!("../fixtures/fake-podman.sh")).unwrap();
            {
                use std::os::unix::fs::PermissionsExt;
                std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o755)).unwrap();
            }
            std::fs::write(dir.join("machines.json"), include_str!("../fixtures/machine-list-running.json")).unwrap();
            std::fs::write(dir.join("state"), state).unwrap();
            let keys = ["PATH", "PHENOMATON_RUNTIME", "PHENOMATON_IMAGE", "XDG_CONFIG_HOME"];
            let saved = keys.iter().map(|k| (*k, std::env::var_os(k))).collect();
            std::env::set_var("PATH", format!("{}:/usr/bin:/bin", dir.display()));
            std::env::set_var("PHENOMATON_RUNTIME", "podman");
            std::env::set_var("XDG_CONFIG_HOME", &dir); // no settings file of the user's is read
            match image {
                Some(image) => std::env::set_var("PHENOMATON_IMAGE", image),
                None => std::env::remove_var("PHENOMATON_IMAGE"),
            }
            Fake { dir, saved, _guard: guard }
        }
        fn read(&self, name: &str) -> String {
            std::fs::read_to_string(self.dir.join(name)).unwrap_or_default()
        }
        fn calls(&self) -> Vec<String> {
            self.read("calls").lines().filter(|l| !l.starts_with("info") && !l.starts_with("image inspect") && !l.starts_with("machine list")).map(str::to_string).collect()
        }
    }

    impl Drop for Fake {
        fn drop(&mut self) {
            for (key, value) in &self.saved {
                match value {
                    Some(v) => std::env::set_var(key, v),
                    None => std::env::remove_var(key),
                }
            }
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    fn finish(jobs: &Jobs) -> JobView {
        for _ in 0..200 {
            if !jobs.0.lock().unwrap().running {
                return view(jobs);
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        panic!("the step did not end");
    }

    fn marks(shared: &Mutex<Backend>) -> Vec<(&'static str, &'static str, Option<&'static str>)> {
        setup::steps(&find(shared).facts).iter().map(|s| (s.id, s.mark, s.label)).collect()
    }

    fn alive(pid: &str) -> bool {
        let pid: libc::pid_t = pid.trim().parse().unwrap();
        unsafe { libc::kill(pid, 0) == 0 }
    }

    #[test]
    fn with_no_machine_one_is_created_at_the_stated_size_then_started() {
        if !MACHINES {
            return;
        }
        let fake = Fake::new("absent", None);
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        assert_eq!(marks(&shared), vec![("runtime", "ok", None), ("machine", "no", Some("Set up")), ("image", "maybe", None)]);
        let plan = find(&shared).facts.plan;
        assert!(do_step(&shared, &jobs, "image").is_err(), "the image is not this state's step");
        do_step(&shared, &jobs, "machine").unwrap();
        let end = finish(&jobs);
        assert!(end.ok, "{:?}", end.error);
        assert_eq!(
            fake.calls(),
            vec![format!("machine init --cpus {} --memory {} --disk-size 80", plan.cpus, plan.memory_mib), "machine start".to_string()]
        );
        assert_eq!(marks(&shared)[1], ("machine", "ok", None));
    }

    #[test]
    fn a_stopped_machine_is_started_and_nothing_else() {
        if !MACHINES {
            return;
        }
        let fake = Fake::new("stopped", None);
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        let found = find(&shared);
        assert_eq!(found.facts.machine, setup::Machine::Stopped("podman-machine-default".into()));
        assert_eq!(marks(&shared)[1], ("machine", "no", Some("Start")));
        do_step(&shared, &jobs, "machine").unwrap();
        assert!(finish(&jobs).ok);
        assert_eq!(fake.calls(), vec!["machine start podman-machine-default"]);
        assert_eq!(marks(&shared)[1], ("machine", "ok", None));
        // Running: there is no machine step to run.
        assert!(do_step(&shared, &jobs, "machine").is_err());
        assert_eq!(fake.calls().len(), 1);
    }

    #[test]
    fn a_machine_that_fails_to_start_shows_podmans_lines() {
        if !MACHINES {
            return;
        }
        let _fake = Fake::new("broken", None);
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        do_step(&shared, &jobs, "machine").unwrap();
        let end = finish(&jobs);
        assert!(!end.ok && !end.cancelled);
        // The runtime's last lines follow the sentence. They come from two pipes (stdout and stderr), so
        // their order is not fixed: both must be there.
        let error = end.error.as_deref().unwrap_or_default();
        assert!(error.starts_with("The Podman machine did not start.\n"), "{error}");
        assert!(error.contains("Starting machine \"podman-machine-default\""), "{error}");
        assert!(error.contains("Error: vm did not come up"), "{error}");
        assert_eq!(error.lines().count(), 3, "{error}");
    }

    #[test]
    fn a_download_is_followed_and_the_image_then_counts() {
        let fake = Fake::new("running", Some("registry.invalid/test/image:1"));
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        assert_eq!(marks(&shared).last().unwrap(), &("image", "no", Some("Download")));
        do_step(&shared, &jobs, "image").unwrap();
        assert!(do_step(&shared, &jobs, "image").is_err(), "one step at a time");
        let end = finish(&jobs);
        assert!(end.ok, "{:?}", end.error);
        assert_eq!((end.progress.done, end.progress.total), (2, 2));
        assert_eq!(fake.calls(), vec!["pull registry.invalid/test/image:1"]);
        match find(&shared).facts.image {
            setup::Image::Local(reference) => assert_eq!(reference, "registry.invalid/test/image:1"),
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn a_cancelled_download_leaves_no_process() {
        let fake = Fake::new("running", Some("registry.invalid/test/slow:1"));
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        do_step(&shared, &jobs, "image").unwrap();
        for _ in 0..100 {
            if !fake.read("child").is_empty() {
                break;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        let (client, child) = (fake.read("client"), fake.read("child"));
        assert!(alive(&client) && alive(&child), "the pull and its helper are running");
        assert_eq!(view(&jobs).line, "Copying blob sha256:1111111111111111111111111111111111111111111111111111111111111111");
        request_cancel(&jobs);
        let end = finish(&jobs);
        assert!(end.cancelled && !end.ok && end.error.is_none());
        std::thread::sleep(Duration::from_millis(100));
        assert!(!alive(&client) && !alive(&child), "nothing of the pull is left");
        // The page is usable again: the step is offered, and a retry runs.
        assert_eq!(marks(&shared).last().unwrap(), &("image", "no", Some("Download")));
        do_step(&shared, &jobs, "image").unwrap();
        stop_job(&jobs); // as on quitting the app
        assert!(!view(&jobs).running);
        std::thread::sleep(Duration::from_millis(100));
        assert!(!alive(&fake.read("client")) && !alive(&fake.read("child")));
    }

    #[test]
    fn a_download_that_ignores_sigterm_is_killed() {
        let fake = Fake::new("running", Some("registry.invalid/test/stubborn:1"));
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        do_step(&shared, &jobs, "image").unwrap();
        for _ in 0..100 {
            if !fake.read("child").is_empty() {
                break;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        request_cancel(&jobs);
        let end = finish(&jobs);
        assert!(end.cancelled);
        std::thread::sleep(Duration::from_millis(100));
        assert!(!alive(&fake.read("client")) && !alive(&fake.read("child")));
    }

    #[test]
    fn a_refused_download_says_so_in_the_runtimes_words() {
        let _fake = Fake::new("running", Some("registry.invalid/test/denied:1"));
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        do_step(&shared, &jobs, "image").unwrap();
        let end = finish(&jobs);
        let error = end.error.unwrap();
        assert!(error.starts_with("The registry refused"), "{error}");
        assert!(error.ends_with("403 Forbidden"), "{error}");
        assert!(!error.contains("panicked") && error.lines().count() <= 9);
    }

    #[test]
    fn an_image_for_another_architecture_is_not_used() {
        // The registry had one build and handed it over: found out after the pull.
        let _fake = Fake::new("running", Some("registry.invalid/test/amd64:1"));
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        do_step(&shared, &jobs, "image").unwrap();
        let end = finish(&jobs);
        assert_eq!(end.error.as_deref(), Some("This image has no build for arm64: it is built for amd64."));
        match find(&shared).facts.image {
            setup::Image::WrongArch { built, host, .. } => assert_eq!((built.as_str(), host.as_str()), ("amd64", "arm64")),
            other => panic!("{other:?}"),
        }
        assert_eq!(marks(&shared).last().unwrap(), &("image", "no", None));
    }

    #[test]
    fn a_reference_that_is_not_one_never_reaches_the_runtime() {
        for bad in ["--privileged", "x; rm -rf /", "$(id)", "ghcr.io/Owner/Image"] {
            let fake = Fake::new("running", Some(bad));
            let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
            assert!(matches!(find(&shared).facts.image, setup::Image::Invalid(_)), "{bad}");
            assert!(do_step(&shared, &jobs, "image").is_err());
            assert!(fake.calls().is_empty() && !fake.read("calls").contains("image inspect"), "{bad}");
        }
        // A name with no registry is looked for here and never pulled.
        let fake = Fake::new("running", Some("mine:1"));
        let (shared, jobs) = (Mutex::new(Backend::default()), Jobs::default());
        assert_eq!(find(&shared).facts.image, setup::Image::Missing { reference: "mine:1".into(), bytes: None, remote: false });
        assert!(do_step(&shared, &jobs, "image").is_err());
        assert!(fake.calls().is_empty());
    }

    #[test]
    fn an_image_of_this_version_built_here_needs_no_download() {
        let fake = Fake::new("running", None);
        std::fs::write(fake.dir.join("local"), setup::LOCAL_IMAGE).unwrap();
        let shared = Mutex::new(Backend::default());
        shared.lock().unwrap().probes.insert(setup::DEFAULT_IMAGE.into(), Probe::Size { layers: 1, bytes: 1 });
        assert_eq!(find(&shared).facts.image, setup::Image::Local(setup::LOCAL_IMAGE.into()));
        assert!(setup::steps(&find(&shared).facts).iter().all(|s| s.mark == "ok"));
    }

    #[test]
    fn the_images_toolkit_versions_are_read_from_its_label() {
        let fake = Fake::new("running", None);
        std::fs::write(fake.dir.join("local"), setup::LOCAL_IMAGE).unwrap();
        let shared = Mutex::new(Backend::default());
        // an image built before the label: no choice is offered
        assert!(find(&shared).toolkits.is_empty());
        std::fs::write(fake.dir.join("toolkits"), "heptapod=3.14.23,3.14.22;phenomaton=0.12.0\n").unwrap();
        let held = find(&shared).toolkits;
        assert_eq!(held.len(), 2);
        assert_eq!(setup::choices(&held).iter().map(|t| (t.name.as_str(), t.versions.join(" "))).collect::<Vec<_>>(), [("heptapod", "3.14.23 3.14.22".to_string())]);
        // read with `image inspect` and nothing else: no container is run for it
        assert!(fake.calls().is_empty());
        assert!(fake.read("calls").lines().any(|l| l.starts_with("image inspect") && l.contains("org.phenomaton.toolkits")));
        // an image that is not here says nothing
        std::fs::remove_file(fake.dir.join("local")).unwrap();
        shared.lock().unwrap().probes.insert(setup::DEFAULT_IMAGE.into(), Probe::Size { layers: 1, bytes: 1 });
        assert!(find(&shared).toolkits.is_empty());

        // a project's remembered choice: its own file, read as data
        let project = fake.dir.join("project");
        std::fs::create_dir_all(project.join(".hylo")).unwrap();
        let file = project.join(setup::VERSIONS_FILE);
        let at = project.to_string_lossy().into_owned();
        assert!(remembered_in(&at, &held).is_empty());
        std::fs::write(&file, r#"{"chosen": {"heptapod": "3.14.22"}}"#).unwrap();
        assert_eq!(remembered_in(&at, &held).get("heptapod").map(String::as_str), Some("3.14.22"));
        assert!(remembered_in(&at, &[]).is_empty());
        assert!(remembered_in("relative/project", &held).is_empty());
        assert!(remembered_in(&fake.dir.join("not-there").to_string_lossy(), &held).is_empty());
        assert!(!fake.dir.join("not-there").exists());
        std::fs::write(&file, r#"{"chosen": {"heptapod": "9.9.9"}}"#).unwrap();
        assert!(remembered_in(&at, &held).is_empty());
    }

    #[test]
    fn a_report_link_holds_what_failed_and_nothing_of_the_user() {
        let fake = Fake::new("running", None);
        let home = std::env::var("HOME").unwrap_or_else(|_| "/Users/someone".into());
        let ask = ReportAsk {
            mode: Some("container".into()),
            step: Some("image".into()),
            error: Some(format!("The registry refused the download.\ncannot write {home}/phenomaton/x with token=abcd1234efgh5678")),
            rows: Some(vec![ReportRow { name: "Image".into(), text: format!("{home}/images/x.sif is missing") }]),
        };
        let url = report_url(&ask, runtime().as_ref());
        assert!(url.starts_with(&format!("https://github.com/{}/issues/new?title=", update::REPOSITORY)) && url.len() <= report::MAX_URL);
        let parsed = url::Url::parse(&url).unwrap();
        let q: HashMap<String, String> = parsed.query_pairs().into_owned().collect();
        assert_eq!(q["title"], "Downloading the image: The registry refused the download.");
        let body = &q["body"];
        for line in [
            format!("- Phenomaton app {}", env!("PHENOMATON_VERSION")),
            "- Container runtime: `podman`".into(),
            "- Mode: container, this version's image".into(),
            "  - `Image`: `<path> is missing`".into(),
            "cannot write <path> with token=<redacted>".into(),
        ] {
            assert!(body.contains(&line), "{line}\n{body}");
        }
        assert!(body.contains("- System: ") && body.contains(std::env::consts::ARCH));
        let mut private = vec![home.clone(), fake.dir.to_string_lossy().into_owned()];
        private.extend(std::env::var("USER").ok().filter(|u| u.len() >= 3 && u != "root"));
        private.extend(hostname().map(|h| h.split('.').next().unwrap_or("").to_string()).filter(|h| h.len() >= 3));
        // Read in the title and body (the repository's own name, in the base, may share a word with a machine's).
        let query = url.split_once('?').unwrap().1;
        for p in private {
            assert!(!query.contains(&p) && !body.contains(&p) && !q["title"].contains(&p), "a private name is in the link");
        }
        // The permanent link: no error, no title, the same environment.
        let plain = report_url(&ReportAsk::default(), None);
        let q: HashMap<String, String> = url::Url::parse(&plain).unwrap().query_pairs().into_owned().collect();
        assert!(q["title"].is_empty() && !q["body"].contains("### Error") && q["body"].contains("Container runtime: none found"));
        // A step or a mode the app does not know is left out.
        let odd = ReportAsk { mode: Some("<script>".into()), step: Some("rm -rf".into()), ..Default::default() };
        let q: HashMap<String, String> = url::Url::parse(&report_url(&odd, None)).unwrap().query_pairs().into_owned().collect();
        assert!(q["title"].is_empty() && !q["body"].contains("Mode:") && !q["body"].contains("script"));
    }

    #[test]
    fn a_python_is_chosen_kept_with_the_users_lines_and_reset() {
        let fake = Fake::new("running", None);           // XDG_CONFIG_HOME is its folder: no file of the user's is touched
        let saved = std::env::var_os("PHENOMATON_PYTHON");
        std::env::remove_var("PHENOMATON_PYTHON");
        let conf = fake.dir.join("phenomaton");
        std::fs::create_dir_all(&conf).unwrap();
        std::fs::write(conf.join("native.env"), "# mine\nPHENOMATON_KIT=/nowhere\n").unwrap();
        let env = fake.dir.join("my env/bin");
        std::fs::create_dir_all(&env).unwrap();
        let py = env.join("python3");
        std::fs::write(&py, "#!/bin/sh\necho 'PROBE python 3.12.2'; echo 'PROBE hylo -'; echo 'PROBE toolbase -'; echo 'PROBE tooltrace -'; echo 'PROBE yaml -'\n").unwrap();
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&py, std::fs::Permissions::from_mode(0o755)).unwrap();
        }
        // a file that is not an interpreter is refused and nothing is written
        assert!(keep_python(&fake.dir.join("podman").to_string_lossy()).is_err());
        assert_eq!(std::fs::read_to_string(conf.join("native.env")).unwrap(), "# mine\nPHENOMATON_KIT=/nowhere\n");
        // the environment's folder stands for its python
        let state = keep_python(&fake.dir.join("my env").to_string_lossy()).unwrap();
        assert_eq!(
            std::fs::read_to_string(conf.join("native.env")).unwrap(),
            format!("# mine\nPHENOMATON_KIT=/nowhere\nPHENOMATON_PYTHON={}\n", py.display())
        );
        let python = state.python.unwrap();
        assert_eq!((python.source, python.ok, python.text.as_str()), ("chosen", false, "Python 3.12.2; no hylo or toolbase"));
        assert!(python.fix.unwrap().starts_with(&format!("\"{}\" -m pip install", py.display())));
        assert!(!state.ready && state.reason.is_some());
        // the environment wins, and the page cannot change it
        std::env::set_var("PHENOMATON_PYTHON", "/elsewhere/python3");
        assert_eq!(python_choice().map(|(p, s)| (p, s)), Some(("/elsewhere/python3".to_string(), "environment")));
        std::env::remove_var("PHENOMATON_PYTHON");
        // reset: the line goes, the user's stay
        let dir = config_dir().unwrap();
        settings::write(&dir, NATIVE_ENV.0, "PHENOMATON_PYTHON", None).unwrap();
        assert_eq!(std::fs::read_to_string(conf.join("native.env")).unwrap(), "# mine\nPHENOMATON_KIT=/nowhere\n");
        assert_ne!(python_choice().map(|(_, s)| s), Some("chosen"));
        if let Some(v) = saved {
            std::env::set_var("PHENOMATON_PYTHON", v);
        }
    }

    #[test]
    fn earlier_images_go_by_name_without_force_and_a_refusal_or_a_hang_is_silent() {
        let fake = Fake::new("running", None);
        let current = env!("PHENOMATON_VERSION");
        let (published, local) = (setup::DEFAULT_IMAGE.rsplit_once(':').unwrap().0, setup::LOCAL_IMAGE.rsplit_once(':').unwrap().0);
        let rows = [
            format!("{published}\t0.1.0\t12.9 GB"),
            format!("{published}\t0.1.1\t12.0 GB"),
            format!("localhost/{local}\t0.1.2\t1 GB"),
            format!("{published}\t{current}\t12.9 GB"),
            format!("{published}\t99.0.0\t12.9 GB"),
            format!("{published}\t0.1.3-next\t1 GB"),
            format!("{published}-dev\t0.1.0\t1 GB"),
            format!("{published}\t0.1.4\t1 GB"),
        ];
        std::fs::write(fake.dir.join("images"), rows.join("\n") + "\n").unwrap();
        std::fs::write(fake.dir.join("inuse"), format!("{published}:0.1.1\n")).unwrap();
        let runtime = fake.dir.join("podman");
        let keep = vec![format!("{published}:0.1.4")];
        let removed = images::remove_old_within(&runtime, current, &keep, Duration::from_secs(5), Duration::from_secs(5));
        let calls: Vec<String> = fake.read("calls").lines().map(str::to_string).collect();
        assert_eq!(
            calls,
            vec![
                format!("images --format {}", images::FORMAT),
                format!("rmi {published}:0.1.0"),
                format!("rmi {published}:0.1.1"),
                format!("rmi localhost/{local}:0.1.2"),
            ]
        );
        assert!(calls.iter().flat_map(|c| c.split_whitespace()).all(|a| a != "-f" && a != "--force" && !a.starts_with("--force=")));
        // the one in use stays, and is not counted
        assert_eq!(removed, images::Removed { tags: vec!["0.1.0".into(), "0.1.2".into()], bytes: Some(13_900_000_000) });
        let left = fake.read("images");
        assert!(left.contains(&format!("{published}\t0.1.1")) && left.contains(&format!("{published}\t{current}")) && !left.lines().any(|l| l.starts_with(&format!("{published}\t0.1.0\t"))) && left.contains(&format!("{published}-dev\t0.1.0")));
        // said once
        images::remember(&fake.dir, &removed);
        assert_eq!(images::take(&fake.dir), Some(removed));
        assert_eq!(images::take(&fake.dir), None);

        // a removal that hangs is given up on, its process group with it, and nothing is said
        std::fs::write(fake.dir.join("hang"), "").unwrap();
        let start = Instant::now();
        let hung = images::remove_old_within(&runtime, current, &[], Duration::from_secs(5), Duration::from_millis(800));
        assert!(hung.tags.is_empty() && hung.bytes.is_none());
        assert!(start.elapsed() < Duration::from_secs(5), "{:?}", start.elapsed());
        std::thread::sleep(Duration::from_millis(200));
        assert!(!alive(&fake.read("client")), "the hung removal is gone");
        // nothing listed at all: nothing asked of it
        std::fs::remove_file(fake.dir.join("hang")).unwrap();
        std::fs::write(fake.dir.join("images"), "").unwrap();
        std::fs::write(fake.dir.join("calls"), "").unwrap();
        assert!(images::remove_old_within(&runtime, current, &[], Duration::from_secs(5), Duration::from_secs(5)).tags.is_empty());
        assert_eq!(fake.read("calls").lines().count(), 1);
    }

    #[test]
    fn one_ready_python_from_the_scan_is_found_and_several_are_not() {
        let _fake = Fake::new("running", None);          // PATH without hylo, the settings in a temp folder
        let saved = std::env::var_os("PHENOMATON_PYTHON");
        std::env::remove_var("PHENOMATON_PYTHON");
        let entry = |path: &str, group: u8| scan::Found { path: path.into(), shown: path.into(), kind: "venv", name: None, python: "3.12.0".into(), group, text: String::new() };
        let real = std::env::current_exe().unwrap().to_string_lossy().into_owned();     // a file that is there
        *SCANNED.lock().unwrap() = None;
        assert_eq!(found_python(), None);
        *SCANNED.lock().unwrap() = Some(scan::Scan { found: vec![entry(&real, 0), entry("/x/b/bin/python3", 1)], ..Default::default() });
        assert_eq!(found_python(), Some(real.clone()));
        assert_eq!(python_choice().map(|(_, s)| s), Some("found"));
        *SCANNED.lock().unwrap() = Some(scan::Scan { found: vec![entry(&real, 0), entry(&real, 0)], ..Default::default() });
        assert_eq!(found_python(), None, "two that could run it: the choice is the person's");
        *SCANNED.lock().unwrap() = Some(scan::Scan { found: vec![entry("/gone/bin/python3", 0)], ..Default::default() });
        assert_eq!(found_python(), None, "one that is no longer there is not found");
        *SCANNED.lock().unwrap() = None;
        if let Some(v) = saved {
            std::env::set_var("PHENOMATON_PYTHON", v);
        }
    }

    // ---- against the real runtime and registries; run by hand ----
    //   PHENOMATON_IMAGE=<reference> cargo test -- --ignored --nocapture real_

    fn real() -> (Mutex<Backend>, Jobs, std::sync::MutexGuard<'static, ()>) {
        (Mutex::new(Backend::default()), Jobs::default(), ENV.lock().unwrap_or_else(|e| e.into_inner()))
    }

    fn watch(jobs: &Jobs, seconds: u64) -> JobView {
        let (mut last, start) = (String::new(), Instant::now());
        while start.elapsed() < Duration::from_secs(seconds) {
            let v = view(jobs);
            if v.line != last {
                println!("  {:5.1}s {}/{} {}", start.elapsed().as_secs_f32(), v.progress.done, v.progress.total, v.line);
                last = v.line.clone();
            }
            if !v.running {
                return v;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        view(jobs)
    }

    #[test]
    #[ignore]
    fn real_status() {
        let (shared, _jobs, _g) = real();
        let found = find(&shared);
        println!("runtime {:?} arch {:?} probe {:?}", found.runtime, found.arch, found.probe);
        for s in setup::steps(&found.facts) {
            println!("{:8} {:5} {:40} {:?}", s.id, s.mark, s.text, s.label);
        }
    }

    #[test]
    #[ignore]
    fn real_pull() {
        let (shared, jobs, _g) = real();
        real_print(&shared);
        do_step(&shared, &jobs, "image").unwrap();
        let end = watch(&jobs, 900);
        println!("ok={} cancelled={} error={:?}", end.ok, end.cancelled, end.error);
        real_print(&shared);
    }

    fn real_print(shared: &Mutex<Backend>) {
        let found = find(shared);
        println!("probe {:?}", found.probe);
        for s in setup::steps(&found.facts) {
            println!("{:8} {:5} {:60} {:?}", s.id, s.mark, s.text, s.label);
        }
    }

    /// Cancel a real pull once it is under way, see that the client is gone
    /// and the image did not arrive, then pull again to the end.
    #[test]
    #[ignore]
    fn real_pull_cancel_and_retry() {
        let (shared, jobs, _g) = real();
        real_print(&shared);
        do_step(&shared, &jobs, "image").unwrap();
        let start = Instant::now();
        while !view(&jobs).line.starts_with("Copying blob") && view(&jobs).running && start.elapsed() < Duration::from_secs(60) {
            std::thread::sleep(Duration::from_millis(20));
        }
        std::thread::sleep(Duration::from_millis(std::env::var("CANCEL_AFTER_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(1500)));
        let before = view(&jobs);
        let pid = jobs.0.lock().unwrap().pid;
        println!("cancelling at {}/{} running={} pid={pid:?}: {}", before.progress.done, before.progress.total, before.running, before.line);
        assert!(before.running, "the pull ended before it could be cancelled; use a larger image");
        let asked = Instant::now();
        request_cancel(&jobs);
        let end = watch(&jobs, 10);
        println!("stopped {:.2}s after Cancel: cancelled={} ok={} error={:?}", asked.elapsed().as_secs_f32(), end.cancelled, end.ok, end.error);
        assert!(end.cancelled && !end.running && !end.ok);
        assert!(!alive(&pid.unwrap().to_string()), "the client is gone");
        std::thread::sleep(Duration::from_secs(std::env::var("SETTLE_S").ok().and_then(|v| v.parse().ok()).unwrap_or(20)));
        println!("after settling:");
        real_print(&shared);
        assert!(matches!(find(&shared).facts.image, setup::Image::Missing { .. }), "the pull did not go on behind the app");
        do_step(&shared, &jobs, "image").unwrap();
        let end = watch(&jobs, 900);
        println!("retry: ok={} error={:?} {}/{}", end.ok, end.error, end.progress.done, end.progress.total);
        assert!(end.ok);
        real_print(&shared);
    }
}
