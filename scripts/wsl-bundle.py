#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assemble the AndroDos WSL engine bundle for windows/Install-AndroDos.ps1 (C7).

Takes the output directories of wsl-kernel-build.py (C1), wsl-rootfs-build.py
(C2) and wsl-images-fetch.py (C3), checks every file against the hash in its
report.json, adds the Windows scripts, and writes bundle.json with the size and
SHA-256 of each file. The installer refuses a bundle whose files differ.
"""
import argparse, hashlib, json, os, shutil, subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WINDOWS_FILES = ['Install-AndroDos.ps1', 'Uninstall-AndroDos.ps1', 'androdos-wsl.ps1', 'AndroDos.Wsl.psm1']


def require(value, message):
    if not value:
        raise SystemExit('wsl-bundle: ' + message)


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def place(source, target):
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def checked(directory, name, sha_key, bytes_key, kind):
    directory = Path(directory)
    report = json.loads((directory / 'report.json').read_text())
    require(report.get('kind') == kind, f'{directory}: report kind is {report.get("kind")!r}, expected {kind!r}')
    path = directory / name
    require(path.is_file(), f'missing {path}')
    require(path.stat().st_size == report[bytes_key], f'{name}: size differs from report.json')
    require(sha(path) == report[sha_key], f'{name}: SHA-256 differs from report.json')
    return path, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', required=True, help='wsl-kernel-build.py output directory')
    parser.add_argument('--rootfs', required=True, help='wsl-rootfs-build.py output directory')
    parser.add_argument('--images', required=True, help='wsl-images-fetch.py output directory')
    parser.add_argument('--output', required=True, help='new bundle directory')
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    kernel, kernel_report = checked(args.kernel, 'bzImage', 'bzImage_sha256', 'bzImage_bytes', 'AndroDos WSL2 Android kernel build')
    rootfs, rootfs_report = checked(args.rootfs, 'androdos-android-rootfs.tar.gz', 'rootfs_sha256', 'rootfs_bytes',
                                    'AndroDos WSL Android container rootfs')
    images, images_report = checked(args.images, 'androdos-android-images.tar', 'bundle_sha256', 'bundle_bytes',
                                    'AndroDos WSL Android images')
    require(rootfs_report.get('session_user', {}).get('uid') == 1000, 'rootfs predates the C4 session user; rebuild it')
    files = []
    for role, source in (('kernel', kernel), ('rootfs', rootfs), ('images', images)):
        place(source, output / source.name)
        files.append({'role': role, 'path': source.name})
    for name in WINDOWS_FILES:
        shutil.copyfile(REPO / 'windows' / name, output / name)
        files.append({'role': 'script', 'path': name})
    for entry in files:
        path = output / entry['path']
        entry.update({'sha256': sha(path), 'bytes': path.stat().st_size})
    commit = subprocess.run(['git', '-C', str(REPO), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    manifest = {
        'kind': 'AndroDos WSL engine bundle', 'version': commit[:12] or 'unknown', 'source_commit': commit,
        'kernel_release': kernel_report.get('kernel_release'), 'waydroid_version': rootfs_report.get('waydroid_version'),
        'images': [image['zip'] for image in images_report.get('images', [])],
        'files': files, 'verified_on_windows': False,
    }
    (output / 'bundle.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
