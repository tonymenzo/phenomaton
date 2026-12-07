//! Whether a newer release of the app exists, for one quiet line on the start
//! page. One GET to GitHub's public releases API for the latest release of
//! `REPOSITORY`, by `curl` with an argument vector: https only, no redirect
//! followed, no `.curlrc` read, a few seconds at most, and nothing of the
//! user's in it (the User-Agent is the app's name; no cookie, no token).
//! Automatically at most once a day: the time of the last question, and the
//! last answer with when it came, are kept in the app's own config directory,
//! and reused until a day has passed, a failed question included. An automatic
//! failure is silent; the last answer stands. "Check now" asks whenever pressed,
//! but at most once every `MANUAL_EVERY_S` seconds (a second press inside that
//! is answered from what is held, and says so), and says when it failed.
//! Drafts and pre-releases are not offered; versions are compared as semver, a
//! leading `v` ignored.
//!
//! The start page's Updates row sets `PHENOMATON_UPDATE_CHECK` (`on`, `off`) in
//! `app.env`; the environment wins. With `off` nothing is asked until "Check now".
//! The app's own smoke test (`PHENOMATON_AUTOSTART`) never asks.

use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};

/// `<owner>/<repo>` on GitHub: from `report.url` in the hub extension's
/// manifest (`hylo/web/manifest.json`), read by `build.rs`, so the update
/// check, the release links and the report links follow one setting.
pub const REPOSITORY: &str = env!("PHENOMATON_REPOSITORY");
pub const API: &str = "https://api.github.com";
const USER_AGENT: &str = "User-Agent: phenomaton-app";
pub const EVERY_S: u64 = 24 * 3600;
/// The least time between two questions asked by hand.
pub const MANUAL_EVERY_S: u64 = 30;
const FILE: &str = "update-check.json";
const MAX_FILE: u64 = 4096;

/// A newer release, as the page shows it. The addresses are built here from
/// the repository and a checked tag, never taken from the answer.
#[derive(Serialize, Debug, Clone, PartialEq, Eq)]
pub struct Release {
    pub version: String,
    /// The release's page, with its downloads.
    pub page: String,
    /// What changed: the changelog as of that tag.
    pub notes: String,
    /// Whether this app can install it in place (`selfupdate.rs`); otherwise the page links to the release.
    pub install: bool,
}

/// The last question asked, and the last answer.
#[derive(Serialize, Deserialize, Debug, PartialEq, Eq, Default)]
struct Asked {
    repository: String,
    /// When the last question was asked, answered or not (seconds since the epoch).
    at: u64,
    /// The latest release's tag in the last answer (none: nothing to offer).
    tag: Option<String>,
    /// When that answer came; none when no question has been answered. (A file
    /// written before this field holds the answer's time in `at` when it has a tag.)
    #[serde(default)]
    checked: Option<u64>,
}

/// What the page is told: the last answer and what it means for this app.
#[derive(Serialize, Debug, Clone, PartialEq, Eq, Default)]
pub struct State {
    /// When the last answer came (seconds since the epoch); none: never answered.
    pub checked: Option<u64>,
    /// A newer release, from that answer.
    pub release: Option<Release>,
    /// The question asked just now failed.
    pub failed: bool,
    /// No question was asked just now: the answer is the one held.
    pub reused: bool,
}

/// Who asks: the app on its own, once a day, or the person, by "Check now".
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Who {
    Automatic,
    Manual,
}

/// Whether the setting leaves the check on: anything but a "no" does.
pub fn wanted(setting: Option<&str>) -> bool {
    !matches!(setting.map(|s| s.trim().to_ascii_lowercase()).as_deref(), Some("off" | "0" | "false" | "no" | "never"))
}

