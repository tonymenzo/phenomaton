//! After an update, the previous versions' images go (about 9 GB each).
//!
//! Only once this version's hub has started (so a failed download or start
//! leaves the old image to go back to), in the background, with Podman or
//! Docker. Touched are images of this app only, by the names `setup.rs` gives
//! them (the published image's repository, and the image built on this
//! machine, which Podman lists as `localhost/...`), with a tag that is a plain
//! `X.Y.Z` strictly older than this app's version. Never this version or a
//! newer one, never a tag with anything after the numbers (a developer's
//! `0.13.2-next` is theirs), never an image named by PHENOMATON_IMAGE, never
//! an Apptainer file.
//!
//! The listing is the runtime's own (`images --format`); each image goes by
//! `rmi <repository:tag>` with no `--force`, one at a time, each with a time
//! limit, so the runtime itself refuses one a container uses. Any refusal or
//! failure is silent, and tried again at a later start. With several tags on
//! one image, `rmi` only takes the tag away. `PHENOMATON_KEEP_IMAGES=1`
//! (app.env or the environment) keeps them all.

use std::io::Read;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

use crate::setup;

pub const LIST_TIMEOUT: Duration = Duration::from_secs(30);
pub const REMOVE_TIMEOUT: Duration = Duration::from_secs(300);
/// What `images` is asked for: one line per image name, tab separated.
pub const FORMAT: &str = "{{.Repository}}\t{{.Tag}}\t{{.Size}}";
const FILE: &str = "images-removed.json";

/// The names this app's images go by: `setup.rs`'s, without their tags.
pub fn repositories() -> Vec<String> {
    let repo = |r: &str| r.rsplit_once(':').map(|(name, _)| name.to_string()).unwrap_or_else(|| r.to_string());
    let (published, local) = (repo(setup::DEFAULT_IMAGE), repo(setup::LOCAL_IMAGE));
    vec![published, format!("localhost/{local}"), local]
}

/// A tag that is three plain numbers, and those numbers.
fn plain(tag: &str) -> Option<(u64, u64, u64)> {
    let parts: Vec<&str> = tag.split('.').collect();
    let number = |p: &&str| !p.is_empty() && p.len() <= 9 && p.chars().all(|c| c.is_ascii_digit()) && !(p.len() > 1 && p.starts_with('0'));
    if parts.len() != 3 || !parts.iter().all(number) {
        return None;
    }
    Some((parts[0].parse().ok()?, parts[1].parse().ok()?, parts[2].parse().ok()?))
}

/// A size as a listing prints it ("12.9 GB", "12.9GB", "870 MB", "1.2kB"), in bytes.
pub fn bytes(size: &str) -> Option<u64> {
    let s = size.trim();
    let split = s.find(|c: char| c.is_ascii_alphabetic())?;
    let (num, unit) = s.split_at(split);
    let num: f64 = num.trim().parse().ok().filter(|n: &f64| n.is_finite() && *n >= 0.0)?;
    let scale = match unit.trim() {
        "B" => 1.0,
        "kB" | "KB" => 1e3,
        "MB" => 1e6,
        "GB" => 1e9,
        "TB" => 1e12,
        _ => return None,
    };
    Some((num * scale) as u64)
}

/// The images to remove from a listing (`repository<TAB>tag<TAB>size` lines):
/// one of `repos`, a plain tag older than `current`, not one of `keep`. Each
/// once, with its size when the listing gave one.
pub fn stale(listing: &str, repos: &[String], current: &str, keep: &[String]) -> Vec<(String, Option<u64>)> {
    let Some(ours) = current.split(['-', '+']).next().and_then(plain) else { return Vec::new() };
    let mut out: Vec<(String, Option<u64>)> = Vec::new();
    for line in listing.lines() {
        let cols: Vec<&str> = line.split('\t').collect();
        if cols.len() < 2 {
            continue;
        }
        let (repo, tag) = (cols[0].trim(), cols[1].trim());
        let reference = format!("{repo}:{tag}");
        let kept = keep.iter().any(|k| k == &reference || k.strip_prefix("localhost/").is_some_and(|k| k == reference) || reference.strip_prefix("localhost/").is_some_and(|r| r == k));
        let older = plain(tag).is_some_and(|v| v < ours);
        if repos.iter().any(|r| r == repo) && older && !kept && !out.iter().any(|(r, _)| r == &reference) {
            out.push((reference, cols.get(2).and_then(|s| bytes(s))));
        }
    }
    out
}

