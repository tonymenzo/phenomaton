#!/usr/bin/env bash
# Pack this repository's toolkit for a release: phenomaton-<version>.tar.gz
# and phenomaton.tar.gz (the same bytes) in build/, or in the directory given.
#
#   scripts/pack_release.sh [ref] [output directory]      (default: HEAD, build/)
#
# The release workflow runs this on a tag and attaches both files; a developer
# runs it to build an image before a release exists
# (TOOLKIT_TARBALLS=build container/build.sh). Given a tag v<version>, it
# stops unless toolkit.yaml says that version.
#
# The shipped loadouts (.toolbase/loadouts) are kept: `tb export` leaves
# .toolbase out as a project's own state, and the image's launcher offers them.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ref="${1:-HEAD}"
out="${2:-${repo}/build}"
args=(--repo "${repo}" --ref "${ref}" --out "${out}" --keep .toolbase/loadouts --latest)
[[ "${ref}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] && args+=(--expect-version "${ref}")
exec "${PYTHON:-python3}" "${repo}/scripts/pack_toolkit.py" "${args[@]}"
