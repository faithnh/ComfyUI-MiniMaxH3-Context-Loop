"""Optional redirection of intermediate H3 folders to a RAM disk (Windows).

Each intermediate folder of a project becomes a junction into
``<ram disk>/h3_ram_intermediates``. Saved addresses stay inside the output
directory, so path checks must use ``realpath`` from this module, which treats
these junctions, and no other link, as ordinary folders. Files already on the
SSD are copied to the RAM disk; the originals stay beside the junction and come
back when it is removed.
"""

import hashlib
import os
import shutil

try:
    import _winapi
except ImportError:
    _winapi = None


AREA = "h3_ram_intermediates"
KEPT = ".on_ssd"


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


def _unlink(folder):
    """Remove a junction and restore the SSD folder it replaced."""
    os.rmdir(folder)
    if os.path.isdir(folder + KEPT):
        os.rename(folder + KEPT, folder)


def restore(folders):
    """Bring back the SSD folders after a reboot or RAM disk removal."""
    for folder in folders:
        target = _target(folder)
        if target is not None and not os.path.isdir(target):
            _unlink(folder)


def _size(folder):
    return sum(os.path.getsize(os.path.join(directory, name))
               for directory, _, names in os.walk(folder) for name in names)


def redirect(folders, enabled, ram_root):
    """Use the RAM disk for these folders when it can be used.

    Returns why an enabled redirection stayed on the SSD, otherwise None.
    """
    folders = list(dict.fromkeys(map(os.path.abspath, folders)))
    restore(folders)
    if not enabled:
        return None
    ram_root = str(ram_root or "").strip()
    if _winapi is None:
        return "RAM disk storage is only supported on Windows"
    if not os.path.isabs(ram_root) or not os.path.isdir(ram_root):
        return "RAM disk folder %r does not exist" % ram_root
    pending = [folder for folder in folders if _target(folder) is None]
    needed = sum(map(_size, pending))
    free = shutil.disk_usage(ram_root).free
    if needed > free:
        return ("RAM disk has %.1f GB free but the saved intermediates need %.1f GB"
                % (free / 1024 ** 3, needed / 1024 ** 3))
    for folder in pending:
        key = hashlib.sha256(os.path.normcase(folder).encode()).hexdigest()[:16]
        target = os.path.join(os.path.abspath(ram_root), AREA, key)
        if os.path.isdir(target):
            shutil.rmtree(target)
        if os.path.isdir(folder) and os.listdir(folder):
            shutil.copytree(folder, target)
            os.rename(folder, folder + KEPT)
        else:
            os.makedirs(target)
            if os.path.isdir(folder):
                os.rmdir(folder)
        os.makedirs(os.path.dirname(folder), exist_ok=True)
        _winapi.CreateJunction(target, folder)
    return None


def release(project):
    """Delete every RAM folder of a project and restore its SSD folders."""
    links = [os.path.join(directory, name)
             for directory, names, _ in os.walk(project) for name in names
             if _target(os.path.join(directory, name))]
    for folder in links:
        target = _target(folder)
        if os.path.isdir(target):
            shutil.rmtree(target)
        _unlink(folder)
    return len(links)