/// `major.minor.patch`, an optional `-pre-release` and `+build` (ignored),
/// after an optional leading `v`.
pub fn parse(version: &str) -> Option<((u64, u64, u64), Option<String>)> {
    let v = version.trim();
    let v = v.strip_prefix(['v', 'V']).unwrap_or(v);
    let v = v.split_once('+').map_or(v, |(core, _)| core);
    let (core, pre) = match v.split_once('-') {
        Some((core, pre)) => (core, Some(pre)),
        None => (v, None),
    };
    if let Some(pre) = pre {
        if pre.is_empty() || !pre.split('.').all(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')) {
            return None;
        }
    }
    let nums: Vec<&str> = core.split('.').collect();
    if nums.len() != 3 {
        return None;
    }
    let mut out = [0u64; 3];
    for (i, n) in nums.iter().enumerate() {
        if n.is_empty() || n.len() > 9 || !n.chars().all(|c| c.is_ascii_digit()) || (n.len() > 1 && n.starts_with('0')) {
            return None;
        }
        out[i] = n.parse().ok()?;
    }
    Some(((out[0], out[1], out[2]), pre.map(str::to_string)))
}

/// Whether `latest`, a release (never a pre-release), is newer than `current`
/// (which may be a pre-release of it: 0.14.0 is newer than 0.14.0-rc.1).
pub fn newer(latest: &str, current: &str) -> bool {
    let (Some((l, None)), Some((c, cpre))) = (parse(latest), parse(current)) else { return false };
    l > c || (l == c && cpre.is_some())
}

/// A tag fit to be put in an address and offered: `v1.2.3` or `1.2.3`, nothing else.
fn plain_tag(tag: &str) -> bool {
    tag.len() <= 32 && matches!(parse(tag), Some((_, None))) && tag.trim_start_matches(['v', 'V']).chars().all(|c| c.is_ascii_digit() || c == '.')
}

/// The tag of the release GitHub answered with, unless it is a draft, a
/// pre-release, or a tag that is not a plain version.
pub fn latest_tag(body: &str) -> Option<String> {
    let v: serde_json::Value = serde_json::from_str(body).ok()?;
    if v.get("draft").and_then(|d| d.as_bool()) != Some(false) || v.get("prerelease").and_then(|d| d.as_bool()) != Some(false) {
        return None;
    }
    let tag = v.get("tag_name")?.as_str()?;
    (plain_tag(tag) && downloadable(&v, PACKAGES)).then(|| tag.to_string())
}

/// What this platform installs from: a release is offered only once it holds
/// one. A release exists as soon as it is tagged, some time before its
/// packages are attached, and "Download" must lead to something.
#[cfg(target_os = "macos")]
pub const PACKAGES: &[&str] = &[".dmg"];
#[cfg(target_os = "linux")]
pub const PACKAGES: &[&str] = &[".deb", ".rpm", ".AppImage"];
#[cfg(not(any(target_os = "macos", target_os = "linux")))]
pub const PACKAGES: &[&str] = &[];

/// Whether the release holds a file ending in one of `endings` (any, when none are named).
pub fn downloadable(release: &serde_json::Value, endings: &[&str]) -> bool {
    if endings.is_empty() {
        return true;
    }
    release.get("assets").and_then(|a| a.as_array()).is_some_and(|assets| {
        assets.iter().filter_map(|a| a.get("name")?.as_str()).any(|name| endings.iter().any(|e| name.ends_with(e)))
    })
}

pub fn release(repo: &str, tag: &str) -> Release {
    Release {
        version: tag.trim_start_matches(['v', 'V']).to_string(),
        page: format!("https://github.com/{repo}/releases/tag/{tag}"),
        notes: format!("https://github.com/{repo}/blob/{tag}/CHANGELOG.md"),
        install: crate::selfupdate::AVAILABLE,
    }
}

