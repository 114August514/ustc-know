"""Shared bubblewrap command construction; no network or host home."""
from pathlib import Path
import os

def office_sandbox(sandbox, work, args, *, read_only_input=None):
    """Mount only runtime files, a private work directory and optional RO input.

    Bubblewrap is an isolation layer, not a full VM or aggregate memory quota.
    """
    command=[sandbox,"--unshare-all","--die-with-parent","--new-session",
             "--ro-bind","/usr","/usr","--dir","/etc"]
    for mount in ("/etc/fonts","/etc/ld.so.cache","/etc/localtime"):
        if Path(mount).exists():
            command.extend(["--ro-bind",str(Path(mount).resolve()),mount])
    for mount in ("/lib","/lib64","/bin"):
        if os.path.islink(mount):command.extend(["--symlink",os.readlink(mount),mount])
        elif Path(mount).exists():command.extend(["--ro-bind",mount,mount])
    command.extend(["--dev","/dev","--proc","/proc","--tmpfs","/tmp",
                    "--bind",str(work),"/work"])
    if read_only_input is not None:
        command.extend(["--ro-bind",str(read_only_input),"/input"])
    command.extend(["--chdir","/work","--clearenv",
        "--setenv","HOME","/work/home","--setenv","TMPDIR","/tmp",
        "--setenv","PATH","/usr/bin:/bin","--setenv","LANG","C.UTF-8",
        "--setenv","DISPLAY","","--setenv","WAYLAND_DISPLAY","","--",*args])
    return command
