//! "This machine": the Python the hub runs on, and what it holds.
//!
//! The person chooses an existing interpreter (or the app finds one); the app
//! asks it, once per file and change, which Python it is and whether hylo,
//! toolbase, tooltrace and yaml import, at what versions. It is run with a
//! fixed argument vector, never a shell, with `-E` (so `PYTHONPATH`,
//! `PYTHONHOME` and the like in the app's environment cannot point it
//! elsewhere) but not `-s`/`-I`, since the launcher runs it without them and a
//! `pip install --user` would otherwise be reported missing when it is there.
//! It runs in an empty folder of its own, so nothing in the current folder
//! is imported in a package's place. Its answer is untrusted: read up to a
//! few kilobytes, parsed line by line, every value checked; anything else is
//! "it did not answer".
//!
//! When something is missing the page shows the one command that fixes it.
//! The versions in it are the image's (`container/build.sh`, read by
//! `build.rs`), so the two never drift apart.

use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde::Serialize;

/// The release of hylo this app was built against: older ones fail at start (the hub
/// refuses an extension manifest with keys it does not know).
pub const HYLO_REF: &str = env!("PHENOMATON_HYLO_REF");
pub const HYLO_REPOSITORY: &str = env!("PHENOMATON_HYLO_REPOSITORY");
pub const TOOLBASE_VERSION: &str = env!("PHENOMATON_TOOLBASE_VERSION");
/// The oldest Python the toolkit supports (`toolkit.yaml`).
pub const PYTHON_MIN: &str = env!("PHENOMATON_PYTHON_MIN");
/// The first Python too new for the toolkit ("3.14" for `<3.14`), or empty.
pub const PYTHON_BELOW: &str = env!("PHENOMATON_PYTHON_BELOW");

/// Whether this Python is one the toolkit supports: not older than `PYTHON_MIN`, and older than `PYTHON_BELOW`.
pub fn supported(python: &str) -> std::cmp::Ordering {
    use std::cmp::Ordering::*;
    let have = numbers(python).unwrap_or((0, 0, 0));
    let min = numbers(PYTHON_MIN).unwrap_or((3, 12, 0));
    if (have.0, have.1) < (min.0, min.1) {
        return Less;
    }
    match numbers(PYTHON_BELOW) {
        Some(below) if (have.0, have.1) >= (below.0, below.1) => Greater,
        _ => Equal,
    }
}
pub const TIMEOUT: Duration = Duration::from_secs(8);
const MAX_OUTPUT: usize = 4096;

/// Asks for the version first, in a form even an old Python runs, then each
/// package: whether it imports, and its version from its distribution.
const PROGRAM: &str = r#"import sys
print("PROBE python %d.%d.%d" % tuple(sys.version_info[:3]))
try:
    from importlib import metadata
except Exception:
    metadata = None
for name, dist in (("hylo", "hylo"), ("toolbase", "toolbase"), ("tooltrace", "tooltrace"), ("yaml", "pyyaml")):
    try:
        module = __import__(name)
    except Exception:
        print("PROBE %s -" % name)
        continue
    # The package's own word first: an editable install's recorded version stays at the one it
    # was installed at, while the code moves on.
    version = getattr(module, "__version__", None)
    if not isinstance(version, str) or not version:
        try:
            version = metadata.version(dist)
        except Exception:
            version = "?"
    print("PROBE %s %s" % (name, version))
"#;

/// What the interpreter said. A package is `Some(version)` when it imports
/// (`"?"` when it has no version to give), `None` when it does not.
#[derive(Serialize, Debug, Clone, PartialEq, Eq, Default)]
pub struct Probe {
    pub python: String,
    pub hylo: Option<String>,
    pub toolbase: Option<String>,
    pub tooltrace: Option<String>,
    pub yaml: Option<String>,
}

/// What the page is told about the Python in use.
#[derive(Serialize, Debug, Clone, PartialEq, Eq)]
pub struct PythonView {
    /// The interpreter, in full (the tooltip), and shortened for its row.
    pub path: String,
    pub shown: String,
    /// `chosen` (native.env), `environment` (PHENOMATON_PYTHON set outside), `found` (the `hylo` on PATH).
    pub source: &'static str,
    pub probe: Option<Probe>,
    /// Whether it can run the hub.
    pub ok: bool,
    /// What it has, or what is wrong, in a few words.
    pub text: String,
    /// The one command that fixes it, when one does.
    pub fix: Option<String>,
}

