#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the AndroDos WSL distribution rootfs for the container track (C2).

Creates a minimal Ubuntu noble rootfs with debootstrap, adds the Waydroid
repository with its pinned signing key fingerprint, installs the locked Waydroid
version after checking the .deb hash, and exports a tar for `wsl --import`.
The Android system image is not included (C3). Running this needs root on
Linux. It also creates the session user `androdos` (uid 1000, the owner of
WSLg's runtime directory), installs wsl/rootfs/overlay (androdos-session and
its systemd user units) and patches Waydroid so `suspend_action = none` never
freezes the container on focus loss; the patched file must match its locked
hash first. Build evidence only: importing into WSL2 and starting the container
are separate Windows steps.
"""
import argparse, hashlib, json, os, shutil, subprocess, tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def require(value, message):
    if not value:
        raise SystemExit('wsl-rootfs-build: ' + message)


def run(command, log, **kwargs):
    print('+', ' '.join(map(str, command)), flush=True)
    result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, text=True, **kwargs)
    require(result.returncode == 0, 'command failed: ' + ' '.join(map(str, command)))


def chroot(root, command, log):
    env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'DEBIAN_FRONTEND': 'noninteractive', 'LC_ALL': 'C.UTF-8'}
    run(['chroot', str(root)] + command, log, env=env)


SUSPEND_OLD = """        else:
            tools.actions.container_manager.freeze(args)
"""
SUSPEND_NEW = """        elif cfg["waydroid"]["suspend_action"] != "none":
            tools.actions.container_manager.freeze(args)
        # androdos: suspend_action none keeps the container running; AndroDos
        # stops the session itself after the last app window closes.
