# SPDX-License-Identifier: Apache-2.0
"""wsl-kernel-build.py --check: no modules, fragment kept, Docker's options built in."""
import sys; sys.dont_write_bytecode = True
import json, subprocess, tempfile, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'scripts/wsl-kernel-build.py'
LOCK = json.loads((REPO / 'wsl/kernel/kernel.lock.json').read_text())


def names(path):
    return [line.split('#', 1)[0].strip() for line in path.read_text().splitlines() if line.split('#', 1)[0].strip()]


def fragment_lines():
    return [line.strip() for line in (REPO / LOCK['fragment']).read_text().splitlines()
            if line.strip().startswith('CONFIG_')]


class KernelConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.docker = names(REPO / LOCK['docker_required'])

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, lines):
        config = Path(self.tmp.name) / 'config'
        config.write_text('\n'.join(['CONFIG_MODULES=y', *lines]) + '\n')
        return subprocess.run([sys.executable, str(SCRIPT), '--check', str(config)], capture_output=True, text=True)

    def good(self):
        return fragment_lines() + ['CONFIG_' + name + '=y' for name in self.docker]

    def test_docker_list_names_the_options_docker_needs(self):
        for name in ('NETFILTER_XT_MATCH_ADDRTYPE', 'NETFILTER_XT_MATCH_CONNTRACK', 'NFT_COMPAT', 'NFT_CT',
                     'IP_SET', 'IPVLAN', 'MACVLAN', 'DUMMY', 'VETH', 'BRIDGE', 'OVERLAY_FS'):
            self.assertIn(name, self.docker)

    def test_lock_runs_mod2yesconfig(self):
        self.assertIn("'mod2yesconfig'", SCRIPT.read_text())

    def test_complete_builtin_config_passes(self):
        result = self.check(self.good())
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_any_module_fails(self):
        result = self.check(self.good() + ['CONFIG_SOME_DRIVER=m'])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('CONFIG_SOME_DRIVER', result.stderr + result.stdout)

    def test_docker_option_as_module_fails(self):
        lines = [line for line in self.good() if not line.startswith('CONFIG_NFT_COMPAT=')]
        result = self.check(lines + ['CONFIG_NFT_COMPAT=m'])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('CONFIG_NFT_COMPAT', result.stderr + result.stdout)

    def test_missing_docker_option_fails(self):
        lines = [line for line in self.good() if not line.startswith('CONFIG_MACVLAN=')]
        result = self.check(lines)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('options Docker needs are not built in', result.stderr + result.stdout)
        self.assertIn('CONFIG_MACVLAN', result.stderr + result.stdout)

    def test_dropped_fragment_option_fails(self):
        lines = [line for line in self.good() if not line.startswith('CONFIG_ANDROID_BINDERFS=')]
        result = self.check(lines + ['# CONFIG_ANDROID_BINDERFS is not set'])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('CONFIG_ANDROID_BINDERFS', result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
