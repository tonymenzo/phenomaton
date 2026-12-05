#!/usr/bin/env bash
# Surface this repository's skills and subagents to Claude Code and Codex when
# working inside the repository, under the names toolbase serves them by
# (phenomaton__<skill>). An installed toolkit is surfaced by `tb connect`
# instead; these links are for development in place.
set -euo pipefail
cd "$(dirname "$0")/.."
for harness in .claude .codex; do
  mkdir -p "$harness/skills"
  find "$harness/skills" -maxdepth 1 -type l -name 'phenomaton__*' -delete
  for d in skills/*/; do
    n=$(basename "$d")
    ln -s "../../skills/$n" "$harness/skills/phenomaton__$n"
  done
done
mkdir -p .claude/agents
find .claude/agents -maxdepth 1 -type l -delete
for a in skills/*/agents/*.md; do ln -s "../../$a" ".claude/agents/$(basename "$a")"; done
echo "linked $(ls -d skills/*/ | wc -l | tr -d ' ') skills and $(ls skills/*/agents/*.md | wc -l | tr -d ' ') subagents"