/// Run `program args` with a time limit, in a process group of its own that goes
/// whole when the time is up. `Some(stdout)` when it ended well.
pub fn run(program: &Path, args: &[&str], limit: Duration) -> Option<String> {
    let mut cmd = Command::new(program);
    cmd.args(args).env("PATH", crate::search_path()).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    let mut child = cmd.spawn().ok()?;
    let mut stdout = child.stdout.take()?;
    let reader = std::thread::spawn(move || {
        let mut buf = Vec::new();
        let _ = (&mut stdout).take(1_000_000).read_to_end(&mut buf);
        buf
    });
    let start = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) if start.elapsed() < limit => std::thread::sleep(Duration::from_millis(50)),
            _ => {
                crate::kill_group(child.id(), true);
                let _ = child.wait();
                break None;
            }
        }
    };
    let out = reader.join().ok()?;
    status?.success().then(|| String::from_utf8_lossy(&out).into_owned())
}

/// What was removed at the last start, for the start page to say once.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq, Default)]
pub struct Removed {
    pub tags: Vec<String>,
    /// The listing's sizes added up; none when one was not given.
    pub bytes: Option<u64>,
}

/// List, choose, remove; what went. `runtime` is podman or docker.
pub fn remove_old(runtime: &Path, current: &str, keep: &[String]) -> Removed {
    remove_old_within(runtime, current, keep, LIST_TIMEOUT, REMOVE_TIMEOUT)
}

pub fn remove_old_within(runtime: &Path, current: &str, keep: &[String], list: Duration, remove: Duration) -> Removed {
    let Some(listing) = run(runtime, &["images", "--format", FORMAT], list) else { return Removed::default() };
    let mut removed = Removed { tags: Vec::new(), bytes: Some(0) };
    for (reference, size) in stale(&listing, &repositories(), current, keep) {
        if run(runtime, &["rmi", &reference], remove).is_some() {
            eprintln!("images: removed {reference}");
            removed.tags.push(reference.rsplit_once(':').map(|(_, t)| t.to_string()).unwrap_or_default());
            removed.bytes = removed.bytes.zip(size).map(|(a, b)| a + b);
        } else {
            eprintln!("images: {reference} was not removed (in use, or the runtime refused); tried again at a later start");
        }
    }
    removed.tags.sort();
    removed.tags.dedup();
    if removed.tags.is_empty() {
        removed.bytes = None;
    }
    removed
}

/// Keep what was removed for the start page; added to what it has not said yet.
pub fn remember(dir: &Path, removed: &Removed) {
    if removed.tags.is_empty() {
        return;
    }
    let mut all = take_peek(dir).unwrap_or_default();
    all.tags.extend(removed.tags.iter().cloned());
    all.tags.sort();
    all.tags.dedup();
    all.bytes = if all.tags.len() == removed.tags.len() { removed.bytes } else { all.bytes.zip(removed.bytes).map(|(a, b)| a + b) };
    if std::fs::create_dir_all(dir).is_ok() {
        if let Ok(text) = serde_json::to_string(&all) {
            let tmp = dir.join(format!("{FILE}.{}", std::process::id()));
            if std::fs::write(&tmp, text).is_ok() && std::fs::rename(&tmp, dir.join(FILE)).is_err() {
                let _ = std::fs::remove_file(&tmp);
            }
        }
    }
}

fn take_peek(dir: &Path) -> Option<Removed> {
    let file = dir.join(FILE);
    let meta = std::fs::metadata(&file).ok().filter(|m| m.is_file() && m.len() < 4096)?;
    let _ = meta;
    let removed: Removed = serde_json::from_str(&std::fs::read_to_string(file).ok()?).ok()?;
    removed.tags.iter().all(|t| plain(t).is_some()).then_some(removed)
}

