#!/usr/bin/env bash
# Build the phenomaton appliance image.
#
#   container/build.sh [--stage-only] [--wolfram] [--sif]
#
# The toolkits are release tarballs, the ones container/toolkits.lock lists:
# each is fetched once into a cache, its sha256 compared with the lock's, and
# placed in the build context. A tarball that is not the lock's is refused,
# and so is a lock whose default versions are not the ones the default
# phenomaton's loadouts pin. The image may hold several versions of a toolkit;
# container/README.md says what listing one claims.
#
# The harness comes from pinned releases: toolbase from PyPI, hylo and
# tooltrace with `git archive` from local checkouts beside this repository, so
# no untracked file of theirs (an .env, a key, a run directory) can reach a
# layer. REF=WORKTREE takes a checkout's tracked files as they are now.
#
#   RUNTIME                 podman | docker            (first found)
#   IMAGE                   phenomaton:<the lock's default phenomaton version>
#   FLAVOR                  full | core                (heptapod's image flavour)
#   BASE_IMAGE              an existing heptapod environment image; skips building one.
#                           "toolkit" is the image the default heptapod's toolkit.yaml offers
#                           (environment.container.image): the one its release published.
#   BUILD_CACHE_FROM        with docker: an image whose layers this build may reuse (the last
#                           release). Layers whose inputs did not change are then the very same
#                           layers, so whoever updates does not fetch them again.
#   TOOLKITS_LOCK           the lock to build from     (container/toolkits.lock)
#   TOOLKIT_TARBALLS        directories (colon separated) searched for <toolkit>-<version>.tar.gz
#                           before any download, to build before an asset is uploaded; the
#                           sha256 must still be the lock's
#   TOOLKIT_CACHE           where verified tarballs are kept, by sha256 (~/.cache/phenomaton/toolkits)
#   GH_TOKEN                read by `gh release download` where there is no login (CI)
#   TOOLBASE_VERSION        the toolbase release on PyPI
#   TOOLBASE_REF            instead of it, a ref of TOOLBASE_REPO (an unreleased toolbase)
#   HYLO_REPO/_REF, TOOLTRACE_REPO/_REF
#   HEPTAPOD_REPO, HEPTAPOD_CONTAINER_REF   where the environment image's recipe comes from;
#                           read only when BASE_IMAGE is not given, or with --wolfram
#   CLAUDE_CODE_VERSION, CODEX_VERSION      default: container/engines/versions.env
#   PYTHON                  a Python with PyYAML, which reads the lock (python3)
#
# --wolfram adds the Wolfram Engine and FeynRules with heptapod's
# Dockerfile.wolfram. That image holds Wolfram's software under Wolfram's
# licence: it is for your own use and must not be pushed to a registry.
# --sif also writes <image>.sif for Apptainer (needs apptainer on PATH).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "${here}/.." && pwd)"
research="$(cd "${repo}/.." && pwd)"

stage_only=0 wolfram=0 sif=0
for arg in "$@"; do
  case "${arg}" in
    --stage-only) stage_only=1 ;;
    --wolfram) wolfram=1 ;;
    --sif) sif=1 ;;
    *) echo "usage: build.sh [--stage-only] [--wolfram] [--sif]" >&2; exit 2 ;;
  esac
done

