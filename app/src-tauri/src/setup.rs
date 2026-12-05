//! First run: what is decided before anything is run.
//!
//! Everything here is a function of its arguments: the image reference and
//! its check, the size of a new Podman machine, what a machine listing means,
//! the commands that follow from it, how far a pull has come from the lines
//! the runtime printed, what a registry's manifest says, and which toolkit
//! versions an image holds and a project may be started on. `lib.rs` runs
//! the commands; the unit tests below hold these decisions in place.

use std::collections::{HashMap, HashSet};

use serde::Serialize;

/// The phenomaton version this app was built with (`toolkit.yaml`, read by `build.rs`).
#[cfg(test)]
pub const VERSION: &str = env!("PHENOMATON_VERSION");
/// The image a new user downloads. `PHENOMATON_IMAGE` names another.
pub const DEFAULT_IMAGE: &str = concat!("ghcr.io/tonymenzo/phenomaton:", env!("PHENOMATON_VERSION"));
/// An image built on this machine, which needs no download.
pub const LOCAL_IMAGE: &str = concat!("phenomaton:", env!("PHENOMATON_VERSION"));
/// What the page says when the registry does not give the default image's size.
pub const DEFAULT_SIZE: &str = "about 11 GB";

/// Blobs containers/image copies at once; with no terminal Podman prints a
/// blob when it starts, so this many of the started ones may be unfinished.
const PODMAN_PARALLEL: u32 = 6;

// ---------------------------------------------------------------- reference

/// An image reference taken apart: `[host[:port]/]path[:tag][@sha256:hex]`.
#[derive(Debug, PartialEq, Eq, Clone)]
pub struct Reference {
    pub host: Option<String>,
    pub path: String,
    pub tag: Option<String>,
    pub digest: Option<String>,
}

fn alnum_ends(s: &str) -> bool {
    let b = s.as_bytes();
    !b.is_empty() && b[0].is_ascii_alphanumeric() && b[b.len() - 1].is_ascii_alphanumeric()
}

/// The strict pattern every reference must match before a runtime sees it.
/// It begins with a letter or digit, so it can never be read as an option,
/// and holds nothing a shell or a URL would treat specially.
pub fn parse_reference(raw: &str) -> Result<Reference, String> {
    let bad = |why: &str| Err(format!("not an image reference ({why})"));
    if raw.is_empty() || raw.len() > 255 {
        return bad("empty or too long");
    }
    if !raw.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-/:@".contains(&b)) {
        return bad("unexpected character");
    }
    let (rest, digest) = match raw.split_once('@') {
        None => (raw, None),
        Some((rest, d)) => {
            let hex = d.strip_prefix("sha256:").unwrap_or("");
            if hex.len() != 64 || !hex.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
                return bad("digest");
            }
            (rest, Some(d.to_string()))
        }
    };
    let last_slash = rest.rfind('/').map(|i| i + 1).unwrap_or(0);
    let (name, tag) = match rest[last_slash..].rfind(':') {
        None => (rest, None),
        Some(i) => {
            let tag = &rest[last_slash + i + 1..];
            let first_ok = tag.bytes().next().is_some_and(|b| b.is_ascii_alphanumeric() || b == b'_');
            if !first_ok || tag.len() > 128 || tag.contains(['/', ':', '@']) {
                return bad("tag");
            }
            (&rest[..last_slash + i], Some(tag.to_string()))
        }
    };
    let mut parts: Vec<&str> = name.split('/').collect();
    let mut host = None;
    if parts.len() > 1 && (parts[0].contains(['.', ':']) || parts[0] == "localhost") {
        let h = parts.remove(0);
        let (hostname, port) = h.split_once(':').map(|(a, b)| (a, Some(b))).unwrap_or((h, None));
        let port_ok = port.is_none_or(|p| !p.is_empty() && p.len() <= 5 && p.bytes().all(|b| b.is_ascii_digit()));
        if !alnum_ends(hostname) || hostname.contains(['_', ':']) || hostname.contains("..") || !port_ok {
            return bad("registry");
        }
        host = Some(h.to_string());
    }
    for part in &parts {
        let lower = part.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"._-".contains(&b));
        if !lower || !alnum_ends(part) || part.contains("..") {
            return bad("name");
        }
    }
    Ok(Reference { host, path: parts.join("/"), tag, digest })
}

// ------------------------------------------------------------------ machine

/// The size of a machine this app creates.
#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub struct MachinePlan {
    pub cpus: u32,
    pub memory_mib: u64,
    pub disk_gib: u32,
}

/// Six cores or as many as there are; 12 GiB of memory or half of what the
/// machine has, never under 4 GiB; an 80 GiB disk (it grows as it fills).
pub fn machine_plan(cores: usize, memory_bytes: Option<u64>) -> MachinePlan {
    let half_mib = memory_bytes.map(|b| b / 2 / (1024 * 1024)).unwrap_or(0);
    MachinePlan { cpus: cores.clamp(1, 6) as u32, memory_mib: half_mib.clamp(4096, 12288), disk_gib: 80 }
}

impl MachinePlan {
    pub fn words(&self) -> String {
        let gib = self.memory_mib as f64 / 1024.0;
        let memory = if gib.fract() == 0.0 { format!("{gib:.0}") } else { format!("{gib:.1}") };
        format!("{} CPUs, {memory} GiB memory, {} GiB disk", self.cpus, self.disk_gib)
    }
}

/// What `podman machine list --format json` says.
#[derive(Debug, PartialEq, Eq, Clone)]
pub enum Machine {
    Absent,
    Stopped(String),
    Starting(String),
    Running(String),
    /// The listing could not be read.
    Unknown,
}

/// The default machine if one is marked, else a running one, else the first.
pub fn machine_state(listing: &str) -> Machine {
    let Ok(serde_json::Value::Array(list)) = serde_json::from_str::<serde_json::Value>(listing.trim()) else {
        return if listing.trim().is_empty() || listing.trim() == "null" { Machine::Absent } else { Machine::Unknown };
    };
    let flag = |m: &serde_json::Value, key: &str| m.get(key).and_then(|v| v.as_bool()).unwrap_or(false);
    let pick = list
        .iter()
        .find(|m| flag(m, "Default"))
        .or_else(|| list.iter().find(|m| flag(m, "Running")))
        .or_else(|| list.first());
    let Some(m) = pick else { return Machine::Absent };
    let Some(name) = m.get("Name").and_then(|n| n.as_str()).filter(|n| machine_name_ok(n)) else {
        return Machine::Unknown;
    };
    let name = name.to_string();
    if flag(m, "Running") {
        Machine::Running(name)
    } else if flag(m, "Starting") {
        Machine::Starting(name)
    } else {
        Machine::Stopped(name)
    }
}

