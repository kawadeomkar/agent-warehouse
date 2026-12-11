# A56's steps (.github/workflows/a56-macos.yml): whole, tip or base. pytest's --keep-duplicates collects the file once
# a time it is named, so a case runs that many times, spread by --dist load over a worker a CPU: --dist loadgroup keys
# a test by its node id and folds the copies back into one (run 48793016346 ran 3 of 600). A repeat fails unless
# pytest's own last line counts exactly the runs asked, passed and failed together.
set -o pipefail
step=$1
copies() {
    local files="" i
    for i in $(seq "$1"); do files="$files tests/unit/test_processes.py"; done
    printf '%s' "$files"
}
counted() {
    local n
    n=$(printf '%s\n' "$1" | grep -oE "[0-9]+ $2" | cut -d' ' -f1)
    printf '%s' "${n:-0}"
}
# run <what> <runs asked, or - for none> <pytest arguments...>
run() {
    local what=$1 asked=$2 code last passed failed
    shift 2
    echo "### A56 $what"
    tools/env-run pytest "$@" -n auto --dist load -p no:cacheprovider -rfE --tb=short \
        > "$RUNNER_TEMP/a56-$what.out" 2>&1
    code=$?
    grep -E '^(FAILED|ERROR)|A56-LEFT' "$RUNNER_TEMP/a56-$what.out" | sort | uniq -c | sort -rn | head -40
    last=$(tail -1 "$RUNNER_TEMP/a56-$what.out")
    echo "$last"
    if [ "$asked" != - ]; then
        passed=$(counted "$last" passed)
        failed=$(counted "$last" failed)
        if [ $((passed + failed)) -eq "$asked" ]; then
            echo "### A56 $what: $asked runs asked, $passed passed, $failed failed"
        else
            echo "### A56 $what: $asked runs asked, but $passed passed and $failed failed"
            code=1
        fi
    fi
    echo "### A56 $what end: exit $code"
    return "$code"
}
case "$step" in
whole)
    run whole - tests/unit/test_processes.py
    ;;
tip)
    # shellcheck disable=SC2046
    run tip-valueerror 200 $(copies 200) --keep-duplicates -k "second_read_fails and ValueError"
    first=$?
    # shellcheck disable=SC2046
    run tip-blind-and-leaving 200 $(copies 100) --keep-duplicates -k "second_read_fails and Blind or leaving_the_group"
    second=$?
    echo "### A56 tip: [ValueError] exit $first; [Blind] and group-leaving exit $second"
    [ "$first" -eq 0 ] && [ "$second" -eq 0 ]
    ;;
base)
    cp .github/a56/proc-d1cdf3a3.txt lib/claude_vm/proc.py
    git diff --stat -- lib/claude_vm/proc.py
    # shellcheck disable=SC2046
    run base 500 $(copies 500) --keep-duplicates -k "second_read_fails and ValueError"
    first=$?
    # shellcheck disable=SC2046
    run base-leaving 10 $(copies 10) --keep-duplicates -k "leaving_the_group"
    echo "### A56 base: second-read exit $first; group-leaving exit $? (it fails 10 of 10 by design: the group's stop)"
    git checkout -- lib/claude_vm/proc.py
    exit "$first"
    ;;
esac