FLAVOR="${FLAVOR:-full}"
PYTHON="${PYTHON:-python3}"
HEPTAPOD_REPO="${HEPTAPOD_REPO:-${research}/heptapod}"
# The harness at the releases this version was built and checked with. heptapod's container
# directory comes from its main as last fetched, since it is not part of a toolkit release.
HEPTAPOD_CONTAINER_REF="${HEPTAPOD_CONTAINER_REF:-origin/main}"
TOOLBASE_VERSION="${TOOLBASE_VERSION:-0.18.1}"
TOOLBASE_REPO="${TOOLBASE_REPO:-${research}/toolbase}"
HYLO_REPO="${HYLO_REPO:-${research}/hylo}"
HYLO_REF="${HYLO_REF:-v0.4.12}"
TOOLTRACE_REPO="${TOOLTRACE_REPO:-${research}/tooltrace}"
TOOLTRACE_REF="${TOOLTRACE_REF:-v0.3.0}"
lock="${TOOLKITS_LOCK:-${here}/toolkits.lock}"
# FeynRules (GPL-3.0) is shipped in the image: its release archive from GitHub, checked against
# this sha256. FEYNRULES_TARBALL names a file already fetched, for a build without the network.
FEYNRULES_VERSION="${FEYNRULES_VERSION:-2.3.49}"
FEYNRULES_SHA256="${FEYNRULES_SHA256:-b4df007737ffb5f5dabe9f2a44d7354082bf0081126e45c84618517e26fa22be}"
# FeynCalc (GPL-3.0) and the FeynArts (LGPL) it loads as an add-on are shipped too, each as the
# GitHub archive of one commit, checked against its sha256: FeynCalc's own repository, and its
# mirror of FeynArts, which fapatch.py then patches as FeynCalc's FAPatch[] does.
# FEYNCALC_TARBALL and FEYNARTS_TARBALL name files already fetched.
FEYNCALC_VERSION="${FEYNCALC_VERSION:-10.2.0}"
FEYNCALC_COMMIT="${FEYNCALC_COMMIT:-d0ce7a9e1fba772d305c80b0d6976bebf9d39a28}"
FEYNCALC_SHA256="${FEYNCALC_SHA256:-1a97269931212f06af81e3ab8989e99f98d71f0be7d506568be82b941b84dd84}"
FEYNARTS_VERSION="${FEYNARTS_VERSION:-3.12}"
FEYNARTS_COMMIT="${FEYNARTS_COMMIT:-024e6976523eea5ab4d22f6d9869b978b0f3f7a6}"
FEYNARTS_SHA256="${FEYNARTS_SHA256:-497d1df880949300de15acac4b6cf8bd5c914e8c2064da4c51f25d2baa7b96ea}"

# archive <repo> <ref> <dest> [paths...]: the ref's tracked files, nothing else.
archive() {
  local src="$1" ref="$2" dest="$3"; shift 3
  mkdir -p "${dest}"
  if [[ "${ref}" == WORKTREE ]]; then
    # A commit object of the tracked files as they are, without touching the
    # checkout or its stash list; HEAD when nothing is modified.
    ref="$(git -C "${src}" stash create)"; ref="${ref:-HEAD}"
  fi
  git -C "${src}" archive --format=tar "${ref}" -- "$@" | tar -x -C "${dest}"
  git -C "${src}" rev-parse "${ref}^{commit}"
}

stage="${STAGE:-${repo}/build/appliance}"
rm -rf "${stage}"; mkdir -p "${stage}/src" "${stage}/container"
cp -R "${here}/engines" "${here}/entrypoint.sh" "${here}/session.py" "${here}/check.sh" "${here}/toolkits.py" "${stage}/container/"
cp "${here}/Dockerfile" "${stage}/Dockerfile"

# The toolkits: every tarball the lock lists, verified, in the context. Each is also unpacked
# under scan/ for the credential scan below; scan/ is removed again before anything is built.
"${PYTHON}" -c 'import yaml' 2>/dev/null \
  || { echo "build.sh: ${PYTHON} has no PyYAML, which reads the lock (pip install pyyaml, or set PYTHON)" >&2; exit 1; }
echo "toolkits from ${lock}:" >&2
toolkits_json="$("${PYTHON}" "${here}/toolkits.py" stage --lock "${lock}" --dest "${stage}/toolkits" --scan "${stage}/scan")"
default_of() {
  "${PYTHON}" -c 'import json, sys; print(json.loads(sys.argv[1])["defaults"].get(sys.argv[2], ""))' "${toolkits_json}" "$1"
}
phen_version="$(default_of phenomaton)"
hept_version="$(default_of heptapod)"
[[ -n "${phen_version}" && -n "${hept_version}" ]] \
  || { echo "build.sh: the lock must list phenomaton and heptapod" >&2; exit 1; }
IMAGE="${IMAGE:-phenomaton:${phen_version}}"
here_version="$(sed -n 's/^version: *//p' "${repo}/toolkit.yaml" | head -n 1)"
[[ "${here_version}" == "${phen_version}" ]] \
  || echo "build.sh: note: this checkout is phenomaton ${here_version}; the image serves the lock's ${phen_version}" >&2
# The recipe (this directory) is the checkout's, as it is now.
recipe_commit="$(git -C "${repo}" rev-parse HEAD 2>/dev/null || echo unknown)"
[[ -z "$(git -C "${repo}" status --porcelain -- container 2>/dev/null)" ]] || recipe_commit="${recipe_commit}+modified"

if [[ -n "${TOOLBASE_REF:-}" ]]; then
  tb_source="$(archive "${TOOLBASE_REPO}" "${TOOLBASE_REF}" "${stage}/src/toolbase" .)"
  toolbase_spec=/opt/phenomaton/src/toolbase