"""


def patch_suspend(root, locked_sha):
    path = root / 'usr/lib/waydroid/tools/services/hardware_manager.py'
    require(path.is_file(), 'Waydroid hardware_manager.py not found')
    require(sha(path) == locked_sha, 'hardware_manager.py differs from the locked Waydroid version')
    text = path.read_text()
    require(text.count(SUSPEND_OLD) == 1, 'suspend() body not found in hardware_manager.py')
    path.write_text(text.replace(SUSPEND_OLD, SUSPEND_NEW))
    shutil.rmtree(path.parent / '__pycache__', ignore_errors=True)
    return sha(path)


def overlay_files():
    base = REPO / 'wsl/rootfs/overlay'
    return base, sorted(p for p in base.rglob('*') if p.is_file() and '__pycache__' not in p.parts)


def install_overlay(root):
    base, files = overlay_files()
    digest = hashlib.sha256()
    for source in files:
        relative = source.relative_to(base).as_posix()
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        mode = 0o755 if os.access(source, os.X_OK) else 0o644
        os.chmod(target, mode)
        os.chown(target, 0, 0)
        digest.update(f'{relative}\0{mode:o}\0{sha(source)}\n'.encode())
    return digest.hexdigest(), len(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', required=True, help='new work directory for the rootfs tree')
    parser.add_argument('--output', required=True, help='new output directory')
    parser.add_argument('--build-ca', help='extra CA bundle trusted only during the build (TLS-inspecting proxy); removed before export')
    args = parser.parse_args()
    require(os.geteuid() == 0, 'root is required for debootstrap/chroot')
    lock_path = REPO / 'wsl/rootfs/rootfs.lock.json'
    lock = json.loads(lock_path.read_text())
    work = Path(args.work).resolve(); output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=False); output.mkdir(parents=True, exist_ok=False)
    root = work / 'rootfs'
    base = lock['base']; wd = lock['waydroid']
    mounts = []
    with open(output / 'build.log', 'w') as log:
        try:
            run(['debootstrap', '--variant=' + base['variant'], '--components=main,universe',
                 base['suite'], str(root), base['mirror']], log)
            for source, target, kind in [('proc', 'proc', 'proc'), ('sysfs', 'sys', 'sysfs'), ('/dev', 'dev', None)]:
                path = root / target
                run(['mount', '--bind', source, str(path)] if kind is None else ['mount', '-t', kind, source, str(path)], log)
                mounts.append(path)
            shutil.copyfile('/etc/resolv.conf', root / 'etc/resolv.conf')
            (root / 'etc/apt/sources.list').write_text(
                f"deb {base['mirror']} {base['suite']} main universe\n"
                f"deb {base['mirror']} {base['suite']}-updates main universe\n"
                f"deb {base['mirror']} {base['suite']}-security main universe\n")
            chroot(root, ['apt-get', 'update', '-q'], log)
            chroot(root, ['apt-get', 'install', '-y', '-q', '--no-install-recommends'] + lock['packages'], log)
            build_ca = root / 'usr/local/share/ca-certificates/androdos-build-proxy.crt'
            if args.build_ca:
                shutil.copyfile(args.build_ca, build_ca)
                chroot(root, ['update-ca-certificates'], log)
            # Waydroid repository: the key must carry the locked signing key ID.
            keyring = root / 'usr/share/keyrings/waydroid.gpg'
            run(['curl', '-fsSL', '-o', str(keyring), wd['key_url']], log)
            listing = subprocess.run(['gpg', '--show-keys', '--with-colons', str(keyring)], capture_output=True, text=True)
            require(listing.returncode == 0, 'cannot read the Waydroid signing key')
            fingerprints = [line.split(':')[9] for line in listing.stdout.splitlines() if line.startswith('fpr')]
            require(fingerprints[:1] == [wd['signing_key_fingerprint']], 'Waydroid signing key fingerprint mismatch: ' + ','.join(fingerprints))
            (root / 'etc/apt/sources.list.d/waydroid.list').write_text(
                f"deb [signed-by=/usr/share/keyrings/waydroid.gpg] {wd['repository']}/ {wd['suite']} main\n")
            chroot(root, ['apt-get', 'update', '-q'], log)
            chroot(root, ['apt-get', 'download', f"{wd['package']}={wd['version']}"], log)
            debs = sorted(root.glob(f"{wd['package']}_{wd['version']}_*.deb"))
            require(len(debs) == 1, 'missing downloaded Waydroid package')
            require(sha(debs[0]) == wd['deb_sha256'], 'Waydroid package hash mismatch')
            debs[0].unlink()
            chroot(root, ['apt-get', 'install', '-y', '-q', '--no-install-recommends', f"{wd['package']}={wd['version']}"], log)
            chroot(root, ['apt-mark', 'hold', wd['package']], log)
            patched_sha = patch_suspend(root, wd['hardware_manager_sha256'])
            overlay_sha, overlay_count = install_overlay(root)
            user = lock['session_user']
            chroot(root, ['useradd', '--create-home', '--uid', str(user['uid']), '--user-group',
                          '--shell', '/bin/bash', user['name']], log)
            # Linger starts the user's systemd manager (and its D-Bus) at boot,
            # which androdos-session needs for the Waydroid session unit.
            (root / 'var/lib/systemd/linger').mkdir(parents=True, exist_ok=True)
            (root / 'var/lib/systemd/linger' / user['name']).touch()
            chroot(root, ['/usr/bin/androdos-session', '--help'], log)
            chroot(root, ['apt-get', 'clean'], log)
            if build_ca.exists():
                build_ca.unlink()
                chroot(root, ['update-ca-certificates', '--fresh'], log)
            require(not build_ca.exists(), 'build CA left in the rootfs')
            shutil.copyfile(REPO / 'wsl/rootfs/wsl.conf', root / 'etc/wsl.conf')
            (root / 'etc/resolv.conf').unlink()
            packages = subprocess.run(['chroot', str(root), 'dpkg-query', '-W', '-f', '${Package}\t${Version}\t${Architecture}\n'],
                                      capture_output=True, text=True, check=True).stdout
            (output / 'packages.tsv').write_text(packages)
            installed = dict(line.split('\t')[:2] for line in packages.splitlines())
            require(installed.get(wd['package']) == wd['version'], 'Waydroid version not installed')
        finally:
            for path in reversed(mounts):
                subprocess.run(['umount', '-l', str(path)], stdout=log, stderr=subprocess.STDOUT)
    archive = output / 'androdos-android-rootfs.tar.gz'
    with tarfile.open(archive, 'w:gz', compresslevel=6) as tar:
        tar.add(root, arcname='.', recursive=True)
    report = {
        'kind': 'AndroDos WSL Android container rootfs', 'lock_sha256': sha(lock_path),
        'wsl_conf_sha256': sha(REPO / 'wsl/rootfs/wsl.conf'),
        'waydroid_version': wd['version'], 'waydroid_deb_sha256': wd['deb_sha256'],
        'packages_sha256': sha(output / 'packages.tsv'), 'package_count': len(installed),
        'build_ca_used': bool(args.build_ca),
        'overlay_sha256': overlay_sha, 'overlay_files': overlay_count,
        'hardware_manager_patched_sha256': patched_sha, 'session_user': lock['session_user'],
        'rootfs_sha256': sha(archive), 'rootfs_bytes': archive.stat().st_size,
        'android_image_included': False, 'imported_in_wsl2': False, 'android_container_started': False,
    }
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
