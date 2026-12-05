/// The phenomaton version comes from the repository's `toolkit.yaml`, so the
/// image this app asks for is the one released with it and no second copy of
/// the number is kept.
///
/// The application's own version is that number too. Cargo and npm each want
/// it written in their manifest (`Cargo.toml`, `../package.json`), so those
/// two copies exist, and this build stops when either says anything else:
/// a package cannot be built, or its tests run, with a version that drifted.
/// `tauri.conf.json` names no version and takes Cargo's.
///
/// The GitHub repository releases and problem reports go to is one setting
/// too: `report.url` in the hub extension's manifest (`hylo/web/manifest.json`),
/// `https://github.com/<owner>/<repo>/issues/new`, which the hub uses for its
/// own "Report a problem" links. The app takes `<owner>/<repo>` from it for the
/// update check, the release links and the start page's report link; without
/// the field it is `tonymenzo/phenomaton`.
fn main() {
    println!("cargo:rerun-if-changed=../../toolkit.yaml");
    println!("cargo:rerun-if-changed=../../hylo/web/manifest.json");
    println!("cargo:rerun-if-changed=../package.json");
    println!("cargo:rerun-if-changed=tauri.conf.json");
    let text = std::fs::read_to_string("../../toolkit.yaml").expect("toolkit.yaml is read for the phenomaton version");
    let version = text
        .lines()
        .find_map(|l| l.strip_prefix("version:"))
        .map(|v| v.trim().trim_matches(['"', '\'']).to_string())
        .expect("toolkit.yaml has a version");
    let ok = !version.is_empty() && version.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-');
    assert!(ok, "the phenomaton version {version:?} cannot be an image tag");

    let cargo = std::env::var("CARGO_PKG_VERSION").expect("cargo sets the package version");
    assert!(
        cargo == version,
        "app/src-tauri/Cargo.toml says version {cargo}, toolkit.yaml says {version}: set `version = \"{version}\"` in Cargo.toml"
    );
    let npm = std::fs::read_to_string("../package.json").expect("app/package.json is read for its version");
    assert!(
        npm.lines().any(|l| l.trim().trim_end_matches(',') == format!("\"version\": \"{version}\"")),
        "app/package.json does not say \"version\": \"{version}\", which toolkit.yaml does"
    );
    let conf = std::fs::read_to_string("tauri.conf.json").expect("tauri.conf.json is read");
    assert!(
        !conf.lines().any(|l| l.trim_start().starts_with("\"version\"")),
        "tauri.conf.json must not name a version: it takes Cargo.toml's, which is toolkit.yaml's"
    );

    println!("cargo:rustc-env=PHENOMATON_VERSION={version}");

    let manifest = std::fs::read_to_string("../../hylo/web/manifest.json").expect("hylo/web/manifest.json is read for the repository");
    let manifest: serde_json::Value = serde_json::from_str(&manifest).expect("hylo/web/manifest.json is JSON");
    let repo = match manifest["report"]["url"].as_str() {
        Some(url) => url
            .strip_prefix("https://github.com/")
            .and_then(|r| r.strip_suffix("/issues/new"))
            .expect("report.url in hylo/web/manifest.json is https://github.com/<owner>/<repo>/issues/new"),
        // A manifest without it (for a hylo that does not know the field): the default.
        None => "tonymenzo/phenomaton",
    };
    let url = format!("https://github.com/{repo}/issues/new");
    let parts: Vec<&str> = repo.split('/').collect();
    assert!(
        parts.len() == 2
            && parts.iter().all(|p| !p.is_empty() && *p != "." && *p != ".." && p.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))),
        "report.url in hylo/web/manifest.json does not name a GitHub repository: {url}"
    );
    println!("cargo:rustc-env=PHENOMATON_REPOSITORY={repo}");

    // What "This machine" needs, from where the release process keeps it, so the app's install
    // command never drifts from the image: hylo's tag and toolbase's release from
    // container/build.sh (the harness the image is built with), hylo's GitHub repository from
    // the release workflow, the oldest Python from toolkit.yaml.
    println!("cargo:rerun-if-changed=../../container/build.sh");
    println!("cargo:rerun-if-changed=../../.github/workflows/release.yml");
    let build_sh = std::fs::read_to_string("../../container/build.sh").expect("container/build.sh is read for the harness versions");
    let pinned = |name: &str| -> String {
        let prefix = format!("{name}=\"${{{name}:-");
        let value = build_sh
            .lines()
            .find_map(|l| l.trim().strip_prefix(&prefix).and_then(|r| r.strip_suffix("}\"")))
            .unwrap_or_else(|| panic!("container/build.sh has no line {name}=\"${{{name}:-...}}\""));
        assert!(
            !value.is_empty() && value.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-'),
            "{name} in container/build.sh is not a plain version: {value}"
        );
        value.to_string()
    };
    let hylo_ref = pinned("HYLO_REF");
    assert!(hylo_ref.starts_with('v') && hylo_ref[1..].split('.').count() == 3, "HYLO_REF in container/build.sh is not vX.Y.Z: {hylo_ref}");
    let toolbase = pinned("TOOLBASE_VERSION");
    assert!(toolbase.split('.').count() == 3, "TOOLBASE_VERSION in container/build.sh is not X.Y.Z: {toolbase}");
    let workflow = std::fs::read_to_string("../../.github/workflows/release.yml").expect("release.yml is read for hylo's repository");
    let hylo_repo = workflow
        .lines()
        .find_map(|l| l.trim().strip_prefix("HYLO_REPOSITORY: ${{ vars.HYLO_REPOSITORY || '").and_then(|r| r.strip_suffix("' }}")))
        .expect("release.yml names HYLO_REPOSITORY's default");
    assert!(
        hylo_repo.split('/').count() == 2 && hylo_repo.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_./".contains(&b)),
        "HYLO_REPOSITORY in release.yml is not <owner>/<repo>: {hylo_repo}"
    );
    let python = text
        .lines()
        .find_map(|l| l.strip_prefix("python_version:"))
        .and_then(|v| v.trim().trim_matches(['"', '\'']).split(',').find_map(|p| p.trim().strip_prefix(">=")))
        .expect("toolkit.yaml's python_version has a >= bound")
        .to_string();
    assert!(python.split('.').count() == 2 && python.split('.').all(|n| n.parse::<u32>().is_ok()), "python_version's bound is not X.Y: {python}");
    println!("cargo:rustc-env=PHENOMATON_HYLO_REF={hylo_ref}");
    println!("cargo:rustc-env=PHENOMATON_HYLO_REPOSITORY={hylo_repo}");
    println!("cargo:rustc-env=PHENOMATON_TOOLBASE_VERSION={toolbase}");
    println!("cargo:rustc-env=PHENOMATON_PYTHON_MIN={python}");
    // The first Python that is too new, when toolkit.yaml names one ("<3.14"); empty when it does not.
    let below = text
        .lines()
        .find_map(|l| l.strip_prefix("python_version:"))
        .and_then(|v| v.trim().trim_matches(['"', '\'']).split(',').find_map(|p| p.trim().strip_prefix('<').filter(|p| !p.starts_with('='))).map(str::to_string))
        .unwrap_or_default();
    assert!(below.is_empty() || (below.split('.').count() == 2 && below.split('.').all(|n| n.parse::<u32>().is_ok())), "python_version's upper bound is not X.Y: {below}");
    println!("cargo:rustc-env=PHENOMATON_PYTHON_BELOW={below}");
    tauri_build::build()
}
