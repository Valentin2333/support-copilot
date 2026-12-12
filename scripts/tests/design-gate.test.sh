#!/usr/bin/env bash
# Tests for the design merge gate (scripts/design-gate.sh) and the Claude Code hook
# (.claude/hooks/gate-pr-merge.sh).
#
# Runs entirely in a throwaway git repository with a fake `gh` on PATH, so no real
# pull request is ever inspected or merged.
#
# Usage: bash scripts/tests/design-gate.test.sh
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GATE="$ROOT/scripts/design-gate.sh"
HOOK="$ROOT/.claude/hooks/gate-pr-merge.sh"
REVIEW_FIRST="Run the UI design review first."

passed=0
failed=0
pass() { passed=$((passed + 1)); echo "  ok   $1"; }
fail() { failed=$((failed + 1)); echo "  FAIL $1"; [[ -n "${2:-}" ]] && echo "       $2"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
REPO="$WORK/repo"
FAKE_BIN="$WORK/bin"
mkdir -p "$REPO" "$FAKE_BIN"

g() { git -C "$REPO" -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false -c core.autocrlf=false "$@"; }
write() { mkdir -p "$(dirname "$REPO/$1")"; printf '%s\n' "$2" >"$REPO/$1"; }
commit() { g add -A && g commit -q -m "$1" && g rev-parse HEAD; }

# --- Fixture history -------------------------------------------------------
# base:      backend code and the empty web/ scaffold
# frontend:  a real page in web/, no design evidence
# reviewed:  design docs, screenshots and an approved review of `frontend`
# stale:     web/ changed again after the review
# rejected:  like `reviewed`, but the verdict is not APPROVED
g init -q -b main
write api/app/main.py "app = None"
write web/.gitkeep ""
base="$(commit base)"

write web/app/page.tsx "export default function Page() { return null }"
frontend="$(commit frontend)"

write docs/DESIGN.md "# Design"
write docs/DESIGN-SKILLS.md "# Skills"
write docs/screenshots/before/inbox-1280.png "png"
write docs/screenshots/after/inbox-1280.png "png"
write docs/design-review.md "# Design review
Reviewed commit: $frontend
Verdict: APPROVED"
reviewed="$(commit reviewed)"

write web/app/page.tsx "export default function Page() { return 'changed' }"
stale="$(commit stale)"

g switch -q -c rejected "$reviewed"
write docs/design-review.md "# Design review
Reviewed commit: $frontend
Verdict: CHANGES REQUESTED"
rejected="$(commit rejected)"

g switch -q -c unknown-sha "$reviewed"
write docs/design-review.md "# Design review
Reviewed commit: deadbeefdeadbeef
Verdict: APPROVED"
unknown_sha="$(commit unknown-sha)"

g switch -q -c two-verdicts "$reviewed"
write docs/design-review.md "# Design review
Reviewed commit: $frontend
Verdict: CHANGES REQUESTED
Verdict: APPROVED"
two_verdicts="$(commit two-verdicts)"

# --- Gate script -----------------------------------------------------------
run_gate() { (cd "$REPO" && printf '%s\n' "$2" | bash "$GATE" "$1"); }

expect_gate() {
  local name="$1" want="$2" head="$3" files="$4" needle="${5:-}" out status
  out="$(run_gate "$head" "$files")"
  status=$?
  if [[ "$want" == allow && $status -eq 0 ]]; then
    pass "$name"
  elif [[ "$want" == deny && $status -eq 1 && "$out" == *"$REVIEW_FIRST"* && "$out" == *"$needle"* ]]; then
    pass "$name"
  else
    fail "$name" "exit=$status output: $out"
  fi
}

echo "design-gate.sh"
expect_gate "backend-only change is allowed" allow "$base" "api/app/main.py"
expect_gate "empty web/ scaffold is allowed" allow "$base" $'web/.gitkeep\nweb/README.md'
expect_gate "no changed files is allowed" allow "$base" ""
expect_gate "frontend change without evidence is denied" deny "$frontend" "web/app/page.tsx" "docs/design-review.md is missing"
REVIEWED_FILES=$'web/app/page.tsx\ndocs/design-review.md\ndocs/screenshots/after/inbox-1280.png'
expect_gate "frontend change with current approved review is allowed" allow "$reviewed" "$REVIEWED_FILES"
expect_gate "review without new after-screenshots in this change is denied" deny "$reviewed" $'web/app/page.tsx\ndocs/design-review.md' "no new screenshots"
expect_gate "two verdict lines are denied" deny "$two_verdicts" "$REVIEWED_FILES" "exactly one verdict line"
expect_gate "frontend changed after the review is denied" deny "$stale" "web/app/page.tsx" "changed after the reviewed commit"
expect_gate "review without APPROVED verdict is denied" deny "$rejected" "web/app/page.tsx" "Verdict: APPROVED"
expect_gate "review of an unknown commit is denied" deny "$unknown_sha" "web/app/page.tsx" "does not exist"
expect_gate "windows line endings are handled" deny "$frontend" $'web/app/page.tsx\r' "is missing"

# --- Hook ------------------------------------------------------------------
# Fake gh: answers `pr view` and the PR files API from env vars, records its
# arguments, and fails loudly if anything tries to merge.
#   FAKE_PR_FILES  one line per file as the hook's --jq prints it: path, then a tab
#                  and the old path for a rename
#   FAKE_PR_COUNT  overrides the changed-file count, to simulate a partial list
#   FAKE_PR_URL    overrides the PR URL (default github.com/owner/name/pull/N)
#   FAKE_CRLF=1    ends every output line with CRLF, as gh can on Windows
cat >"$FAKE_BIN/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_GH_LOG"
out() { if [[ "${FAKE_CRLF:-}" == 1 ]]; then sed 's/$/\r/'; else cat; fi; }
number="${FAKE_PR_NUMBER:-12}"
case "$1 $2" in
  "pr view") [[ "${FAKE_GH_FAIL:-}" == 1 ]] && { echo "no pull requests found" >&2; exit 1; }
             [[ "$*" == *changedFiles,url* ]] || { echo "unexpected pr view fields: $*" >&2; exit 1; }
             count="${FAKE_PR_COUNT-$(grep -c . <<<"$FAKE_PR_FILES")}"
             echo "$number $FAKE_PR_HEAD $count ${FAKE_PR_URL:-https://github.com/owner/name/pull/$number}" | out ;;
  "api --paginate") [[ "${FAKE_FILES_FAIL:-}" == 1 ]] && { echo "HTTP 500" >&2; exit 1; }
                    if [[ -n "$FAKE_PR_FILES" ]]; then printf '%s\n' "$FAKE_PR_FILES" | out; fi ;;
  "pr merge") echo "FAKE GH: MERGE MUST NEVER RUN FROM THE HOOK" >&2; exit 99 ;;
  *) exit 1 ;;
