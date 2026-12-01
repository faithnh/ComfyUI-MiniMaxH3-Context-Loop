"""Optional redirection of intermediate H3 folders to a RAM disk (Windows).

Each intermediate folder of a project becomes a junction into
``<ram disk>/h3_ram_intermediates``. Saved addresses stay inside the output
directory, so path checks must use ``realpath`` from this module, which treats
these junctions, and no other link, as ordinary folders.
"""

import hashlib
import os
import shutil

try:
    import _winapi
except ImportError:
    _winapi = None


AREA = "h3_ram_intermediates"


def _target(path):
    """Return the RAM folder behind one of our junctions, otherwise None."""
    try:
        target = os.readlink(path)
    except (OSError, ValueError):
        return None
    target = target.removeprefix("\\\\?\\")
    return target if AREA in target.split(os.sep) else None


def realpath(path):
    path = os.path.abspath(path)
    head, tail = path, []
    while os.path.dirname(head) != head:
        if _target(head):
            return os.path.join(realpath(os.path.dirname(head)),
                                os.path.basename(head), *reversed(tail))
        tail.append(os.path.basename(head))
        head = os.path.dirname(head)
    return os.path.realpath(path)


def redirect(folders, ram_root):
    """Point each project folder at the RAM disk, recreating lost targets."""
    if _winapi is None:
        raise ValueError("H3 intermediates in RAM are only supported on Windows.")
    ram_root = str(ram_root or "").strip()
    if not os.path.isabs(ram_root) or not os.path.isdir(ram_root):
        raise ValueError("H3 RAM disk folder %r does not exist. Create the RAM disk "
                         "first, or turn intermediates_in_ram off." % ram_root)
    for folder in dict.fromkeys(map(os.path.abspath, folders)):
        target = _target(folder)
        if target is None:
            if os.path.isdir(folder):
                if os.listdir(folder):
                    raise ValueError(
                        "H3 intermediates_in_ram needs a new project: %s already "
                        "holds files on disk." % folder)
                os.rmdir(folder)
            key = hashlib.sha256(os.path.normcase(folder).encode()).hexdigest()[:16]
            target = os.path.join(os.path.abspath(ram_root), AREA, key)
            os.makedirs(target, exist_ok=True)
            os.makedirs(os.path.dirname(folder), exist_ok=True)
            _winapi.CreateJunction(target, folder)
        else:
            # The RAM disk is empty again after a reboot.
            os.makedirs(target, exist_ok=True)


def release(project):
    """Delete every RAM folder of a project and its junctions."""
    released = 0
    for directory, names, _ in os.walk(project):
        for name in list(names):
            folder = os.path.join(directory, name)
            target = _target(folder)
            if target is None:
                continue
            names.remove(name)
            if os.path.isdir(target):
                shutil.rmtree(target)
            os.rmdir(folder)
            released += 1
    return released
