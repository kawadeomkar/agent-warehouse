# A56's steps (.github/workflows/a56-macos.yml): whole, tip or base. pytest's --keep-duplicates collects the file once
# a time it is named, so the case runs that many times, spread over a worker a CPU as ci.yml runs the file.
set -o pipefail
step=$1
copies() {
    local files="" i
    for i in $(seq "$1"); do files="$files tests/unit/test_processes.py"; done
    printf '%s' "$files"
}
run() {
    local what=$1 code
    shift
    echo "### A56 $what"
    tools/env-run pytest "$@" -n auto --dist loadgroup -p no:cacheprovider -rfE --tb=short > "$RUNNER_TEMP/a56-$what.out" 2>&1
    code=$?
    grep -E '^(FAILED|ERROR)|A56-LEFT' "$RUNNER_TEMP/a56-$what.out" | sort | uniq -c | sort -rn | head -40
    tail -1 "$RUNNER_TEMP/a56-$what.out"
    echo "### A56 $what end: exit $code"
    return "$code"
}
case "$step" in
whole)
    run whole tests/unit/test_processes.py
    ;;
tip)
    # shellcheck disable=SC2046
    run tip $(copies 200) --keep-duplicates -k "second_read_fails or leaving_the_group"
    ;;
base)
    git show d1cdf3a3:lib/claude_vm/proc.py > lib/claude_vm/proc.py
    git diff --stat -- lib/claude_vm/proc.py
    # shellcheck disable=SC2046
    run base $(copies 500) --keep-duplicates -k "second_read_fails"
    first=$?
    # shellcheck disable=SC2046
    run base-leaving $(copies 10) --keep-duplicates -k "leaving_the_group"
    echo "### A56 base: second-read exit $first; group-leaving exit $? (it fails here by design: the group's stop)"
    git checkout -- lib/claude_vm/proc.py
    exit "$first"
    ;;
esac
