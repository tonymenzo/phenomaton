#!/usr/bin/env bash
# A release's notes: its section of CHANGELOG.md, without the heading.
#
#   scripts/release_notes.sh <version>      (0.13.8, or v0.13.8)
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
version="${1:?usage: release_notes.sh <version>}"; version="${version#v}"
notes="$(awk -v h="## phenomaton ${version}" '$0 == h { found = 1; next } /^## / { if (found) exit } found' "${repo}/CHANGELOG.md")"
[[ -n "${notes//[[:space:]]/}" ]] || { echo "release_notes.sh: CHANGELOG.md has no section for ${version}" >&2; exit 1; }
printf '%s\n' "${notes}"
