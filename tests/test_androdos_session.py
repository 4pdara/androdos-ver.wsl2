# SPDX-License-Identifier: Apache-2.0
"""Unit tests for androdos-session with a fake host (no WSL, no Android)."""
import sys; sys.dont_write_bytecode = True
import importlib.util, io, json, os, struct, subprocess, sys, tempfile, unittest, zipfile
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('androdos_session', REPO / 'wsl/rootfs/overlay/usr/lib/androdos/androdos_session.py')
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

DUMPSYS_OPEN = """ACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)
Display #0 (activities from top to bottom):
  * Task{5d8c2e1 #12 type=standard A=10093:net.gsantner.markor U=0 visible=true visibleRequested=true mode=freeform translucent=false sz=1}
    mResumedActivity: ActivityRecord{1f2 u0 net.gsantner.markor/.activity.MainActivity t12}
  * Task{77aa #1 type=home A=10070:com.android.launcher3 U=0 visible=false mode=fullscreen sz=1}
"""
DUMPSYS_CLOSED = DUMPSYS_OPEN.splitlines()[0] + "\n  * Task{77aa #1 type=home A=10070:com.android.launcher3 U=0 visible=false}\n"


class FakeHost(S.Host):
    def __init__(self, root):
        super().__init__(root)
        self.commands, self.clock, self.dumpsys = [], 0.0, [DUMPSYS_OPEN]
        self.unit_active = False
        self.container = 'STOPPED'
        self.booted = True
        self.rule = '21000: from all fwmark 0x10064/0x1ffff iif lo lookup eth0\n'
        self.route_fixed = False
        self.pm_output = 'Success\n'
        self.alive = set()

    def run(self, command, check=True, timeout=120, input=None):
        self.commands.append(command)
        out, code = '', 0
        tail = command[command.index('--') + 1:] if 'lxc-attach' in command else command
        joined = ' '.join(tail)
        user_ctl = command[:2] == ['runuser', '-u'] and 'systemctl' in command and '--user' in command
        if user_ctl and 'is-active' in command:
            out = 'active\n' if self.unit_active else 'inactive\n'
        elif user_ctl and command[-2:-1] == ['start'] and S.ANDROID_UNIT in command:
            self.unit_active, self.container = True, 'RUNNING'
        elif user_ctl and 'stop' in command and S.ANDROID_UNIT in command:
            self.unit_active, self.container = False, 'STOPPED'
        elif command[:1] == ['lxc-info']:
            out = self.container + '\n'
        elif joined == 'getprop sys.boot_completed':
            out = '1\n' if self.booted else '\n'
        elif joined == 'ip route show table eth0':
            out = 'default via 192.168.240.1 dev eth0\n' if self.route_fixed else '192.168.240.0/24 dev eth0\n'
        elif joined.startswith('ndc network route add') and '0.0.0.0/0' in joined:
            self.route_fixed = True
        elif joined == 'ip rule list':
            out = self.rule
        elif command[:4] == ['ip', '-4', '-o', 'addr']:
            out = '5: waydroid0    inet 192.168.240.1/24 brd 192.168.240.255 scope global waydroid0\n'
        elif tail[:2] == ['pm', 'install']:
            out = self.pm_output
        elif tail[:2] == ['pm', 'uninstall']:
            out = 'Success\n'
        elif 'dumpsys' in tail:
            out = self.dumpsys.pop(0) if len(self.dumpsys) > 1 else self.dumpsys[0]
        elif tail[-3:-1] == ['app', 'list'] or tail[-2:] == ['app', 'list']:
            out = 'Name: מרקור\npackageName: net.gsantner.markor\ncategories:\n\tandroid.intent.category.LAUNCHER\n'
        elif command[:2] == ['wslpath', '-u']:
            out = '/mnt/c/Users/x/' + command[2].split('\\')[-1] + '\n'
        elif command[:1] == ['mountpoint']:
            code = 1
        result = subprocess.CompletedProcess(command, code, out, '')
        if check and code:
            raise S.Failure('failed: ' + joined)
        return result

    def sleep(self, seconds):
        self.clock += seconds or 1

    def now(self):
        return self.clock

    def which(self, name):
        return '/usr/sbin/' + name

    def pid_alive(self, pid):
        return pid in self.alive

    def getpid(self):
        return 4242


