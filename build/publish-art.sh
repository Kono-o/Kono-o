#!/usr/bin/env bash
# Replaces the art branch with one commit holding whatever is in assets/, if any of it is new.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)/assets"
export GIT_DIR=../.git GIT_WORK_TREE=. GIT_INDEX_FILE
GIT_INDEX_FILE=$(mktemp -u)
trap 'rm -f "$GIT_INDEX_FILE"' EXIT
git add --all --force .
tree=$(git write-tree)
if git fetch -q --depth 1 origin art && [ "$(git rev-parse 'FETCH_HEAD^{tree}')" = "$tree" ]; then
  echo "Nothing has changed"
  exit
fi
commit=$(git commit-tree "$tree" -m "Pictures for $(date -u +%F)")
git push --force origin "$commit:refs/heads/art"
