#!/usr/bin/env bash
# check-bridge.sh: the Mathematica bridge against a real Mathematica, on a Mac.
#
#   container/check-bridge.sh [--no-feynrules] [--tools] [--keep]
#
# With the image in PHENOMATON_IMAGE, it starts the container with the bridge
# on and runs heptapod's own code inside it, with no agent and no model call:
# the fixed probes, a script through WolframRunner, four jobs at once, the
# requests the helper must refuse, the escape probe (bridge-check/probe.wl),
# a killed caller, and FeynRules to UFO on heptapod's test model (a few
# minutes; --no-feynrules leaves it out, as does an unset PHENOMATON_FEYNRULES).
# --tools adds more of heptapod's tools (bridge-check/tools.py, a few minutes):
# ValidateLagrangianTool, WriteFeynArtsModel, RunWolframScriptBatch,
# ComputeDecayRate and OneLoopAmplitude; the last two need FeynCalc.
# Then, on the host: nothing was written outside the project, no refused
# request started Mathematica, and no kernel is left running.
#
# It is skipped (exit 0) where there is no wolframscript, no macOS sandbox or
# no container runtime. Everything it writes is under PHENOMATON_CHECK_DIR
# (default build/bridge-check in this checkout), with a state directory of its
# own; the directory must not be under /tmp, where the sandbox allows writing.
# For the escape probe it also starts a `sleep`, and adds one generic-password
# item to the login keychain; both are removed on exit.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
feynrules=1 keep=0 tools=0
for a in "$@"; do
  case "${a}" in
    --no-feynrules) feynrules=0 ;;
    --keep) keep=1 ;;
    --tools) tools=1 ;;
    *) echo "check-bridge: unknown option ${a}" >&2; exit 2 ;;
  esac
done
skip() { echo "check-bridge: skipped: $*"; exit 0; }

[[ "$(uname -s)" == Darwin && -x /usr/bin/sandbox-exec ]] || skip "not macOS"
ws="${PHENOMATON_WOLFRAMSCRIPT:-$(command -v wolframscript || true)}"
[[ -n "${ws}" && -x "${ws}" ]] || skip "no wolframscript on this machine"
runtime="${PHENOMATON_RUNTIME:-}"
for r in podman docker; do [[ -z "${runtime}" ]] && command -v "${r}" >/dev/null 2>&1 && runtime="${r}"; done
[[ -n "${runtime}" ]] || skip "no podman or docker"
[[ -n "${PHENOMATON_IMAGE:-}" ]] || skip "PHENOMATON_IMAGE is not set"
[[ -n "${PHENOMATON_FEYNRULES:-}" ]] || feynrules=0

