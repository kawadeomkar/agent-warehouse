# X69: the environment each program's commands run in, sourced by the drivers. aw_run and just_run run one command line
# of each program from its checkout, standard input from /dev/null, as a script or an agent runs it. Under ~/x69 by
# default (the experiment VM), or where X69_WORK, X69_TREE, X69_V270, X69_PROTO, X69_PATH_AW and X69_PATH_JUST say.
work=${X69_WORK:-$HOME/x69}
tree=${X69_TREE:-$work/tree}
v270=${X69_V270:-$work/v270}
proto=${X69_PROTO:-$work/proto}
system=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
aw_run() { (cd "$tree" && env PATH="$proto/bin:${X69_PATH_AW:-$system}" AGENT_WAREHOUSE_HOME="$work/awhome" LOG_DIR="$work/runlogs-aw" ./aw "$@" </dev/null); }
just_run() { (cd "$v270" && env -u VIRTUAL_ENV -u UV_PYTHON PATH="$proto/bin:${X69_PATH_JUST:-$system}" LOG_DIR="$work/runlogs-v270" ANSIBLE_VAULT_PASSWORD_FILE="${X69_V270_KEY:-$work/v270-vault-pass}" just "$@" </dev/null); }
