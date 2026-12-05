# SPDX-License-Identifier: Apache-2.0
"""wsl-bundle.py: hashes are checked against each report.json."""
import sys; sys.dont_write_bytecode = True
import hashlib, json, subprocess, tempfile, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def stage(directory, name, data, report):
    directory.mkdir()
    (directory / name).write_bytes(data)
    (directory / 'report.json').write_text(json.dumps(report))


class Bundle(unittest.TestCase):
    def build(self, rootfs_bytes=b'rootfs'):
        tmp = Path(self.tmp.name)
        digest = lambda data: hashlib.sha256(data).hexdigest()
        stage(tmp / 'k', 'bzImage', b'kernel', {'kind': 'AndroDos WSL2 Android kernel build', 'bzImage_sha256': digest(b'kernel'),
                                                'bzImage_bytes': 6, 'kernel_release': '6.18.64.1-microsoft-standard-WSL2+'})
        stage(tmp / 'r', 'androdos-android-rootfs.tar.gz', rootfs_bytes,
              {'kind': 'AndroDos WSL Android container rootfs', 'rootfs_sha256': digest(b'rootfs'), 'rootfs_bytes': 6,
               'session_user': {'name': 'androdos', 'uid': 1000}, 'waydroid_version': '1.6.3'})
        stage(tmp / 'i', 'androdos-android-images.tar', b'images', {'kind': 'AndroDos WSL Android images',
              'bundle_sha256': digest(b'images'), 'bundle_bytes': 6, 'images': [{'zip': 'system.zip'}]})
        return subprocess.run([sys.executable, str(REPO / 'scripts/wsl-bundle.py'), '--kernel', str(tmp / 'k'), '--rootfs',
                               str(tmp / 'r'), '--images', str(tmp / 'i'), '--output', str(tmp / 'out')],
                              capture_output=True, text=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_bundle(self):
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        out = Path(self.tmp.name) / 'out'
        manifest = json.loads((out / 'bundle.json').read_text())
        roles = sorted(f['role'] for f in manifest['files'])
        self.assertEqual(roles, ['images', 'kernel', 'rootfs', 'script', 'script', 'script', 'script'])
        for entry in manifest['files']:
            self.assertEqual(hashlib.sha256((out / entry['path']).read_bytes()).hexdigest(), entry['sha256'])

    def test_tampered_file_is_refused(self):
        result = self.build(rootfs_bytes=b'rootfX')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SHA-256 differs', result.stderr)


if __name__ == '__main__':
    unittest.main()