esac
EOF
chmod +x "$FAKE_BIN/gh"
export FAKE_GH_LOG="$WORK/gh.log"

run_hook() {
  local command="$1"
  jq -n --arg c "$command" '{hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {command: $c}}' |
    PATH="$FAKE_BIN:$PATH" CLAUDE_PROJECT_DIR="$REPO" bash "$HOOK"
}

# expect_hook NAME pass|deny COMMAND [TEXT THE DENY REASON MUST CONTAIN]
expect_hook() {
  local name="$1" want="$2" command="$3" reason="${4:-}" out decision
  : >"$FAKE_GH_LOG"
  out="$(run_hook "$command")"
  decision="$(jq -r '.hookSpecificOutput.permissionDecision // empty' <<<"$out" 2>/dev/null)"
  if [[ "$want" == pass && -z "$out" ]]; then
    pass "$name"
  elif [[ "$want" == deny && "$decision" == deny && "$out" == *"$REVIEW_FIRST"* && "$out" == *"$reason"* ]]; then
    pass "$name"
  else
    fail "$name" "output: ${out:-<none>}"
  fi
}

echo "gate-pr-merge.sh (hook)"
expect_hook "unrelated command passes through" pass "git status"
expect_hook "other gh pr command passes through" pass "gh pr view 12"

FAKE_PR_HEAD="$frontend" FAKE_PR_FILES="web/app/page.tsx" \
  expect_hook "frontend merge without review is denied" deny \
  'cd repo && gh pr merge 12 --squash --delete-branch --subject "feat(web): add inbox"'
grep -q '^pr view 12 ' "$FAKE_GH_LOG" && pass "hook inspected PR 12 from a chained command" ||
  fail "hook inspected PR 12 from a chained command" "$(cat "$FAKE_GH_LOG")"
grep -q '^pr merge' "$FAKE_GH_LOG" && fail "hook never runs a merge" || pass "hook never runs a merge"

FAKE_PR_HEAD="$reviewed" FAKE_PR_FILES="$REVIEWED_FILES" \
  expect_hook "frontend merge with current review falls through to normal permissions" pass "gh pr merge 12 --squash"

FAKE_PR_HEAD="$stale" FAKE_PR_FILES="web/app/page.tsx" \
  expect_hook "frontend merge with stale review is denied" deny "gh pr merge --squash"

FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "backend-only merge passes through" pass "gh pr merge 7 --squash --delete-branch"

FAKE_PR_HEAD="$base" FAKE_PR_FILES="web/.gitkeep" \
  expect_hook "scaffold-only merge passes through" pass "gh pr merge 1 --squash"