/// A version's first three numbers, as far as they go (`0.4.5.dev1` is 0.4.5).
pub fn numbers(version: &str) -> Option<(u64, u64, u64)> {
    let v = version.trim().trim_start_matches(['v', 'V']);
    let mut parts = v.split(|c: char| !c.is_ascii_digit()).take(3).map(|p| p.parse::<u64>());
    let major = parts.next()?.ok()?;
    let minor = parts.next().and_then(|p| p.ok()).unwrap_or(0);
    let patch = parts.next().and_then(|p| p.ok()).unwrap_or(0);
    Some((major, minor, patch))
}

fn version_word(word: &str) -> bool {
    !word.is_empty() && word.len() <= 40 && word.chars().all(|c| c.is_ascii_alphanumeric() || "._+-?".contains(c))
}

/// The probe's answer, or `None` when it is not one: lines `PROBE <name> <version or ->`,
/// every name at most once, the Python version first and three numbers.
pub fn parse(output: &str) -> Option<Probe> {
    let mut probe = Probe::default();
    let mut seen = std::collections::HashSet::new();
    for line in output.lines() {
        let Some(rest) = line.strip_prefix("PROBE ") else { continue };
        let (name, value) = rest.split_once(' ')?;
        if !seen.insert(name.to_string()) || !version_word(value) {
            return None;
        }
        let present = (value != "-").then(|| value.to_string());
        match name {
            "python" => {
                let nums: Vec<&str> = value.split('.').collect();
                if nums.len() != 3 || !nums.iter().all(|n| !n.is_empty() && n.len() <= 4 && n.chars().all(|c| c.is_ascii_digit())) {
                    return None;
                }
                probe.python = value.to_string();
            }
            "hylo" => probe.hylo = present,
            "toolbase" => probe.toolbase = present,
            "tooltrace" => probe.tooltrace = present,
            "yaml" => probe.yaml = present,
            _ => return None,
        }
    }
    (!probe.python.is_empty()).then_some(probe)
}

/// An interpreter the page may name: an absolute path to a regular, executable
/// file called `python`, `python3` or `python3.N`; an environment's folder
/// (a venv or a conda env) stands for its `bin/python3` or `bin/python`.
pub fn interpreter(raw: &str) -> Result<PathBuf, String> {
    let path = PathBuf::from(raw);
    if raw.is_empty() || raw.chars().any(|c| c.is_control()) || !path.is_absolute() {
        return Err("choose the Python by its full path".into());
    }
    let path = if path.is_dir() {
        ["bin/python3", "bin/python"]
            .iter()
            .map(|p| path.join(p))
            .find(|p| p.is_file())
            .ok_or("that folder holds no bin/python3 or bin/python")?
    } else {
        path
    };
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
    let named = name == "python"
        || name == "python3"
        || name.strip_prefix("python3.").is_some_and(|n| !n.is_empty() && n.len() <= 3 && n.chars().all(|c| c.is_ascii_digit()));
    if !named {
        return Err(format!("{name} is not a Python interpreter (python, python3 or python3.N)"));
    }
    let meta = std::fs::metadata(&path).map_err(|_| "that file is not there".to_string())?;
    if !meta.is_file() {
        return Err("that is not a file".into());
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o111 == 0 {
            return Err("that file is not executable".into());
        }
    }
    Ok(path)
}

/// Ask `python` what it holds. `None`: it did not answer in time, failed, or said something else.
pub fn probe(python: &Path) -> Option<Probe> {
    static N: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
    let n = N.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    let cwd = std::env::temp_dir().join(format!("phenomaton-probe-{}-{n}", std::process::id()));
    std::fs::create_dir_all(&cwd).ok()?;
    let mut cmd = Command::new(python);
    cmd.args(["-E", "-c", PROGRAM]).current_dir(&cwd).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    // A file just written can be refused as "text file busy" while another thread's new process
    // still holds it open for writing; that passes in a moment.
    let mut tries = 0;
    let mut child = loop {
        match cmd.spawn() {
            Ok(child) => break child,
            Err(e) if e.raw_os_error() == Some(26) && tries < 20 => {
                tries += 1;
                std::thread::sleep(Duration::from_millis(10));
            }
            Err(_) => {
                let _ = std::fs::remove_dir(&cwd);
                return None;
            }
        }
    };
    let mut stdout = child.stdout.take()?;
    let reader = std::thread::spawn(move || {
        let mut buf = Vec::new();
        let _ = (&mut stdout).take(MAX_OUTPUT as u64).read_to_end(&mut buf);
        buf
    });
    let start = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) if start.elapsed() < TIMEOUT => std::thread::sleep(Duration::from_millis(25)),
            _ => {
                #[cfg(unix)]
                unsafe {
                    libc::killpg(child.id() as libc::pid_t, libc::SIGKILL);
                }
                let _ = child.kill();
                let _ = child.wait();
                break None;
            }
        }
    };
    let _ = std::fs::remove_dir(&cwd);
    let out = reader.join().ok()?;
    status?.success().then_some(())?;
    parse(&String::from_utf8_lossy(&out))
}

