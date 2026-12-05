//! The Pythons on this machine that a person could mean, for "This machine"'s
//! list: found in fixed places only, never by walking the disk.
//!
//! Where it looks (`Places`):
//! - every `python`, `python3` and `python3.N` in a folder on PATH;
//! - conda: each environment `~/.conda/environments.txt` lists (conda's own
//!   record of them all), and the usual roots and their `envs/`: miniconda3,
//!   anaconda3, miniforge3, mambaforge, micromamba, under the home folder (and
//!   `~/opt`), `/opt`, and Homebrew's Caskroom; `$MAMBA_ROOT_PREFIX/envs`;
//! - pyenv's `versions/*` (`$PYENV_ROOT`, else `~/.pyenv`), with
//!   pyenv-virtualenv's `versions/*/envs/*`;
//! - uv's managed Pythons (`$UV_PYTHON_INSTALL_DIR`, else `~/.local/share/uv/python`);
//! - the virtualenv homes: `~/.venvs`, `~/.virtualenvs`, `$WORKON_HOME`, pipx's
//!   `venvs` (`$PIPX_HOME`, `~/.local/pipx`, `~/.local/share/pipx`), Poetry's and
//!   Hatch's caches (macOS and Linux places);
//! - a `.venv` or `venv` in the project folder and in the home folder;
//! - Homebrew and the system: `/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin`,
//!   the Command Line Tools' Python, python.org's framework builds;
//! - the interpreter of a `hylo` or `tb` command on PATH, and the chosen one.
//!
//! Each folder is listed, never descended into beyond the depth named, and at
//! most `MAX_ENTRIES` of its entries are read. Nothing is run but the
//! interpreters found, each once, by `native::probe` (fixed arguments, `-E`, an
//! empty folder, 8 s, 4 KB): at most `WORKERS` at a time, at most `MAX_PROBED`
//! of them, and no longer than `TOTAL` in all; what has not answered by then is
//! counted, not waited for.
//!
//! One interpreter is listed once: a virtual environment (a folder with
//! `pyvenv.cfg`) is one entry whatever its `bin/` holds, since its `python` is
//! a link to its base and it is the environment that is meant (two venvs on one
//! base stay two); any other interpreter is one entry per file it resolves to
//! (`python3` and `python3.12` beside each other are one). What is shown and
//! stored is the path as found, not the file it resolves to.

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::Serialize;

use crate::native;

pub const MAX_PROBED: usize = 64;
pub const WORKERS: usize = 8;
pub const TOTAL: Duration = Duration::from_secs(15);
const MAX_ENTRIES: usize = 400;

/// Where to look: the environment's say, gathered once, so a test can give its own.
#[derive(Debug, Clone, Default)]
pub struct Places {
    pub home: Option<PathBuf>,
    pub path: String,
    /// PYENV_ROOT, WORKON_HOME, PIPX_HOME, UV_PYTHON_INSTALL_DIR, MAMBA_ROOT_PREFIX, when set.
    pub vars: HashMap<String, String>,
    pub project: Option<PathBuf>,
    pub chosen: Option<PathBuf>,
    /// Homebrew's and the system's folders, and conda roots outside the home folder.
    pub system: Vec<PathBuf>,
    pub conda_roots: Vec<PathBuf>,
    pub frameworks: Vec<PathBuf>,
}