else
  [[ "${TOOLBASE_VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "build.sh: bad TOOLBASE_VERSION" >&2; exit 1; }
  tb_source="pypi:${TOOLBASE_VERSION}"
  toolbase_spec="toolbase==${TOOLBASE_VERSION}"
fi
hylo_commit="$(archive "${HYLO_REPO}" "${HYLO_REF}" "${stage}/src/hylo" .)"

# pinned <name> <file> <url> <sha256> <staged name>: the archive, fetched once, checked, staged.
pinned_archive() {
  local name="$1" file="$2" url="$3" want="$4" as="$5" got
  if [[ ! -f "${file}" ]]; then
    mkdir -p "$(dirname "${file}")"
    curl -fsSL -o "${file}.part" "${url}" && mv "${file}.part" "${file}" \
      || { rm -f "${file}.part"; echo "build.sh: could not fetch ${name}; name a copy with its _TARBALL setting" >&2; exit 1; }
  fi
  got="$("${PYTHON}" -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "${file}")"
  [[ "${got}" == "${want}" ]] \
    || { echo "build.sh: ${file} has sha256 ${got}, not the pinned ${want}" >&2; exit 1; }
  cp "${file}" "${stage}/${as}"
}
[[ "${FEYNRULES_VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "build.sh: bad FEYNRULES_VERSION" >&2; exit 1; }
[[ "${FEYNCALC_VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "${FEYNARTS_VERSION}" =~ ^[0-9]+\.[0-9]+$ ]] \
  || { echo "build.sh: bad FEYNCALC_VERSION or FEYNARTS_VERSION" >&2; exit 1; }
[[ "${FEYNCALC_COMMIT}" =~ ^[0-9a-f]{40}$ && "${FEYNARTS_COMMIT}" =~ ^[0-9a-f]{40}$ ]] \
  || { echo "build.sh: FEYNCALC_COMMIT and FEYNARTS_COMMIT are full commit ids" >&2; exit 1; }
pinned_archive "FeynRules ${FEYNRULES_VERSION}" "${FEYNRULES_TARBALL:-${repo}/build/feynrules-${FEYNRULES_VERSION}.tar.gz}" \
  "https://github.com/FeynRules/FeynRules/archive/refs/tags/fr-${FEYNRULES_VERSION}.tar.gz" "${FEYNRULES_SHA256}" feynrules.tar.gz
pinned_archive "FeynCalc ${FEYNCALC_VERSION}" "${FEYNCALC_TARBALL:-${repo}/build/feyncalc-${FEYNCALC_COMMIT:0:12}.tar.gz}" \
  "https://github.com/FeynCalc/feyncalc/archive/${FEYNCALC_COMMIT}.tar.gz" "${FEYNCALC_SHA256}" feyncalc.tar.gz
pinned_archive "FeynArts ${FEYNARTS_VERSION}" "${FEYNARTS_TARBALL:-${repo}/build/feynarts-${FEYNARTS_COMMIT:0:12}.tar.gz}" \
  "https://github.com/FeynCalc/feynarts-mirror/archive/${FEYNARTS_COMMIT}.tar.gz" "${FEYNARTS_SHA256}" feynarts.tar.gz
cp "${here}/fapatch.py" "${stage}/fapatch.py"
tt_commit="$(archive "${TOOLTRACE_REPO}" "${TOOLTRACE_REF}" "${stage}/src/tooltrace" .)"

# BASE_IMAGE=toolkit: the image heptapod's own manifest names for this version.
if [[ "${BASE_IMAGE:-}" == toolkit ]]; then
  BASE_IMAGE="$("${PYTHON}" -c 'import sys, yaml
env = (yaml.safe_load(open(sys.argv[1])) or {}).get("environment") or {}
print(((env.get("container") or {}).get("image")) or "")' "${stage}/scan/heptapod/${hept_version}/toolkit.yaml")"
  [[ "${BASE_IMAGE}" =~ ^[a-z0-9][a-z0-9./_-]*:[A-Za-z0-9._-]+$ ]] \
    || { echo "build.sh: heptapod ${hept_version} names no image (environment.container.image in its toolkit.yaml)" >&2; exit 1; }
  [[ "${FLAVOR}" == full ]] || BASE_IMAGE="${BASE_IMAGE}-${FLAVOR}"
  echo "build.sh: base image ${BASE_IMAGE}, from heptapod ${hept_version}'s toolkit.yaml"
fi

# What the harness depends on, for a layer of its own (Dockerfile): the requirements hylo and
# tooltrace declare, with the extras the image installs, and toolbase's release. Sorted, and without
# their own versions, so the file changes only when a dependency does. Where it cannot be worked
# out the file is empty and the install is done in one step, as it always was.
"${PYTHON}" - "${stage}/src" "${toolbase_spec}" > "${stage}/harness-requirements.txt" <<'PY' || : > "${stage}/harness-requirements.txt"
import re, sys
import tomllib
from pathlib import Path

src, toolbase = Path(sys.argv[1]), sys.argv[2]
wanted = set()
for kit, extras in (("hylo", ("claude_agent", "toolbase", "env")), ("tooltrace", ())):
    project = tomllib.loads((src / kit / "pyproject.toml").read_text())["project"]
    wanted.update(project.get("dependencies") or [])
    for extra in extras:
        wanted.update((project.get("optional-dependencies") or {}).get(extra) or [])
own = re.compile(r"^(hylo|tooltrace|toolbase)\b", re.I)
lines = sorted(r.strip() for r in wanted if r.strip() and not own.match(r.strip()))
if re.fullmatch(r"toolbase==[0-9][0-9A-Za-z.]*", toolbase):
    lines.append(toolbase)
print("\n".join(lines))
PY

# heptapod's environment image, when one is built here: the recipe from heptapod's container
# branch, the Python requirements from the default heptapod's own tarball.
envc_commit=""
if [[ -z "${BASE_IMAGE:-}" || "${wolfram}" == 1 ]]; then
  mkdir -p "${stage}/env/scripts" "${stage}/env/tools/oneloop"
  envc_commit="$(archive "${HEPTAPOD_REPO}" "${HEPTAPOD_CONTAINER_REF}" "${stage}/env" container)"
  kit="${stage}/scan/heptapod/${hept_version}"
  cp "${kit}/requirements.txt" "${kit}/toolkit.yaml" "${stage}/env/"
  cp "${kit}/scripts/build_looptools_driver.sh" "${stage}/env/scripts/"
  cp "${kit}/tools/oneloop/looptools_driver.c" "${stage}/env/tools/oneloop/"
fi

# The CLIs' versions: the environment, else the pinned file, so a build is the same on any machine.
pinned() { sed -n "s/^$1=//p" "${here}/engines/versions.env" 2>/dev/null | head -n 1; }
CLAUDE_CODE_VERSION="${CLAUDE_CODE_VERSION:-$(pinned CLAUDE_CODE_VERSION)}"
CODEX_VERSION="${CODEX_VERSION:-$(pinned CODEX_VERSION)}"
[[ "${CLAUDE_CODE_VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "${CODEX_VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] \
  || { echo "build.sh: set CLAUDE_CODE_VERSION and CODEX_VERSION (container/engines/versions.env)" >&2; exit 1; }

# What the image holds, as a label: the launcher and the desktop application read it from the
# image without starting a container ("heptapod=3.14.23,3.14.22;phenomaton=0.12.0", defaults first).
toolkits_label="$("${PYTHON}" -c 'import json, sys
print(";".join(f"{k}=" + ",".join(v) for k, v in json.loads(sys.argv[1])["toolkits"].items()))' "${toolkits_json}")"
[[ "${toolkits_label}" =~ ^[A-Za-z0-9_.,=\;-]+$ ]] || { echo "build.sh: cannot write the toolkits label" >&2; exit 1; }

"${PYTHON}" - "${stage}/image.json" "${toolkits_json}" <<PY
import json, sys
json.dump({
    "image": "${IMAGE}", "flavor": "${FLAVOR}", "wolfram": bool(${wolfram}),
    # toolkits: every version held, the default first. defaults: the one a session gets unless it
    # chooses. tarballs: each version's file, sha256 and where the lock says it is.
    **json.loads(sys.argv[2]),
    "sources": {
        "recipe": "${recipe_commit}", "heptapod_container": "${envc_commit}" or None,
        "base_image": "${BASE_IMAGE:-}" or None,
        "toolbase": "${tb_source}", "hylo": "${hylo_commit}", "tooltrace": "${tt_commit}",
    },
    "engines": {"claude-code": "${CLAUDE_CODE_VERSION}", "codex": "${CODEX_VERSION}"},
    "programs": {
        "feynrules": {"version": "${FEYNRULES_VERSION}", "sha256": "${FEYNRULES_SHA256}", "path": "/opt/feynrules"},
        "feyncalc": {"version": "${FEYNCALC_VERSION}", "commit": "${FEYNCALC_COMMIT}", "sha256": "${FEYNCALC_SHA256}",
                     "path": "/opt/wolfram/Applications/FeynCalc"},
        "feynarts": {"version": "${FEYNARTS_VERSION}", "commit": "${FEYNARTS_COMMIT}", "sha256": "${FEYNARTS_SHA256}",
                     "path": "/opt/wolfram/Applications/FeynCalc/FeynArts"},
    },
}, open(sys.argv[1], "w"), indent=1, sort_keys=True)
PY

# Nothing that looks like a credential may be in the context, even from a ref
# or inside a tarball (scan/ holds what each tarball unpacks to).
hits="$(grep -rIlE --exclude-dir=tests \
  '(sk-ant-[A-Za-z0-9_-]{20,}|sk-proj-[A-Za-z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,})' \
  "${stage}" 2>/dev/null || true)"
if [[ -n "${hits}" ]]; then
  echo "build.sh: these staged files look like they hold a credential; refusing to build:" >&2
  echo "${hits}" >&2; exit 1
fi
find "${stage}" \( -name '.env' -o -name '.env.*' -o -name 'auth.json' -o -name '.credentials.json' \) \
     ! -name '*.example' ! -name '*.template' -print \
  | grep -q . && { echo "build.sh: a credentials file is staged; refusing to build" >&2; exit 1; }
rm -rf "${stage}/scan"                                # scanned; the image unpacks the tarballs itself

echo "staged ${stage} ($(du -sh "${stage}" | cut -f1))"
sed 's/^/  /' "${stage}/image.json"
[[ "${stage_only}" == 1 ]] && exit 0

RUNTIME="${RUNTIME:-$(command -v podman >/dev/null && echo podman || { command -v docker >/dev/null && echo docker; } || true)}"
[[ -n "${RUNTIME}" ]] || { echo "build.sh: no podman or docker on PATH" >&2; exit 1; }

base="${BASE_IMAGE:-}"
if [[ -z "${base}" ]]; then
  base="heptapod-env:${hept_version}-${FLAVOR}"
  "${RUNTIME}" build -f "${stage}/env/container/Dockerfile" --build-arg "FLAVOR=${FLAVOR}" -t "${base}" "${stage}/env"
fi
if [[ "${wolfram}" == 1 ]]; then
  # Wolfram's image is linux/amd64; the whole appliance must then be amd64.
  "${RUNTIME}" build -f "${stage}/env/container/Dockerfile.wolfram" \
    --build-arg "HEPTAPOD_IMAGE=${base}" -t "${base}-wolfram" "${stage}/env"
  base="${base}-wolfram"
fi
# Reusing the last release's layers (docker's BuildKit; the cache it reads is the one the image
# itself carries, which BUILDKIT_INLINE_CACHE writes into this one for the next release).
cache=()
if [[ "${RUNTIME}" == docker && -n "${BUILD_CACHE_FROM:-}" ]]; then
  cache=(--cache-from "${BUILD_CACHE_FROM}" --build-arg BUILDKIT_INLINE_CACHE=1)
elif [[ "${RUNTIME}" == docker ]]; then
  cache=(--build-arg BUILDKIT_INLINE_CACHE=1)
fi
"${RUNTIME}" build -f "${stage}/Dockerfile" ${cache[@]+"${cache[@]}"} \
  --build-arg "BASE_IMAGE=${base}" --build-arg "IMAGE_NAME=${IMAGE}" --build-arg "TOOLBASE_SPEC=${toolbase_spec}" \
  --build-arg "CLAUDE_CODE_VERSION=${CLAUDE_CODE_VERSION}" --build-arg "CODEX_VERSION=${CODEX_VERSION}" \
  --label "org.phenomaton.toolkits=${toolkits_label}" \
  --label "org.phenomaton.feynrules=${FEYNRULES_VERSION}" \
  --label "org.phenomaton.feyncalc=${FEYNCALC_VERSION}" \
  -t "${IMAGE}" "${stage}"
echo "built ${IMAGE} with ${RUNTIME}"

if [[ "${sif}" == 1 ]]; then
  out="${repo}/build/${IMAGE//[:\/]/-}.sif"
  "${RUNTIME}" save --format oci-archive -o "${out%.sif}.oci.tar" "${IMAGE}"
  apptainer build --force "${out}" "oci-archive://${out%.sif}.oci.tar"
  rm -f "${out%.sif}.oci.tar"
  echo "wrote ${out}"
fi
