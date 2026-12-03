#!/usr/bin/env python3
"""Build the local Octopus plugin package using only the Python standard library."""

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import zipfile
from pathlib import Path

MAX_ENTRIES = 5000
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
ROOT_FILES = ["plugin.json", "LICENSE", "NOTICE.md", "README.octopus.md"]
INCLUDE_DIRS = ["src", "tree"]
FIXED_ZIP_DATE = (1980, 1, 1, 0, 0, 0)


class PackageError(Exception):
    pass


def is_safe_archive_name(name):
    if not isinstance(name, str) or not name or name in (".", "./"):
        return False
    if name.startswith(("/", "./")) or "\\" in name or re.match(r"^[A-Za-z]:", name):
        return False
    parts = name.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def verify_safe_name(name):
    if not is_safe_archive_name(name):
        raise PackageError(f"unsafe archive path: {name!r}")


def read_manifest(root):
    manifest_path = root / "plugin.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PackageError(f"cannot read plugin.json: {exc}") from exc
    plugin_id = manifest.get("id")
    version = manifest.get("version")
    if not isinstance(plugin_id, str) or not re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*(?:\.[a-z0-9]+(?:-[a-z0-9]+)*)+$", plugin_id):
        raise PackageError("plugin.json has no valid lowercase publisher.name id")
    if not isinstance(version, str) or not SEMVER.match(version):
        raise PackageError("plugin.json has no semantic version")
    main = manifest.get("main")
    if not isinstance(main, str) or not (main.endswith(".js") or main.endswith(".mjs")):
        raise PackageError("plugin.json main must be a .js or .mjs ES module")
    verify_safe_name(main)
    return manifest


def add_file(files, root, path, arcname):
    verify_safe_name(arcname)
    if arcname in files:
        raise PackageError(f"duplicate archive path: {arcname}")
    if os.path.islink(path):
        raise PackageError(f"symlinks are not allowed in the package: {arcname}")
    if not os.path.isfile(path):
        raise PackageError(f"required package file is missing: {arcname}")
    files[arcname] = Path(path)


def collect_files(root):
    root = root.resolve()
    manifest = read_manifest(root)
    files = {}
    for name in ROOT_FILES:
        add_file(files, root, root / name, name)

    for directory in INCLUDE_DIRS:
        base = root / directory
        if not base.is_dir():
            raise PackageError(f"required package directory is missing: {directory}")
        if base.is_symlink():
            raise PackageError(f"symlink package directories are not allowed: {directory}")
        for current, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames.sort()
            filenames.sort()
            for dirname in list(dirnames):
                full = Path(current) / dirname
                if dirname == "__pycache__":
                    dirnames.remove(dirname)
                    continue
                if full.is_symlink():
                    raise PackageError(f"symlink package directories are not allowed: {full}")
            for filename in filenames:
                full = Path(current) / filename
                relative = full.relative_to(root).as_posix()
                if filename == ".DS_Store" or filename.endswith(".pyc"):
                    continue
                add_file(files, root, full, relative)

    entries = sorted(files)
    if len(entries) > MAX_ENTRIES:
        raise PackageError(f"package would contain {len(entries)} files; the limit is {MAX_ENTRIES}")
    total = sum(os.path.getsize(files[name]) for name in entries)
    if total > MAX_UNPACKED_BYTES:
        raise PackageError(f"package would unpack to {total} bytes; the limit is {MAX_UNPACKED_BYTES}")
    return manifest, files, entries, total


def write_archive(root, output_dir):
    manifest, files, entries, total = collect_files(root)
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / f"{manifest['id']}-{manifest['version']}.octoplugin"
    temporary = archive.with_suffix(archive.suffix + ".tmp")

    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in entries:
            info = zipfile.ZipInfo(name, FIXED_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            zf.writestr(info, files[name].read_bytes())
    temporary.replace(archive)

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    return archive, digest, len(entries), total


def build(root, output_dir):
    archive, digest, count, total = write_archive(Path(root), Path(output_dir))
    print(f"path: {archive}")
    print(f"sha256: {digest}")
    print(f"entries: {count}")
    print(f"uncompressed_size: {total}")
    return archive


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create dist/<id>-<version>.octoplugin for the native pstack Octopus plugin.")
    parser.add_argument("--root", default=Path(__file__).resolve().parents[1], help="repository/plugin package root")
    parser.add_argument("--output-dir", default=None, help="output directory (default: <root>/dist)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    output_dir = Path(args.output_dir).resolve() if args.output_dir else root / "dist"
    try:
        build(root, output_dir)
    except (OSError, PackageError) as exc:
        print(f"package_octopus: error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