impl Places {
    pub fn from_env(project: Option<PathBuf>, chosen: Option<PathBuf>) -> Places {
        let mut vars = HashMap::new();
        for key in ["PYENV_ROOT", "WORKON_HOME", "PIPX_HOME", "UV_PYTHON_INSTALL_DIR", "MAMBA_ROOT_PREFIX"] {
            if let Some(v) = std::env::var(key).ok().filter(|v| !v.is_empty() && Path::new(v).is_absolute()) {
                vars.insert(key.to_string(), v);
            }
        }
        let opt = |s: &str| PathBuf::from(s);
        Places {
            home: std::env::var_os("HOME").map(PathBuf::from).filter(|h| h.is_absolute()),
            path: crate::search_path(),
            vars,
            project,
            chosen,
            system: ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/Library/Developer/CommandLineTools/usr/bin"].map(opt).to_vec(),
            conda_roots: [
                "/opt/miniconda3", "/opt/anaconda3", "/opt/miniforge3", "/opt/mambaforge", "/opt/conda",
                "/opt/homebrew/Caskroom/miniconda/base", "/opt/homebrew/Caskroom/miniforge/base", "/opt/homebrew/Caskroom/anaconda/base",
                "/usr/local/Caskroom/miniconda/base", "/usr/local/Caskroom/miniforge/base", "/usr/local/Caskroom/anaconda/base",
            ]
            .map(opt)
            .to_vec(),
            frameworks: vec![opt("/Library/Frameworks/Python.framework/Versions")],
        }
    }
}

/// An interpreter found, before it is asked anything.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Candidate {
    pub path: PathBuf,
    pub kind: &'static str,
    pub name: Option<String>,
}

/// One entry of the list, as the page shows it.
#[derive(Serialize, Debug, Clone, PartialEq, Eq)]
pub struct Found {
    pub path: String,
    pub shown: String,
    pub kind: &'static str,
    pub name: Option<String>,
    pub python: String,
    /// 0 ready to run the hub; 1 a supported Python lacking packages (one command away); 2 the rest.
    pub group: u8,
    pub text: String,
}

#[derive(Serialize, Debug, Clone, Default, PartialEq, Eq)]
pub struct Scan {
    pub found: Vec<Found>,
    /// Interpreters that did not answer as a Python does, or not in time.
    pub unanswered: usize,
    /// Interpreters not asked, past `MAX_PROBED`.
    pub skipped: usize,
    pub took_ms: u64,
    #[serde(skip)]
    pub looked: Vec<PathBuf>,
}

/// The entries of `dir` (at most `MAX_ENTRIES`), sorted, or none.
fn entries(dir: &Path, looked: &mut Vec<PathBuf>) -> Vec<PathBuf> {
    let Ok(read) = std::fs::read_dir(dir) else { return Vec::new() };
    looked.push(dir.to_path_buf());
    let mut out: Vec<PathBuf> = read.flatten().take(MAX_ENTRIES).map(|e| e.path()).collect();
    out.sort();
    out
}

fn python_name(name: &str) -> bool {
    name == "python" || name == "python3" || name.strip_prefix("python3.").is_some_and(|n| !n.is_empty() && n.len() <= 3 && n.chars().all(|c| c.is_ascii_digit()))
}

/// The interpreter of an environment folder: `bin/python3`, else `bin/python`.
fn in_env(root: &Path) -> Option<PathBuf> {
    ["bin/python3", "bin/python"].iter().map(|p| root.join(p)).find(|p| native::interpreter(&p.to_string_lossy()).is_ok())
}

/// The interpreter a script starts with (`#!/path/python`), if it is one.
fn shebang(script: &Path) -> Option<PathBuf> {
    let meta = std::fs::metadata(script).ok()?;
    if !meta.is_file() || meta.len() > 1_000_000 {
        return None;
    }
    let mut head = [0u8; 512];
    use std::io::Read;
    let n = std::fs::File::open(script).ok()?.read(&mut head).ok()?;
    let line = String::from_utf8_lossy(&head[..n]).lines().next()?.strip_prefix("#!")?.trim().to_string();
    let path = PathBuf::from(line.split_whitespace().next()?);
    native::interpreter(&path.to_string_lossy()).ok()
}