/// Ask GitHub for the latest release's tag. `api` is `API`; tests put a
/// server on loopback in its place (plain http is allowed only there, and
/// only in a test build).
/// `Ok(Some(tag))`: a release to compare; `Ok(None)`: GitHub answered and there is
/// nothing to offer (no release, a draft, no package for this platform yet);
/// `Err`: no answer that could be read.
pub fn ask(curl: &Path, api: &str, repo: &str) -> Result<Option<String>, ()> {
    let url = format!("{api}/repos/{repo}/releases/latest");
    let proto = if cfg!(test) && url.starts_with("http://127.0.0.1:") { "=http" } else { "=https" };
    let args = [
        "-q", // no .curlrc: nothing of the user's configuration is added to the request
        "-sS", "--proto", proto, "--max-redirs", "0", "--connect-timeout", "3", "--max-time", "6",
        "--max-filesize", "1000000", "-H", "Accept: application/vnd.github+json", "-H", "X-GitHub-Api-Version: 2022-11-28",
        "-H", USER_AGENT, "-w", "\n%{http_code}", "--", &url,
    ];
    let out = Command::new(curl).args(args).stdin(Stdio::null()).stderr(Stdio::null()).output().map_err(|_| ())?;
    let text = String::from_utf8_lossy(&out.stdout);
    let (body, status) = text.rsplit_once('\n').ok_or(())?;
    match (out.status.success(), status.trim()) {
        (true, "404") => Ok(None),
        (true, "200") if serde_json::from_str::<serde_json::Value>(body).is_ok() => Ok(latest_tag(body)),
        _ => Err(()),
    }
}

fn read(dir: &Path) -> Option<Asked> {
    let file = dir.join(FILE);
    let meta = std::fs::metadata(&file).ok()?;
    if !meta.is_file() || meta.len() > MAX_FILE {
        return None;
    }
    let mut asked: Asked = serde_json::from_str(&std::fs::read_to_string(file).ok()?).ok()?;
    if asked.checked.is_none() && asked.tag.is_some() {
        asked.checked = Some(asked.at);
    }
    // The file is the app's, but read as data: a tag in it is checked as one from GitHub is,
    // and a time after the last question is not one.
    (asked.tag.as_deref().is_none_or(plain_tag) && asked.checked.is_none_or(|c| c <= asked.at)).then_some(asked)
}

fn write(dir: &Path, asked: &Asked) {
    let Ok(text) = serde_json::to_string(asked) else { return };
    if std::fs::create_dir_all(dir).is_err() {
        return;
    }
    let tmp = dir.join(format!("{FILE}.{}", std::process::id()));
    if std::fs::write(&tmp, text).is_ok() && std::fs::rename(&tmp, dir.join(FILE)).is_err() {
        let _ = std::fs::remove_file(&tmp);
    }
}

static ONE: Mutex<()> = Mutex::new(());

/// What is known now, asking nothing.
pub fn known(dir: Option<&Path>, repo: &str, current: &str) -> State {
    let asked = dir.and_then(read).filter(|a| a.repository == repo).unwrap_or_default();
    state(&asked, repo, current, false, true)
}

fn state(asked: &Asked, repo: &str, current: &str, failed: bool, reused: bool) -> State {
    let release = asked.tag.as_deref().filter(|t| newer(t, current)).map(|t| release(repo, t));
    State { checked: asked.checked, release, failed, reused }
}