/// A machine's name goes on a command line: letters, digits, `.`, `_`, `-`, not starting with `-`.
fn machine_name_ok(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 64
        && name.bytes().next().is_some_and(|b| b.is_ascii_alphanumeric())
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}

/// The `podman` argument vectors that bring a machine up. A machine that
/// exists is only ever started: its configuration is never touched.
pub fn machine_commands(state: &Machine, plan: MachinePlan) -> Vec<Vec<String>> {
    let s = |words: &[&str]| words.iter().map(|w| w.to_string()).collect::<Vec<_>>();
    match state {
        Machine::Absent => vec![
            s(&[
                "machine", "init",
                "--cpus", &plan.cpus.to_string(),
                "--memory", &plan.memory_mib.to_string(),
                "--disk-size", &plan.disk_gib.to_string(),
            ]),
            s(&["machine", "start"]),
        ],
        Machine::Stopped(name) => vec![s(&["machine", "start", name])],
        Machine::Starting(_) | Machine::Running(_) | Machine::Unknown => Vec::new(),
    }
}

// ----------------------------------------------------------------- progress

/// How far a pull has come, from the lines the runtime printed.
#[derive(Debug, Default, Clone, Serialize)]
pub struct Progress {
    /// Layers known to be finished. With Podman this is a lower bound.
    pub done: u32,
    /// Layers in the image, from the registry's manifest or the lines seen so far; 0 when unknown.
    pub total: u32,
    /// The download's size from the registry's manifest; 0 when unknown.
    pub bytes_total: u64,
    #[serde(skip)]
    seen: HashSet<String>,
    #[serde(skip)]
    finished: HashSet<String>,
}

impl Progress {
    pub fn expecting(layers: u32, bytes: u64) -> Self {
        Progress { total: layers, bytes_total: bytes, ..Default::default() }
    }
}

fn layer_id(word: &str) -> Option<&str> {
    let id = word.strip_prefix("sha256:").unwrap_or(word);
    (id.len() >= 12 && id.bytes().all(|b| b.is_ascii_hexdigit())).then_some(id)
}

/// Read one line of `podman pull` or `docker pull` output into the count.
pub fn parse_progress(runtime: &str, line: &str, p: &mut Progress) {
    let line = line.trim();
    if runtime == "docker" {
        // `0123456789ab: Pull complete`, one line per layer and state.
        if let Some((id, state)) = line.split_once(": ") {
            if let Some(id) = layer_id(id).filter(|id| id.len() == 12) {
                p.seen.insert(id.to_string());
                if state.starts_with("Pull complete") || state.starts_with("Already exists") {
                    p.finished.insert(id.to_string());
                }
            }
        }
        p.total = p.total.max(p.seen.len() as u32);
        p.done = p.finished.len() as u32;
        if line.starts_with("Status: Downloaded") || line.starts_with("Status: Image is up to date") {
            p.done = p.total;
        }
        return;
    }
    // Podman: `Copying blob sha256:<hex>` when a layer starts (no terminal), or
    // `Copying blob <id> done` / `skipped: already exists` (a terminal).
    if let Some(rest) = line.strip_prefix("Copying blob ") {
        let mut words = rest.split_whitespace();
        if let Some(id) = words.next().and_then(layer_id) {
            p.seen.insert(id.to_string());
            if words.any(|w| w == "done" || w == "skipped:") {
                p.finished.insert(id.to_string());
            }
        }
        let started = p.seen.len() as u32;
        p.total = p.total.max(started);
        p.done = (p.finished.len() as u32).max(started.saturating_sub(PODMAN_PARALLEL)).min(p.total);
    } else if line.starts_with("Copying config ") || line.starts_with("Writing manifest ") {
        // The configuration is copied after every layer.
        p.total = p.total.max(p.seen.len() as u32);
        p.done = p.total;
    }
}

/// A size as the page shows it.
pub fn size_words(bytes: u64) -> String {
    let b = bytes as f64;
    if b >= 1e9 {
        format!("{:.1} GB", b / 1e9)
    } else if b >= 1e6 {
        format!("{:.0} MB", b / 1e6)
    } else {
        format!("{:.0} kB", (b / 1e3).max(1.0))
    }
}

/// `aarch64` and `arm64` are one architecture, as are `x86_64` and `amd64`.
pub fn arch_name(raw: &str) -> String {
    match raw.trim() {
        "aarch64" | "arm64" | "arm64/v8" => "arm64".into(),
        "x86_64" | "amd64" | "x64" => "amd64".into(),
        other => other.to_string(),
    }
}

/// Why a step failed, in one sentence, then the runtime's own last lines.
pub fn explain(step: &str, lines: &[String], arch: &str) -> String {
    let all = lines.join("\n").to_lowercase();
    let has = |needles: &[&str]| needles.iter().any(|n| all.contains(n));
    let head = if step == "machine" {
        "The Podman machine did not start.".to_string()
    } else if has(&["no image found in image index for architecture", "no matching manifest for", "no image found in manifest list"]) {
        format!("This image has no build for {arch}.")
    } else if has(&["unauthorized", "authentication required", "denied", "403 forbidden", "401 unauthorized"]) {
        "The registry refused: the image is not there, or it needs a sign-in, which this app does not do.".to_string()
    } else if has(&["manifest unknown", "name unknown", "not found"]) {
        "The registry has no such image.".to_string()
    } else if has(&["no space left"]) {
        "The disk is full.".to_string()
    } else if has(&["no such host", "dial tcp", "i/o timeout", "connection refused", "network is unreachable", "tls handshake timeout", "connection reset"]) {
        "The registry could not be reached.".to_string()
    } else {
        "The download failed.".to_string()
    };
    let tail: Vec<&str> = lines.iter().rev().take(8).rev().map(String::as_str).collect();
    if tail.is_empty() { head } else { format!("{head}\n{}", tail.join("\n")) }
}

// ----------------------------------------------------------------- registry

/// What a registry's manifest says about an image.
#[derive(Debug, PartialEq, Eq, Clone)]
pub enum Manifest {
    /// Several builds: the digest of the one for this architecture, if any, and the architectures offered.
    Index { digest: Option<String>, archs: Vec<String> },
    /// One build: its layers and their total size.
    Image { layers: u32, bytes: u64 },
}