/// Every candidate, in the order they are looked for (the likeliest first, so a
/// cap leaves out the least likely), before duplicates are taken out.
pub fn candidates(places: &Places, looked: &mut Vec<PathBuf>) -> Vec<Candidate> {
    let mut out: Vec<Candidate> = Vec::new();
    let add = |path: PathBuf, kind: &'static str, name: Option<String>, out: &mut Vec<Candidate>| {
        if native::interpreter(&path.to_string_lossy()).is_ok() {
            out.push(Candidate { path, kind, name });
        }
    };
    let home = places.home.clone();
    let under = |rel: &str| home.as_ref().map(|h| h.join(rel));
    let var = |k: &str| places.vars.get(k).map(PathBuf::from);
    let env_name = |root: &Path| root.file_name().map(|n| n.to_string_lossy().into_owned());

    if let Some(chosen) = &places.chosen {
        add(chosen.clone(), "chosen", None, &mut out);
    }
    // The interpreter of hylo and tb on PATH.
    let path_dirs: Vec<PathBuf> = places.path.split(':').filter(|d| !d.is_empty() && Path::new(d).is_absolute()).map(PathBuf::from).collect();
    for tool in ["hylo", "tb"] {
        if let Some(script) = path_dirs.iter().map(|d| d.join(tool)).find(|p| p.is_file()) {
            looked.push(script.clone());
            if let Some(py) = shebang(&script) {
                add(py, "", None, &mut out);
            }
        }
    }
    // The project's own environment, and one in the home folder.
    for root in [places.project.clone(), home.clone()].into_iter().flatten() {
        for name in [".venv", "venv"] {
            if let Some(py) = in_env(&root.join(name)) {
                looked.push(root.join(name));
                add(py, "", None, &mut out);
            }
        }
    }
    // conda: its own record, then the usual roots.
    if let Some(list) = under(".conda/environments.txt") {
        looked.push(list.clone());
        if let Ok(text) = std::fs::read_to_string(&list) {
            for line in text.lines().take(MAX_ENTRIES) {
                let root = PathBuf::from(line.trim());
                if root.is_absolute() {
                    if let Some(py) = in_env(&root) {
                        add(py, "conda", None, &mut out);
                    }
                }
            }
        }
    }
    let mut roots: Vec<PathBuf> = ["miniconda3", "anaconda3", "miniforge3", "mambaforge", "micromamba", "opt/miniconda3", "opt/anaconda3"]
        .iter()
        .filter_map(|r| under(r))
        .collect();
    roots.extend(places.conda_roots.iter().cloned());
    for root in roots {
        if let Some(py) = in_env(&root) {
            add(py, "conda", None, &mut out);
        }
        for env in entries(&root.join("envs"), looked) {
            if let Some(py) = in_env(&env) {
                add(py, "conda", None, &mut out);
            }
        }
    }
    if let Some(mamba) = var("MAMBA_ROOT_PREFIX") {
        for env in entries(&mamba.join("envs"), looked) {
            if let Some(py) = in_env(&env) {
                add(py, "conda", None, &mut out);
            }
        }
    }
    // pyenv, with pyenv-virtualenv's environments under each version.
    if let Some(pyenv) = var("PYENV_ROOT").or_else(|| under(".pyenv")) {
        for version in entries(&pyenv.join("versions"), looked) {
            if let Some(py) = in_env(&version) {
                add(py, "pyenv", env_name(&version), &mut out);
            }
            for env in entries(&version.join("envs"), looked) {
                if let Some(py) = in_env(&env) {
                    add(py, "pyenv", env_name(&env), &mut out);
                }
            }
        }
    }
    // uv's managed Pythons.
    if let Some(uv) = var("UV_PYTHON_INSTALL_DIR").or_else(|| under(".local/share/uv/python")) {
        for install in entries(&uv, looked) {
            if let Some(py) = in_env(&install) {
                add(py, "uv", env_name(&install), &mut out);
            }
        }
    }
    // Virtualenv homes.
    let mut homes: Vec<(PathBuf, &'static str)> = Vec::new();
    for (rel, kind) in [
        (".venvs", ""), (".virtualenvs", ""), (".local/pipx/venvs", "pipx"), (".local/share/pipx/venvs", "pipx"),
        ("Library/Caches/pypoetry/virtualenvs", "Poetry"), (".cache/pypoetry/virtualenvs", "Poetry"),
    ] {
        if let Some(dir) = under(rel) {
            homes.push((dir, kind));
        }
    }
    if let Some(w) = var("WORKON_HOME") {
        homes.push((w, ""));
    }
    if let Some(p) = var("PIPX_HOME") {
        homes.push((p.join("venvs"), "pipx"));
    }
    for (dir, kind) in homes {
        for env in entries(&dir, looked) {
            if let Some(py) = in_env(&env) {
                add(py, kind, None, &mut out);
            }
        }
    }
    // Hatch: env/virtual/<project>/<id>/<environment>.
    for rel in ["Library/Application Support/hatch/env/virtual", ".local/share/hatch/env/virtual"] {
        let Some(base) = under(rel) else { continue };
        for project in entries(&base, looked) {
            for id in entries(&project, looked) {
                for env in entries(&id, looked) {
                    if let Some(py) = in_env(&env) {
                        let name = format!("{}/{}", env_name(&project).unwrap_or_default(), env_name(&env).unwrap_or_default());
                        add(py, "Hatch", Some(name), &mut out);
                    }
                }
            }
        }
    }
    // PATH, then Homebrew's and the system's folders, then python.org's builds.
    let system_kind = |dir: &Path| -> &'static str {
        let d = dir.to_string_lossy();
        if d.ends_with("homebrew/bin") {
            "Homebrew"
        } else if d.ends_with("CommandLineTools/usr/bin") {
            "Xcode tools"
        } else if d.ends_with("/usr/bin") || d == "/usr/bin" || d == "/bin" {
            "system"
        } else {
            ""
        }
    };
    let mut dirs: Vec<(PathBuf, &'static str)> = path_dirs.iter().map(|d| (d.clone(), "")).collect();
    dirs.extend(places.system.iter().map(|d| (d.clone(), system_kind(d))));
    let mut seen_dirs = HashSet::new();
    for (dir, kind) in dirs {
        if !seen_dirs.insert(dir.clone()) {
            continue;
        }
        for file in entries(&dir, looked) {
            if file.file_name().and_then(|n| n.to_str()).is_some_and(python_name) {
                add(file, kind, None, &mut out);
            }
        }
    }
    for versions in &places.frameworks {
        for version in entries(versions, looked) {
            if let Some(py) = in_env(&version) {
                add(py, "python.org", env_name(&version), &mut out);
            }
        }
    }
    out
}

