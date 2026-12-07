# syntax=docker/dockerfile:1
#
# The phenomaton appliance: one image that holds the whole system, so a machine
# needs only a container runtime and a browser.
#
#   heptapod's environment image   MG5_aMC, Pythia 8, Delphes, Rivet, TeX, ...
#   + the harness                  toolbase, hylo, tooltrace (their own venv)
#   + the engines                  Claude Code and Codex CLIs (their own prefix)
#   + FeynRules, FeynCalc, FeynArts  pinned releases, for a Mathematica the user has
#   + the toolkits                 heptapod and phenomaton from release tarballs,
#                                  every version container/toolkits.lock lists,
#                                  installed at first run
#
# Build it with container/build.sh, which fetches and verifies the tarballs,
# stages the harness from pinned releases (so no untracked file, key or .env
# can reach a layer) and records all of it in /opt/phenomaton/image.json.
#
# Nothing here is a secret and nothing runs as root at run time: the image is
# run as the calling user, with a state directory as HOME and a project
# directory as /work (container/phenomaton, container/README.md).

ARG BASE_IMAGE

# ── toolkits: each tarball checked against image.json and unpacked ──────────
# In a stage of its own, so the image holds each toolkit once, as files, at
# /opt/phenomaton/toolkits/<toolkit>/<version>. Nothing is fetched here or at
# run time: a compute node has no network.
FROM ${BASE_IMAGE} AS toolkits
USER root
COPY toolkits /tmp/toolkits
COPY image.json container/toolkits.py /tmp/
RUN python /tmp/toolkits.py unpack --image /tmp/image.json --from /tmp/toolkits --to /opt/phenomaton/toolkits \
 && chmod -R a+rX,go-w /opt/phenomaton/toolkits

FROM ${BASE_IMAGE}
USER root
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# ── engines: Node and the two agent CLIs, in a prefix of their own ──────────
# Pinned by build.sh to the versions on the building machine unless set.
ARG NODE_VERSION=26
ARG CLAUDE_CODE_VERSION
ARG CODEX_VERSION
RUN test -n "${CLAUDE_CODE_VERSION}" && test -n "${CODEX_VERSION}" \
 && micromamba create -y -p /opt/node -c conda-forge "nodejs=${NODE_VERSION}" \
 && micromamba clean -afy \
 && PATH=/opt/node/bin:$PATH npm install -g --prefix /opt/node --no-fund --no-audit \
      "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" "@openai/codex@${CODEX_VERSION}" \
 && PATH=/opt/node/bin:$PATH npm cache clean --force \
 && rm -rf /root/.npm \
 && chmod -R a+rX,go-w /opt/node

# The steps below are in the order of how seldom they change: the programs and
# tools first, then the harness, then the toolkits and this release's own
# files. A build reuses every layer up to the first one whose inputs changed
# (build.sh, BUILD_CACHE_FROM), so an update fetches only what comes after it.

# ── FeynRules (GPL-3.0), from its release archive, checked by build.sh ───────
# Used as it is where the image has a Mathematica (the Wolfram flavor, or one
# mounted in). On a Mac, where Mathematica runs on the host through the bridge,
# the launcher copies it out to the host for that Mathematica to load.
COPY feynrules.tar.gz /tmp/feynrules.tar.gz
RUN mkdir -p /opt/feynrules \
 && tar -xzf /tmp/feynrules.tar.gz -C /opt/feynrules --strip-components=1 \
 && test -f /opt/feynrules/FeynRules.m && test -f /opt/feynrules/LICENSE \
 && rm /tmp/feynrules.tar.gz \
 && chmod -R a+rX,go-w /opt/feynrules \
 && { grep -q '^feynrules_path:' /etc/toolbase/config.yaml || echo 'feynrules_path: /opt/feynrules' >> /etc/toolbase/config.yaml; }

# ── FeynCalc (GPL-3.0) with FeynArts (LGPL) as its add-on, checked by build.sh ──
# Under /opt/wolfram/Applications, with /opt/wolfram as Mathematica's base
# directory: `<< FeynCalc`` then finds it, after a FeynCalc of the user's own.
# FeynArts is patched for FeynCalc here, as FAPatch[] would on first load.
# Used as FeynRules is: by a Mathematica in the image, or copied out for the bridge.
COPY feyncalc.tar.gz feynarts.tar.gz fapatch.py /tmp/
RUN mkdir -p /opt/wolfram/Applications/FeynCalc/FeynArts \
 && tar -xzf /tmp/feyncalc.tar.gz -C /opt/wolfram/Applications --strip-components=1 --wildcards '*/FeynCalc' \
 && tar -xzf /tmp/feynarts.tar.gz -C /opt/wolfram/Applications/FeynCalc/FeynArts --strip-components=1 \
 && python3 /tmp/fapatch.py /opt/wolfram/Applications/FeynCalc/FeynArts \
 && test -f /opt/wolfram/Applications/FeynCalc/FeynCalc.m && test -f /opt/wolfram/Applications/FeynCalc/COPYING \
 && head -n 1 /opt/wolfram/Applications/FeynCalc/FeynArts/FeynArts.m | grep -q 'Patched for use with FeynCalc' \
 && rm /tmp/feyncalc.tar.gz /tmp/feynarts.tar.gz /tmp/fapatch.py \
 && chmod -R a+rX,go-w /opt/wolfram
ENV MATHEMATICA_BASE=/opt/wolfram WOLFRAM_BASE=/opt/wolfram

