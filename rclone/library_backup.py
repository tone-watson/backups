#!/usr/bin/env python3
"""One copy of each published library for the Dropbox backup, and its restore.

A published library (sys/api docs/libraries) is a folder of hard links: its sounds are the
originals somewhere else on the farm (generated takes under /srv/farm/assets, a sample
folder the library follows, a production folder), and the same audio can sit in several
libraries. Uploading the libraries folder as it is would upload a sound once per library,
and a sound whose original is in the production tree a second time. So the backup holds
each sound once, by its content:

    objects/<first 2 of id>/<id><ext>    the audio, once (a sound's id is its SHA-256)
    libraries/<library id>/library.json  the library, naming each sound's id and file

``stage`` rebuilds that tree as hard links (no extra disk), leaving out sounds whose
original is the same file in the production tree, which the production upload already
holds (their ``origin`` in library.json says where). ``restore`` rebuilds the libraries
folder from a downloaded copy of the backup and the restored production tree.

    library_backup.py stage <libraries> <stage> --production <production>
    library_backup.py restore <backup> <libraries> --production <production>
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

LIBRARY_ID = re.compile(r"[a-f0-9]{32}\Z")
SOUND_ID = re.compile(r"[a-f0-9]{64}\Z")
SUFFIX = re.compile(r"\.[A-Za-z0-9]{1,8}\Z")


def _inside(path, parent):
    path, parent = os.path.normpath(str(path)), os.path.normpath(str(parent))
    return path == parent or path.startswith(parent.rstrip(os.sep) + os.sep)


def production_holds(origin, production):
    """Whether the production upload holds ``origin``: inside the production tree and not
    possibly one of its excludes (rclone/exclude.txt: Syncthing's files, hidden and macOS
    files, temporary files and caches). Errs towards no, which only costs a second copy."""
    if not origin or not _inside(origin, production):
        return False
    relative = os.path.relpath(os.path.normpath(origin), os.path.normpath(str(production)))
    for part in relative.split(os.sep):
        lowered = part.lower()
        if (
            part.startswith((".", "~"))
            or ".syncthing." in lowered
            or "~syncthing~" in lowered
            or lowered.endswith((".tmp", ".pyc"))
            or part == "__pycache__"
        ):
            return False
    return True


def _digest(path):
    hasher = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def _object(sound_id, suffix):
    return Path("objects") / sound_id[:2] / (sound_id + suffix.lower())


def _libraries(root):
    """(id, folder, library) for every readable library under ``root``."""
    for folder in sorted(Path(root).iterdir()):
        if not LIBRARY_ID.fullmatch(folder.name) or not folder.is_dir():
            continue
        try:
            library = json.loads((folder / "library.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"WARNING: skipping library {folder.name}: {exc}", file=sys.stderr)
            continue
        if isinstance(library, dict):
            if not isinstance(library.get("sounds"), list):
                library["sounds"] = []
            yield folder.name, folder, library


def _sound_file(folder, sound):
    name = sound.get("file") if isinstance(sound, dict) else None
    if not isinstance(name, str) or not name:
        return None
    path = Path(os.path.normpath(folder / name))
    return path if _inside(path, folder) and path != folder else None


def _same_file(first, second):
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def _replace_link(source, target):
    """Make ``target`` a hard link to ``source`` unless it already is one."""
    if _same_file(source, target):
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".linking")
    if temporary.exists():
        temporary.unlink()
    # A copy would fill the disk with a second copy of every library: fail instead.
    os.link(source, temporary)
    os.replace(temporary, target)
    return True


def stage(libraries, staging, production):
    """Rebuild ``staging`` (see the module docstring). Returns counts for the log."""
    staging = Path(staging)
    wanted = {}
    manifests = {}
    counts = {"libraries": 0, "sounds": 0, "objects": 0, "in_production": 0, "missing": 0}
    for library_id, folder, library in _libraries(libraries):
        counts["libraries"] += 1
        manifests[Path("libraries") / library_id / "library.json"] = folder / "library.json"
        for sound in library["sounds"]:
            path = _sound_file(folder, sound)
            if path is None or not path.is_file():
                counts["missing"] += 1
                continue
            counts["sounds"] += 1
            origin = sound.get("origin")
            if production_holds(origin, production) and _same_file(path, origin):
                counts["in_production"] += 1
                continue
            sound_id = sound.get("id")
            if not isinstance(sound_id, str) or not SOUND_ID.fullmatch(sound_id):
                sound_id = _digest(path)
            suffix = path.suffix if SUFFIX.fullmatch(path.suffix or "") else ""
            wanted.setdefault(_object(sound_id, suffix), path)
    counts["objects"] = len(wanted)

    staging.mkdir(parents=True, exist_ok=True)
    keep = set(wanted) | set(manifests)
    for directory, _, files in os.walk(staging, topdown=False):
        for name in files:
            path = Path(directory) / name
            if path.relative_to(staging) not in keep:
                path.unlink()
        if Path(directory) != staging and not any(Path(directory).iterdir()):
            Path(directory).rmdir()
    for relative, source in wanted.items():
        _replace_link(source, staging / relative)
    for relative, source in manifests.items():
        target = staging / relative
        data = source.read_bytes()
        if not target.is_file() or target.read_bytes() != data:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".writing")
            temporary.write_bytes(data)
            shutil.copystat(source, temporary)
            os.replace(temporary, target)
    return counts


def restore(backup, libraries, production):
    """Rebuild every library in ``backup`` under ``libraries``: each sound from its object,
    or from its original in the restored production tree. Never replaces a sound that is
    already there. Returns counts; ``missing`` lists sounds found nowhere."""
    backup, libraries = Path(backup), Path(libraries)
    counts = {"libraries": 0, "restored": 0, "present": 0, "missing": []}
    for library_id, folder, library in _libraries(backup / "libraries"):
        target_folder = libraries / library_id
        (target_folder / "sounds").mkdir(parents=True, exist_ok=True)
        counts["libraries"] += 1
        for sound in library["sounds"]:
            target = _sound_file(target_folder, sound)
            if target is None:
                continue
            if target.exists():
                counts["present"] += 1
                continue
            sound_id = sound.get("id") if isinstance(sound.get("id"), str) else ""
            suffix = target.suffix if SUFFIX.fullmatch(target.suffix or "") else ""
            candidates = []
            if SOUND_ID.fullmatch(sound_id):
                candidates.append(backup / _object(sound_id, suffix))
            origin = sound.get("origin")
            if production_holds(origin, production):
                candidates.append(Path(origin))
            source = next((path for path in candidates if path.is_file()), None)
            if source is None:
                counts["missing"].append(f"{library_id}/{sound.get('file')}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, target)
            except OSError:
                shutil.copy2(source, target)
            counts["restored"] += 1
        manifest = target_folder / "library.json"
        if not manifest.exists():
            shutil.copy2(folder / "library.json", manifest)
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    staging = commands.add_parser("stage", help="rebuild the upload's staging tree")
    staging.add_argument("libraries")
    staging.add_argument("staging")
    staging.add_argument("--production", required=True)
    restoring = commands.add_parser("restore", help="rebuild libraries from a downloaded backup")
    restoring.add_argument("backup")
    restoring.add_argument("libraries")
    restoring.add_argument("--production", required=True)
    args = parser.parse_args(argv)
    if args.command == "stage":
        counts = stage(args.libraries, args.staging, args.production)
        print(
            "Libraries staged: {libraries} libraries, {sounds} sounds as {objects} files"
            " ({in_production} held by the production upload, {missing} missing)".format(**counts)
        )
        return 0
    counts = restore(args.backup, args.libraries, args.production)
    print(
        f"Restored {counts['libraries']} libraries: {counts['restored']} sounds put back,"
        f" {counts['present']} already there, {len(counts['missing'])} found nowhere"
    )
    for missing in counts["missing"]:
        print(f"  missing: {missing}")
    return 1 if counts["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
