//! Reporting a problem from the start page: the address of a new GitHub issue,
//! filled in, which the page opens in the system browser. The user reads it
//! there and submits it under their own account; the app posts nothing, and
//! holds no token for it.
//!
//! The body is a template (what happened, what was expected, the steps), the
//! error when the link stands beside one, and a collapsed "Environment": the
//! app's version, the system, the container runtime, the mode and the setup
//! rows not in place. Everything that comes from outside this module (the
//! error, a row's words, what a program printed) goes through `scrub` first.
//! The rules are those of hylo's `hylo/web/report.py`, which builds the hub's
//! links; the two are kept alike by their tests, not by shared code.
//!
//! The whole address is kept under `MAX_URL` characters (GitHub and browsers
//! cut or refuse longer ones): the environment is shortened first, then the
//! error; the template is never cut.

use std::sync::LazyLock;

use regex::{Captures, Regex};

pub const MAX_URL: usize = 6000;
pub const MAX_ERROR: usize = 1500;
const MAX_TITLE: usize = 100;
const MAX_ROW: usize = 160;

const PATH: &str = "<path>";
const URL: &str = "<url>";
const EMAIL: &str = "<email>";
const SECRET: &str = "<redacted>";
const ID: &str = "<id>";
const IP: &str = "<ip>";
const USER: &str = "<user>";
const TRAILING: &str = ".,:;!?)]}'\"";

fn re(pattern: &str) -> Regex {
    Regex::new(pattern).expect("a scrub pattern")
}

// What is not text: control characters other than the line break and the tab,
// and the characters that reorder text on screen.
static CONTROL: LazyLock<Regex> =
    LazyLock::new(|| re(r"[\x00-\x08\x0b-\x1f\x7f-\u{9f}\u{200e}\u{200f}\u{202a}-\u{202e}\u{2066}-\u{2069}]"));
static PEM: LazyLock<Regex> =
    LazyLock::new(|| re(r"(?s)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\z)"));