/// `path` for a row: the home folder as `~`, and a long path cut to its last parts.
pub fn shorten(path: &str, home: Option<&str>) -> String {
    let path = match home.filter(|h| h.len() > 1) {
        Some(h) if path.starts_with(&format!("{h}/")) => format!("~{}", &path[h.len()..]),
        _ => path.to_string(),
    };
    if path.chars().count() <= 48 {
        return path;
    }
    let parts: Vec<&str> = path.split('/').collect();
    let tail = parts[parts.len().saturating_sub(4)..].join("/");
    format!("…/{tail}")
}

fn quote(path: &str) -> String {
    format!("\"{}\"", path.replace('\\', "\\\\").replace('"', "\\\"").replace('$', "\\$").replace('`', "\\`"))
}

/// What pip is asked for: hylo at the image's tag, from GitHub (it is not on PyPI), and toolbase at
/// the image's release. tooltrace is optional and its repository is not public, so it is left out.
fn packages() -> String {
    format!("\"hylo[claude_agent,toolbase,env] @ git+https://github.com/{HYLO_REPOSITORY}@{HYLO_REF}\" \"toolbase=={TOOLBASE_VERSION}\"")
}

/// The command that installs or upgrades hylo and toolbase into `python`.
pub fn install_command(python: &str) -> String {
    format!("{} -m pip install --upgrade {}", quote(python), packages())
}

/// For a Python too old to use: a new environment from a recent one, then the same install.
fn fresh_command() -> String {
    format!("python{PYTHON_MIN} -m venv \"$HOME/phenomaton-env\" && \"$HOME/phenomaton-env/bin/python\" -m pip install --upgrade {}", packages())
}

