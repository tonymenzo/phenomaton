#!/usr/bin/env bash
# The appliance's entrypoint: make the state directory ready, then run the
# command. Apptainer's `run` calls this too (it becomes the runscript).
#
# State is the caller's HOME inside the container: a directory of their own
# on the host, holding the toolkit installs, engine logins and session
# records, and nothing else of theirs.
set -euo pipefail
umask 077

if [[ "$(id -u)" == 0 && "${PHENOMATON_ALLOW_ROOT:-}" != 1 ]]; then
  echo "phenomaton: refusing to run as root; run it with container/phenomaton," \
       "which maps your own user (PHENOMATON_ALLOW_ROOT=1 overrides)" >&2
  exit 1
fi
if [[ -z "${HOME:-}" || ! -w "${HOME}" ]]; then
  echo "phenomaton: HOME (${HOME:-unset}) is not writable; mount a state directory there" >&2
  exit 1
fi

stamp="${HOME}/.phenomaton/installed"
want="$(sha256sum /opt/phenomaton/image.json | cut -d' ' -f1)"
if [[ "$(cat "${stamp}" 2>/dev/null || true)" != "${want}" ]]; then
  # First run in this state directory, or a different image (image.json
  # names every version held and each tarball's sha256, so any change to the
  # set is a different image): install from the image's own copies whatever
  # this state directory does not already hold. Inside the image an install
  # copies the files and records the image's configuration; it builds nothing
  # and needs no network.
  #
  # A toolkit version is installed again only when it changed. What an install
  # depends on is the toolkit's files (its tarball's sha256, from image.json),
  # the image's program paths (/etc/toolbase/config.yaml) and its Python;
  # ${HOME}/.phenomaton/installs.json keeps those for each version installed,
  # and one whose three still match, and which toolbase still holds, is left
  # as it is. (toolbase's own record of such an install names the image it was
  # made under; image.json is what says which image is running.) Versions sit
  # side by side in toolbase's cache and a loadout's pin chooses among them;
  # where any version of a toolkit is installed, its default goes in last.
  mkdir -p "${HOME}/.phenomaton"
  /opt/phenomaton/venv/bin/python - "${HOME}" > "${HOME}/.phenomaton/install.list" <<'PY'
import hashlib, json, platform, sys
from pathlib import Path

home = Path(sys.argv[1])
info = json.load(open("/opt/phenomaton/image.json"))
try:
    config = hashlib.sha256(Path("/etc/toolbase/config.yaml").read_bytes()).hexdigest()
except OSError:
    config = ""
try:
    held = json.loads((home / ".phenomaton" / "installs.json").read_text())
except (OSError, ValueError):
    held = {}
if not isinstance(held, dict):
    held = {}
for kit, versions in info["toolkits"].items():
    default = info["defaults"][kit]
    todo = []
    for version in versions:
        sha = ((info.get("tarballs") or {}).get(kit) or {}).get(version, {}).get("sha256")
        want = f"{sha}:{config}:{platform.python_version()}" if sha else None
        here = (home / ".toolbase" / "cache" / kit / version / ".tb_meta.json").is_file()
        if not (want and here and held.get(f"{kit} {version}") == want):
            todo.append((version, want or ""))
    if todo and default not in [v for v, _ in todo]:
        sha = ((info.get("tarballs") or {}).get(kit) or {}).get(default, {}).get("sha256")
        todo.append((default, f"{sha}:{config}:{platform.python_version()}" if sha else ""))
    for version, want in sorted(todo, key=lambda t: t[0] == default):
        print(kit, version, want or "-")
PY
  # "first start" in a new state directory; after that, a new image.
  [[ -f "${HOME}/.phenomaton/installs.json" || -f "${stamp}" ]] && said="new image" || said="first start"
  while read -r kit version mark; do
    # A directory, not the tarball: toolbase 0.18 drops --container when it
    # is handed a tarball, and would build an environment of its own.
    echo "phenomaton: ${said}: installing ${kit} ${version}" >&2      # shown on the start page
    tb install "/opt/phenomaton/toolkits/${kit}/${version}" --container --no-input \
      > "${HOME}/.phenomaton/install-${kit}-${version}.log" 2>&1 < /dev/null \
      || { echo "phenomaton: installing ${kit} ${version} failed:" >&2
           tail -n 30 "${HOME}/.phenomaton/install-${kit}-${version}.log" >&2; exit 1; }
    /opt/phenomaton/venv/bin/python - "${HOME}/.phenomaton/installs.json" "${kit} ${version}" "${mark}" <<'PY'
import json, os, sys
path, key, want = sys.argv[1:]
try:
    held = json.load(open(path))
except (OSError, ValueError):
    held = {}
if not isinstance(held, dict):
    held = {}
if want == "-":
    held.pop(key, None)
else:
    held[key] = want
tmp = path + ".tmp"
json.dump(held, open(tmp, "w"), indent=1, sort_keys=True)
os.replace(tmp, path)
PY
  done < "${HOME}/.phenomaton/install.list"
  printf '%s\n' "${want}" > "${stamp}"
fi

exec "$@"