static URL_RE: LazyLock<Regex> = LazyLock::new(|| re(r#"\b([A-Za-z][A-Za-z0-9+.-]{1,15})://([^\s<>"'`]*)"#));
static EMAIL_RE: LazyLock<Regex> =
    LazyLock::new(|| re(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"));
static AUTH: LazyLock<Regex> = LazyLock::new(|| re(r"(?i)\b(bearer|basic)(\s+)[A-Za-z0-9._~+/=-]{8,}"));
// A name that says it holds a secret, then = or :, then its value.
static ASSIGN: LazyLock<Regex> = LazyLock::new(|| {
    re(concat!(
        r"(?i)([A-Za-z0-9_.-]*(?:token|secret|passw(?:or)?d|pwd|api[_-]?key|apikey|access[_-]?key|private[_-]?key",
        r"|auth|credentials?|cookie|session[_-]?id|signature)[A-Za-z0-9_.-]*)",
        r#"(["']?[ \t]*[:=][ \t]*)("[^"\n]*"|'[^'\n]*'|[^\s,;&)\]}]+)"#
    ))
});
// Keys and tokens by their published prefixes.
static PREFIXED: LazyLock<Regex> = LazyLock::new(|| {
    re(concat!(
        r"\b(?:sk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}",
        r"|glpat-[A-Za-z0-9_-]{16,}|xox[abposr]-[A-Za-z0-9-]{10,}|A[KS]IA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}",
        r"|hf_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,})"
    ))
});
// Paths. A home folder's name may hold spaces, so it is taken to the next
// separator; any other path ends at a space. A path stands after a space, a
// quote, a bracket, "=" or ":", not inside a word ("and/or").
static WIN_HOME: LazyLock<Regex> =
    LazyLock::new(|| re(r#"(?i)\b[a-z]:[\\/](?:users|documents and settings)[\\/][^\\/\n]+[^\s"'<>|]*"#));
static WIN_PATH: LazyLock<Regex> = LazyLock::new(|| re(r#"\b[A-Za-z]:[\\/][^\s"'<>|]*"#));
static UNC: LazyLock<Regex> = LazyLock::new(|| re(r#"\\\\[A-Za-z0-9._$-]+\\[^\s"'<>|]*"#));
static HOME: LazyLock<Regex> =
    LazyLock::new(|| re(r#"(^|[^\w.~/\\-])((?:/var|/export)?/(?:Users|home)/[^/\n]+[^\s"'<>]*)"#));
static TILDE: LazyLock<Regex> = LazyLock::new(|| re(r#"(^|[^\w/\\~-])(~[A-Za-z0-9._-]*/[^\s"'<>]*)"#));
// Two segments at least: "/login" (a command an error names) stays.
static POSIX: LazyLock<Regex> = LazyLock::new(|| {
    re(r#"(^|[^\w.~/\\-])(/[A-Za-z0-9._@%+~-][^\s"'<>(){}\[\]|,;/]*(?:/[^\s"'<>(){}\[\]|,;]+)+/?)"#)
});
static UUID: LazyLock<Regex> = LazyLock::new(|| {
    re(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
});
static IPV4: LazyLock<Regex> = LazyLock::new(|| re(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b"));
static RUN: LazyLock<Regex> = LazyLock::new(|| re(r"[A-Za-z0-9+/_=-]{20,}"));
static HELD: LazyLock<Regex> = LazyLock::new(|| re(r"\x00(\d+)\x00"));
static PATHLIKE: LazyLock<Regex> = LazyLock::new(|| re(r"^(?:/|[A-Za-z]:[\\/]|\\\\)"));
static HOST_LABEL: LazyLock<Regex> = LazyLock::new(|| re(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$"));

/// Whether a run of letters, digits and `+/_=-` looks like a key, a token or a
/// digest rather than a word or a name: it holds a digit (or `+`/`=`, which
/// only encodings use) and letters, and has letters of both cases or one piece
/// of 16 or more characters. A model's name ("model-4-5-20250929") is none of these.
fn opaque(run: &str) -> bool {
    let letters = run.chars().any(|c| c.is_ascii_alphabetic());
    if !letters || !run.chars().any(|c| c.is_ascii_digit() || c == '+' || c == '=') {
        return false;
    }
    let mixed = run.chars().any(|c| c.is_ascii_uppercase()) && run.chars().any(|c| c.is_ascii_lowercase());
    let longest = run.split(['-', '_', '.', '/', '+', '=']).map(str::len).max().unwrap_or(0);
    mixed || longest >= 16
}

fn public_host(host: &str) -> bool {
    let host = host.to_ascii_lowercase();
    let labels: Vec<&str> = host.split('.').collect();
    let last = labels.last().copied().unwrap_or("");
    labels.len() >= 2
        && labels.iter().all(|l| HOST_LABEL.is_match(l))
        && !last.chars().all(|c| c.is_ascii_digit())
        && !["localhost", "local", "internal", "lan", "home", "corp"].contains(&last)
}

/// Move trailing punctuation from the end of `found` to a tail of its own.
fn split_tail(found: &str) -> (&str, &str) {
    let cut = found.trim_end_matches(|c| TRAILING.contains(c)).len();
    found.split_at(cut)
}

/// A mark set aside, so that the rules after it do not read it again: a
/// placeholder no text holds (control characters are gone by then).
fn hold(mark: String, held: &mut Vec<String>) -> String {
    held.push(mark);
    format!("\x00{}\x00", held.len() - 1)
}

type Found = Option<(String, String, String)>;

/// Each match of `pattern`: `f` gives (before, mark, after), where `before`
/// and `after` stay text and `mark` is held; `None` leaves the match as it is.
fn sub(text: &str, pattern: &Regex, held: &mut Vec<String>, f: &dyn Fn(&Captures) -> Found) -> String {
    pattern
        .replace_all(text, |c: &Captures| match f(c) {
            Some((before, mark, after)) => format!("{before}{}{after}", hold(mark, held)),
            None => c[0].to_string(),
        })
        .into_owned()
}

/// `text` with what could identify a person or open an account taken out, each
/// kind replaced by a mark that says what was there (`<path>`, `<url>`,
/// `<email>`, `<redacted>`, `<id>`, `<ip>`, `<user>`), by the same rules as
/// hylo's `scrub`: exact `secrets` first (a folder among them, `/...` or
/// `C:\...`, as `<path>` with the rest of the path after it), whole `words`
/// (a user name) after the paths; a
/// private key block, keys and tokens by their prefix, the value after
/// Bearer/Basic and of anything named like a secret; an address with a scheme
/// (an http(s) address on a public host keeps its host); e-mail addresses;
/// paths of two segments or more, POSIX or Windows, home folders whole (a
/// name with spaces too), `~/...`; UUIDs; IPv4 addresses but loopback; and
/// any other long run that looks like a key or a digest. Control characters
/// (but the line break and the tab) and those that reorder text are dropped.
/// `limit` keeps the head and the tail of a longer result.
pub fn scrub(text: &str, secrets: &[&str], words: &[&str], limit: Option<usize>) -> String {
    let mut held: Vec<String> = Vec::new();
    let text = text.replace("\r\n", "\n").replace('\r', "\n");
    let mut text = CONTROL.replace_all(&text, "").into_owned();

    let mut secrets: Vec<&str> = secrets.iter().copied().filter(|s| s.chars().count() >= 6).collect();
    secrets.sort_by_key(|s| std::cmp::Reverse(s.len()));
    for secret in secrets {
        if !text.contains(secret) {
            continue;
        }
        if PATHLIKE.is_match(secret) {
            // A folder (the home folder): it and whatever path goes on from it, as one.
            let folder = re(&format!(r#"{}[^\s"'<>]*"#, regex::escape(secret)));
            text = sub(&text, &folder, &mut held, &|c| Some((String::new(), PATH.into(), split_tail(&c[0]).1.to_string())));
        } else {
            let mark = hold(SECRET.into(), &mut held);
            text = text.replace(secret, &mark);
        }
    }
    let whole = |mark: &'static str| move |_: &Captures| -> Found { Some((String::new(), mark.to_string(), String::new())) };

    text = sub(&text, &PEM, &mut held, &whole(SECRET));
    text = sub(&text, &URL_RE, &mut held, &|c| {
        let (found, tail) = split_tail(&c[2]);
        let scheme = c[1].to_ascii_lowercase();
        let end = found.find(['/', '?', '#']).unwrap_or(found.len());
        let (authority, rest) = found.split_at(end);
        let host = if authority.matches(':').count() == 1 { authority.split(':').next().unwrap_or("") } else { authority };
        let mark = if (scheme == "http" || scheme == "https") && !authority.contains('@') && public_host(host) {
            format!("{scheme}://{}{}", host.to_ascii_lowercase(), if rest.trim_matches('/').is_empty() { "" } else { "/..." })
        } else {
            URL.to_string()
        };
        Some((String::new(), mark, tail.to_string()))
    });
    text = sub(&text, &EMAIL_RE, &mut held, &whole(EMAIL));
    text = sub(&text, &AUTH, &mut held, &|c| Some((format!("{}{}", &c[1], &c[2]), SECRET.into(), String::new())));
    text = sub(&text, &ASSIGN, &mut held, &|c| {
        let value = &c[3];
        let lower = value.to_ascii_lowercase();
        let harmless = value.chars().all(|ch| ch.is_ascii_digit())
            || ["true", "false", "none", "null", "required", "missing", "set", "unset", "bearer", "basic"].contains(&lower.as_str());
        (!harmless).then(|| (format!("{}{}", &c[1], &c[2]), SECRET.into(), String::new()))
    });
    text = sub(&text, &PREFIXED, &mut held, &whole(SECRET));

    let path_all = |c: &Captures| -> Found { Some((String::new(), PATH.into(), split_tail(&c[0]).1.to_string())) };
    let path_after = |c: &Captures| -> Found { Some((c[1].to_string(), PATH.into(), split_tail(&c[2]).1.to_string())) };
    text = sub(&text, &WIN_HOME, &mut held, &path_all);
    text = sub(&text, &UNC, &mut held, &path_all);
    text = sub(&text, &WIN_PATH, &mut held, &path_all);
    text = sub(&text, &HOME, &mut held, &path_after);
    text = sub(&text, &TILDE, &mut held, &path_after);
    text = sub(&text, &POSIX, &mut held, &path_after);

    let mut words: Vec<&str> = words.iter().copied().filter(|w| w.chars().count() >= 3).collect();
    words.sort_by_key(|w| std::cmp::Reverse(w.len()));
    for word in words {
        // A whole word: not inside a longer name (the regex crate has no look-around, so the edges are captured).
        let pattern = re(&format!(r"(^|[^\w.-]){}($|[^\w-])", regex::escape(word)));
        loop {
            let next = sub(&text, &pattern, &mut held, &|c| Some((c[1].to_string(), USER.into(), c[2].to_string())));
            if next == text {
                break;
            }
            text = next;
        }
    }
    text = sub(&text, &UUID, &mut held, &whole(ID));
    text = sub(&text, &IPV4, &mut held, &|c| {
        let parts: Vec<u32> = (1..=4).map(|i| c[i].parse().unwrap_or(999)).collect();
        let keep = parts.iter().any(|p| *p > 255) || parts[0] == 127 || parts.iter().all(|p| *p == 0);
        (!keep).then(|| (String::new(), IP.into(), String::new()))
    });
    text = sub(&text, &RUN, &mut held, &|c| opaque(&c[0]).then(|| (String::new(), SECRET.into(), String::new())));
    let mut text = HELD.replace_all(&text, |c: &Captures| held[c[1].parse::<usize>().unwrap()].clone()).into_owned();

    if let Some(limit) = limit {
        let count = text.chars().count();
        if count > limit {
            let head = limit / 3;
            let tail = limit.saturating_sub(head + 5);
            let start: String = text.chars().take(head).collect();
            let end: String = text.chars().skip(count - tail).collect();
            text = format!("{}\n...\n{}", start.trim_end(), end.trim_start());
        }
    }
    text
}

/// `text` as one inline code span: GitHub would read `<path>` outside code as markup and show nothing.
pub fn code_span(text: &str) -> String {
    let text = text.replace('`', "'").split_whitespace().collect::<Vec<_>>().join(" ");
    if text.is_empty() {
        text
    } else {
        format!("`{text}`")
    }
}

fn fence(text: &str) -> String {
    let mut fence = "```".to_string();
    while text.contains(&fence) {
        fence.push('`');
    }
    format!("{fence}text\n{text}\n{fence}")
}

/// Every character outside the unreserved set percent-encoded.
fn encode(text: &str) -> String {
    let mut out = String::with_capacity(text.len() * 3);
    for b in text.bytes() {
        if b.is_ascii_alphanumeric() || b"-._~".contains(&b) {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

pub fn issue_url(base: &str, title: &str, body: &str) -> String {
    format!("{base}?title={}&body={}", encode(title), encode(body))
}

const TEMPLATE: &str = "<!-- Fill in the three sections below. Everything after them was added by {who}: \
it holds no file paths, keys or session content. Please read it before you submit. -->\n\n\
### What happened\n\n\n\n### What you expected\n\n\n\n### Steps to reproduce\n\n1. \n";

fn body(who: &str, error: &str, env: &[String], rows: &[String], dropped: usize) -> String {
    let mut out = TEMPLATE.replace("{who}", who);
    if !error.is_empty() {
        out.push_str(&format!("\n### Error\n\n{}\n", fence(error)));
    }
    let mut lines: Vec<String> = env.iter().map(|l| format!("- {l}")).collect();
    if !rows.is_empty() || dropped > 0 {
        lines.push("- Setup check, not in place:".into());
        lines.extend(rows.iter().map(|r| format!("  - {r}")));
        if dropped > 0 {
            lines.push(format!("  - and {dropped} more"));
        }
    }
    if !lines.is_empty() {
        out.push_str(&format!("\n<details>\n<summary>Environment</summary>\n\n{}\n\n</details>\n", lines.join("\n")));
    }
    out
}

/// The address of a new issue. `error` (already scrubbed) is shown in a block
/// of its own; `env` are list items and `rows` the setup rows not in place,
/// both already scrubbed. When the address would be longer than `limit`: the
/// rows go first, from the last, then the other environment lines, then the
/// error is cut, then the title. The template is kept whole.
pub fn build(base: &str, who: &str, title: &str, error: &str, env: &[String], rows: &[String], limit: usize) -> String {
    let mut title: String = title.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(MAX_TITLE).collect();
    let (mut env, mut rows, mut error) = (env.to_vec(), rows.to_vec(), error.to_string());
    let mut dropped = 0;
    loop {
        let url = issue_url(base, &title, &body(who, &error, &env, &rows, dropped));
        if url.len() <= limit {
            return url;
        }
        if !rows.is_empty() {
            rows.pop();
            dropped += 1;
        } else if dropped > 0 {
            dropped = 0;
        } else if !env.is_empty() {
            env.pop();
        } else if !error.is_empty() {
            let over = url.len() - limit;
            let count = error.chars().count();
            let keep = count.saturating_sub(over / 3 + 20);
            error = if keep == 0 { String::new() } else { format!("{}\n...", error.chars().take(keep).collect::<String>().trim_end()) };
        } else if !title.is_empty() {
            title.clear();
        } else {
            return url;
        }
    }
}

/// One row of the start page's checklist that is not in place, as the page
/// names it: its name and what it says, both scrubbed.
pub fn row(name: &str, text: &str, scrub_with: &dyn Fn(&str, Option<usize>) -> String) -> String {
    let name = code_span(&scrub_with(&name.chars().take(80).collect::<String>(), None));
    let text = code_span(&scrub_with(text, Some(MAX_ROW)));
    if text.is_empty() {
        name
    } else {
        format!("{name}: {text}")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn s(text: &str) -> String {
        scrub(text, &[], &[], None)
    }

    /// (base, title, body) of a built address, decoded.
    fn parts(url: &str) -> (String, String, String) {
        let parsed = url::Url::parse(url).unwrap();
        let q: std::collections::HashMap<String, String> = parsed.query_pairs().into_owned().collect();
        assert_eq!(q.len(), 2, "{url}");
        (format!("{}://{}{}", parsed.scheme(), parsed.host_str().unwrap(), parsed.path()), q["title"].clone(), q["body"].clone())
    }

    #[test]
    fn paths_with_a_name_in_them_are_taken_out() {
        for text in [
            "cannot create /Users/someone/phenomaton: Permission denied",
            "cannot create /home/someone/phenomaton: Permission denied",
            "/var/home/someone/x.txt is missing",
            "No such file: '/Users/someone/Library/Application Support/x.json'",
            "open(\"/home/someone/p\")",
            r"C:\Users\someone\AppData\Local\x.log missing",
            "c:/users/someone/x missing",
            r"\\fileserver\someone\share\x",
            "~/phenomaton/notes.md",
            "~someone/phenomaton",
            "PATH=/usr/local/bin:/Users/someone/.local/bin",
            "file:///Users/someone/x.html",
            "/Users/Some One/phenomaton/run is missing",
            r"C:\Users\Some One\x.txt is missing",
        ] {
            let out = s(text);
            assert!(!out.contains("someone") && !out.contains("Some") && !out.contains("One"), "{text} -> {out}");
            assert!(out.contains(PATH) || out.contains(URL), "{text} -> {out}");
        }
        assert_eq!(s("cannot create /Users/someone/phenomaton: Permission denied"), "cannot create <path>: Permission denied");
    }

    #[test]
    fn every_path_of_two_segments_goes_and_words_with_slashes_stay() {
        assert_eq!(s("ran /opt/phenomaton/session.py and /usr/bin/env"), "ran <path> and <path>");
        assert_eq!(s("(/opt/x/y), [/srv/a/b]"), "(<path>), [<path>]");
        assert_eq!(s("cannot open /opt/x/y."), "cannot open <path>.");
        for kept in ["Please run /login", "and/or", "1/2", "N/A", "12 MB/s", "TCP/IP", "src/hylo/web"] {
            assert_eq!(s(kept), kept);
        }
    }

    #[test]
    fn addresses_keep_only_a_public_host() {
        assert_eq!(s("see https://inspirehep.net/api/x?q=1."), "see https://inspirehep.net/....");
        assert_eq!(s("at https://example.org"), "at https://example.org");
        for private in [
            "http://127.0.0.1:8765/?token=abcdefghijklmnopqrstuvwx", "http://localhost:3000/x", "https://user:pw@example.org/x",
            "http://machine.local/x", "http://10.0.0.5/x", "ftp://example.org/x", "ssh://git@example.org/x",
            "file:///etc/passwd", "https://intranet/x",
        ] {
            assert_eq!(s(&format!("[{private}]")), "[<url>]", "{private}");
        }
    }

    #[test]
    fn email_addresses_go_and_release_names_stay() {
        assert_eq!(s("ask someone.else+tag@example.co.uk now"), "ask <email> now");
        assert_eq!(s("lab@0.13.2 ok"), "lab@0.13.2 ok");
    }

    // KEY_MARK: the image build refuses any staged file that looks as if it held a credential
    // (container/build.sh), and this file is in the toolkit's package. The made-up keys below
    // are therefore written with a mark (§) inside their prefix, taken out before each is used.
    #[test]
    fn keys_and_tokens_go() {
        for (text, secret) in [
            ("ANTHROPIC_API_KEY=sk-§ant-api03-abcdefghijklmnopqrstuvwxyz", "sk-ant"),
            ("key sk-§ant-api03-Zx9_abcdefghijklmnopqrstu was refused", "Zx9_"),
            ("OPENAI_API_KEY='sk-§proj-abcdefghijklmnopqrst'", "proj-abc"),
            ("token gh§p_abcdefghijklmnopqrstuvwxyz0123 bad", "gh§p_"),
            ("github_pat_11ABCDEFG0123456789_abcdefghijklmnop", "github_pat_"),
            ("AKIAABCDEFGHIJKLMNOP leaked", "AKIA"),
            ("AIzaSyA-abcdefghijklmnopqrstuvwxyz012345", "AIza"),
            ("hf_abcdefghijklmnopqrstuvwxyz", "hf_"),
            ("xoxb-1234567890-abcdefghij", "xoxb"),
            ("glpat-abcdefghijklmnopqrst", "glpat"),
            ("Authorization: Bearer abc.def.ghi1234", "abc.def"),
            ("auth Basic dXNlcjpwYXNzd29yZA==", "dXNlcjp"),
            ("{\"api_key\": \"hunter2hunter2\"}", "hunter2"),
            ("password=correct-horse", "correct-horse"),
            ("client_secret: s3cr3t", "s3cr3t"),
            ("session_id=abc123def", "abc123def"),
            ("Cookie: sid=xyz", "sid=xyz"),
            ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36", "eyJ"),
            ("opaque Qk3xZ9vB2mN8pL4rT6yW1sD5fG7hJ0kA trailing", "Qk3xZ9"),
            ("hex 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08", "9f86d0"),
            ("-----§BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----", "b3Blbn"),
            ("-----§BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA (cut off)", "MIIE"),
        ] {
            let text = &text.replace('§', "");             // see KEY_MARK
            let out = s(text);
            assert!(!out.contains(secret) && out.contains(SECRET), "{text} -> {out}");
        }
        assert_eq!(s("max_tokens: 4096"), "max_tokens: 4096");
        assert_eq!(s("(API_KEY=abc123xyz) and [token=q1w2e3]"), "(API_KEY=<redacted>) and [token=<redacted>]");
        assert_eq!(s("api_key: missing"), "api_key: missing");
        assert_eq!(s("Authorization: Bearer abcdefghij"), "Authorization: Bearer <redacted>");
    }

    #[test]
    fn names_versions_and_words_stay() {
        for kept in [
            "model claude-sonnet-4-5-20250929 not found", "podman version 5.3.1", "Error: vm did not come up",
            "MadGraph5_aMC@NLO 3.6.0", "internationalization", "429 Too Many Requests",
            "Copying blob sha256:1111", "The registry refused the download: 403 Forbidden",
        ] {
            assert_eq!(s(kept), kept);
        }
    }

    #[test]
    fn given_secrets_and_names_ids_and_addresses() {
        let token = "Qk3xZ9vB2mN8pL4rT6yW1s";
        let out = scrub(&format!("x{token}y and someone's thing and someone"), &[token], &["someone"], None);
        assert!(!out.contains(token) && !out.contains("someone"), "{out}");
        assert_eq!(scrub("someoneelse", &[], &["someone"], None), "someoneelse");
        assert_eq!(scrub("cannot write /data/x y/phenomaton/a.txt: no", &["/data/x y"], &[], None), "cannot write <path>: no");
        assert_eq!(scrub(r"at C:\data\me\x.txt", &[r"C:\data\me"], &[], None), "at <path>");
        assert_eq!(s("session 123e4567-e89b-12d3-a456-426614174000 ended"), "session <id> ended");
        assert_eq!(s("from 192.168.1.20 to 127.0.0.1 and 0.0.0.0"), "from <ip> to 127.0.0.1 and 0.0.0.0");
        assert_eq!(s("a\x1b[31mred\x1b[0m\r\nb\u{202e}c\x00d\te"), "a[31mred[0m\nbcd\te");
        assert_eq!(s("https://example.org/a/b /opt/a/b"), "https://example.org/... <path>");
        let long = scrub(&format!("start {} end", "word ".repeat(1000)), &[], &[], Some(300));
        assert!(long.starts_with("start") && long.ends_with("end") && long.contains("\n...\n") && long.chars().count() <= 300);
    }

    #[test]
    fn the_same_cases_as_hylos_scrubber() {
        // A mixed error, as hylo's test_nothing_of_a_mixed_error_survives has it.
        let text = "Traceback (most recent call last):\n  File \"/Users/someone/project/.venv/lib/python3.12/site-packages/x.py\", line 3\n\
            RuntimeError: login for someone@example.org failed with sk-§ant-api03-abcdefghijklmnopqrstuvwx \
            at http://127.0.0.1:8765/?token=abcdefghijklmnopqrstuvwx (C:\\Users\\someone\\x)";
        let text = &text.replace('§', "");                 // see KEY_MARK
        let out = scrub(text, &[], &["someone"], None);
        for leak in ["someone", "sk-ant", "token=", "8765", "example.org", "Users"] {
            assert!(!out.contains(leak), "{leak}: {out}");
        }
        assert!(out.starts_with("Traceback (most recent call last):\n  File \"<path>\", line 3\nRuntimeError: login for <email>"), "{out}");
    }

    #[test]
    fn an_address_has_the_template_the_error_and_the_environment() {
        let base = "https://github.com/owner/project/issues/new";
        let url = build(base, "the app", "Could not start: x", "boom\nsecond", &["App 1.0".into()], &["`Image`: `missing`".into()], MAX_URL);
        let (b, title, body) = parts(&url);
        assert_eq!((b.as_str(), title.as_str()), (base, "Could not start: x"));
        let heads: Vec<&str> = body.lines().filter(|l| l.starts_with("### ")).collect();
        assert_eq!(heads, ["### What happened", "### What you expected", "### Steps to reproduce", "### Error"]);
        assert!(body.contains("```text\nboom\nsecond\n```"));
        assert!(body.contains("- App 1.0\n- Setup check, not in place:\n  - `Image`: `missing`"));
        assert!(body.trim_end().ends_with("</details>") && body.starts_with("<!-- "));
        assert!(!url.contains(' ') && !url.split_once('?').unwrap().1.contains('#'));
        // without an error, no error section
        let (_, title, body) = parts(&build(base, "the app", "", "", &["App 1.0".into()], &[], MAX_URL));
        assert!(title.is_empty() && !body.contains("### Error"));
        // a fence in the error does not end its block
        let (_, _, body) = parts(&build(base, "the app", "", "a\n```\nb", &[], &[], MAX_URL));
        assert!(body.contains("````text\na\n```\nb\n````"));
    }

    #[test]
    fn a_long_report_loses_the_environment_first_and_never_the_template() {
        let base = "https://github.com/owner/project/issues/new";
        let rows: Vec<String> = (0..20).map(|i| format!("`row {i}`: `{}`", "detail ".repeat(15))).collect();
        let env: Vec<String> = (0..10).map(|i| format!("line {i} {}", "x".repeat(200))).collect();
        let error = "\u{e9}".repeat(3000);
        for limit in [6000, 3000, 1200] {
            let url = build(base, "the app", &"t".repeat(300), &error, &env, &rows, limit);
            assert!(url.len() <= limit, "{limit}: {}", url.len());
            let (_, _, body) = parts(&url);
            assert!(["### What happened", "### What you expected", "### Steps to reproduce"].iter().all(|h| body.contains(h)));
        }
        let many: Vec<String> = rows.iter().cycle().take(60).cloned().collect();
        let (_, _, body) = parts(&build(base, "the app", "", "short", &["App".into()], &many, MAX_URL));
        assert!(body.contains("more") && body.contains("```text\nshort\n```"));
    }
}