/// The environment folder an interpreter belongs to (the folder holding its `bin/`).
fn root_of(path: &Path) -> Option<&Path> {
    let bin = path.parent()?;
    (bin.file_name()? == "bin").then(|| bin.parent()).flatten()
}

/// What kind of Python this is, and its name, from where it was found.
pub fn describe(c: &Candidate, places: &Places) -> (&'static str, Option<String>) {
    let p = c.path.to_string_lossy();
    let root = root_of(&c.path);
    let folder = |r: &Path| r.file_name().map(|n| n.to_string_lossy().into_owned());
    if c.kind == "chosen" {
        // Described by where it is, like any other.
        let again = Candidate { kind: "", ..c.clone() };
        return describe(&again, places);
    }
    if let Some(root) = root {
        if root.join("pyvenv.cfg").is_file() {
            let name = match folder(root).as_deref() {
                Some(".venv") | Some("venv") => root.parent().and_then(folder).map(|p| format!("{p}/{}", folder(root).unwrap_or_default())),
                other => other.map(str::to_string),
            };
            let kind = if c.kind.is_empty() { "venv" } else { c.kind };
            return (kind, c.name.clone().or(name));
        }
        if root.join("conda-meta").is_dir() {
            let base = root.join("envs").is_dir() || root.join("condabin").is_dir();
            return ("conda", Some(if base { "base".to_string() } else { folder(root).unwrap_or_default() }));
        }
    }
    if !c.kind.is_empty() {
        return (c.kind, c.name.clone());
    }
    let resolved = std::fs::canonicalize(&c.path).map(|r| r.to_string_lossy().into_owned()).unwrap_or_default();
    if p.starts_with("/opt/homebrew/") || resolved.contains("/Cellar/") || resolved.starts_with("/opt/homebrew/") {
        return ("Homebrew", None);
    }
    if p.starts_with("/Library/Developer/CommandLineTools/") || resolved.starts_with("/Library/Developer/CommandLineTools/") || resolved.contains("/Xcode.app/") {
        return ("Xcode tools", None);
    }
    if resolved.starts_with("/Library/Frameworks/Python.framework/") {
        return ("python.org", None);
    }
    if p.starts_with("/usr/bin/") || p.starts_with("/bin/") {
        return ("system", None);
    }
    let _ = places;
    ("PATH", None)
}