def axml(package, utf8=False):
    """Minimal binary XML with <manifest package=...> (the fields the parser reads)."""
    strings = ['package', 'manifest', package]
    data, offsets = b'', []
    for text in strings:
        offsets.append(len(data))
        if utf8:
            raw = text.encode('utf-8')
            data += bytes([len(text), len(raw)]) + raw + b'\0'
        else:
            data += struct.pack('<H', len(text)) + text.encode('utf-16-le') + b'\0\0'
    while len(data) % 4:
        data += b'\0'
    header = 28
    start = header + 4 * len(strings)
    pool = struct.pack('<HHIIIIII', 1, header, start + len(data), len(strings), 0, 0x100 if utf8 else 0, start, 0)
    pool += struct.pack('<%dI' % len(strings), *offsets) + data
    attr = struct.pack('<IIIHBBI', 0xffffffff, 0, 2, 8, 0, 3, 2)
    element = struct.pack('<HHIIIIIHHHHHH', 0x0102, 16, 36 + len(attr), 1, 0xffffffff, 0xffffffff, 1,
                          20, 20, 1, 0, 0, 0) + attr
    body = pool + element
    return struct.pack('<HHI', 3, 8, 8 + len(body)) + body


def apk_bytes(package, utf8=False):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('AndroidManifest.xml', axml(package, utf8))
        archive.writestr('classes.dex', b'dex\n035\0')
    return buffer.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.host = FakeHost(self.root)
        self.session = S.Session(self.host)
        self.put(S.WAYDROID_CFG, '[waydroid]\narch = x86_64\nsuspend_action = freeze\n\n[properties]\npersist.waydroid.width = 900\n')
        self.put(S.WSLG_SOCKET, '')

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, path, text, binary=False):
        target = Path(self.root) / path.lstrip('/')
        target.parent.mkdir(parents=True, exist_ok=True)
        (target.write_bytes if binary else target.write_text)(text)
        return target

    def get(self, path):
        return (Path(self.root) / path.lstrip('/')).read_text()


class PureHelpers(Base):
    def test_axml_utf16_and_utf8(self):
        self.assertEqual(S.apk_package(apk_bytes('net.gsantner.markor')), 'net.gsantner.markor')
        self.assertEqual(S.apk_package(apk_bytes('org.example.app', utf8=True)), 'org.example.app')

    def test_bad_apk(self):
        with self.assertRaises(S.Failure):
            S.apk_package(b'not a zip')
        with self.assertRaises(S.Failure):
            S.apk_package(apk_bytes('bad name'))

    def test_task_packages(self):
        self.assertEqual(S.task_packages(DUMPSYS_OPEN), {'net.gsantner.markor', 'com.android.launcher3'})
        self.assertEqual(S.task_packages(DUMPSYS_CLOSED), {'com.android.launcher3'})

    def test_netd_network_id_and_subnet(self):
        self.assertEqual(S.netd_network_id('21000: from all fwmark 0x10064/0x1ffff iif lo lookup eth0'), 100)
        self.assertIsNone(S.netd_network_id('0: from all lookup local'))
        self.assertEqual(S.network_of('192.168.240.1', 24), '192.168.240.0/24')

    def test_layouts(self):
        self.assertEqual(S.parse_layouts('hebrew, english_us'), ['hebrew', 'english_us'])
        for bad in ('', 'klingon', 'hebrew,hebrew'):
            with self.assertRaises(S.Failure):
                S.parse_layouts(bad)

    def test_merge_keyboard_state(self):
        original = ("<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<input-manager-state><input-devices>"
                    "<input-device descriptor=\"abc\"><keyboard-layout descriptor=\"x\" current=\"true\" /></input-device>"
                    "<input-device descriptor=\"vendor:1,product:1\"><keyboard-layout descriptor=\"%skeyboard_layout_english\" current=\"true\" /></input-device>"
                    "</input-devices></input-manager-state>") % S.LAYOUT_PREFIX
        merged = S.merge_keyboard_state(original, ['hebrew', 'english_us'])
        import xml.etree.ElementTree as ET
        root = ET.fromstring(merged.split('\n', 1)[1])
        devices = {d.get('descriptor'): d for d in root.iter('input-device')}
        self.assertEqual(devices['abc'][0].get('descriptor'), 'x')
        layouts = [(e.get('descriptor').rsplit('_layout_', 1)[1], e.get('current')) for e in devices[S.WAYDROID_KEYBOARD]]
        self.assertEqual(layouts, [('english_us', None), ('hebrew', 'true')])

    def test_app_list(self):
        apps = S.parse_app_list('Name: Settings\npackageName: com.android.settings\ncategories:\nName: x\npackageName: \n')
        self.assertEqual(apps, [{'name': 'Settings', 'package': 'com.android.settings'}])