pub fn read_manifest(body: &str, arch: &str) -> Option<Manifest> {
    let doc: serde_json::Value = serde_json::from_str(body).ok()?;
    if let Some(list) = doc.get("manifests").and_then(|m| m.as_array()) {
        let (mut digest, mut archs) = (None, Vec::new());
        for m in list {
            let platform = m.get("platform");
            let field = |k: &str| platform.and_then(|p| p.get(k)).and_then(|v| v.as_str()).unwrap_or("");
            if field("os") != "linux" {
                continue; // attestations are listed as unknown/unknown
            }
            let a = arch_name(field("architecture"));
            if a == arch && digest.is_none() {
                digest = m.get("digest").and_then(|d| d.as_str()).map(str::to_string);
            }
            if !archs.contains(&a) {
                archs.push(a);
            }
        }
        return Some(Manifest::Index { digest, archs });
    }
    let layers = doc.get("layers")?.as_array()?;
    let bytes = layers.iter().filter_map(|l| l.get("size").and_then(|s| s.as_u64())).sum();
    Some(Manifest::Image { layers: layers.len() as u32, bytes })
}

/// Where a registry keeps a manifest. Docker Hub's API is not at its name.
pub fn manifest_url(r: &Reference, digest: Option<&str>) -> Option<String> {
    let host = r.host.as_deref()?;
    let (host, path) = match host {
        "docker.io" | "index.docker.io" => {
            ("registry-1.docker.io", if r.path.contains('/') { r.path.clone() } else { format!("library/{}", r.path) })
        }
        other => (other, r.path.clone()),
    };
    let which = digest.or(r.digest.as_deref()).or(r.tag.as_deref()).unwrap_or("latest");
    Some(format!("https://{host}/v2/{path}/manifests/{which}"))
}

/// The address a registry's `WWW-Authenticate: Bearer ...` header sends an
/// anonymous client to for a pull token. Only an https address is accepted.
pub fn token_url(headers: &str) -> Option<String> {
    let line = headers.lines().find(|l| l.to_ascii_lowercase().starts_with("www-authenticate:"))?;
    let params = line.split_once(':')?.1.trim().strip_prefix("Bearer ").or_else(|| line.split_once(':')?.1.trim().strip_prefix("bearer "))?;
    let mut found: Vec<(String, String)> = Vec::new();
    let mut rest = params;
    while let Some((key, after)) = rest.split_once("=\"") {
        let (value, tail) = after.split_once('"')?;
        found.push((key.trim_matches([',', ' ']).to_string(), value.to_string()));
        rest = tail;
    }
    let get = |k: &str| found.iter().find(|(key, _)| key == k).map(|(_, v)| v.as_str());
    let mut url = url::Url::parse(get("realm")?).ok()?;
    if url.scheme() != "https" || url.host_str().is_none() {
        return None;
    }
    {
        let mut q = url.query_pairs_mut();
        if let Some(service) = get("service") {
            q.append_pair("service", service);
        }
        if let Some(scope) = get("scope") {
            q.append_pair("scope", scope);
        }
    }
    Some(url.to_string())
}

/// The token in a registry's answer, if it is one that can sit in a header.
pub fn token_of(body: &str) -> Option<String> {
    let doc: serde_json::Value = serde_json::from_str(body).ok()?;
    let token = doc.get("token").or_else(|| doc.get("access_token"))?.as_str()?;
    let ok = !token.is_empty() && token.len() < 8192 && token.bytes().all(|b| b.is_ascii_alphanumeric() || b"._~+/=-".contains(&b));
    ok.then(|| token.to_string())
}

/// `curl -D -` output taken apart: the status, the last header block, the body.
pub fn split_response(raw: &str) -> Option<(u16, &str, &str)> {
    let mut rest = raw;
    let mut head = "";
    while rest.starts_with("HTTP/") {
        let (h, body) = rest.split_once("\r\n\r\n").or_else(|| rest.split_once("\n\n"))?;
        head = h;
        rest = body;
    }
    let status = head.lines().next()?.split_whitespace().nth(1)?.parse().ok()?;
    Some((status, head, rest))
}

// ----------------------------------------------------------------- toolkits

/// The image label that says which toolkit versions it holds, written when it
/// is built (`container/build.sh`): `heptapod=3.14.23,3.14.22;phenomaton=0.12.0`,
/// each toolkit's default first. It is read with `image inspect`, so nothing
/// of the image is run to learn it.
pub const TOOLKITS_LABEL: &str = "org.phenomaton.toolkits";
/// Where a project keeps the versions it was last set to (`container/session.py`).
pub const VERSIONS_FILE: &str = ".hylo/toolkit-versions.json";

/// A toolkit an image holds, and its versions, the default first.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Toolkit {
    pub name: String,
    pub versions: Vec<String>,
}

/// A toolkit's name or a version: letters, digits, `_`, `.` and `-`, starting
/// with a letter or digit. Nothing else is ever put on the launcher's command line.
pub fn plain(s: &str) -> bool {
    (1..=64).contains(&s.len())
        && s.as_bytes()[0].is_ascii_alphanumeric()
        && s.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
}

/// What the label says. A label that is absent or not of this form means an
/// image that says nothing, and the page then offers no choice.
pub fn parse_toolkits(label: &str) -> Vec<Toolkit> {
    let mut out: Vec<Toolkit> = Vec::new();
    for entry in label.trim().split(';') {
        let Some((name, versions)) = entry.split_once('=') else { return Vec::new() };
        let versions: Vec<String> = versions.split(',').map(str::to_string).collect();
        let distinct: HashSet<&String> = versions.iter().collect();
        if !plain(name) || !versions.iter().all(|v| plain(v)) || distinct.len() != versions.len() || out.iter().any(|t| t.name == name) {
            return Vec::new();
        }
        out.push(Toolkit { name: name.to_string(), versions });
    }
    out
}

/// The toolkits the start page asks about: those held in more than one version.
pub fn choices(toolkits: &[Toolkit]) -> Vec<Toolkit> {
    toolkits.iter().filter(|t| t.versions.len() > 1).cloned().collect()
}