/// The key one interpreter is known by: a virtual environment's folder, else the file it resolves to.
pub fn identity(path: &Path) -> Option<PathBuf> {
    if let Some(root) = root_of(path).filter(|r| r.join("pyvenv.cfg").is_file()) {
        return std::fs::canonicalize(root).ok().map(|r| r.join("<venv>"));
    }
    std::fs::canonicalize(path).ok()
}

/// The candidates, each interpreter once (the first found stands), the chosen one first.
pub fn distinct(found: Vec<Candidate>) -> Vec<Candidate> {
    let mut seen = HashSet::new();
    found.into_iter().filter(|c| identity(&c.path).is_some_and(|id| seen.insert(id))).collect()
}

fn group(ok: bool, probe: &native::Probe) -> u8 {
    if ok {
        0
    } else if native::supported(&probe.python) == std::cmp::Ordering::Equal {
        1
    } else {
        2
    }
}

/// Find, ask, sort. `probe` is `native::probe`; a test may give its own.
pub fn scan(places: &Places, probe: impl Fn(&Path) -> Option<native::Probe> + Send + Sync + 'static) -> Scan {
    let start = Instant::now();
    let mut looked = Vec::new();
    let all = distinct(candidates(places, &mut looked));
    let skipped = all.len().saturating_sub(MAX_PROBED);
    let asked: Vec<Candidate> = all.into_iter().take(MAX_PROBED).collect();
    let queue = Arc::new(Mutex::new(asked.iter().cloned().enumerate().collect::<Vec<_>>()));
    let probe = Arc::new(probe);
    let (tx, rx) = mpsc::channel::<(usize, Option<native::Probe>)>();
    for _ in 0..WORKERS.min(asked.len()) {
        let (queue, probe, tx) = (queue.clone(), probe.clone(), tx.clone());
        std::thread::spawn(move || loop {
            let next = queue.lock().unwrap().pop();
            let Some((i, c)) = next else { break };
            if tx.send((i, probe(&c.path))).is_err() {
                break;
            }
        });
    }
    drop(tx);
    let mut answers: HashMap<usize, native::Probe> = HashMap::new();
    let mut heard = 0;
    while heard < asked.len() {
        let left = TOTAL.saturating_sub(start.elapsed());
        match rx.recv_timeout(left) {
            Ok((i, answer)) => {
                heard += 1;
                if let Some(a) = answer {
                    answers.insert(i, a);
                }
            }
            Err(_) => break,                     // the time is up, or every worker is done
        }
    }
    // What is still queued is not asked: the workers stop at the next item.
    queue.lock().unwrap().clear();
    let unanswered = asked.len() - answers.len();
    let home = places.home.as_ref().map(|h| h.to_string_lossy().into_owned());
    let mut found: Vec<Found> = asked
        .iter()
        .enumerate()
        .filter_map(|(i, c)| {
            let p = answers.get(&i)?;
            let path = c.path.to_string_lossy().into_owned();
            let (ok, text, _) = native::judge(&path, Some(p));
            let (kind, name) = describe(c, places);
            Some(Found { shown: native::shorten(&path, home.as_deref()), path, kind, name, python: p.python.clone(), group: group(ok, p), text })
        })
        .collect();
    let version = |f: &Found| native::numbers(&f.python).unwrap_or((0, 0, 0));
    found.sort_by(|a, b| a.group.cmp(&b.group).then(version(b).cmp(&version(a))).then(a.kind.cmp(b.kind)).then(a.shown.cmp(&b.shown)));
    Scan { found, unanswered, skipped, took_ms: start.elapsed().as_millis() as u64, looked }
}