class Configure(Base):
    def test_direct_mode(self):
        self.session.configure(display='direct')
        cfg = self.get(S.WAYDROID_CFG)
        self.assertIn('suspend_action = none', cfg)
        self.assertIn('persist.waydroid.multi_windows = true', cfg)
        self.assertIn('persist.waydroid.no_background_subsurface = true', cfg)
        self.assertNotIn('persist.waydroid.width', cfg)
        self.assertIn('WAYLAND_DISPLAY=/mnt/wslg/runtime-dir/wayland-0', self.get(S.CONF + '/session.env'))
        self.assertIn(['waydroid', 'upgrade', '--offline'], self.host.commands)

    def test_nested_and_fixed_size(self):
        self.session.configure(display='nested', width=1024, height=768)
        self.assertIn('persist.waydroid.multi_windows = false', self.get(S.WAYDROID_CFG))
        self.assertIn('WAYLAND_DISPLAY=androdos-nested', self.get(S.CONF + '/session.env'))
        self.assertIn('--width=1024 --height=768', self.get(S.CONF + '/weston.env'))
        self.session.configure(display='direct')
        self.assertIn('persist.waydroid.width = 1024', self.get(S.WAYDROID_CFG))


class Lifecycle(Base):
    def test_start_boots_and_fixes_route(self):
        result = self.session.start()
        self.assertTrue(result['started'])
        self.assertTrue(result['post_boot']['network']['default_route'])
        self.assertEqual(result['post_boot']['network']['net_id'], 100)
        joined = [' '.join(c) for c in self.host.commands]
        self.assertTrue(any(c.endswith('ndc network route add 100 eth0 192.168.240.0/24') for c in joined))
        self.assertTrue(any('settings put global hide_error_dialogs 1' in c for c in joined))

    def test_nested_waits_for_weston(self):
        self.session.configure(display='nested')
        with self.assertRaises(S.Failure) as caught:
            self.session.start()
        self.assertIn('Weston', str(caught.exception))
        self.put(S.USER_RUNTIME + '/' + S.NESTED_SOCKET, '')
        self.assertTrue(self.session.start()['boot_completed'])

    def test_start_requires_wslg(self):
        os.unlink(Path(self.root) / S.WSLG_SOCKET.lstrip('/'))
        with self.assertRaises(S.Failure):
            self.session.start()

    def test_start_times_out(self):
        self.host.booted = False
        with self.assertRaises(S.Failure) as caught:
            self.session.start(timeout=10)
        self.assertIn('boot_completed', str(caught.exception))

    def test_launch_wait_then_idle_stop(self):
        self.host.dumpsys = [DUMPSYS_OPEN, DUMPSYS_OPEN, DUMPSYS_CLOSED]
        result = self.session.launch('net.gsantner.markor', wait=True, grace=0)
        self.assertTrue(result['closed'])
        self.assertTrue(result['session_stopped'])
        self.assertFalse(self.host.unit_active)

    def test_idle_stop_respects_other_waiters(self):
        self.session.start()
        self.put(S.RUN + '/waiters/77', '')
        self.host.alive = {77}
        self.host.dumpsys = [DUMPSYS_CLOSED]
        self.assertFalse(self.session.stop_if_idle(grace=0))
        self.host.alive = set()
        self.assertTrue(self.session.stop_if_idle(grace=0))

    def test_launch_never_opens(self):
        self.host.dumpsys = [DUMPSYS_CLOSED]
        with self.assertRaises(S.Failure):
            self.session.launch('net.gsantner.markor', wait=True, appear_timeout=4, grace=0)