/// The versions a project was last set to, from its versions file, kept only
/// where the image holds that version of a toolkit it offers a choice of. The
/// file is the project's, so it is read as data and nothing in it is trusted.
pub fn remembered(file: &str, toolkits: &[Toolkit]) -> HashMap<String, String> {
    let mut out = HashMap::new();
    let Ok(value) = serde_json::from_str::<serde_json::Value>(file) else { return out };
    let Some(chosen) = value.get("chosen").and_then(|c| c.as_object()) else { return out };
    for t in choices(toolkits) {
        if let Some(version) = chosen.get(&t.name).and_then(|v| v.as_str()) {
            if t.versions.iter().any(|v| v == version) {
                out.insert(t.name, version.to_string());
            }
        }
    }
    out
}

/// The launcher's arguments for the versions chosen on the start page: one
/// `--toolkit-version NAME=VERSION` for each toolkit the image holds in more
/// than one version, the default where the page chose none (which also clears
/// what the project remembered). A name or version the image does not list is
/// refused: the page sends identifiers, and they are checked here against
/// what was read from the image.
pub fn version_args(toolkits: &[Toolkit], chosen: &HashMap<String, String>) -> Result<Vec<String>, String> {
    let offered = choices(toolkits);
    for (name, version) in chosen {
        match offered.iter().find(|t| &t.name == name) {
            None => return Err(format!("the image offers no choice of {name:?}")),
            Some(t) if !t.versions.contains(version) => {
                return Err(format!("the image does not hold {name} {version:?} (it holds {})", t.versions.join(", ")))
            }
            Some(_) => {}
        }
    }
    let mut args = Vec::new();
    for t in offered {
        let version = chosen.get(&t.name).unwrap_or(&t.versions[0]);
        args.push("--toolkit-version".to_string());
        args.push(format!("{}={}", t.name, version));
    }
    Ok(args)
}

// -------------------------------------------------------------------- steps

/// What is known about the image to run.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Image {
    /// On this machine, for this architecture: nothing to download.
    Local(String),
    /// On this machine, built for another architecture.
    WrongArch { reference: String, built: String, host: String },
    /// Not on this machine. `bytes` is the download's size if the registry gave it;
    /// `remote` is false for a name with no registry, which cannot be downloaded.
    Missing { reference: String, bytes: Option<u64>, remote: bool },
    /// The registry has it, but not for this architecture.
    NoBuild { reference: String, arch: String },
    /// `PHENOMATON_IMAGE` is not a reference.
    Invalid(String),
    /// Apptainer runs a file: the `.sif` named in `PHENOMATON_IMAGE`, if it is there.
    Sif(Option<String>),
}

/// What the start page's container checklist is drawn from.
#[derive(Debug, Clone)]
pub struct Facts {
    /// This platform runs containers in a virtual machine (macOS, Windows).
    pub machines: bool,
    pub runtime: Option<String>,
    /// Podman or Docker answered `info`.
    pub answers: bool,
    pub machine: Machine,
    pub plan: MachinePlan,
    pub image: Image,
}

/// One row of the checklist: a mark (`ok`, `no`, `maybe`), what was found, and
/// the one thing to do about it, if this is the row that holds things up.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Step {
    pub id: &'static str,
    pub name: &'static str,
    pub mark: &'static str,
    pub text: String,
    pub action: Option<&'static str>,
    pub label: Option<&'static str>,
}

