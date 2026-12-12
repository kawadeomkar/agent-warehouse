# A57's steps (.github/workflows/a57-macos.yml): whole, tip or base, as A56's run.sh. pytest's --keep-duplicates
# collects the file once a time it is named, so a case runs that many times, spread by --dist load over a worker a CPU:
# --dist loadgroup keys a test by its node id and folds the copies back into one. A repeat fails unless pytest's own
# last line counts exactly the runs asked, passed and failed together.
set -o pipefail
step=$1
A57="first_read_so_one_calling_setsid or root_exited_names_each_member or names_each_member_of_a_group_it_signals"
P3P4="in_the_group_of_its_parent or names_no_member_of_the_root_s_group"
A56="never_left_stopped or second_read_fails_kills_what_it_stopped"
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
    echo "### A57 $what"
    tools/env-run pytest "$@" -n auto --dist load -p no:cacheprovider -rfE --tb=short \
        > "$RUNNER_TEMP/a57-$what.out" 2>&1
    code=$?
    grep -E '^(FAILED|ERROR)' "$RUNNER_TEMP/a57-$what.out" | sed 's/ - .*//' | sort | uniq -c | sort -rn | head -40
    last=$(tail -1 "$RUNNER_TEMP/a57-$what.out")
    echo "$last"
    if [ "$asked" != - ]; then
        passed=$(counted "$last" passed)
        failed=$(counted "$last" failed)
        if [ $((passed + failed)) -eq "$asked" ]; then
            echo "### A57 $what: $asked runs asked, $passed passed, $failed failed"
        else
            echo "### A57 $what: $asked runs asked, but $passed passed and $failed failed"
            code=1
        fi
    fi
    echo "### A57 $what end: exit $code"
    return "$code"
}
case "$step" in
whole)
    run whole - tests/unit/test_processes.py
    ;;
tip)
    # shellcheck disable=SC2046
    run tip-a57 1000 $(copies 200) --keep-duplicates -k "$A57 or $P3P4"
    first=$?
    # shellcheck disable=SC2046
    run tip-a56 800 $(copies 200) --keep-duplicates -k "$A56"
    second=$?
    echo "### A57 tip: A57's cases exit $first; group-leaving and second-read exit $second"
    [ "$first" -eq 0 ] && [ "$second" -eq 0 ]
    ;;
base)
    cp .github/a57/proc-08c655395.txt lib/claude_vm/proc.py
    git diff --stat -- lib/claude_vm/proc.py
    # shellcheck disable=SC2046
    run base 40 $(copies 10) --keep-duplicates -k "${A57% or names_each*} or never_left_stopped"
    code=$?
    echo "### A57 base: exit $code (30 of 40 fail by design: all but the group-leaving case joining after a read)"
    git checkout -- lib/claude_vm/proc.py
    exit "$code"
    ;;
esac
