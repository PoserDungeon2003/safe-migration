#!/usr/bin/env bash
# Package the skill as dist/safe-migration.skill, ready to upload to claude.ai.
# Usage: bash scripts/build-skill.sh   (run from anywhere)
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -n "$(git status --porcelain)" ]; then
  echo "error: working tree is dirty; commit or stash before building" >&2
  exit 1
fi

OUT="dist/safe-migration.skill"
mkdir -p dist
git archive --format=zip --prefix=safe-migration/ --output="$OUT" HEAD:plugins/safe-migration/skills/safe-migration

SKILL_MD_COUNT=$(unzip -l "$OUT" | grep -c "SKILL.md" || true)
if [ "$SKILL_MD_COUNT" -ne 1 ]; then
  echo "error: expected exactly one SKILL.md, found $SKILL_MD_COUNT" >&2
  exit 1
fi

echo "built $OUT ($(du -h "$OUT" | cut -f1 | tr -d ' '))"
