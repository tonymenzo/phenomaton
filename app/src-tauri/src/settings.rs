//! Writing one setting into a `KEY=value` file under `~/.config/phenomaton`
//! (`app.env`, `native.env`): files a person may also edit by hand, so
//! everything else in them is kept as it was, comments and blank lines
//! included.
//!
//! - Only the line that sets the key changes: the first one is replaced in
//!   place, later ones (which the reader ignores, but would read once the first
//!   was gone) are dropped. Removing a setting drops every line that sets it.
//!   A comment that mentions the key is a comment and is left alone.
//! - The file is written whole to a new file beside it and renamed over it, so
//!   a reader never sees half of it. The new file takes the old one's
//!   permissions, or `0600` when there was none; a missing directory is made
//!   `0700`. A file reached through a link is written where the link points,
//!   so the link stays.
//! - A value is one line of plain text with no surrounding blanks or quotes
//!   (the reader trims those), checked by the caller for what it may be.

use std::io::Write;
use std::path::{Path, PathBuf};

const MAX_FILE: u64 = 64 * 1024;

/// Whether `line` is one that sets `key`, as the reader (`lib.rs`'s `settings`) reads it.
fn sets(line: &str, key: &str) -> bool {
    let line = line.trim();
    !line.starts_with('#') && line.split_once('=').is_some_and(|(k, _)| k.trim() == key)
}

/// The file's text with `key` set to `value`, or removed when `value` is `None`.
pub fn edit(text: &str, key: &str, value: Option<&str>) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut done = false;
    for line in text.lines() {
        if !sets(line, key) {
            out.push(line.to_string());
        } else if let (Some(value), false) = (value, done) {
            out.push(format!("{key}={value}"));
            done = true;
        }
    }
    if let (Some(value), false) = (value, done) {
        out.push(format!("{key}={value}"));
    }
    let mut text = out.join("\n");
    if !text.is_empty() {
        text.push('\n');
    }
    text
}

/// A value a setting may hold: one line, no control character, nothing the
/// reader would trim away.
pub fn plain(value: &str) -> Result<(), String> {
    if value.is_empty() || value.len() > 4096 {
        return Err("the value is empty or too long".into());
    }
    if value.chars().any(|c| c.is_control()) {
        return Err("the value has a control character in it".into());
    }
    if value != value.trim() || value.starts_with(['"', '\'']) || value.ends_with(['"', '\'']) {
        return Err("the value starts or ends with a blank or a quote".into());
    }
    Ok(())
}