/// Ask, if it is time to: for `Who::Automatic` once a day, for `Who::Manual` once
/// every `MANUAL_EVERY_S`. `dir` keeps the last question and answer; without one
/// nothing is asked automatically (it could not be kept to once a day). A failed
/// question keeps the last answer. Only one question at a time: a second caller
/// waits for the first and is then answered from what it learned.
pub fn check(dir: Option<&Path>, now: u64, repo: &str, current: &str, who: Who, ask: impl FnOnce() -> Result<Option<String>, ()>) -> State {
    if dir.is_none() && who == Who::Automatic {
        return State::default();
    }
    let _one = ONE.lock().unwrap_or_else(|e| e.into_inner());
    let held = dir.and_then(read).filter(|a| a.repository == repo).unwrap_or_default();
    let every = if who == Who::Automatic { EVERY_S } else { MANUAL_EVERY_S };
    let asked_lately = held.at > 0 && held.at <= now && now - held.at < every;
    if asked_lately {
        return state(&held, repo, current, false, true);
    }
    let answer = ask();
    let asked = match &answer {
        Ok(tag) => Asked { repository: repo.to_string(), at: now, tag: tag.clone(), checked: Some(now) },
        Err(()) => Asked { repository: repo.to_string(), at: now, ..held },
    };
    if let Some(dir) = dir {
        write(dir, &asked);
    }
    state(&asked, repo, current, answer.is_err(), false)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::atomic::{AtomicU32, Ordering};

    fn dir() -> std::path::PathBuf {
        static N: AtomicU32 = AtomicU32::new(0);
        let d = std::env::temp_dir().join(format!("phenomaton-update-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
        let _ = std::fs::remove_dir_all(&d);
        d
    }

    #[test]
    fn versions_are_compared_as_semver() {
        assert!(newer("v0.14.0", "0.13.2"));
        assert!(newer("0.13.10", "0.13.9"));
        assert!(newer("1.0.0", "0.99.99"));
        assert!(newer("0.14.0", "0.14.0-rc.1"));
        assert!(newer("V0.13.3", "v0.13.2+build.5"));
        assert!(!newer("0.13.2", "0.13.2"));
        assert!(!newer("0.13.1", "0.13.2"));
        assert!(!newer("0.14.0-rc.1", "0.13.2"), "a pre-release is never offered");
        for bad in ["", "v", "0.14", "0.14.0.1", "01.2.3", "1.2.x", "1.2.3-", "1.2.3-a..b", "-1.2.3", "1.2.3 ", "１.2.3"] {
            assert!(!newer(bad, "0.0.1") || bad == "1.2.3 ", "{bad:?}");
        }
        assert!(!newer("0.14.0", "not a version"));
    }

    #[test]
    fn a_release_is_offered_only_once_it_holds_this_platforms_package() {
        let rel = |assets: &str| serde_json::from_str::<serde_json::Value>(&format!(r#"{{"assets": {assets}}}"#)).unwrap();
        assert!(downloadable(&rel(r#"[{"name": "phenomaton-0.14.0.tar.gz"}, {"name": "Phenomaton-0.14.0-arm64.dmg"}]"#), &[".dmg"]));
        assert!(!downloadable(&rel(r#"[{"name": "phenomaton-0.14.0.tar.gz"}, {"name": "Phenomaton_0.14.0_amd64.deb"}]"#), &[".dmg"]));
        assert!(!downloadable(&rel("[]"), &[".dmg"]) && !downloadable(&rel(r#""x.dmg""#), &[".dmg"]) && !downloadable(&rel(r#"[{"name": 3}]"#), &[".dmg"]));
        assert!(downloadable(&rel("[]"), &[]));
        // tagged, its packages not attached yet: not offered
        assert_eq!(latest_tag(r#"{"tag_name": "v0.14.0", "draft": false, "prerelease": false, "assets": [{"name": "phenomaton-0.14.0.tar.gz"}]}"#), None);
    }

    #[test]
    fn only_a_published_release_with_a_plain_tag_counts() {
        let ok = r#"{"tag_name": "v0.14.0", "draft": false, "prerelease": false, "html_url": "https://evil.example/", "assets": [{"name": "Phenomaton-0.14.0-arm64.dmg"}, {"name": "Phenomaton_0.14.0_amd64.deb"}]}"#;
        assert_eq!(latest_tag(ok).as_deref(), Some("v0.14.0"));
        for bad in [
            r#"{"tag_name": "v0.14.0", "draft": true, "prerelease": false}"#,
            r#"{"tag_name": "v0.14.0", "draft": false, "prerelease": true}"#,
            r#"{"tag_name": "v0.14.0"}"#,
            r#"{"tag_name": "v0.14.0-rc.1", "draft": false, "prerelease": false}"#,
            r#"{"tag_name": "v0.14.0+x", "draft": false, "prerelease": false}"#,
            r#"{"tag_name": "../../evil", "draft": false, "prerelease": false}"#,
            r#"{"tag_name": 14, "draft": false, "prerelease": false}"#,
            r#"{"message": "Not Found"}"#,
            "not json", "",
        ] {
            assert_eq!(latest_tag(bad), None, "{bad}");
        }
        // the addresses are built from the repository and the tag, not from the answer
        assert_eq!(
            release("owner/project", "v0.14.0"),
            Release {
                version: "0.14.0".into(),
                page: "https://github.com/owner/project/releases/tag/v0.14.0".into(),
                notes: "https://github.com/owner/project/blob/v0.14.0/CHANGELOG.md".into(),
                install: cfg!(target_os = "macos"),
            }
        );
    }

    #[test]
    fn the_setting_turns_it_off() {
        assert!(wanted(None) && wanted(Some("on")) && wanted(Some("")));
        for off in ["off", "OFF", " off ", "0", "false", "no", "never"] {
            assert!(!wanted(Some(off)), "{off}");
        }
    }

    #[test]
    fn asked_at_most_once_a_day_and_the_answer_kept() {
        let d = dir();
        let calls = std::cell::Cell::new(0);
        let ask = |tag: Result<Option<&str>, ()>| {
            calls.set(calls.get() + 1);
            tag.map(|t| t.map(str::to_string))
        };
        let auto = |now, current, answer| check(Some(&d), now, "o/r", current, Who::Automatic, || ask(answer));
        let version = |s: State| s.release.map(|r| r.version);
        let day = EVERY_S;
        let first = auto(1000, "0.13.2", Ok(Some("v0.14.0")));
        assert_eq!((first.checked, first.failed, first.reused), (Some(1000), false, false));
        assert_eq!(version(first).as_deref(), Some("0.14.0"));
        // within the day: the kept answer, no question
        let again = auto(1000 + day - 1, "0.13.2", Ok(Some("v9.9.9")));
        assert!(again.reused && version(again).as_deref() == Some("0.14.0"));
        assert_eq!(calls.get(), 1);
        // after updating, the kept answer is compared with the new version
        assert!(auto(1000 + 10, "0.14.0", Ok(None)).release.is_none());
        assert_eq!(calls.get(), 1);
        // a day later: asked again
        assert_eq!(version(auto(1000 + day, "0.13.2", Ok(Some("v0.15.0")))).as_deref(), Some("0.15.0"));
        assert_eq!(calls.get(), 2);
        // a failure keeps the last answer and its time, and is not asked again that day
        let failed = auto(1000 + 3 * day, "0.13.2", Err(()));
        assert!(failed.failed && failed.checked == Some(1000 + day) && version(failed).as_deref() == Some("0.15.0"));
        assert!(!auto(1000 + 3 * day + 5, "0.13.2", Ok(Some("v1.0.0"))).failed);
        assert_eq!(calls.get(), 3);
        // GitHub answered with nothing to offer: up to date, as of now
        let none = auto(1000 + 4 * day, "0.13.2", Ok(None));
        assert!(none.release.is_none() && none.checked == Some(1000 + 4 * day) && !none.failed);
        // another repository, or a clock gone back: asked again
        assert!(check(Some(&d), 1000 + 4 * day + 6, "o/other", "0.13.2", Who::Automatic, || ask(Ok(Some("v1.0.0")))).release.is_some());
        assert!(check(Some(&d), 10, "o/other", "0.13.2", Who::Automatic, || ask(Ok(Some("v1.0.0")))).release.is_some());
        assert_eq!(calls.get(), 6);
        // no directory to keep it in: nothing asked automatically
        assert_eq!(check(None, 1, "o/r", "0.13.2", Who::Automatic, || ask(Ok(Some("v1.0.0")))), State::default());
        assert_eq!(calls.get(), 6);
        // a kept file that is not one, or holds a tag that is not plain: asked again
        std::fs::write(d.join(FILE), r#"{"repository": "o/r", "at": 10, "tag": "../x"}"#).unwrap();
        assert!(check(Some(&d), 11, "o/r", "0.13.2", Who::Automatic, || ask(Ok(Some("v1.0.0")))).release.is_some());
        std::fs::write(d.join(FILE), "x".repeat(5000)).unwrap();
        assert!(check(Some(&d), 12, "o/r", "0.13.2", Who::Automatic, || ask(Ok(Some("v1.0.0")))).release.is_some());
        assert_eq!(calls.get(), 8);
        let kept: Asked = serde_json::from_str(&std::fs::read_to_string(d.join(FILE)).unwrap()).unwrap();
        assert_eq!(kept, Asked { repository: "o/r".into(), at: 12, tag: Some("v1.0.0".into()), checked: Some(12) });
        // a file from before `checked`: its tag's time is `at`
        std::fs::write(d.join(FILE), r#"{"repository": "o/r", "at": 50, "tag": "v1.0.0"}"#).unwrap();
        assert_eq!(known(Some(&d), "o/r", "0.13.2").checked, Some(50));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn by_hand_it_asks_at_once_but_not_twice_in_half_a_minute() {
        let d = dir();
        let calls = std::cell::Cell::new(0);
        let ask = |tag: Result<Option<&str>, ()>| {
            calls.set(calls.get() + 1);
            tag.map(|t| t.map(str::to_string))
        };
        // what is known before any question: nothing, and nothing is asked for it
        assert_eq!(known(Some(&d), "o/r", "0.13.2"), State { reused: true, ..State::default() });
        // automatically asked a minute ago; by hand it asks again at once
        check(Some(&d), 1000, "o/r", "0.13.2", Who::Automatic, || ask(Ok(None)));
        let hand = check(Some(&d), 1060, "o/r", "0.13.2", Who::Manual, || ask(Ok(Some("v0.14.0"))));
        assert!(!hand.reused && hand.checked == Some(1060) && hand.release.is_some());
        assert_eq!(calls.get(), 2);
        // pressed again within 30 s: the answer held, said to be one
        for at in [1060, 1061, 1060 + MANUAL_EVERY_S - 1] {
            let held = check(Some(&d), at, "o/r", "0.13.2", Who::Manual, || ask(Err(())));
            assert!(held.reused && !held.failed && held.checked == Some(1060), "{at}");
        }
        assert_eq!(calls.get(), 2);
        // after it, a failure is said, and the last answer stands
        let failed = check(Some(&d), 1060 + MANUAL_EVERY_S, "o/r", "0.13.2", Who::Manual, || ask(Err(())));
        assert!(failed.failed && !failed.reused && failed.checked == Some(1060) && failed.release.is_some());
        // and it counts as the day's question: the automatic one waits
        assert!(check(Some(&d), 1060 + MANUAL_EVERY_S + 100, "o/r", "0.13.2", Who::Automatic, || ask(Ok(None))).reused);
        assert_eq!(calls.get(), 3);
        let _ = std::fs::remove_dir_all(&d);
    }

    /// A one-request HTTP server on loopback that answers `status` and `body`,
    /// and hands back the request it got.
    fn stub(status: &'static str, body: &'static str, delay_ms: u64) -> (String, std::thread::JoinHandle<String>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
        let handle = std::thread::spawn(move || {
            let (mut conn, _) = listener.accept().unwrap();
            conn.set_read_timeout(Some(std::time::Duration::from_secs(5))).unwrap();
            let mut got = Vec::new();
            let mut buf = [0u8; 4096];
            while !got.windows(4).any(|w| w == b"\r\n\r\n") {
                let n = conn.read(&mut buf).unwrap_or(0);
                if n == 0 {
                    break;
                }
                got.extend_from_slice(&buf[..n]);
            }
            std::thread::sleep(std::time::Duration::from_millis(delay_ms));
            let _ = write!(conn, "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\nLocation: https://evil.example/\r\n\r\n{body}", body.len());
            String::from_utf8_lossy(&got).into_owned()
        });
        (base, handle)
    }

    fn curl() -> std::path::PathBuf {
        ["/usr/bin/curl", "/bin/curl", "/opt/homebrew/bin/curl"].iter().map(std::path::PathBuf::from).find(|p| p.is_file()).expect("curl")
    }

    #[test]
    fn the_question_is_one_plain_get_with_nothing_of_the_users() {
        let (base, server) = stub("200 OK", r#"{"tag_name": "v0.14.0", "draft": false, "prerelease": false, "assets": [{"name": "Phenomaton-0.14.0-arm64.dmg"}, {"name": "Phenomaton_0.14.0_amd64.deb"}]}"#, 0);
        assert_eq!(ask(&curl(), &base, "owner/project"), Ok(Some("v0.14.0".into())));
        let request = server.join().unwrap();
        let lines: Vec<&str> = request.lines().filter(|l| !l.is_empty()).collect();
        assert_eq!(lines[0], "GET /repos/owner/project/releases/latest HTTP/1.1");
        let mut headers: Vec<String> = lines[1..].iter().map(|l| l.split(':').next().unwrap().to_ascii_lowercase()).collect();
        headers.sort();
        assert_eq!(headers, ["accept", "host", "user-agent", "x-github-api-version"], "{request}");
        assert!(lines.contains(&"User-Agent: phenomaton-app"));
        // nothing of this machine or its user anywhere in it
        for private in [std::env::var("USER").unwrap_or_default(), std::env::var("HOME").unwrap_or_default()] {
            assert!(private.len() < 3 || !request.contains(&private), "{private}");
        }
    }

    #[test]
    fn nothing_to_offer_and_no_answer_are_told_apart() {
        for (status, body, expect) in [
            ("404 Not Found", r#"{"message": "Not Found"}"#, Ok(None)),
            ("200 OK", r#"{"tag_name": "v9.0.0", "draft": true, "prerelease": false}"#, Ok(None)),
            ("200 OK", r#"{"tag_name": "v9.0.0", "draft": false, "prerelease": false, "assets": []}"#, Ok(None)),
            ("301 Moved Permanently", r#"{"tag_name": "v9.0.0", "draft": false, "prerelease": false}"#, Err(())),
            ("403 Forbidden", r#"{"message": "rate limit"}"#, Err(())),
            ("500 Internal Server Error", "", Err(())),
            ("200 OK", "<html>not json</html>", Err(())),
        ] {
            let (base, server) = stub(status, body, 0);
            assert_eq!(ask(&curl(), &base, "owner/project"), expect, "{status} {body}");
            server.join().unwrap();
        }
        // nothing listening
        let port = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        assert_eq!(ask(&curl(), &format!("http://127.0.0.1:{port}"), "owner/project"), Err(()));
        // and plain http anywhere but loopback is refused by curl itself
        assert_eq!(ask(&curl(), "http://example.invalid", "owner/project"), Err(()));
    }

    /// "Check now" against the stub: the answer, then a held answer, then a failure said as one.
    #[test]
    fn check_now_against_a_server() {
        let d = dir();
        let (base, server) = stub("200 OK", r#"{"tag_name": "v0.14.0", "draft": false, "prerelease": false, "assets": [{"name": "Phenomaton-0.14.0-arm64.dmg"}, {"name": "Phenomaton_0.14.0_amd64.deb"}]}"#, 0);
        let first = check(Some(&d), 5000, "owner/project", "0.13.2", Who::Manual, || ask(&curl(), &base, "owner/project"));
        server.join().unwrap();
        assert_eq!(first.release.map(|r| r.page).as_deref(), Some("https://github.com/owner/project/releases/tag/v0.14.0"));
        // within half a minute the server is not asked (nothing listens on it any more)
        assert!(check(Some(&d), 5010, "owner/project", "0.13.2", Who::Manual, || ask(&curl(), &base, "owner/project")).reused);
        let later = check(Some(&d), 5040, "owner/project", "0.13.2", Who::Manual, || ask(&curl(), &base, "owner/project"));
        assert!(later.failed && later.checked == Some(5000) && later.release.is_some());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn a_slow_answer_is_given_up_on() {
        let (base, server) = stub("200 OK", r#"{"tag_name": "v0.14.0", "draft": false, "prerelease": false, "assets": [{"name": "Phenomaton-0.14.0-arm64.dmg"}, {"name": "Phenomaton_0.14.0_amd64.deb"}]}"#, 8000);
        let start = std::time::Instant::now();
        assert_eq!(ask(&curl(), &base, "owner/project"), Err(()));
        assert!(start.elapsed() < std::time::Duration::from_secs(8), "{:?}", start.elapsed());
        let _ = server.join();
    }
}
