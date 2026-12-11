#!/usr/bin/env bash
# Design merge gate: decides whether a set of changed files may be merged.
#
# Usage:  design-gate.sh <head-commit>  < changed-file-paths (one per line)
# Exit 0: allowed. Exit 1: blocked, with the reason printed on stdout.
#
# Used by the Claude Code PreToolUse hook (.claude/hooks/gate-pr-merge.sh) and by CI.
# Evidence is read from the head commit itself (not the working tree), so it reflects
# exactly what would be merged.
set -euo pipefail

head="${1:?usage: design-gate.sh <head-commit> < changed-files}"
readonly REVIEW_FIRST="Run the UI design review first."
readonly REVIEW_DOC="docs/design-review.md"

# The empty web/ placeholder from milestone 1. Changing only these is not frontend work.
is_scaffold_file() {
  case "$1" in
    web/.gitkeep | web/README.md) return 0 ;;
    *) return 1 ;;
  esac
}

# Reads paths on stdin and prints those that are real frontend implementation files.
frontend_only() {
  local path
  while IFS= read -r path || [[ -n "$path" ]]; do
    path="${path%$'\r'}"
    [[ "$path" == web/* ]] || continue
    is_scaffold_file "$path" || printf '%s\n' "$path"
  done
}

file_exists_at_head() { git cat-file -e "$head:$1" 2>/dev/null; }

image_count_at_head() {
  git ls-tree -r --name-only "$head" -- "$1/" 2>/dev/null | grep -ciE '\.(png|jpe?g|webp)$' || true
}

git rev-parse --verify --quiet "$head^{commit}" >/dev/null || {
  echo "$REVIEW_FIRST Design gate could not find head commit '$head'."
  exit 1
}

changed_files="$(tr -d '\r')"
frontend_changes="$(frontend_only <<<"$changed_files")"
if [[ -z "$frontend_changes" ]]; then
  echo "No frontend implementation changes: design review not required."
  exit 0
fi

problems=()

for doc in docs/DESIGN.md docs/DESIGN-SKILLS.md "$REVIEW_DOC"; do
  file_exists_at_head "$doc" || problems+=("$doc is missing")
done

for dir in docs/screenshots/before docs/screenshots/after; do
  [[ "$(image_count_at_head "$dir")" -gt 0 ]] || problems+=("$dir/ has no screenshots")
done

# Screenshots from an earlier PR do not count: this change must add or update "after" shots.
grep -qiE '^docs/screenshots/after/.+\.(png|jpe?g|webp)$' <<<"$changed_files" ||
  problems+=("this change adds no new screenshots under docs/screenshots/after/")

if file_exists_at_head "$REVIEW_DOC"; then
  review="$(git show "$head:$REVIEW_DOC" | tr -d '\r')"

  verdicts="$(grep -E '^Verdict:' <<<"$review" || true)"
  if [[ "$(grep -c . <<<"$verdicts")" -ne 1 ]] || ! grep -qE '^Verdict:[[:space:]]*APPROVED[[:space:]]*$' <<<"$verdicts"; then
    problems+=("$REVIEW_DOC must contain exactly one verdict line, 'Verdict: APPROVED'")
  fi

  reviewed="$(grep -oE '^Reviewed commit:[[:space:]]*[0-9a-f]{7,40}' <<<"$review" | head -n1 | grep -oE '[0-9a-f]{7,40}$' || true)"
  if [[ -z "$reviewed" ]]; then
    problems+=("$REVIEW_DOC has no 'Reviewed commit: <sha>' line")
  elif ! git rev-parse --verify --quiet "$reviewed^{commit}" >/dev/null; then
    problems+=("reviewed commit $reviewed does not exist in this repository")
  elif ! git merge-base --is-ancestor "$reviewed" "$head"; then
    problems+=("reviewed commit $reviewed is not part of this branch")
  else
    # The review only counts if no frontend file changed after the reviewed commit.
    changed_since="$(git -c core.quotePath=false diff --no-renames --name-only "$reviewed" "$head" -- web/ | frontend_only)"
    if [[ -n "$changed_since" ]]; then
      problems+=("frontend files changed after the reviewed commit ${reviewed:0:7}, e.g. $(head -n1 <<<"$changed_since")")
    fi
  fi
fi

if ((${#problems[@]} > 0)); then
  count="$(wc -l <<<"$frontend_changes" | tr -d ' ')"
  first="$(head -n1 <<<"$frontend_changes")"
  reasons="$(printf '%s; ' "${problems[@]}")"
  echo "$REVIEW_FIRST This change touches $count frontend file(s) (e.g. $first) but the design evidence is incomplete: ${reasons%; }."
  exit 1
fi

echo "Frontend changes have current design review evidence."
exit 0