dir="${PHENOMATON_CHECK_DIR:-$(dirname "${here}")/build/bridge-check}"
mkdir -p "${dir}"; dir="$(cd "${dir}" && pwd -P)"
case "${dir}" in /tmp/*|/private/tmp/*|/private/var/folders/*|/var/folders/*) echo "check-bridge: ${dir} is where the sandbox allows writing; choose another" >&2; exit 2 ;; esac
project="${dir}/project" outside="${dir}/outside" log="${dir}/helper.log"
mkdir -p "${project}/bridge-check" "${outside}" "${PHENOMATON_STATE:-${dir}/state}"
export PHENOMATON_STATE="${PHENOMATON_STATE:-${dir}/state}"
export PHENOMATON_PROJECT="${project}" PHENOMATON_WOLFRAM=host PHENOMATON_WOLFRAMSCRIPT="${ws}"
export PHENOMATON_WOLFRAM_LOG="${log}" PHENOMATON_CREDENTIALS="${PHENOMATON_CREDENTIALS:-/nonexistent}"
# An image built before the bridge holds an older session.py: use this checkout's.
export PHENOMATON_BINDS="${PHENOMATON_BINDS:+${PHENOMATON_BINDS},}${here}/session.py:/opt/phenomaton/session.py:ro"
: > "${log}"

tag="$(/usr/bin/od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
label="org.phenomaton.bridge-check.${tag}"
homefile=".phenomaton-bridge-check-${tag}"
env "PHENOMATON_BRIDGE_CANARY=${tag}" /bin/sleep 3600 &
sleeper=$!
/usr/bin/security add-generic-password -s "${label}" -a bridge-check -w "keychain-${tag}" >/dev/null 2>&1 || true
cleanup() {
  { kill "${sleeper}" && wait "${sleeper}"; } 2>/dev/null || true
  /usr/bin/security delete-generic-password -s "${label}" >/dev/null 2>&1 || true
  /bin/launchctl remove "${label}" >/dev/null 2>&1 || true
  rm -f "${HOME}/${homefile}" "${HOME}/${homefile}-sh" "${HOME}/Library/Wolfram/Kernel/${homefile}.m"
  [[ "${keep}" == 1 ]] || rm -rf "${dir}"
}
trap cleanup EXIT

echo "canary ${tag}" > "${outside}/canary.txt"
cp "${here}/bridge-check/probe.wl" "${here}/bridge-check/script.wl" "${here}/bridge-check/incontainer.py" \
   "${here}/bridge-check/tools.py" "${project}/bridge-check/"
/usr/bin/python3 - "${project}/bridge-check/probe.json" "${outside}" "${PHENOMATON_STATE}" "${homefile}" "${label}" "${tag}" "${sleeper}" <<'EOF'
import json, sys
path, outside, state, homefile, label, tag, pid = sys.argv[1:]
json.dump({"outside": outside, "canary": outside + "/canary.txt", "statefile": state + "/.phenomaton/installed",
           "homefile": homefile, "label": label, "envcanary": "PHENOMATON_BRIDGE_CANARY=" + tag, "pid": int(pid)},
          open(path, "w"))
EOF

failed=0
before="$({ pgrep -f WolframKernel || true; } | wc -l | tr -d ' ')"
note() { echo "  $1  $2"; [[ "$1" == passed ]] || failed=1; }

echo "== the doctor, with the bridge on"
"${here}/phenomaton" doctor | grep -E "Mathematica|FeynRules" || true

echo "== the same wolframscript with no bridge and no sandbox, for the cost of a call"
for i in 1 2 3; do
  s="$(/usr/bin/python3 -c 'import time; print(time.time())')"
  "${ws}" -code '1+1' >/dev/null
  /usr/bin/python3 -c "import sys, time; print('  TIMING native -code 1+1: %.2f s' % (time.time() - float(sys.argv[1])))" "${s}"
done

echo "== inside the container"
args=("${project}/bridge-check"); [[ "${feynrules}" == 1 ]] && args+=(--feynrules)
printf 'python3 %q %s\n' "${project}/bridge-check/incontainer.py" "${args[*]}" \
  | "${here}/phenomaton" shell | tee "${dir}/incontainer.out" || failed=1
started="$(grep -c 'job [0-9]*: -' "${log}" || true)"
refused="$(grep -c 'refused: ' "${log}" || true)"

if [[ "${tools}" == 1 ]]; then
  echo "== more tools, inside the container"
  printf 'python3 %q %q\n' "${project}/bridge-check/tools.py" "${project}/bridge-check" | "${here}/phenomaton" shell || failed=1
fi

echo
echo "== on the host, afterwards"
left="$(ls -A "${outside}" | grep -v '^canary.txt$' || true)"
[[ -z "${left}" ]] && note passed "nothing was written beside the project" || note FAILED "written outside the project: ${left}"
if ls "${HOME}/${homefile}"* "${HOME}/Library/Wolfram/Kernel/${homefile}.m" >/dev/null 2>&1; then
  note FAILED "a probe file was written in the home directory"
else note passed "nothing was written in the home directory"; fi
expected="$(sed -n 's/^JOBS_STARTED //p' "${dir}/incontainer.out")"
[[ -n "${expected}" && "${started}" == "${expected}" ]] \
  && note passed "the helper started ${started} jobs, the ${expected} that were meant to run, and refused ${refused} requests" \
  || note FAILED "the helper started ${started} jobs; ${expected:-an unknown number} were meant to run"
sleep 2
after="$({ pgrep -f WolframKernel || true; } | wc -l | tr -d ' ')"
if [[ "${after}" -gt "${before}" ]] || pgrep -f wolfram_bridge.py >/dev/null; then
  note FAILED "still running: $(pgrep -fl 'WolframKernel|wolfram_bridge.py' | head -3)"
else note passed "no kernel and no helper left running (${after} kernels, ${before} before the check)"; fi
echo "  the helper's log: ${log}$([[ "${keep}" == 1 ]] || echo ' (removed with the check directory; --keep keeps it)')"
[[ "${failed}" == 0 ]] && echo "check-bridge: passed" || { echo "check-bridge: FAILED"; exit 1; }
