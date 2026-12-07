//! Installing a newer release in place, on a Mac: Tauri's updater downloads the
//! release's signed bundle (`Phenomaton-<version>-<arch>.app.tar.gz`), checks it
//! against the public key in `tauri.conf.json` and replaces the application.
//! Nothing is fetched until the person asks, and the app restarts only when they
//! say so. The manifest read is the one attached to the release that was
//! offered (`latest.json` at its tag), at an address built here from the
//! repository and a checked version, like the other release addresses.
//!
//! On Linux a package install needs root, so the app does not replace itself:
//! the page keeps its link to the release.

use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};

use serde::Serialize;

/// How far a download is, for the page to show.
#[derive(Default)]
pub struct Progress {
    busy: AtomicBool,
    done: AtomicU64,
    total: AtomicU64,
}

#[derive(Serialize, Debug, PartialEq, Eq)]
pub struct Seen {
    pub done: u64,
    /// The size of the download, when the server said (0: unknown).
    pub total: u64,
}

impl Progress {
    pub fn seen(&self) -> Seen {
        Seen { done: self.done.load(Ordering::Relaxed), total: self.total.load(Ordering::Relaxed) }
    }
    /// One install at a time: false when one is already under way.
    fn begin(&self) -> bool {
        if self.busy.swap(true, Ordering::SeqCst) {
            return false;
        }
        self.done.store(0, Ordering::Relaxed);
        self.total.store(0, Ordering::Relaxed);
        true
    }
    fn end(&self) {
        self.busy.store(false, Ordering::SeqCst);
    }
}

/// Whether this build can replace itself.
pub const AVAILABLE: bool = cfg!(target_os = "macos");

/// The update manifest attached to a release, or none for a version that is not plain `X.Y.Z`.
pub fn manifest(repo: &str, version: &str) -> Option<String> {
    let plain = matches!(crate::update::parse(version), Some((_, None))) && version.len() <= 32 && version.chars().all(|c| c.is_ascii_digit() || c == '.');
    plain.then(|| format!("https://github.com/{repo}/releases/download/v{version}/latest.json"))
}

#[cfg(target_os = "macos")]
pub async fn install(app: &tauri::AppHandle, version: &str) -> Result<(), String> {
    use tauri::Manager;
    use tauri_plugin_updater::UpdaterExt;

    let url = manifest(crate::update::REPOSITORY, version).ok_or("not a release version")?;
    // A debug build can be pointed at a manifest of its own, to try an install without a release.
    #[cfg(debug_assertions)]
    let url = std::env::var("PHENOMATON_UPDATE_MANIFEST").unwrap_or(url);
    let url = url.parse::<tauri::Url>().map_err(|e| e.to_string())?;
    let progress = app.state::<Progress>();
    if !progress.begin() {
        return Err("an update is already being installed".into());
    }
    let result = async {
        let updater = app.updater_builder().endpoints(vec![url]).map_err(|e| e.to_string())?.build().map_err(|e| e.to_string())?;
        let update = updater.check().await.map_err(|e| e.to_string())?.ok_or("this release holds no update for this Mac")?;
        if update.version != version {
            return Err(format!("the release's update is {}, not {version}", update.version));
        }
        update
            .download_and_install(
                |chunk, total| {
                    progress.done.fetch_add(chunk as u64, Ordering::Relaxed);
                    progress.total.store(total.unwrap_or(0), Ordering::Relaxed);
                },
                || {},
            )
            .await
            .map_err(|e| e.to_string())
    }
    .await;
    progress.end();
    result
}

#[cfg(not(target_os = "macos"))]
pub async fn install(_app: &tauri::AppHandle, _version: &str) -> Result<(), String> {
    Err("this app does not replace itself on this system".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_manifest_is_the_offered_releases_own() {
        assert_eq!(manifest("owner/project", "0.14.0").as_deref(), Some("https://github.com/owner/project/releases/download/v0.14.0/latest.json"));
        for bad in ["", "v0.14.0", "0.14", "0.14.0-rc.1", "0.14.0+x", "../x", "0.14.0/..", "latest"] {
            assert_eq!(manifest("owner/project", bad), None, "{bad}");
        }
    }

    #[test]
    fn one_install_at_a_time_and_progress_starts_from_nothing() {
        let p = Progress::default();
        assert!(p.begin() && !p.begin());
        p.done.store(5, Ordering::Relaxed);
        p.end();
        assert!(p.begin());
        assert_eq!(p.seen(), Seen { done: 0, total: 0 });
    }
}