class Apps(Base):
    def test_install(self):
        self.put('/mnt/c/Users/x/markor.apk', apk_bytes('net.gsantner.markor'), binary=True)
        self.put(S.DATA + '/icons/net.gsantner.markor.png', b'\x89PNG', binary=True)
        result = self.session.install('/mnt/c/Users/x/markor.apk')
        self.assertEqual(result['package'], 'net.gsantner.markor')
        self.assertEqual(result['label'], 'מרקור')
        self.assertEqual(result['icon_png_base64'], 'iVBORw==')
        self.assertFalse((Path(self.root) / S.DATA.lstrip('/') / 'local/tmp/androdos-install.apk').exists())

    def test_install_refused(self):
        self.put('/a.apk', apk_bytes('net.gsantner.markor'), binary=True)
        self.host.pm_output = 'Failure [INSTALL_FAILED_NO_MATCHING_ABIS]\n'
        with self.assertRaises(S.Failure) as caught:
            self.session.install('/a.apk')
        self.assertIn('NO_MATCHING_ABIS', str(caught.exception))

    def test_cli_json_is_ascii(self):
        self.put('/mnt/c/Users/x/markor.apk', apk_bytes('net.gsantner.markor'), binary=True)
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = S.main(['install', '--windows-path', 'C:\\Users\\x\\markor.apk'], host=self.host)
        self.assertEqual(code, 0)
        text = out.getvalue()
        text.encode('ascii')
        self.assertEqual(json.loads(text)['result']['label'], 'מרקור')

    def test_cli_error_code(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = S.main(['launch', 'not a package'], host=self.host)
        self.assertEqual(code, 2)
        self.assertFalse(json.loads(out.getvalue())['ok'])


class Keyboard(Base):
    def test_seed_requires_first_boot_and_stopped_android(self):
        with self.assertRaises(S.Failure):
            self.session.seed_keyboard(['hebrew'])
        self.put(S.DATA + '/system/input-manager-state.xml', '<input-manager-state><input-devices /></input-manager-state>')
        self.host.container = 'RUNNING'
        with self.assertRaises(S.Failure):
            self.session.seed_keyboard(['hebrew'])
        self.host.container = 'STOPPED'
        self.session.seed_keyboard(['english_us', 'hebrew'])
        self.assertIn('keyboard_layout_hebrew', self.get(S.DATA + '/system/input-manager-state.xml'))


class Images(Base):
    def make_tar(self, names):
        import tarfile
        path = Path(self.root) / 'images.tar'
        with tarfile.open(path, 'w') as archive:
            for name in names:
                data = name.encode()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        return '/images.tar'

    def test_import(self):
        tar = self.make_tar(['usr/share/waydroid-extra/images/system.img', 'usr/share/waydroid-extra/images/vendor.img'])
        self.session.import_images(tar)
        self.assertEqual(self.get(S.IMAGES + '/vendor.img'), 'usr/share/waydroid-extra/images/vendor.img')

    def test_reject_other_members(self):
        tar = self.make_tar(['usr/share/waydroid-extra/images/system.img', 'etc/passwd'])
        with self.assertRaises(S.Failure):
            self.session.import_images(tar)
        self.assertFalse((Path(self.root) / 'etc/passwd').exists())


class Doctor(Base):
    def test_doctor_reports_each_check(self):
        result = self.session.doctor()
        names = {c['name'] for c in result['checks']}
        self.assertIn('wslg_socket', names)
        self.assertFalse(result['ok'])


if __name__ == '__main__':
    unittest.main()
