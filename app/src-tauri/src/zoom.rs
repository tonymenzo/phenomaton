//! The size of everything in the window: Command or Control with `+`, `-` and `0`, as in a
//! browser, on the start page and on the hub's pages alike. The keys are heard by a script
//! the app puts in every page (`KEYS`), which asks by navigating to `phenomaton-app://zoom/<how>`:
//! the app sees every navigation, takes this one as the request and refuses it, so the page
//! stays where it is. That is the one thing a page can ask this way, and all it can change
//! is the zoom. The level is kept as `PHENOMATON_ZOOM=<percent>` in `app.env`.

/// The levels the keys step through, in percent (a browser's own).
pub const LEVELS: [u32; 11] = [50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200];

/// Put in every page of the window.
pub const KEYS: &str = r#"
document.addEventListener('keydown', function (event) {
  if (!(event.metaKey || event.ctrlKey) || event.altKey) return;
  var how = event.key === '=' || event.key === '+' ? 'in' : event.key === '-' || event.key === '_' ? 'out' : event.key === '0' ? 'reset' : null;
  if (!how) return;
  event.preventDefault();
  window.location.href = 'phenomaton-app://zoom/' + how;
}, true);
"#;

/// The level kept in the settings, or 100 for none or one that is not a level's range.
pub fn kept(setting: Option<&str>) -> u32 {
    setting.and_then(|s| s.trim().trim_end_matches('%').parse::<u32>().ok()).filter(|p| (LEVELS[0]..=LEVELS[LEVELS.len() - 1]).contains(p)).unwrap_or(100)
}

/// The level after a key: the next one up or down, or 100. None for anything else asked.
pub fn step(now: u32, how: &str) -> Option<u32> {
    match how {
        "in" => Some(LEVELS.iter().copied().find(|l| *l > now).unwrap_or(now)),
        "out" => Some(LEVELS.iter().rev().copied().find(|l| *l < now).unwrap_or(now)),
        "reset" => Some(100),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_keys_step_through_the_levels_and_stop_at_the_ends() {
        assert_eq!(step(100, "in"), Some(110));
        assert_eq!(step(100, "out"), Some(90));
        assert_eq!(step(125, "reset"), Some(100));
        assert_eq!(step(200, "in"), Some(200));
        assert_eq!(step(50, "out"), Some(50));
        assert_eq!(step(105, "in"), Some(110));      // a level set by hand moves to the next one
        assert_eq!(step(105, "out"), Some(100));
        assert_eq!(step(100, "sideways"), None);
    }

    #[test]
    fn a_kept_level_outside_the_range_is_ignored() {
        assert_eq!(kept(Some("125")), 125);
        assert_eq!(kept(Some(" 90% ")), 90);
        for bad in [None, Some(""), Some("big"), Some("20"), Some("900"), Some("-110"), Some("1.25")] {
            assert_eq!(kept(bad), 100, "{bad:?}");
        }
    }
}