# ── small command-line tools an agent reaches for ───────────────────────────
# pdftotext (poppler-utils) to read a paper's PDF, jq, unzip, wget. Python
# packages are not added here: `pip install` works for the user at run time.
RUN apt-get update \
 && apt-get install -y --no-install-recommends poppler-utils jq unzip wget \
 && rm -rf /var/lib/apt/lists/* \
 && command -v pdftotext jq unzip wget >/dev/null

# ── login shells keep the image's programs ──────────────────────────────────
# /etc/profile resets PATH, so a login shell (Codex runs every command in one,
# `bash -lc`) lost /opt/conda/bin and found the system's bare python3 with no
# numpy. The image's own PATH is put back for them, and checked here.
RUN printf 'export PATH="%s"\n' "${PATH}" > /etc/profile.d/phenomaton.sh \
 && chmod 0644 /etc/profile.d/phenomaton.sh \
 && bash -lc 'test "$(command -v python3)" = /opt/conda/bin/python3 && python3 -c "import numpy, scipy, sympy, matplotlib"'

# ── harness: toolbase, hylo and tooltrace in a venv apart from heptapod's ───
# The toolkits' tools run on the image's own Python (/opt/conda); the harness
# must not share its packages, exactly as toolbase keeps them apart on a host.
# toolbase is its release on PyPI (TOOLBASE_SPEC is toolbase==<version>), or
# a staged checkout when build.sh is given TOOLBASE_REF.
#
# In two layers. The first holds what the harness depends on (build.sh lists
# it in harness-requirements.txt, from hylo's and tooltrace's own metadata):
# some 240 MB that a release seldom changes, so an update does not fetch it
# again. The second installs hylo and tooltrace themselves over it, a few MB
# that most releases change. The second step is the whole install, as it was:
# if the list missed something, pip adds it there and nothing is wrong.
COPY harness-requirements.txt /tmp/harness-requirements.txt
RUN python -m venv /opt/phenomaton/venv \
 && if [ -s /tmp/harness-requirements.txt ]; then \
      /opt/phenomaton/venv/bin/pip install --no-cache-dir -r /tmp/harness-requirements.txt; \
    fi \
 && rm /tmp/harness-requirements.txt \
 && chmod -R a+rX,go-w /opt/phenomaton/venv
ARG TOOLBASE_SPEC
COPY src /opt/phenomaton/src
# (Permissions only on what this step wrote: a chmod over the whole venv would
# store the layer above a second time.)
RUN test -n "${TOOLBASE_SPEC}" \
 && touch /tmp/before \
 && /opt/phenomaton/venv/bin/pip install --no-cache-dir \
      "${TOOLBASE_SPEC}" \
      "/opt/phenomaton/src/hylo[claude_agent,toolbase,env]" \
      /opt/phenomaton/src/tooltrace \
 && rm -rf /opt/phenomaton/src \
 && find /opt/phenomaton/venv -newer /tmp/before -exec chmod a+rX,go-w {} + \
 && rm /tmp/before \
 && for cmd in tb hylo tooltrace; do \
      test -x "/opt/phenomaton/venv/bin/${cmd}" \
        && ln -s "/opt/phenomaton/venv/bin/${cmd}" "/usr/local/bin/${cmd}" || exit 1; \
    done \
 && for cmd in node claude codex; do \
      test -x "/opt/node/bin/${cmd}" && ln -s "/opt/node/bin/${cmd}" "/usr/local/bin/${cmd}" || exit 1; \
    done

# ── toolkits: files only; installed into the user's state at first run ──────
COPY --from=toolkits /opt/phenomaton/toolkits /opt/phenomaton/toolkits
COPY image.json /opt/phenomaton/image.json
COPY container/engines /opt/phenomaton/engines
COPY container/entrypoint.sh /usr/local/bin/phenomaton-entrypoint
COPY container/session.py /opt/phenomaton/session.py
COPY container/check.sh /usr/local/bin/phenomaton-check
RUN chmod 0755 /usr/local/bin/phenomaton-entrypoint /usr/local/bin/phenomaton-check \
 && printf '#!/bin/sh\nexec /opt/phenomaton/venv/bin/python /opt/phenomaton/session.py "$@"\n' \
      > /usr/local/bin/phenomaton-session \
 && chmod 0755 /usr/local/bin/phenomaton-session \
 && find /opt/phenomaton -path /opt/phenomaton/venv -prune -o -path /opt/phenomaton/toolkits -prune -o \
      -exec chmod a+rX,go-w {} +
# Permissions are set in the step that writes each tree (above), never over a
# tree an earlier layer holds: a recursive chmod here stored a second copy of
# the engines and the harness, 2 GB that every update had to fetch again.

# toolbase is inside the image it serves from: nothing to pull or wrap
# (toolbase envs/container.py). The image names itself for the install record.
ARG IMAGE_NAME=phenomaton
ENV TOOLBASE_CONTAINER_RUNTIME=inside \
    TOOLBASE_CONTAINER_IMAGE=${IMAGE_NAME} \
    PHENOMATON_IMAGE=${IMAGE_NAME} \
    PYTHONDONTWRITEBYTECODE=1 \
    DISABLE_AUTOUPDATER=1

LABEL org.opencontainers.image.title="phenomaton" \
      org.opencontainers.image.description="Phenomaton with its tools, harness and engines" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"

WORKDIR /work
ENTRYPOINT ["/usr/local/bin/phenomaton-entrypoint"]
CMD ["phenomaton-session", "serve"]