/// The rows, always the same ones in the same order on a platform. Only the
/// first row that is not done offers an action; the rows after it wait.
pub fn steps(f: &Facts) -> Vec<Step> {
    let row = |id, name, mark, text: String, act: Option<(&'static str, &'static str)>| Step {
        id,
        name,
        mark,
        text,
        action: act.map(|a| a.0),
        label: act.map(|a| a.1),
    };
    let rt = f.runtime.as_deref();
    let oci = matches!(rt, Some("podman" | "docker"));
    let mut out = Vec::new();
    let mut held = false;

    const RUNTIME: &str = "Runtime";
    match rt {
        None => {
            out.push(row("runtime", RUNTIME, "no", "not found".into(), Some(("install", "Get Podman"))));
            held = true;
        }
        Some(name) if !f.machines && oci && !f.answers => {
            let text = if name == "docker" {
                "docker is not answering; start its daemon".into()
            } else {
                format!("{name} is not answering")
            };
            out.push(row("runtime", RUNTIME, "no", text, None));
            held = true;
        }
        Some(name) => out.push(row("runtime", RUNTIME, "ok", name.into(), None)),
    }

    if f.machines {
        const MACHINE: &str = "Machine";
        let step = if held {
            row("machine", MACHINE, "maybe", String::new(), None)
        } else if !oci {
            row("machine", MACHINE, "maybe", "not needed".into(), None)
        } else if f.answers {
            row("machine", MACHINE, "ok", "running".into(), None)
        } else if rt == Some("docker") {
            row("machine", MACHINE, "no", "start Docker Desktop".into(), None)
        } else {
            match &f.machine {
                Machine::Absent => {
                    row("machine", MACHINE, "no", format!("not created · {}", f.plan.words()), Some(("machine", "Set up")))
                }
                Machine::Stopped(name) => row("machine", MACHINE, "no", format!("{name} is stopped"), Some(("machine", "Start"))),
                Machine::Starting(name) => row("machine", MACHINE, "maybe", format!("{name} is starting"), None),
                Machine::Running(name) => row("machine", MACHINE, "no", format!("{name} is running but not answering"), None),
                Machine::Unknown => row("machine", MACHINE, "no", "podman could not list its machines".into(), None),
            }
        };
        held = held || (oci && step.mark != "ok");
        out.push(step);
    }

    const IMAGE: &str = "Image";
    out.push(if held {
        row("image", IMAGE, "maybe", String::new(), None)
    } else {
        match &f.image {
            Image::Local(reference) => row("image", IMAGE, "ok", reference.clone(), None),
            Image::Sif(Some(path)) => row("image", IMAGE, "ok", path.clone(), None),
            Image::Sif(None) => row("image", IMAGE, "no", "set PHENOMATON_IMAGE to a .sif file".into(), None),
            Image::WrongArch { reference, built, host } => {
                row("image", IMAGE, "no", format!("{reference} is built for {built}; this machine is {host}"), None)
            }
            Image::NoBuild { reference, arch } => row("image", IMAGE, "no", format!("{reference} has no {arch} build"), None),
            Image::Invalid(why) => row("image", IMAGE, "no", format!("PHENOMATON_IMAGE is {why}"), None),
            Image::Missing { reference, remote: false, .. } => {
                row("image", IMAGE, "no", format!("{reference} is not on this machine"), None)
            }
            Image::Missing { reference, bytes, .. } => {
                let size = match bytes {
                    Some(b) => size_words(*b),
                    None if reference == DEFAULT_IMAGE => DEFAULT_SIZE.to_string(),
                    None => "size unknown".to_string(),
                };
                row("image", IMAGE, "no", format!("{reference} \u{b7} {size}"), Some(("image", "Download")))
            }
        }
    });
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn kit(name: &str, versions: &[&str]) -> Toolkit {
        Toolkit { name: name.into(), versions: versions.iter().map(|v| v.to_string()).collect() }
    }

    #[test]
    fn the_label_lists_each_toolkit_with_its_default_first() {
        assert_eq!(
            parse_toolkits("heptapod=3.14.23,3.14.22;phenomaton=0.12.0\n"),
            vec![kit("heptapod", &["3.14.23", "3.14.22"]), kit("phenomaton", &["0.12.0"])]
        );
        assert_eq!(choices(&parse_toolkits("heptapod=3.14.23,3.14.22;phenomaton=0.12.0")), vec![kit("heptapod", &["3.14.23", "3.14.22"])]);
        assert!(choices(&parse_toolkits("heptapod=3.14.23;phenomaton=0.12.0")).is_empty());
    }

    #[test]
    fn a_label_that_is_not_one_offers_nothing() {
        for bad in [
            "", "<no value>", "heptapod", "heptapod=", "=3.14.23", "heptapod=3.14.23,", "heptapod=3.14.23;",
            "heptapod=3.14.23,3.14.23", "heptapod=3.14.23;heptapod=3.14.22", "heptapod=3.14.23 --privileged",
            "heptapod=$(id)", "hept apod=1.0", "heptapod=../1", "-x=1.0", "heptapod=3.14.23\nphenomaton=0.12.0",
            "{\"heptapod\": [\"3.14.23\"]}",
        ] {
            assert!(parse_toolkits(bad).is_empty(), "{bad:?}");
        }
        assert!(parse_toolkits(&format!("heptapod={}", "1".repeat(65))).is_empty());
    }

    #[test]
    fn a_projects_remembered_version_is_used_only_if_the_image_holds_it() {
        let held = parse_toolkits("heptapod=3.14.23,3.14.22;phenomaton=0.12.0");
        let chosen = |file: &str| remembered(file, &held);
        assert_eq!(chosen(r#"{"chosen": {"heptapod": "3.14.22"}, "ran": {"heptapod": "3.14.23"}}"#).get("heptapod").map(String::as_str), Some("3.14.22"));
        for file in [
            "", "not json", "[]", r#"{"ran": {"heptapod": "3.14.22"}}"#, r#"{"chosen": ["heptapod"]}"#,
            r#"{"chosen": {"heptapod": "3.14.21"}}"#, r#"{"chosen": {"heptapod": 3.14}}"#,
            r#"{"chosen": {"heptapod": "3.14.22 --privileged"}}"#, r#"{"chosen": {"phenomaton": "0.12.0"}}"#,
            r#"{"chosen": {"sherpa": "3.0.0"}}"#,
        ] {
            assert!(chosen(file).is_empty(), "{file}");
        }
    }

    #[test]
    fn the_launcher_is_given_only_versions_the_image_lists() {
        let held = parse_toolkits("heptapod=3.14.23,3.14.22;phenomaton=0.12.0");
        let pick = |pairs: &[(&str, &str)]| pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect::<HashMap<_, _>>();
        assert_eq!(version_args(&held, &pick(&[("heptapod", "3.14.22")])).unwrap(), ["--toolkit-version", "heptapod=3.14.22"]);
        // nothing chosen is the default, said outright, so a remembered choice does not outlive the page's
        assert_eq!(version_args(&held, &pick(&[])).unwrap(), ["--toolkit-version", "heptapod=3.14.23"]);
        for bad in [
            ("heptapod", "3.14.21"), ("heptapod", "3.14.22 --privileged"), ("heptapod", "default"), ("heptapod", ""),
            ("phenomaton", "0.12.0"), ("sherpa", "3.0.0"), ("--native", "1"), ("heptapod=3.14.22 --x", "3.14.22"),
        ] {
            assert!(version_args(&held, &pick(&[bad])).is_err(), "{bad:?}");
        }
        // an image with one version of everything, or no label: no arguments, and no choice accepted
        let one = parse_toolkits("heptapod=3.14.23;phenomaton=0.12.0");
        assert!(version_args(&one, &pick(&[])).unwrap().is_empty());
        assert!(version_args(&one, &pick(&[("heptapod", "3.14.23")])).is_err());
        assert!(version_args(&[], &pick(&[])).unwrap().is_empty());
    }

    fn facts(runtime: Option<&str>, answers: bool, machine: Machine) -> Facts {
        Facts {
            machines: true,
            runtime: runtime.map(str::to_string),
            answers,
            machine,
            plan: MachinePlan { cpus: 6, memory_mib: 12288, disk_gib: 80 },
            image: Image::Missing { reference: DEFAULT_IMAGE.into(), bytes: None, remote: true },
        }
    }

    fn brief(steps: &[Step]) -> Vec<(&str, &str, Option<&str>)> {
        steps.iter().map(|s| (s.id, s.mark, s.label)).collect()
    }

    #[test]
    fn the_rows_keep_their_place_and_one_offers_an_action() {
        // Nothing installed.
        let s = steps(&facts(None, false, Machine::Unknown));
        assert_eq!(brief(&s), vec![("runtime", "no", Some("Get Podman")), ("machine", "maybe", None), ("image", "maybe", None)]);
        // Podman, no machine: the size is stated before anything is run.
        let s = steps(&facts(Some("podman"), false, Machine::Absent));
        assert_eq!(brief(&s), vec![("runtime", "ok", None), ("machine", "no", Some("Set up")), ("image", "maybe", None)]);
        assert_eq!(s[1].text, "not created · 6 CPUs, 12 GiB memory, 80 GiB disk");
        // A stopped machine is started.
        let s = steps(&facts(Some("podman"), false, Machine::Stopped("podman-machine-default".into())));
        assert_eq!(brief(&s), vec![("runtime", "ok", None), ("machine", "no", Some("Start")), ("image", "maybe", None)]);
        assert_eq!(s[1].action, Some("machine"));
        // Starting, or broken: nothing to press but Check again.
        for m in [Machine::Starting("m".into()), Machine::Running("m".into()), Machine::Unknown] {
            let s = steps(&facts(Some("podman"), false, m));
            assert!(s.iter().all(|step| step.action.is_none()));
            assert_eq!(s[2].mark, "maybe");
        }
        // Docker Desktop not started.
        let s = steps(&facts(Some("docker"), false, Machine::Unknown));
        assert_eq!((s[1].mark, s[1].text.as_str(), s[1].action), ("no", "start Docker Desktop", None));
        // Running, no image: the reference and the size, and Download.
        let mut f = facts(Some("podman"), true, Machine::Unknown);
        let s = steps(&f);
        assert_eq!(brief(&s), vec![("runtime", "ok", None), ("machine", "ok", None), ("image", "no", Some("Download"))]);
        assert_eq!(s[2].text, format!("{DEFAULT_IMAGE} \u{b7} about 11 GB"));
        f.image = Image::Missing { reference: DEFAULT_IMAGE.into(), bytes: Some(10_800_000_000), remote: true };
        assert_eq!(steps(&f)[2].text, format!("{DEFAULT_IMAGE} \u{b7} 10.8 GB"));
        f.image = Image::Missing { reference: "quay.io/a/b:1".into(), bytes: None, remote: true };
        assert_eq!(steps(&f)[2].text, "quay.io/a/b:1 \u{b7} size unknown");
        // What cannot be downloaded says why and offers nothing.
        for image in [
            Image::Missing { reference: "mine:1".into(), bytes: None, remote: false },
            Image::NoBuild { reference: "quay.io/a/b:1".into(), arch: "arm64".into() },
            Image::WrongArch { reference: "quay.io/a/b:1".into(), built: "amd64".into(), host: "arm64".into() },
            Image::Invalid("not an image reference (name)".into()),
        ] {
            f.image = image;
            let s = steps(&f);
            assert_eq!((s[2].mark, s[2].action), ("no", None), "{:?}", f.image);
        }
        f.image = Image::NoBuild { reference: "quay.io/a/b:1".into(), arch: "arm64".into() };
        assert_eq!(steps(&f)[2].text, "quay.io/a/b:1 has no arm64 build");
        // All there.
        f.image = Image::Local(LOCAL_IMAGE.into());
        assert!(steps(&f).iter().all(|s| s.mark == "ok" && s.action.is_none()));
        // Every state on this platform has the same rows.
        for state in [facts(None, false, Machine::Unknown), facts(Some("docker"), true, Machine::Unknown), facts(Some("apptainer"), false, Machine::Unknown)] {
            assert_eq!(steps(&state).iter().map(|s| s.id).collect::<Vec<_>>(), vec!["runtime", "machine", "image"]);
        }
    }

    #[test]
    fn linux_has_no_machine_row() {
        let mut f = facts(Some("podman"), false, Machine::Unknown);
        f.machines = false;
        let s = steps(&f);
        assert_eq!(brief(&s), vec![("runtime", "no", None), ("image", "maybe", None)]);
        assert_eq!(s[0].text, "podman is not answering");
        f.runtime = Some("docker".into());
        assert_eq!(steps(&f)[0].text, "docker is not answering; start its daemon");
        f.answers = true;
        assert_eq!(brief(&steps(&f)), vec![("runtime", "ok", None), ("image", "no", Some("Download"))]);
        f.runtime = Some("apptainer".into());
        f.answers = false;
        f.image = Image::Sif(None);
        assert_eq!(brief(&steps(&f)), vec![("runtime", "ok", None), ("image", "no", None)]);
        f.runtime = None;
        assert_eq!(brief(&steps(&f)), vec![("runtime", "no", Some("Get Podman")), ("image", "maybe", None)]);
    }

    #[test]
    fn the_default_reference_carries_the_toolkit_version() {
        let toolkit = include_str!("../../../toolkit.yaml");
        let version = toolkit.lines().find_map(|l| l.strip_prefix("version:")).unwrap().trim();
        assert_eq!(VERSION, version);
        assert_eq!(DEFAULT_IMAGE, format!("ghcr.io/tonymenzo/phenomaton:{version}"));
        assert_eq!(LOCAL_IMAGE, format!("phenomaton:{version}"));
        assert!(parse_reference(DEFAULT_IMAGE).is_ok() && parse_reference(LOCAL_IMAGE).is_ok());
    }

    #[test]
    fn a_reference_matches_the_pattern_or_is_refused() {
        let r = parse_reference("ghcr.io/tonymenzo/phenomaton:0.11.1").unwrap();
        assert_eq!((r.host.as_deref(), r.path.as_str(), r.tag.as_deref()), (Some("ghcr.io"), "tonymenzo/phenomaton", Some("0.11.1")));
        let r = parse_reference("phenomaton:0.11.1").unwrap();
        assert_eq!((r.host, r.path.as_str(), r.tag.as_deref()), (None, "phenomaton", Some("0.11.1")));
        let r = parse_reference("localhost:5000/a/b").unwrap();
        assert_eq!((r.host.as_deref(), r.path.as_str(), r.tag), (Some("localhost:5000"), "a/b", None));
        let digest = format!("sha256:{}", "0123456789abcdef".repeat(4));
        let r = parse_reference(&format!("quay.io/podman/hello:latest@{digest}")).unwrap();
        assert_eq!((r.tag.as_deref(), r.digest.as_deref()), (Some("latest"), Some(digest.as_str())));
        for good in ["alpine", "library/alpine:3.20", "docker.io/library/alpine:3.20", "quay.io/podman/hello", "localhost/phenomaton:0.11.1", "a.b/c_d/e-f:V1_x.y-z"] {
            assert!(parse_reference(good).is_ok(), "{good}");
        }
        for bad in [
            "", "-v", "--privileged", "-/x", "a b", "a;b", "a$(id)", "a`id`", "a|b", "a&b", "a>b", "a\nb", "a\tb", "a'b", "a\"b", "a\\b",
            "a*", "~/x", "../x", "a/../b", "/abs/path", "a//b", "a/", "Upper/case", "ghcr.io/Owner/x", "a:", "a:-tag", "a:tag:tag",
            "a@sha256:abc", "a@md5:0123", "x.io:port/a", ".io/a", "a.io./b", "é/x", "a/b?c", "a/b#c", "a=b", "a,b", "a%20b",
        ] {
            assert!(parse_reference(bad).is_err(), "{bad:?}");
        }
        assert!(parse_reference(&"a".repeat(256)).is_err());
    }

    #[test]
    fn a_new_machine_is_sized_to_the_host() {
        let gib = 1024 * 1024 * 1024u64;
        let plan = |cores, mem: u64| machine_plan(cores, Some(mem * gib));
        assert_eq!(plan(16, 48), MachinePlan { cpus: 6, memory_mib: 12288, disk_gib: 80 });
        assert_eq!(plan(8, 16), MachinePlan { cpus: 6, memory_mib: 8192, disk_gib: 80 });
        assert_eq!(plan(4, 8), MachinePlan { cpus: 4, memory_mib: 4096, disk_gib: 80 });
        assert_eq!(plan(2, 4).memory_mib, 4096); // never under 4 GiB
        assert_eq!(plan(8, 24).memory_mib, 12288);
        assert_eq!(plan(8, 18).memory_mib, 9216);
        assert_eq!(machine_plan(0, None), MachinePlan { cpus: 1, memory_mib: 4096, disk_gib: 80 });
        assert_eq!(plan(16, 48).words(), "6 CPUs, 12 GiB memory, 80 GiB disk");
        assert_eq!(plan(8, 18).words(), "6 CPUs, 9 GiB memory, 80 GiB disk");
        assert_eq!(plan(8, 9).words(), "6 CPUs, 4.5 GiB memory, 80 GiB disk");
    }

    #[test]
    fn a_machine_listing_is_read() {
        let running = include_str!("../fixtures/machine-list-running.json");
        assert_eq!(machine_state(running), Machine::Running("podman-machine-default".into()));
        let stopped = running.replace("\"Running\": true", "\"Running\": false");
        assert_eq!(machine_state(&stopped), Machine::Stopped("podman-machine-default".into()));
        let starting = stopped.replace("\"Starting\": false", "\"Starting\": true");
        assert_eq!(machine_state(&starting), Machine::Starting("podman-machine-default".into()));
        assert_eq!(machine_state("[]"), Machine::Absent);
        assert_eq!(machine_state("null"), Machine::Absent);
        assert_eq!(machine_state(""), Machine::Absent);
        assert_eq!(machine_state("Error: something"), Machine::Unknown);
        // The default machine decides, wherever it is in the list.
        let two = r#"[{"Name":"other","Default":false,"Running":true},{"Name":"mine","Default":true,"Running":false}]"#;
        assert_eq!(machine_state(two), Machine::Stopped("mine".into()));
        // A name that could be read as an option is not used.
        assert_eq!(machine_state(r#"[{"Name":"--now","Default":true,"Running":false}]"#), Machine::Unknown);
    }

    #[test]
    fn an_existing_machine_is_only_started() {
        let plan = MachinePlan { cpus: 6, memory_mib: 12288, disk_gib: 80 };
        assert_eq!(
            machine_commands(&Machine::Absent, plan),
            vec![
                vec!["machine", "init", "--cpus", "6", "--memory", "12288", "--disk-size", "80"],
                vec!["machine", "start"],
            ]
        );
        let stopped = machine_commands(&Machine::Stopped("podman-machine-default".into()), plan);
        assert_eq!(stopped, vec![vec!["machine", "start", "podman-machine-default"]]);
        for state in [Machine::Stopped("m".into()), Machine::Starting("m".into()), Machine::Running("m".into()), Machine::Unknown] {
            let words: Vec<String> = machine_commands(&state, plan).concat();
            for never in ["init", "set", "rm", "reset", "stop", "--cpus", "--memory", "--disk-size"] {
                assert!(!words.iter().any(|w| w == never), "{state:?} {never}");
            }
        }
        assert!(machine_commands(&Machine::Running("m".into()), plan).is_empty());
    }

    fn feed(runtime: &str, text: &str, p: &mut Progress) -> Vec<(u32, u32)> {
        text.lines().map(|l| { parse_progress(runtime, l, p); (p.done, p.total) }).collect()
    }

    #[test]
    fn podman_pull_lines_are_counted() {
        // Captured from `podman pull` 6.2.1 with its output piped (macOS client, libkrun machine).
        let mut p = Progress::default();
        let steps = feed("podman", include_str!("../fixtures/podman-pull-hello.txt"), &mut p);
        assert_eq!(steps, vec![(0, 0), (0, 0), (0, 1), (1, 1), (1, 1), (1, 1)]);

        // Four layers, the count known beforehand from the manifest.
        let mut p = Progress::expecting(4, 20_000_000);
        let steps = feed("podman", include_str!("../fixtures/podman-pull-python.txt"), &mut p);
        assert_eq!(steps[1], (0, 4));
        assert_eq!(steps[5], (0, 4)); // four started, all may still be in flight
        assert_eq!(*steps.last().unwrap(), (4, 4));
        assert_eq!(p.bytes_total, 20_000_000);

        // More layers than are copied at once: a started layer beyond six means one finished.
        let mut p = Progress::expecting(10, 0);
        for i in 0..9 {
            parse_progress("podman", &format!("Copying blob sha256:{:064x}", i), &mut p);
        }
        assert_eq!((p.done, p.total), (3, 10));
        parse_progress("podman", "Copying blob sha256:0000000000000000000000000000000000000000000000000000000000000000", &mut p);
        assert_eq!(p.done, 3); // a repeated line is not a new layer

        // With a terminal Podman says which are done.
        let mut p = Progress::default();
        feed("podman", "Copying blob 1ff9adeff444 done   | \nCopying blob 8ab1992027df skipped: already exists  \nCopying blob 6d356b48c1c5 [=>---] 1.0MiB / 9.0MiB\n", &mut p);
        assert_eq!((p.done, p.total), (2, 3));

        // A failed pull counts nothing.
        let mut p = Progress::default();
        feed("podman", include_str!("../fixtures/podman-pull-denied.txt"), &mut p);
        assert_eq!((p.done, p.total), (0, 0));
    }

    #[test]
    fn docker_pull_lines_are_counted() {
        // Not captured on this machine (no Docker here): Docker's plain, no-terminal output as documented.
        let mut p = Progress::default();
        let steps = feed("docker", include_str!("../fixtures/docker-pull-python.txt"), &mut p);
        assert_eq!(steps[0], (0, 0));
        assert_eq!(steps[4], (1, 4)); // one layer was already there, four are named
        assert_eq!(*steps.last().unwrap(), (4, 4));
        assert!(steps.windows(2).all(|w| w[0].0 <= w[1].0), "the count never goes back");

        let mut p = Progress::expecting(4, 0);
        feed("docker", "3.12-alpine: Pulling from library/python\nDigest: sha256:abc\nStatus: Image is up to date for python:3.12-alpine\n", &mut p);
        assert_eq!((p.done, p.total), (4, 4));
    }

    #[test]
    fn a_failure_is_named_and_shows_the_runtimes_lines() {
        let lines = |text: &str| text.lines().map(str::to_string).collect::<Vec<_>>();
        let denied = explain("image", &lines(include_str!("../fixtures/podman-pull-denied.txt")), "arm64");
        assert!(denied.starts_with("The registry refused"), "{denied}");
        assert!(denied.contains("403 Forbidden"));
        let arch = explain("image", &lines("Error: choosing an image from manifest list docker://x: no image found in image index for architecture \"arm64\", variant \"v8\", OS \"linux\""), "arm64");
        assert!(arch.starts_with("This image has no build for arm64."), "{arch}");
        let docker_arch = explain("image", &lines("no matching manifest for linux/arm64/v8 in the manifest list entries"), "arm64");
        assert!(docker_arch.starts_with("This image has no build for arm64."));
        assert!(explain("image", &lines("Error: reading manifest x in quay.io/a/b: manifest unknown"), "arm64").starts_with("The registry has no such image."));
        assert!(explain("image", &lines("Error: ... dial tcp: lookup ghcr.io: no such host"), "arm64").starts_with("The registry could not be reached."));
        assert!(explain("image", &[], "arm64") == "The download failed.");
        assert!(explain("machine", &lines("Error: vm did not start"), "arm64").starts_with("The Podman machine did not start.\nError: vm"));
        let many: Vec<String> = (0..30).map(|i| format!("line {i}")).collect();
        assert_eq!(explain("image", &many, "arm64").lines().count(), 9);
    }

    #[test]
    fn a_manifest_gives_the_build_and_its_size() {
        let index = include_str!("../fixtures/hello-index.json");
        let arm = "sha256:5c44ef36dc5e35a76904da0e028cf9413e0176a653525162368af13fed03571c";
        match read_manifest(index, "arm64").unwrap() {
            Manifest::Index { digest, archs } => {
                assert_eq!(digest.as_deref(), Some(arm));
                assert_eq!(archs, vec!["amd64", "arm64", "ppc64le", "s390x"]);
            }
            other => panic!("{other:?}"),
        }
        assert_eq!(read_manifest(index, "riscv64"), Some(Manifest::Index { digest: None, archs: vec!["amd64".into(), "arm64".into(), "ppc64le".into(), "s390x".into()] }));
        // An amd64-only image whose index also lists an attestation as unknown/unknown.
        let amd = include_str!("../fixtures/amd64-only-index.json");
        assert_eq!(read_manifest(amd, "arm64"), Some(Manifest::Index { digest: None, archs: vec!["amd64".into()] }));
        let image = include_str!("../fixtures/hello-arm64-manifest.json");
        assert_eq!(read_manifest(image, "arm64"), Some(Manifest::Image { layers: 1, bytes: 271892 }));
        assert_eq!(read_manifest("{\"errors\":[]}", "arm64"), None);
        assert_eq!(read_manifest("<html>", "arm64"), None);
    }

    #[test]
    fn a_registry_address_is_built_from_a_checked_reference() {
        let url = |s: &str| manifest_url(&parse_reference(s).unwrap(), None);
        assert_eq!(url("ghcr.io/tonymenzo/phenomaton:0.11.1").as_deref(), Some("https://ghcr.io/v2/tonymenzo/phenomaton/manifests/0.11.1"));
        assert_eq!(url("docker.io/library/alpine:3.20").as_deref(), Some("https://registry-1.docker.io/v2/library/alpine/manifests/3.20"));
        assert_eq!(url("docker.io/alpine").as_deref(), Some("https://registry-1.docker.io/v2/library/alpine/manifests/latest"));
        assert_eq!(url("phenomaton:0.11.1"), None); // a local name has no registry
        let r = parse_reference("quay.io/podman/hello:latest").unwrap();
        assert_eq!(manifest_url(&r, Some("sha256:abc")).as_deref(), Some("https://quay.io/v2/podman/hello/manifests/sha256:abc"));
    }

    #[test]
    fn a_token_address_must_be_https() {
        let head = "HTTP/2 401 \r\ncontent-type: application/json\r\nwww-authenticate: Bearer realm=\"https://ghcr.io/token\",service=\"ghcr.io\",scope=\"repository:tonymenzo/phenomaton:pull\"\r\n";
        assert_eq!(token_url(head).as_deref(), Some("https://ghcr.io/token?service=ghcr.io&scope=repository%3Atonymenzo%2Fphenomaton%3Apull"));
        assert_eq!(token_url("WWW-Authenticate: Bearer realm=\"http://plain.example/token\",service=\"x\""), None);
        assert_eq!(token_url("WWW-Authenticate: Bearer realm=\"file:///etc/passwd\""), None);
        assert_eq!(token_url("WWW-Authenticate: Basic realm=\"https://x.example\""), None);
        assert_eq!(token_url("content-type: text/plain"), None);
        assert_eq!(token_of("{\"token\":\"abc.DEF-123_~+/=\"}").as_deref(), Some("abc.DEF-123_~+/="));
        assert_eq!(token_of("{\"access_token\":\"abc\"}").as_deref(), Some("abc"));
        assert_eq!(token_of("{\"token\":\"a\\r\\nX-Injected: 1\"}"), None);
        assert_eq!(token_of("{\"token\":\"\"}"), None);
    }

    #[test]
    fn a_curl_answer_is_taken_apart() {
        let raw = "HTTP/1.1 200 Connection established\r\n\r\nHTTP/2 401 \r\nwww-authenticate: Bearer realm=\"https://a.example/t\"\r\n\r\n{\"errors\":[]}";
        let (status, head, body) = split_response(raw).unwrap();
        assert_eq!((status, body), (401, "{\"errors\":[]}"));
        assert!(head.contains("www-authenticate"));
        assert_eq!(split_response("not http"), None);
    }

    #[test]
    fn sizes_and_architectures_read_plainly() {
        assert_eq!(size_words(10_800_000_000), "10.8 GB");
        assert_eq!(size_words(271_892), "272 kB");
        assert_eq!(size_words(20_400_000), "20 MB");
        assert_eq!((arch_name("aarch64"), arch_name("x86_64"), arch_name("arm64\n")), ("arm64".into(), "amd64".into(), "arm64".into()));
    }
}