/// What `probe` says of `path`: whether it can run the hub, in words, and the command that fixes it.
pub fn judge(path: &str, probe: Option<&Probe>) -> (bool, String, Option<String>) {
    let Some(p) = probe else {
        return (false, "did not answer as a Python does".into(), None);
    };
    match supported(&p.python) {
        std::cmp::Ordering::Less => {
            return (false, format!("Python {} is too old: {PYTHON_MIN} or later is needed", p.python), Some(fresh_command()));
        }
        std::cmp::Ordering::Greater => {
            return (false, format!("Python {} is too new: one before {PYTHON_BELOW} is needed", p.python), Some(fresh_command()));
        }
        std::cmp::Ordering::Equal => {}
    }
    let mut missing = Vec::new();
    if p.hylo.is_none() {
        missing.push("hylo".to_string());
    }
    if p.toolbase.is_none() {
        missing.push("toolbase".to_string());
    }
    if p.yaml.is_none() && p.hylo.is_some() {
        missing.push("pyyaml".to_string());
    }
    if !missing.is_empty() {
        return (false, format!("Python {}; no {}", p.python, missing.join(" or ")), Some(install_command(path)));
    }
    let hylo = p.hylo.as_deref().unwrap_or("?");
    let wanted = numbers(HYLO_REF).unwrap_or((0, 0, 0));
    if numbers(hylo).is_none_or(|v| v < wanted) {
        return (
            false,
            format!("hylo {hylo} is older than {}, which this app needs", HYLO_REF.trim_start_matches('v')),
            Some(install_command(path)),
        );
    }
    let toolbase = p.toolbase.as_deref().unwrap_or("?");
    let mut text = format!("hylo {hylo} · toolbase {toolbase}");
    if let Some(tt) = &p.tooltrace {
        text.push_str(&format!(" · tooltrace {tt}"));
    }
    (true, text, None)
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_python_is_supported_between_the_toolkits_bounds() {
        use std::cmp::Ordering::*;
        assert_eq!(super::supported("3.11.9"), Less);
        assert_eq!(super::supported(&format!("{}.0", super::PYTHON_MIN)), Equal);
        if !super::PYTHON_BELOW.is_empty() {
            assert_eq!(super::supported(&format!("{}.0", super::PYTHON_BELOW)), Greater);
            let p = super::Probe { python: format!("{}.2", super::PYTHON_BELOW), hylo: Some("9.9.9".into()), toolbase: Some("9.9.9".into()), tooltrace: None, yaml: Some("6".into()) };
            let (ok, text, _) = super::judge("/x/bin/python3", Some(&p));
            assert!(!ok && text.contains("is too new"), "{text}");
        }
    }

    use super::*;
    use std::os::unix::fs::PermissionsExt;
    use std::sync::atomic::{AtomicU32, Ordering};

    fn dir(name: &str) -> PathBuf {
        static N: AtomicU32 = AtomicU32::new(0);
        let d = std::env::temp_dir()
            .join(format!("phenomaton-native-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)))
            .join(name);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    /// A stand-in interpreter: a shell script named `python3` that prints `body`.
    fn fake(folder: &str, body: &str) -> PathBuf {
        let d = dir(folder).join("bin");
        std::fs::create_dir_all(&d).unwrap();
        let p = d.join("python3");
        std::fs::write(&p, format!("#!/bin/sh\n{body}\n")).unwrap();
        std::fs::set_permissions(&p, std::fs::Permissions::from_mode(0o755)).unwrap();
        p
    }

    const COMPLETE: &str = "echo 'PROBE python 3.12.4'; echo 'PROBE hylo 9.9.9'; echo 'PROBE toolbase 0.18.0'; echo 'PROBE tooltrace -'; echo 'PROBE yaml 6.0.2'";

    #[test]
    fn a_complete_python_is_ready() {
        let py = fake("env one", COMPLETE);                 // a folder with a space in its name
        assert!(py.to_string_lossy().contains(' '));
        let p = probe(&py).expect("an answer");
        assert_eq!(p, Probe { python: "3.12.4".into(), hylo: Some("9.9.9".into()), toolbase: Some("0.18.0".into()), tooltrace: None, yaml: Some("6.0.2".into()) });
        let (ok, text, fix) = judge(&py.to_string_lossy(), Some(&p));
        assert!(ok && fix.is_none());
        assert_eq!(text, "hylo 9.9.9 · toolbase 0.18.0");
        // the folder of the environment stands for its interpreter
        assert_eq!(interpreter(&py.parent().unwrap().parent().unwrap().to_string_lossy()).unwrap(), py);
    }

    #[test]
    fn the_probe_gets_a_fixed_argument_vector_and_an_empty_folder() {
        let py = fake("args", "printf '%s|' \"$@\" > \"$(dirname \"$0\")/args\"; pwd > \"$(dirname \"$0\")/cwd\"; ls -A > \"$(dirname \"$0\")/ls\"; echo 'PROBE python 3.13.0'");
        assert!(probe(&py).is_some());
        let args = std::fs::read_to_string(py.parent().unwrap().join("args")).unwrap();
        assert_eq!(args, format!("-E|-c|{PROGRAM}|"));
        assert_eq!(std::fs::read_to_string(py.parent().unwrap().join("ls")).unwrap(), "");
        let cwd = std::fs::read_to_string(py.parent().unwrap().join("cwd")).unwrap();
        assert!(!Path::new(cwd.trim()).exists(), "the folder it ran in is gone");
    }

    #[test]
    fn missing_packages_old_pythons_and_old_hylos_say_what_and_how() {
        let py = fake("missing", "echo 'PROBE python 3.12.1'; echo 'PROBE hylo -'; echo 'PROBE toolbase 0.17.0'; echo 'PROBE tooltrace -'; echo 'PROBE yaml -'");
        let path = py.to_string_lossy().into_owned();
        let (ok, text, fix) = judge(&path, probe(&py).as_ref());
        assert!(!ok);
        assert_eq!(text, "Python 3.12.1; no hylo");
        let fix = fix.unwrap();
        assert!(fix.starts_with(&format!("\"{path}\" -m pip install --upgrade \"hylo[claude_agent,toolbase,env] @ git+https://github.com/{HYLO_REPOSITORY}@{HYLO_REF}\"")), "{fix}");
        assert!(fix.ends_with(&format!("\"toolbase=={TOOLBASE_VERSION}\"")), "{fix}");

        let old = fake("old", "echo 'PROBE python 3.11.9'; echo 'PROBE hylo 9.9.9'; echo 'PROBE toolbase 1.0.0'; echo 'PROBE tooltrace -'; echo 'PROBE yaml 6'");
        let (ok, text, fix) = judge(&old.to_string_lossy(), probe(&old).as_ref());
        assert!(!ok && text.starts_with("Python 3.11.9 is too old") && text.contains(PYTHON_MIN), "{text}");
        let fix = fix.unwrap();
        assert!(fix.starts_with(&format!("python{PYTHON_MIN} -m venv \"$HOME/phenomaton-env\" && \"$HOME/phenomaton-env/bin/python\" -m pip install")), "{fix}");

        let older = fake("older", "echo 'PROBE python 3.13.1'; echo 'PROBE hylo 0.0.1'; echo 'PROBE toolbase 0.18.0'; echo 'PROBE tooltrace -'; echo 'PROBE yaml 6'");
        let (ok, text, fix) = judge(&older.to_string_lossy(), probe(&older).as_ref());
        assert!(!ok && text == format!("hylo 0.0.1 is older than {}, which this app needs", HYLO_REF.trim_start_matches('v')) && fix.is_some(), "{text}");
        // a development version of the release itself counts as it
        let dev = Probe { python: "3.12.0".into(), hylo: Some(format!("{}.dev3", HYLO_REF.trim_start_matches('v'))), toolbase: Some("0.18.0".into()), tooltrace: Some("0.3.0".into()), yaml: Some("6".into()) };
        let (ok, text, _) = judge("/x/python3", Some(&dev));
        assert!(ok && text.ends_with(" · tooltrace 0.3.0"), "{text}");
    }

    #[test]
    fn garbage_a_failure_and_a_hang_are_no_answer() {
        for body in [
            "echo hello",                                                  // not the probe's lines
            "echo 'PROBE python three'",                                   // a version that is not one
            "echo 'PROBE python 3.12.0'; echo 'PROBE hylo $(rm -rf /)'",   // a value that is not a version
            "echo 'PROBE python 3.12.0'; echo 'PROBE python 3.13.0'",      // said twice
            "echo 'PROBE python 3.12.0'; echo 'PROBE evil 1'",             // a name not asked for
            "echo 'PROBE python 3.12.0'; exit 3",                          // failed
            "head -c 100000 /dev/zero | tr '\\0' 'x'",                     // far too much
        ] {
            assert_eq!(probe(&fake("garbage", body)), None, "{body}");
        }
        let start = Instant::now();
        assert_eq!(probe(&fake("hangs", "sleep 60")), None);
        assert!(start.elapsed() < TIMEOUT + Duration::from_secs(2), "{:?}", start.elapsed());
    }

    #[test]
    fn only_an_interpreter_by_its_full_path_is_accepted() {
        let py = fake("ok", COMPLETE);
        assert_eq!(interpreter(&py.to_string_lossy()).unwrap(), py);
        let named = |name: &str, mode: u32| {
            let p = dir("named").join(name);
            std::fs::write(&p, "#!/bin/sh\n").unwrap();
            std::fs::set_permissions(&p, std::fs::Permissions::from_mode(mode)).unwrap();
            p.to_string_lossy().into_owned()
        };
        for good in ["python", "python3", "python3.12"] {
            assert!(interpreter(&named(good, 0o755)).is_ok(), "{good}");
        }
        for bad in ["bash", "python3.12-config", "pythonw", "python2.7", "ipython3"] {
            assert!(interpreter(&named(bad, 0o755)).is_err(), "{bad}");
        }
        assert!(interpreter(&named("python3", 0o644)).unwrap_err().contains("not executable"));
        for bad in ["python3", "relative/bin/python3", "", "/no/such/python3", "/tmp/x\n/python3"] {
            assert!(interpreter(bad).is_err(), "{bad:?}");
        }
        assert!(interpreter(&dir("empty env").to_string_lossy()).is_err());
    }

    #[test]
    fn versions_and_shortening() {
        assert_eq!(numbers("0.4.5"), Some((0, 4, 5)));
        assert_eq!(numbers("v0.4.4"), Some((0, 4, 4)));
        assert_eq!(numbers("0.4.5.dev1"), Some((0, 4, 5)));
        assert_eq!(numbers("1.2"), Some((1, 2, 0)));
        assert_eq!(numbers("?"), None);
        assert_eq!(shorten("/Users/someone/.venv/bin/python", Some("/Users/someone")), "~/.venv/bin/python");
        assert_eq!(shorten("/Users/someoneelse/bin/python", Some("/Users/someone")), "/Users/someoneelse/bin/python");
        let long = "/Users/someone/miniconda3/envs/a-very-long-environment-name/bin/python3.12";
        assert_eq!(shorten(long, Some("/Users/someone")), "…/envs/a-very-long-environment-name/bin/python3.12");
        assert_eq!(quote("/a \"b\"/$x`y`"), "\"/a \\\"b\\\"/\\$x\\`y\\`\"");
    }
}