/// What this machine's scan finds, printed, for a look without the app (it only reads, and runs
/// only the interpreters it finds):
///   cargo test --manifest-path app/src-tauri/Cargo.toml real_scan -- --ignored --nocapture
#[test]
#[ignore]
fn real_scan() {
    let project = std::env::var_os("PHENOMATON_PROJECT").map(PathBuf::from);
    let places = Places::from_env(project, None);
    let found = scan(&places, |p| native::probe(p));
    println!("{}", serde_json::to_string_pretty(&found).unwrap());
    println!("looked in {} places:", found.looked.len());
    for dir in &found.looked {
        println!("  {}", dir.display());
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;

    struct Fake {
        root: PathBuf,
    }

    impl Fake {
        fn new() -> Fake {
            static N: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
            let root = std::env::temp_dir().join(format!("phenomaton-scan-{}-{}", std::process::id(), N.fetch_add(1, std::sync::atomic::Ordering::SeqCst)));
            let _ = std::fs::remove_dir_all(&root);
            std::fs::create_dir_all(&root).unwrap();
            Fake { root: std::fs::canonicalize(&root).unwrap() }
        }
        fn p(&self, rel: &str) -> PathBuf {
            self.root.join(rel)
        }
        /// A stand-in interpreter that answers as `python` with `hylo` (or "-").
        fn python(&self, rel: &str, python: &str, hylo: &str) -> PathBuf {
            let p = self.p(rel);
            std::fs::create_dir_all(p.parent().unwrap()).unwrap();
            std::fs::write(&p, format!("#!/bin/sh\necho 'PROBE python {python}'; echo 'PROBE hylo {hylo}'; echo 'PROBE toolbase {tb}'; echo 'PROBE tooltrace -'; echo 'PROBE yaml 6'\n", tb = if hylo == "-" { "-" } else { "0.18.0" })).unwrap();
            std::fs::set_permissions(&p, std::fs::Permissions::from_mode(0o755)).unwrap();
            p
        }
        fn venv(&self, rel: &str, base: &Path) -> PathBuf {
            let root = self.p(rel);
            std::fs::create_dir_all(root.join("bin")).unwrap();
            std::fs::write(root.join("pyvenv.cfg"), "home = /somewhere\n").unwrap();
            let py = root.join("bin/python3");
            std::os::unix::fs::symlink(base, &py).unwrap();
            std::os::unix::fs::symlink("python3", root.join("bin/python")).unwrap();
            py
        }
        fn places(&self) -> Places {
            Places {
                home: Some(self.p("home")),
                path: format!("{}:{}", self.p("bin1").display(), self.p("bin2").display()),
                vars: HashMap::from([("WORKON_HOME".to_string(), self.p("workon").to_string_lossy().into_owned())]),
                project: Some(self.p("home/work/project")),
                chosen: None,
                system: vec![self.p("usr/bin"), self.p("opt/homebrew/bin")],
                conda_roots: vec![self.p("opt/miniconda3")],
                frameworks: vec![self.p("Library/Frameworks/Python.framework/Versions")],
            }
        }
    }

    impl Drop for Fake {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.root);
        }
    }

    fn version() -> String {
        native::HYLO_REF.trim_start_matches('v').to_string()
    }

    /// Every kind of place, with the awkward cases.
    fn machine(f: &Fake) {
        let v = version();
        let base = f.python("home/.pyenv/versions/3.12.4/bin/python3", "3.12.4", "-");
        f.venv("home/.venvs/alpha", &base);                                 // two venvs on one base
        f.venv("home/.venvs/beta", &base);
        f.python("home/miniconda3/bin/python3", "3.12.2", "-");             // conda base
        std::fs::create_dir_all(f.p("home/miniconda3/conda-meta")).unwrap();
        std::fs::create_dir_all(f.p("home/miniconda3/envs")).unwrap();
        f.python("home/miniconda3/envs/physics/bin/python3", "3.13.1", &v); // ready
        std::fs::create_dir_all(f.p("home/miniconda3/envs/physics/conda-meta")).unwrap();
        f.python("elsewhere/envs/listed/bin/python3", "3.12.9", "-");       // known only from environments.txt
        std::fs::create_dir_all(f.p("elsewhere/envs/listed/conda-meta")).unwrap();
        std::fs::create_dir_all(f.p("home/.conda")).unwrap();
        std::fs::write(f.p("home/.conda/environments.txt"), format!("{}\n{}\n{}\nrelative/path\n",
            f.p("home/miniconda3/envs/physics").display(), f.p("elsewhere/envs/listed").display(), f.p("gone/envs/old").display())).unwrap();
        let project_base = f.python("usr/bin/python3", "3.9.6", "-");      // the system's, too old
        f.venv("home/work/project/.venv", &project_base);
        f.python("opt/homebrew/bin/python3.13", "3.13.0", "-");
        std::os::unix::fs::symlink("python3.13", f.p("opt/homebrew/bin/python3")).unwrap();   // one file, two names
        f.python("home/.local/share/uv/python/cpython-3.13.0-macos-aarch64-none/bin/python3", "3.13.0", "-");
        f.python("Library/Frameworks/Python.framework/Versions/3.12/bin/python3", "3.12.7", "-");
        // a hylo on PATH whose interpreter is a ready env in WORKON_HOME
        let workon = f.venv("workon/lab", &f.python("bases/lab/python3", "3.12.5", &v));
        std::fs::create_dir_all(f.p("bin1")).unwrap();
        std::fs::write(f.p("bin1/hylo"), format!("#!{}\nimport hylo\n", workon.display())).unwrap();
        // a loop, a file that is not executable, a hang
        std::fs::create_dir_all(f.p("bin2")).unwrap();
        std::os::unix::fs::symlink(f.p("bin2/python3.11"), f.p("bin2/python3.10")).unwrap();
        std::os::unix::fs::symlink(f.p("bin2/python3.10"), f.p("bin2/python3.11")).unwrap();
        std::fs::write(f.p("bin2/python3"), "#!/bin/sh\necho 'PROBE python 3.12.0'\n").unwrap();     // mode 644
        let hang = f.p("bin2/python");
        std::fs::write(&hang, "#!/bin/sh\nsleep 60\n").unwrap();
        std::fs::set_permissions(&hang, std::fs::Permissions::from_mode(0o755)).unwrap();
        // something a scan must never look into
        f.python("home/Documents/secret/bin/python3", "3.12.0", &v);
    }

    #[test]
    fn every_kind_of_place_once_in_order() {
        let f = Fake::new();
        machine(&f);
        let places = f.places();
        let scan = scan(&places, |p| native::probe(p));
        let rows: Vec<(u8, &str, Option<&str>, &str)> = scan.found.iter().map(|x| (x.group, x.kind, x.name.as_deref(), x.python.as_str())).collect();
        assert_eq!(
            rows,
            vec![
                (0, "conda", Some("physics"), "3.13.1"),
                (0, "venv", Some("lab"), "3.12.5"),
                (1, "Homebrew", None, "3.13.0"),
                (1, "uv", Some("cpython-3.13.0-macos-aarch64-none"), "3.13.0"),
                (1, "conda", Some("listed"), "3.12.9"),
                (1, "python.org", Some("3.12"), "3.12.7"),
                (1, "pyenv", Some("3.12.4"), "3.12.4"),
                (1, "venv", Some("alpha"), "3.12.4"),
                (1, "venv", Some("beta"), "3.12.4"),
                (1, "conda", Some("base"), "3.12.2"),
                (2, "system", None, "3.9.6"),
                (2, "venv", Some("project/.venv"), "3.9.6"),
            ],
            "{:#?}",
            scan.found
        );
        // the hang is counted, not waited for past its own limit; nothing was skipped
        assert_eq!((scan.unanswered, scan.skipped), (1, 0));
        assert!(scan.took_ms < (native::TIMEOUT.as_millis() as u64) + 3000, "{}", scan.took_ms);
        // shown with the home folder as ~, stored as found (the venv's own path, not its base)
        let alpha = scan.found.iter().find(|x| x.name.as_deref() == Some("alpha")).unwrap();
        assert_eq!(alpha.path, f.p("home/.venvs/alpha/bin/python3").to_string_lossy());
        assert_eq!(alpha.shown, "~/.venvs/alpha/bin/python3");
        assert_eq!(alpha.text, "Python 3.12.4; no hylo or toolbase");
        // nothing outside the places named was read
        for dir in &scan.looked {
            assert!(dir.starts_with(&f.root), "{}", dir.display());
            assert!(!dir.starts_with(f.p("home/Documents")) && !dir.starts_with(f.p("gone")), "{}", dir.display());
        }
        assert!(scan.found.iter().all(|x| !x.path.contains("Documents")));
    }

    #[test]
    fn the_chosen_one_comes_first_among_its_equals_and_is_listed_once() {
        let f = Fake::new();
        machine(&f);
        let mut places = f.places();
        places.chosen = Some(f.p("home/.venvs/beta/bin/python"));        // the venv's other name
        let all = distinct(candidates(&places, &mut Vec::new()));
        assert_eq!(all[0].path, f.p("home/.venvs/beta/bin/python"));
        assert_eq!(all.iter().filter(|c| c.path.starts_with(f.p("home/.venvs/beta"))).count(), 1);
    }

    #[test]
    fn a_great_many_environments_are_capped() {
        let f = Fake::new();
        let base = f.python("bases/py/python3", "3.12.0", "-");
        for i in 0..(MAX_PROBED + 30) {
            f.venv(&format!("home/.virtualenvs/env{i:03}"), &base);
        }
        let mut places = f.places();
        places.vars.clear();
        let calls = Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let counted = calls.clone();
        let scan = scan(&places, move |p| {
            counted.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            native::probe(p)
        });
        assert_eq!(scan.found.len(), MAX_PROBED);
        assert_eq!(scan.skipped, 30);
        assert_eq!(calls.load(std::sync::atomic::Ordering::SeqCst), MAX_PROBED);
    }

    #[test]
    fn the_total_time_is_kept_to() {
        let f = Fake::new();
        for i in 0..(WORKERS * 3) {
            f.python(&format!("home/.venvs/e{i:02}/bin/python3"), "3.12.0", "-");
            std::fs::write(f.p(&format!("home/.venvs/e{i:02}/pyvenv.cfg")), "").unwrap();
        }
        let places = f.places();
        // every probe takes a third of the total: not all can be heard in time
        let slow = TOTAL / 3;
        let start = Instant::now();
        let scan = scan(&places, move |_| {
            std::thread::sleep(slow);
            Some(native::Probe { python: "3.12.0".into(), ..Default::default() })
        });
        assert!(start.elapsed() < TOTAL + Duration::from_secs(1), "{:?}", start.elapsed());
        assert!(scan.unanswered > 0 && !scan.found.is_empty());
    }
}
