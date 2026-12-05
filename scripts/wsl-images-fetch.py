#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fetch and verify the Android images for the container track (C3).

Downloads the locked Waydroid LineageOS system and vendor zips, checks size and
SHA-256 against wsl/images/images.lock.json (values copied from the official
OTA index), optionally re-checks that the OTA index still lists the same hash,
extracts system.img and vendor.img and writes a tar laid out for
`/usr/share/waydroid-extra/images`, which `waydroid init -i` uses offline.
Build evidence only: booting the images in WSL2 is a separate Windows step.
"""
import argparse, hashlib, json, shutil, tarfile, urllib.request, zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def require(value, message):
    if not value:
        raise SystemExit('wsl-images-fetch: ' + message)


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def download(url, target, size):
    request = urllib.request.Request(url, headers={'User-Agent': 'androdos-image-fetch'})
    with urllib.request.urlopen(request, timeout=120) as response, open(target, 'wb') as file:
        copied = 0
        while True:
            block = response.read(1 << 20)
            if not block:
                break
            copied += len(block)
            require(copied <= size, f'{target.name}: larger than the locked size')
            file.write(block)
    require(target.stat().st_size == size, f'{target.name}: size {target.stat().st_size} != locked {size}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', required=True, help='new download directory')
    parser.add_argument('--output', required=True, help='new output directory')
    parser.add_argument('--check-ota-index', action='store_true', help='also require that the OTA index still lists the locked hashes')
    args = parser.parse_args()
    lock_path = REPO / 'wsl/images/images.lock.json'
    lock = json.loads(lock_path.read_text())
    work = Path(args.work).resolve(); output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=False); output.mkdir(parents=True, exist_ok=False)
    index_checked = {}
    if args.check_ota_index:
        for kind, url in lock['ota_index'].items():
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'androdos-image-fetch'}), timeout=60) as response:
                listed = {entry['filename']: entry for entry in json.load(response)['response']}
            for image in (i for i in lock['images'] if i['kind'] == kind):
                entry = listed.get(image['filename'])
                require(entry is not None, f"{image['filename']} no longer in the OTA index")
                require(entry['id'] == image['sha256'] and entry['size'] == image['size'], f"{image['filename']}: OTA index disagrees with the lock")
                index_checked[kind] = True
    stage = work / 'images'; stage.mkdir()
    report_images = []
    for image in lock['images']:
        archive = work / image['filename']
        download(image['url'], archive, image['size'])
        require(sha(archive) == image['sha256'], f"{image['filename']}: SHA-256 mismatch")
        with zipfile.ZipFile(archive) as zipped:
            names = [n for n in zipped.namelist() if not n.endswith('/')]
            require(names == [image['image']], f"{image['filename']}: unexpected members {names}")
            info = zipped.getinfo(image['image'])
            with zipped.open(info) as source, open(stage / image['image'], 'wb') as target:
                shutil.copyfileobj(source, target, 1 << 20)
        archive.unlink()
        report_images.append({'kind': image['kind'], 'zip': image['filename'], 'zip_sha256': image['sha256'],
                              'image': image['image'], 'image_sha256': sha(stage / image['image']),
                              'image_bytes': (stage / image['image']).stat().st_size})
    bundle = output / 'androdos-android-images.tar'
    install = lock['install_path'].lstrip('/')
    with tarfile.open(bundle, 'w') as tar:
        for image in lock['images']:
            tar.add(stage / image['image'], arcname=f"{install}/{image['image']}")
    report = {
        'kind': 'AndroDos WSL Android images', 'lock_sha256': sha(lock_path),
        'ota_index_checked': index_checked, 'images': report_images,
        'bundle_sha256': sha(bundle), 'bundle_bytes': bundle.stat().st_size,
        'install_path': lock['install_path'], 'booted_in_wsl2': False, 'boot_completed': False,
    }
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
