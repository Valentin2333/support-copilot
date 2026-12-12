#!/usr/bin/env bash
# Claude Code PreToolUse hook (matcher: Bash).
#
# Denies `gh pr merge` when the pull request changes frontend code (web/) without
# current design review evidence. Every other command passes through untouched.
# The decision itself lives in scripts/design-gate.sh, which CI also runs, because
# a local hook is not a repository-wide security boundary.
#
# Fails closed: if the PR cannot be inspected, the merge is denied.
set -uo pipefail

readonly REVIEW_FIRST="Run the UI design review first."
readonly GATE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/scripts/design-gate.sh"

# `gh`, `gh.exe` or a path to either, optionally with --repo/-R before `merge`.
readonly GH='(^|[^[:alnum:]_-])gh(\.exe)?'
readonly REPO_FLAG='((-R|--repo)([[:space:]]+|=)[^[:space:]]+[[:space:]]+)?'
readonly MERGE_PATTERN="${GH}[[:space:]]+${REPO_FLAG}pr[[:space:]]+${REPO_FLAG}merge([[:space:]]|\$)"
# Merging through the REST API (gh api .../pulls/<n>/merge) skips `gh pr merge` entirely.
readonly API_MERGE_PATTERN="${GH}[[:space:]].*api.*pulls/[0-9]+/merge"

deny() {
  jq -n --arg reason "$1" \
    '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $reason}}'
  exit 0
}

input="$(cat)"

if ! command -v jq >/dev/null 2>&1; then
  # Cannot parse safely without jq: deny anything that looks like a merge.
  if grep -qE "$MERGE_PATTERN|$API_MERGE_PATTERN" <<<"$input"; then
    printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"Run the UI design review first. The design merge gate needs jq, which is not installed."}}'
  fi
  exit 0
fi

command="$(jq -r '.tool_input.command // empty' <<<"$input")"

if grep -qE "$API_MERGE_PATTERN" <<<"$command"; then
  deny "$REVIEW_FIRST Merging through the GitHub API bypasses the design merge gate; use gh pr merge instead."
fi
grep -qE "$MERGE_PATTERN" <<<"$command" || exit 0

# The gh invocation that merges, up to the next shell separator.
merge_call="$(grep -oE "${MERGE_PATTERN#*)}[^;&|]*" <<<"$command" | head -n1)"

# Split into words, honouring quotes; fall back to plain whitespace splitting.
words="$(xargs -n1 printf '%s\n' <<<"$merge_call" 2>/dev/null)" || words="$(tr -s '[:space:]' '\n' <<<"$merge_call")"

selector=""
repo=""
expect=""
seen_merge=false
while IFS= read -r word; do
  [[ -z "$word" ]] && continue
  case "$expect" in
    repo) repo="$word"; expect=""; continue ;;
    value) expect=""; continue ;;
  esac
  case "$word" in
    -R | --repo) expect="repo" ;;
    --repo=*) repo="${word#--repo=}" ;;
    --auto | --admin)
      deny "$REVIEW_FIRST '$word' merges without the checks this gate relies on; merge explicitly once the PR is ready." ;;
    -t | --subject | -b | --body | -F | --body-file | --match-head-commit | -A | --author-email) expect="value" ;;
    -*) ;;
    merge) $seen_merge && [[ -z "$selector" ]] && selector="$word"; seen_merge=true ;;
    *) $seen_merge && [[ -z "$selector" ]] && selector="$word" ;;
  esac
done <<<"$words"

cd "${CLAUDE_PROJECT_DIR:-.}" || deny "$REVIEW_FIRST The design merge gate could not enter the project directory."

repo_args=()
[[ -n "$repo" ]] && repo_args=(--repo "$repo")
selector_args=()
[[ -n "$selector" ]] && selector_args=("$selector")

errors="$(mktemp)"
trap 'rm -f "$errors"' EXIT

pr_info="$(gh pr view "${selector_args[@]}" "${repo_args[@]}" --json number,headRefOid,changedFiles,url --jq '"\(.number) \(.headRefOid) \(.changedFiles) \(.url)"' 2>"$errors")" ||
  deny "$REVIEW_FIRST The design merge gate could not inspect the pull request (${selector:-current branch}): $(tr '\n' ' ' <"$errors")"
read -r pr_number head_sha changed_count pr_url <<<"${pr_info//$'\r'/}"

# List the files of exactly the PR inspected above: host and repository come from its URL.
[[ "$pr_url" =~ ^https://([^/]+)/([^/]+/[^/]+)/pull/([0-9]+)$ && "${BASH_REMATCH[3]}" == "$pr_number" ]] ||
  deny "$REVIEW_FIRST The design merge gate could not read the repository of PR #$pr_number from '$pr_url'."
pr_host="${BASH_REMATCH[1]}"
pr_repo="${BASH_REMATCH[2]}"

# The files API pages through up to 3000 files; `gh pr diff` refuses PRs with more than 300.
# One line per changed file: its path, then a tab and its old path if it was renamed.
file_entries="$(gh api --paginate "repos/$pr_repo/pulls/$pr_number/files?per_page=100" --hostname "$pr_host" \
  --jq '.[] | "\(.filename)\t\(.previous_filename // "")"' 2>"$errors")" ||
  deny "$REVIEW_FIRST The design merge gate could not list the files changed in PR #$pr_number: $(tr '\n' ' ' <"$errors")"
file_entries="${file_entries//$'\r'/}"
listed_count="$(grep -c . <<<"$file_entries")"
[[ "$listed_count" == "$changed_count" ]] ||
  deny "$REVIEW_FIRST The design merge gate listed $listed_count of the $changed_count files changed in PR #$pr_number and cannot judge a partial list."
# A file renamed out of web/ still changes web/, so both paths are judged.
changed_files="$(tr '\t' '\n' <<<"$file_entries" | grep .)"

if ! git cat-file -e "$head_sha^{commit}" 2>/dev/null; then
  git fetch --quiet origin "refs/pull/$pr_number/head" 2>/dev/null ||
    deny "$REVIEW_FIRST The design merge gate could not fetch the head commit of PR #$pr_number."
fi

verdict="$(bash "$GATE" "$head_sha" <<<"$changed_files")" || deny "$verdict"

# Allowed by the gate: stay silent so the normal permission flow still applies.
exit 0
