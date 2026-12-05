#!/usr/bin/env bash
# What the appliance promises, checked the way it is run: as the calling user,
# through the entrypoint, with a state directory as HOME. No model is called.
#
#   phenomaton-check            (container/phenomaton check runs it)
#
# heptapod-check covers the external programs; this covers the layers above.
set -euo pipefail
step() { printf '== %s\n' "$*"; }
project="${PHENOMATON_WORK:-/work}"                       # the project: its own path on a Mac

step "not root, HOME and the project writable"
[[ "$(id -u)" != 0 ]]
touch "${HOME}/.phenomaton/.w" "${project}/.w" && rm -f "${HOME}/.phenomaton/.w" "${project}/.w"

step "harness and engines"
printf '  %s\n' "toolbase $(tb --version 2>&1 | tail -n 1)" "hylo $(/opt/phenomaton/venv/bin/python -c "import importlib.metadata as m; print(m.version(\"hylo\"))")" \
  "claude $(claude --version 2>&1 | tail -n 1)" "codex $(codex --version 2>&1 | tail -n 1)"
command -v tooltrace >/dev/null

step "the harness and the tools use different interpreters"
[[ "$(readlink -f "$(command -v tb)")" == /opt/phenomaton/venv/* ]]
[[ "$(command -v python3)" == /opt/conda/bin/python3 ]]

step "toolkits installed inside the image, every version it holds"
python3 - > /tmp/other-versions <<'PY'
import json, pathlib, sys
info = json.load(open("/opt/phenomaton/image.json"))
cache = pathlib.Path.home() / ".toolbase" / "cache"
for name, versions in info["toolkits"].items():
    for version in versions:
        slot = cache / name / version
        if not slot.is_dir():
            sys.exit(f"{name} {version} is not installed under {cache}")
        if (slot / ".venv").exists():
            sys.exit(f"{name} {version} built a venv; it should run on the image's Python")
        said = [l.split(":", 1)[1].strip().strip("'\"") for l in (slot / "toolkit.yaml").read_text().splitlines()
                if l.startswith("version:")]
        if said != [version]:
            sys.exit(f"{slot} holds {name} {said}, not {version}")
        default = version == info["defaults"][name]
        print(f"  {name} {version}{' (default)' if default else ''}", file=sys.stderr)
        if not default:
            print(f"{name}={version}")
PY

step "a project provisions, and toolbase serves the version asked for, for each version held"
# serves <toolkit> <version>: the install toolbase would start that toolkit from in this project
# (its own discovery, which an Orchestrator uses) is that version's.
serves() {
  (cd "${project}" && /opt/phenomaton/venv/bin/python - "$1" "$2") <<'PY'
import sys
from pathlib import Path
from toolbase.serve.orchestrator import discover_toolkits
name, version = sys.argv[1:]
found = next((d for d in discover_toolkits() if d.name == name), None)
if found is None or Path(found.path).name != version:
    sys.exit(f"this project should be served {name} {version}; toolbase resolves {getattr(found, 'path', None)}")
print(f"  {name} {version}: served from {found.path}")
PY
}
# A project on a version other than the default runs under a copy of its loadout that pins it,
# made the project's active one. The choice is remembered, so the next start without it serves
# the same; `default` clears it, and the project is left on the defaults.
while IFS='=' read -r kit other; do
  phenomaton-session provision --mode assistant --engine claude --toolkit-version "${kit}=${other}" >/dev/null </dev/null
  serves "${kit}" "${other}"
  phenomaton-session provision --mode assistant --engine claude >/dev/null 2>&1 </dev/null
  serves "${kit}" "${other}" | sed 's/$/ (remembered)/'
  phenomaton-session provision --mode assistant --engine claude --toolkit-version "${kit}=default" >/dev/null 2>&1 </dev/null
done < /tmp/other-versions
phenomaton-session provision --mode assistant --engine claude >/dev/null
python3 -c 'import json; [print(k, v) for k, v in json.load(open("/opt/phenomaton/image.json"))["defaults"].items()]' \
  | while read -r kit version; do serves "${kit}" "${version}"; done
printf '  loadouts:\n'
for f in "${project}"/.toolbase/loadouts/*.yaml; do
  name="$(basename "${f}" .yaml)"
  (cd "${project}" && tb serve --loadout "${name}" --dry-run) > "/tmp/dry-${name}.log" 2>&1 \
    || { tail -n 30 "/tmp/dry-${name}.log" >&2; exit 1; }
  printf '  %s\n' "${name}"
done

step "hylo accepts the configuration"
(cd "${project}" && hylo check .hylo/config.yaml) > /tmp/hylo-check.log 2>&1 \
  || { tail -n 30 /tmp/hylo-check.log >&2; exit 1; }

step "the page: the hub starts and has configured itself"
PHENOMATON_PORT=18765 PHENOMATON_BIND=127.0.0.1 phenomaton-session hub > /tmp/hub.log 2>&1 &
hub=$!
for _ in $(seq 1 60); do grep -q 'token=' /tmp/hub.log 2>/dev/null && break; sleep 1; done
token="$(grep -oE 'token=[A-Za-z0-9_-]+' /tmp/hub.log | head -n 1 | cut -d= -f2)"
[[ -n "${token}" ]] || { kill "${hub}" 2>/dev/null; tail -n 30 /tmp/hub.log >&2; exit 1; }
python3 - "${token}" <<'PY' || { kill "${hub}" 2>/dev/null; exit 1; }
import json, sys, urllib.request, urllib.error
def get(path, token=sys.argv[1]):
    req = urllib.request.Request("http://127.0.0.1:18765" + path, headers={"X-Hylo-Token": token} if token else {})
    return json.load(urllib.request.urlopen(req, timeout=120))
try:
    get("/hub/api/info", token=None); sys.exit("the hub answered without its token")
except urllib.error.HTTPError as exc:
    assert exc.code == 401, exc.code
info = get("/hub/api/info")
assert info["name"] == "phenomaton", info["name"]
presets = get("/hub/api/presets")["presets"]
axes = info["extensions"][0]["preset_axes"]
assert len(axes["presets"]) == 6 and all(p.get("preset") for p in axes["presets"]), "the six presets by two choices"
catalog = get("/hub/api/catalog")
assert catalog["available"], catalog.get("reason")
kits = {k["name"]: k for k in catalog["toolkits"]}
assert set(kits) == {"heptapod", "phenomaton"}, sorted(kits)
off = sorted(b["name"] for b in kits["heptapod"]["bundles"] if b.get("unavailable"))
print(f"  presets {len(presets)}; heptapod bundles {len(kits['heptapod']['bundles'])}, not set up here: {', '.join(off) or 'none'}")
core = {"mg5", "pythia", "delphes", "rivet", "form", "pdg", "nda"}
assert not core & set(off), f"bundles the image should provide are unavailable: {sorted(core & set(off))}"
import time
for _ in range(90):                      # the checks run in the background as the hub starts
    doctor = get("/hub/api/doctor")
    if not doctor.get("running") and doctor.get("rows"):
        break
    time.sleep(1)
rows = doctor.get("rows") or []
assert rows, "the setup checks never reported"
bad = [r["name"] for r in rows if r["required"] and not r["ok"]]
image = json.load(open("/opt/phenomaton/image.json"))
kits = {r["name"]: r["detail"] for r in rows if r.get("group") == "Toolkits"}
assert set(kits) == set(image["defaults"]), f"the setup page's Toolkits rows are {sorted(kits)}"
for kit, version in image["defaults"].items():
    assert kits[kit].split(" ")[0] == version, f"{kit}: the setup page says {kits[kit]!r}, the default is {version}"
    print(f"  {kit}: {kits[kit]}")
print(f"  setup checks {len(rows)}; required and failing: {', '.join(bad) or 'none'}")
PY
kill "${hub}" 2>/dev/null; wait "${hub}" 2>/dev/null || true

step "external programs (heptapod-check ${PHENOMATON_FLAVOR:-full})"
heptapod-check "${PHENOMATON_FLAVOR:-full}" | sed 's/^/  /'

step "MG5 runs from this user's seat: generate, output, and compute a width"
work="$(mktemp -d)"; trap 'rm -rf "${work}"' EXIT
printf 'generate z > e+ e-\noutput %s/zee\nlaunch %s/zee\n' "${work}" "${work}" > "${work}/run.mg5"
python3 /opt/MG5_aMC/bin/mg5_aMC "${work}/run.mg5" > "${work}/mg5.log" 2>&1 \
  || { tail -n 40 "${work}/mg5.log" >&2; exit 1; }
# A width must actually have come out, and be the Z's (83.9 MeV to e+ e-).
width="$(grep -E 'Width *:' "${work}/mg5.log" | tail -n 1 | awk '{print $3}')"
python3 -c "import sys; w=float(sys.argv[1]); sys.exit(0 if 0.07 < w < 0.10 else 'unexpected width %s GeV' % w)" "${width:-nan}"
echo "  Gamma(Z -> e+ e-) = ${width} GeV"

step "phenomaton appliance: all checks passed"
