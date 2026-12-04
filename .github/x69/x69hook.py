"""X69's hook, put in a virtualenv's site-packages with x69hook.pth (`import x69hook`) for the modules pass only, and
taken out before any timing. Where X69_MODULES names a file, each Python process of that virtualenv appends one line at
its exit: its pid, its first words, the modules loaded when site ran this hook, the modules loaded at exit, and each
call of hashlib's key derivations (pbkdf2_hmac, scrypt). It writes no value and no secret."""

import os

_OUT = os.environ.get("X69_MODULES")
if _OUT:
    import sys

    _START = sorted(sys.modules)
    import atexit
    import hashlib

    _KDF = []

    def _wrapped(name):
        real = getattr(hashlib, name)

        def call(*args, **kwargs):
            _KDF.append(name)
            return real(*args, **kwargs)

        return call

    for _name in ("pbkdf2_hmac", "scrypt"):
        if hasattr(hashlib, _name):
            setattr(hashlib, _name, _wrapped(_name))

    def _end():
        words = [w[:60] for w in sys.argv[:6]]
        line = repr({"pid": os.getpid(), "argv": words, "start": _START, "end": sorted(sys.modules), "kdf": _KDF})
        with open(_OUT, "a") as out:
            out.write(line + "\n")

    atexit.register(_end)