/// Set `key` to `value` (or remove it) in `dir/name`, as described above.
pub fn write(dir: &Path, name: &str, key: &str, value: Option<&str>) -> Result<(), String> {
    if let Some(value) = value {
        plain(value)?;
    }
    if !dir.exists() {
        let mut builder = std::fs::DirBuilder::new();
        builder.recursive(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        builder.create(dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    }
    let mut file: PathBuf = dir.join(name);
    if std::fs::symlink_metadata(&file).is_ok_and(|m| m.file_type().is_symlink()) {
        file = std::fs::canonicalize(&file).map_err(|e| format!("cannot follow {}: {e}", file.display()))?;
    }
    let (text, mode) = match std::fs::metadata(&file) {
        Ok(meta) if !meta.is_file() => return Err(format!("{} is not a file", file.display())),
        Ok(meta) if meta.len() > MAX_FILE => return Err(format!("{} is too large to edit", file.display())),
        Ok(meta) => {
            let text = std::fs::read_to_string(&file).map_err(|e| format!("cannot read {}: {e}", file.display()))?;
            #[cfg(unix)]
            let mode = {
                use std::os::unix::fs::PermissionsExt;
                meta.permissions().mode() & 0o7777
            };
            #[cfg(not(unix))]
            let mode = 0o600;
            (text, mode)
        }
        Err(_) => (String::new(), 0o600),
    };
    let new = edit(&text, key, value);
    if new == text {
        return Ok(());
    }
    let parent = file.parent().ok_or("the settings file has no folder")?;
    let tmp = parent.join(format!(".{}.{}.tmp", file.file_name().and_then(|n| n.to_str()).unwrap_or("settings"), std::process::id()));
    let result = (|| -> std::io::Result<()> {
        let mut options = std::fs::OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let mut out = options.open(&tmp)?;
        out.write_all(new.as_bytes())?;
        out.sync_all()?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(mode))?;
        }
        std::fs::rename(&tmp, &file)
    })();
    if let Err(e) = result {
        let _ = std::fs::remove_file(&tmp);
        return Err(format!("cannot write {}: {e}", file.display()));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;
    use std::sync::atomic::{AtomicU32, Ordering};

    fn dir() -> PathBuf {
        static N: AtomicU32 = AtomicU32::new(0);
        let d = std::env::temp_dir().join(format!("phenomaton-settings-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
        let _ = std::fs::remove_dir_all(&d);
        d
    }

    fn mode(p: &Path) -> u32 {
        std::fs::metadata(p).unwrap().permissions().mode() & 0o777
    }

    const HAND: &str = "# my settings\n\
        # PHENOMATON_PYTHON=/old/commented/python\n\
        PHENOMATON_KIT=/opt/kit\n\
        \n\
        PHENOMATON_PYTHON = \"/first/python\"\n\
        # a note between\n\
        PHENOMATON_PYTHON=/second/python\n\
        PHENOMATON_PATHS=/opt/paths.yaml";

    #[test]
    fn only_the_keys_line_changes() {
        let set = edit(HAND, "PHENOMATON_PYTHON", Some("/new/python"));
        assert_eq!(
            set,
            "# my settings\n# PHENOMATON_PYTHON=/old/commented/python\nPHENOMATON_KIT=/opt/kit\n\nPHENOMATON_PYTHON=/new/python\n\
             # a note between\nPHENOMATON_PATHS=/opt/paths.yaml\n"
        );
        let removed = edit(HAND, "PHENOMATON_PYTHON", None);
        assert_eq!(
            removed,
            "# my settings\n# PHENOMATON_PYTHON=/old/commented/python\nPHENOMATON_KIT=/opt/kit\n\n# a note between\nPHENOMATON_PATHS=/opt/paths.yaml\n"
        );
        assert_eq!(edit("", "K", Some("v")), "K=v\n");
        assert_eq!(edit("A=1\n", "K", Some("v")), "A=1\nK=v\n");
        assert_eq!(edit("K=v\n", "K", None), "");
        assert_eq!(edit("KEY=1\nK2=2\n", "K", Some("v")), "KEY=1\nK2=2\nK=v\n", "a longer name is another key");
    }

    #[test]
    fn a_new_file_and_folder_are_private_and_an_old_file_keeps_its_mode() {
        let d = dir().join("phenomaton");
        write(&d, "app.env", "PHENOMATON_UPDATE_CHECK", Some("off")).unwrap();
        assert_eq!(std::fs::read_to_string(d.join("app.env")).unwrap(), "PHENOMATON_UPDATE_CHECK=off\n");
        assert_eq!((mode(&d), mode(&d.join("app.env"))), (0o700, 0o600));
        std::fs::write(d.join("native.env"), HAND).unwrap();
        std::fs::set_permissions(d.join("native.env"), std::fs::Permissions::from_mode(0o644)).unwrap();
        write(&d, "native.env", "PHENOMATON_PYTHON", Some("/a b/python3")).unwrap();
        let text = std::fs::read_to_string(d.join("native.env")).unwrap();
        assert!(text.contains("PHENOMATON_PYTHON=/a b/python3\n") && text.contains("# my settings\n") && text.contains("PHENOMATON_KIT=/opt/kit"));
        assert_eq!(mode(&d.join("native.env")), 0o644);
        // nothing is left beside it
        let names: Vec<String> = std::fs::read_dir(&d).unwrap().map(|e| e.unwrap().file_name().to_string_lossy().into_owned()).collect();
        assert_eq!(names.len(), 2, "{names:?}");
        let _ = std::fs::remove_dir_all(d.parent().unwrap());
    }

    #[test]
    fn a_linked_file_is_written_where_it_points() {
        let d = dir();
        std::fs::create_dir_all(d.join("dotfiles")).unwrap();
        std::fs::create_dir_all(d.join("conf")).unwrap();
        std::fs::write(d.join("dotfiles/native.env"), "# kept\n").unwrap();
        std::os::unix::fs::symlink(d.join("dotfiles/native.env"), d.join("conf/native.env")).unwrap();
        write(&d.join("conf"), "native.env", "PHENOMATON_PYTHON", Some("/x/python")).unwrap();
        assert!(std::fs::symlink_metadata(d.join("conf/native.env")).unwrap().file_type().is_symlink());
        assert_eq!(std::fs::read_to_string(d.join("dotfiles/native.env")).unwrap(), "# kept\nPHENOMATON_PYTHON=/x/python\n");
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn bad_values_and_bad_files_are_refused_and_nothing_changes() {
        let d = dir();
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("native.env"), HAND).unwrap();
        for bad in ["", "two\nlines", "tab\there", " /lead", "/trail ", "\"/quoted\"", "'x", "esc\x1b[0m", &"x".repeat(5000)] {
            assert!(write(&d, "native.env", "PHENOMATON_PYTHON", Some(bad)).is_err(), "{bad:?}");
        }
        assert_eq!(std::fs::read_to_string(d.join("native.env")).unwrap(), HAND);
        std::fs::create_dir_all(d.join("adir.env")).unwrap();
        assert!(write(&d, "adir.env", "K", Some("v")).is_err());
        std::fs::write(d.join("big.env"), "x".repeat(70_000)).unwrap();
        assert!(write(&d, "big.env", "K", Some("v")).is_err());
        let _ = std::fs::remove_dir_all(&d);
    }
}
