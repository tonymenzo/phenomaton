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
  # set is a different image): install every version from the image's own
  # copies. Inside the image this copies the files and records the image's
  # configuration; it builds nothing and needs no network. Versions sit side
  # by side in toolbase's cache and a loadout's pin chooses among them; the
  # default of each toolkit goes in last.
  mkdir -p "${HOME}/.phenomaton"
  /opt/phenomaton/venv/bin/python - > "${HOME}/.phenomaton/install.list" <<'PY'
import json
info = json.load(open("/opt/phenomaton/image.json"))
for kit, versions in info["toolkits"].items():
    for version in [v for v in versions if v != info["defaults"][kit]] + [info["defaults"][kit]]:
        print(kit, version)
PY
  while read -r kit version; do
    # A directory, not the tarball: toolbase 0.18 drops --container when it
    # is handed a tarball, and would build an environment of its own.
    echo "phenomaton: first start: installing ${kit} ${version}" >&2      # shown on the start page
    tb install "/opt/phenomaton/toolkits/${kit}/${version}" --container --no-input \
      > "${HOME}/.phenomaton/install-${kit}-${version}.log" 2>&1 < /dev/null \
      || { echo "phenomaton: installing ${kit} ${version} failed:" >&2
           tail -n 30 "${HOME}/.phenomaton/install-${kit}-${version}.log" >&2; exit 1; }
  done < "${HOME}/.phenomaton/install.list"
  printf '%s\n' "${want}" > "${stamp}"
fi

exec "$@"
