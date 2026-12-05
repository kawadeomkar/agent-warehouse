"""X25's macOS half: the system play swapped, put in the virtualenv's site-packages with x25swap.pth (`import x25swap`)
for the trial alone and taken out at its end. Where X25_PLAY names a play, a process of the engine runs that play in
the system play's place and no step of layer 2 (Claude Code's install, its settings, gh's sign-in and the clones,
Tailscale's join), as the unit kit's aw_kit.SWAPPED does: the real roles converge an Ubuntu machine as root, and the
trial's machine is the runner itself, an account of the trial's own reached over its real sshd. Everything else of
the run, layer 1's child, its ssh and its events, is the engine's own. Without X25_PLAY it does nothing."""

import os

_PLAY = os.environ.get("X25_PLAY")
if _PLAY:
    import importlib.abc
    import importlib.machinery
    import sys
    from pathlib import Path

    def _patch(name, module):
        if name == "claude_vm.guest.system":
            module.PLAY = Path(_PLAY)
        elif name == "claude_vm.engine.configure":
            module.layer_2 = lambda part: ()

    class _Loader(importlib.abc.Loader):
        def __init__(self, real, name):
            self.real, self.name = real, name

        def create_module(self, spec):
            return self.real.create_module(spec)

        def exec_module(self, module):
            self.real.exec_module(module)
            _patch(self.name, module)

    class _Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name not in ("claude_vm.guest.system", "claude_vm.engine.configure"):
                return None
            spec = importlib.machinery.PathFinder.find_spec(name, path, target)
            if spec is not None and spec.loader is not None:
                spec.loader = _Loader(spec.loader, name)
            return spec

    sys.meta_path.insert(0, _Finder())