/// What was removed and not yet said; said once, so it is forgotten as it is read.
pub fn take(dir: &Path) -> Option<Removed> {
    let found = take_peek(dir);
    let _ = std::fs::remove_file(dir.join(FILE));
    found.filter(|r| !r.tags.is_empty())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn repos() -> Vec<String> {
        vec!["ghcr.io/owner/phenomaton".into(), "localhost/phenomaton".into(), "phenomaton".into()]
    }

    #[test]
    fn the_names_are_setups() {
        let r = repositories();
        assert_eq!(r[0], setup::DEFAULT_IMAGE.rsplit_once(':').unwrap().0);
        assert_eq!(r[1], format!("localhost/{}", setup::LOCAL_IMAGE.rsplit_once(':').unwrap().0));
        assert_eq!(r[2], setup::LOCAL_IMAGE.rsplit_once(':').unwrap().0);
    }

    #[test]
    fn only_older_plain_versions_of_this_apps_images() {
        let listing = [
            "ghcr.io/owner/phenomaton\t0.13.1\t12.9 GB",     // yes
            "ghcr.io/owner/phenomaton\t0.12.0\t12.1GB",      // yes (Docker's spelling)
            "localhost/phenomaton\t0.13.0\t13 GB",           // yes: built here (Podman's name)
            "phenomaton\t0.11.9\t870 MB",                    // yes: built here (Docker's name)
            "ghcr.io/owner/phenomaton\t0.13.2\t12.9 GB",     // this version
            "localhost/phenomaton\t0.13.2\t12.9 GB",         // this version, built here
            "ghcr.io/owner/phenomaton\t0.14.0\t12.9 GB",     // newer
            "ghcr.io/owner/phenomaton\t0.13.1-next\t1 GB",   // a suffix: someone's
            "localhost/phenomaton\t0.13.2-released\t1 GB",
            "ghcr.io/owner/phenomaton\tlatest\t1 GB",
            "ghcr.io/owner/phenomaton\t<none>\t1 GB",        // a digest with no tag
            "<none>\t<none>\t1 GB",
            "ghcr.io/owner/phenomaton-nightly\t0.10.0\t1 GB",    // another repository
            "ghcr.io/other/phenomaton\t0.10.0\t1 GB",
            "localhost/my-phenomaton\t0.10.0\t1 GB",
            "docker.io/library/phenomaton\t0.1.0\t1 GB",
            "ghcr.io/owner/phenomaton\t0.9\t1 GB",           // not three numbers
            "ghcr.io/owner/phenomaton\t00.1.0\t1 GB",
            "ghcr.io/owner/phenomaton\t0.13.0\t2 GB",        // named in the settings
            "ghcr.io/owner/phenomaton\t0.13.1\t12.9 GB",     // listed twice
            "not a listing line",
        ]
        .join("\n");
        let keep = vec!["ghcr.io/owner/phenomaton:0.13.0".to_string()];
        let got: Vec<(String, Option<u64>)> = stale(&listing, &repos(), "0.13.2", &keep);
        assert_eq!(
            got,
            vec![
                ("ghcr.io/owner/phenomaton:0.13.1".to_string(), Some(12_900_000_000)),
                ("ghcr.io/owner/phenomaton:0.12.0".to_string(), Some(12_100_000_000)),
                ("localhost/phenomaton:0.13.0".to_string(), Some(13_000_000_000)),
                ("phenomaton:0.11.9".to_string(), Some(870_000_000)),
            ]
        );
        // an image named by its local name in the settings keeps both spellings
        let keep = vec!["phenomaton:0.13.0".to_string()];
        assert!(!stale(&listing, &repos(), "0.13.2", &keep).iter().any(|(r, _)| r == "localhost/phenomaton:0.13.0"));
        // a development build of a version: only strictly older ones go
        assert!(stale(&listing, &repos(), "0.13.1-dev", &[]).iter().all(|(r, _)| !r.ends_with(":0.13.1")));
        assert!(stale(&listing, &repos(), "not a version", &[]).is_empty());
        assert_eq!(bytes("12.9 GB"), Some(12_900_000_000));
        assert_eq!(bytes("1.2kB"), Some(1200));
        assert_eq!(bytes("big"), None);
        assert_eq!(bytes("3 parsecs"), None);
    }
}