FAKE_PR_HEAD="$base" FAKE_PR_FILES="" \
  expect_hook "a PR with no changed files passes through" pass "gh pr merge 3 --squash"

FAKE_GH_FAIL=1 FAKE_PR_HEAD="$base" FAKE_PR_FILES="" \
  expect_hook "merge is denied when the PR cannot be inspected" deny "gh pr merge 404" "could not inspect"

FAKE_PR_HEAD="$frontend" FAKE_PR_FILES="web/app/page.tsx" \
  expect_hook "--repo value is not mistaken for the PR" deny "gh pr merge --repo owner/name 12 --squash"
grep -q -- '^pr view 12 --repo owner/name' "$FAKE_GH_LOG" && pass "--repo is forwarded to gh" ||
  fail "--repo is forwarded to gh" "$(cat "$FAKE_GH_LOG")"

# The files listed must belong to the PR inspected: the repository comes from its URL.
FAKE_PR_NUMBER=7 FAKE_PR_URL="https://github.com/acme/shop/pull/7" FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "files are listed through the paginated API" pass "gh pr merge 7 --squash"
grep -qF -- 'api --paginate repos/acme/shop/pulls/7/files?per_page=100 --hostname github.com' "$FAKE_GH_LOG" &&
  pass "files API uses the repository and host of the inspected PR" ||
  fail "files API uses the repository and host of the inspected PR" "$(cat "$FAKE_GH_LOG")"
FAKE_PR_URL="https://github.com/acme/shop/pull/99" FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "a URL for another PR number is denied" deny "gh pr merge 12 --squash" "could not read the repository"
FAKE_PR_URL="null" FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "a missing PR URL is denied" deny "gh pr merge 12 --squash" "could not read the repository"

# More than 300 files: `gh pr diff` refuses these, the files API does not.
many_files="$(for i in $(seq 1 450); do echo "api/app/file_$i.py"; done)"
FAKE_PR_HEAD="$base" FAKE_PR_FILES="$many_files" \
  expect_hook "a backend PR with 450 files passes through" pass "gh pr merge 7 --squash"
FAKE_PR_HEAD="$frontend" FAKE_PR_FILES="$many_files"$'\n'"web/app/page.tsx" \
  expect_hook "a frontend PR with 451 files is still judged" deny "gh pr merge 12 --squash" "is missing"

FAKE_PR_COUNT=3001 FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "fewer files listed than changed is denied" deny "gh pr merge 7 --squash" "listed 1 of the 3001"
FAKE_PR_COUNT=1 FAKE_PR_HEAD="$base" FAKE_PR_FILES=$'api/app/main.py\napi/app/other.py' \
  expect_hook "more files listed than changed is denied" deny "gh pr merge 7 --squash" "listed 2 of the 1"
FAKE_PR_COUNT=null FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "an unknown changed-file count is denied" deny "gh pr merge 7 --squash" "listed 1 of the null"
FAKE_FILES_FAIL=1 FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "merge is denied when the files cannot be listed" deny "gh pr merge 7 --squash" "could not list the files"

# A file renamed out of web/ still changes web/.
FAKE_PR_HEAD="$base" FAKE_PR_FILES=$'api/x.tsx\tweb/app/page.tsx' \
  expect_hook "a rename out of web/ is judged by its old path" deny "gh pr merge 7 --squash" "is missing"

# gh on Windows can end lines with CRLF.
FAKE_CRLF=1 FAKE_PR_HEAD="$base" FAKE_PR_FILES=$'api/app/main.py\napi/app/other.py' \
  expect_hook "CRLF output from gh is handled" pass "gh pr merge 7 --squash"
FAKE_CRLF=1 FAKE_PR_HEAD="$frontend" FAKE_PR_FILES="web/app/page.tsx" \
  expect_hook "CRLF output still finds frontend changes" deny "gh pr merge 12 --squash" "is missing"

# Command forms that must not slip past the hook.
for form in \
  "gh.exe pr merge 12 --squash" \
  "/usr/bin/gh pr merge 12 --squash" \
  "gh pr -R owner/name merge 12" \
  "gh pr --repo=owner/name merge 12" \
  "echo start; gh pr merge 12 | cat"; do
  FAKE_PR_HEAD="$frontend" FAKE_PR_FILES="web/app/page.tsx" \
    expect_hook "bypass form is denied: $form" deny "$form"
done
FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "merge through the REST API is denied" deny "gh api -X PUT repos/owner/name/pulls/12/merge"
FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "--auto is denied" deny "gh pr merge 12 --auto --squash"
FAKE_PR_HEAD="$base" FAKE_PR_FILES="api/app/main.py" \
  expect_hook "--admin is denied" deny "gh pr merge 12 --admin"

echo
echo "$passed passed, $failed failed"
((failed == 0))
