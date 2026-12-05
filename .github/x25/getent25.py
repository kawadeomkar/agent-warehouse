"""X25's macOS half: glibc's `getent passwd [NAME...]`, which an Ubuntu machine has and macOS has not, for the machine's
stand-ins (configure and code read the VM user's home with it: engine/configure.py, engine/code.py). One line per
name, in /etc/passwd's seven fields, from the system's password database (Directory Services on macOS); with no name,
every entry. Status 2 where a name is not found, 1 for a database other than passwd, as glibc's."""

import pwd
import sys


def line(entry):
    fields = (entry.pw_name, "x", entry.pw_uid, entry.pw_gid, entry.pw_gecos, entry.pw_dir, entry.pw_shell)
    return ":".join(str(field) for field in fields)


def main(argv):
    if not argv or argv[0] != "passwd":
        print(f"getent25: Unknown database: {argv[0] if argv else ''}", file=sys.stderr)
        return 1
    if len(argv) == 1:
        for entry in pwd.getpwall():
            print(line(entry))
        return 0
    status = 0
    for name in argv[1:]:
        try:
            entry = pwd.getpwuid(int(name)) if name.isdigit() else pwd.getpwnam(name)
        except KeyError:
            status = 2
            continue
        print(line(entry))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
