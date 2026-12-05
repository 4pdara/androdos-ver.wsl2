#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""androdos-session: control the Android container inside the AndroDos WSL distro.

Runs as root inside the distro. The Windows adapter (windows/androdos-wsl.ps1)
calls it through `wsl.exe -d AndroDos -u root -- androdos-session ...`.
Every command prints one JSON object on stdout (ASCII only, so Hebrew labels
survive any Windows console code page) and progress lines on stderr.

Layout (container track C4-C6):
  * waydroid-container.service (system, root) owns the LXC container.
  * androdos-android.service (user unit of `androdos`, uid 1000) runs
    `waydroid session start`. WSLg's runtime directory is owned by uid 1000,
    and Waydroid refuses a Wayland socket that its session user does not own.
  * androdos-weston.service (user unit) is the nested-compositor fallback.
  * Android commands run through lxc-attach directly, because `waydroid shell`
    drops the exit code.

Nothing here has run on real WSL2 yet; see docs/PLAN.md.
"""
import argparse, base64, configparser, contextlib, fcntl, io, json, os, re, shutil
import struct, subprocess, sys, time, xml.etree.ElementTree as ET

USER, UID = 'androdos', 1000
HOME = '/home/androdos'
# Kept out of ~/.local/share/applications on purpose, so WSLg does not add a
# second, root-launched Start menu entry for every Android app.
XDG_DATA_HOME = HOME + '/.local/share/androdos'
DATA = XDG_DATA_HOME + '/waydroid/data'
USER_RUNTIME = '/run/user/%d' % UID
WSLG_RUNTIME = '/mnt/wslg/runtime-dir'
WSLG_SOCKET = WSLG_RUNTIME + '/wayland-0'
NESTED_SOCKET = 'androdos-nested'
CONF = '/etc/androdos'
STATE = '/var/lib/androdos'
RUN = '/run/androdos'
WAYDROID_CFG = '/var/lib/waydroid/waydroid.cfg'
LXC_PATH = '/var/lib/waydroid/lxc'
IMAGES = '/usr/share/waydroid-extra/images'
HW_MANAGER = '/usr/lib/waydroid/tools/services/hardware_manager.py'
SUSPEND_PATCH_MARKER = 'androdos: suspend_action none'
ANDROID_UNIT, WESTON_UNIT = 'androdos-android.service', 'androdos-weston.service'
ANDROID_PATH = ('/product/bin:/apex/com.android.runtime/bin:/apex/com.android.art/bin:'
                '/system_ext/bin:/system/bin:/system/xbin:/odm/bin:/vendor/bin:/vendor/xbin')
LAYOUT_PREFIX = 'com.android.inputdevices/com.android.inputdevices.InputDeviceReceiver/keyboard_layout_'
# Waydroid's InputManager patch registers its keyboard under this key.
WAYDROID_KEYBOARD = 'vendor:1,product:1'
KNOWN_LAYOUTS = {'english_us', 'english_uk', 'english_us_intl', 'hebrew', 'arabic', 'russian',
                 'french', 'german', 'spanish', 'italian'}
PACKAGE_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$')
# Home, launcher and system UI tasks do not count as open apps.
BACKGROUND_TASKS = {'com.android.launcher3', 'com.android.systemui', 'org.lineageos.trebuchet',
                    'com.android.settings.FallbackHome', 'android'}


class Failure(Exception):
    def __init__(self, message, code=4, **extra):
        super().__init__(message)
        self.code, self.extra = code, extra


def log(message):
    print('androdos-session: ' + message, file=sys.stderr, flush=True)


class Host:
    """System access. Tests replace it with a fake that records commands."""

    def __init__(self, root='/'):
        self.root = root

    def path(self, path):
        return os.path.join(self.root, path.lstrip('/'))

    def run(self, command, check=True, timeout=120, input=None):
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, input=input)
        if check and result.returncode != 0:
            raise Failure('command failed (%d): %s: %s' % (result.returncode, ' '.join(command),
                                                           (result.stderr or result.stdout).strip()[-400:]))
        return result

    def spawn(self, command):
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)

    def sleep(self, seconds):
        time.sleep(seconds)

    def now(self):
        return time.monotonic()

    def which(self, name):
        return shutil.which(name)

    def pid_alive(self, pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def getpid(self):
        return os.getpid()


class Session:
    def __init__(self, host):
        self.host = host

    # ----- files -------------------------------------------------------
    def p(self, path):
        return self.host.path(path)

    def exists(self, path):
        return os.path.exists(self.p(path))

    def read(self, path, default=None):
        try:
            with open(self.p(path), encoding='utf-8') as file:
                return file.read()
        except FileNotFoundError:
            return default

    def write(self, path, text, mode=0o644, owner=None):
        target = self.p(path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        temporary = target + '.androdos-tmp'
        with open(temporary, 'w', encoding='utf-8') as file:
            file.write(text)
        os.chmod(temporary, mode)
        if owner is not None and os.geteuid() == 0 and self.host.root == '/':
            os.chown(temporary, owner, owner)
        os.replace(temporary, target)

    def load_json(self, path, default):
        text = self.read(path)
        return json.loads(text) if text else default

    # ----- commands as the session user and inside Android ---------------
    def user_env(self):
        return ['env', 'XDG_RUNTIME_DIR=' + USER_RUNTIME,
                'DBUS_SESSION_BUS_ADDRESS=unix:path=%s/bus' % USER_RUNTIME,
                'XDG_DATA_HOME=' + XDG_DATA_HOME]

    def as_user(self, command, **kwargs):
        return self.host.run(['runuser', '-u', USER, '--'] + self.user_env() + command, **kwargs)

    def user_systemctl(self, *arguments, check=True):
        # Through the user's own bus: `--machine=user@` would need systemd-machined.
        return self.as_user(['systemctl', '--user'] + list(arguments), check=check)

    def android(self, command, check=True, timeout=120, input=None):
        attach = ['lxc-attach', '-P', LXC_PATH, '-n', 'waydroid', '--clear-env',
                  '--set-var', 'PATH=' + ANDROID_PATH, '--set-var', 'ANDROID_ROOT=/system',
                  '--set-var', 'ANDROID_DATA=/data', '--']
        return self.host.run(attach + command, check=check, timeout=timeout, input=input)

    def container_state(self):
        result = self.host.run(['lxc-info', '-P', LXC_PATH, '-n', 'waydroid', '-sH'], check=False)
        return result.stdout.strip() if result.returncode == 0 else 'STOPPED'

    def session_running(self):
        result = self.user_systemctl('is-active', ANDROID_UNIT, check=False)
        return result.stdout.strip() in ('active', 'activating')

    def boot_completed(self):
        if self.container_state() == 'FROZEN':
            self.host.run(['waydroid', 'container', 'unfreeze'], check=False)
        if self.container_state() != 'RUNNING':
            return False
        result = self.android(['getprop', 'sys.boot_completed'], check=False, timeout=20)
        return result.returncode == 0 and result.stdout.strip() == '1'

    # ----- configuration ---------------------------------------------------
    def settings(self):
        return self.load_json(CONF + '/settings.json', {'display': 'direct', 'width': 0, 'height': 0,
                                                        'keyboard': ['english_us', 'hebrew'], 'share': ''})

    def save_settings(self, settings):
        self.write(CONF + '/settings.json', json.dumps(settings, indent=2, sort_keys=True) + '\n')

    def waydroid_properties(self, settings):
        mode = settings['display']
        if mode not in ('direct', 'nested'):
            raise Failure('unknown display mode: ' + mode, 2)
        props = {
            # One Windows window per Android app (Waydroid multi-window).
            'persist.waydroid.multi_windows': 'true' if mode == 'direct' else 'false',
            # Hypothesis for the WSLg 1x1 window: Waydroid paints its window
            # background as a 1x1 buffer stretched by wp_viewporter. Without the
            # background subsurface the app buffer itself sizes the window.
            'persist.waydroid.no_background_subsurface': 'true' if mode == 'direct' else 'false',
        }
        if mode == 'direct' and settings.get('width') and settings.get('height'):
            props['persist.waydroid.width'] = str(int(settings['width']))
            props['persist.waydroid.height'] = str(int(settings['height']))
        return props

    def session_env(self, settings):
        if settings['display'] == 'nested':
            display = NESTED_SOCKET
        else:
            display = WSLG_SOCKET  # absolute: Waydroid accepts it and skips XDG_RUNTIME_DIR lookup
        return ('# Written by androdos-session configure.\n'
                'WAYLAND_DISPLAY=%s\nXDG_DATA_HOME=%s\nPULSE_RUNTIME_PATH=%s/pulse\nPYTHONUNBUFFERED=1\n'
                % (display, XDG_DATA_HOME, WSLG_RUNTIME))

    def weston_env(self, settings):
        width = int(settings.get('width') or 1280)
        height = int(settings.get('height') or 800)
        return ('# Written by androdos-session configure.\nWAYLAND_DISPLAY=%s\n'
                'ANDRODOS_WESTON_ARGS=--backend=wayland --shell=kiosk --socket=%s --width=%d --height=%d\n'
                % (WSLG_SOCKET, NESTED_SOCKET, width, height))

    def write_waydroid_cfg(self, settings):
        config = configparser.ConfigParser()
        text = self.read(WAYDROID_CFG)
        if text is None:
            raise Failure('Waydroid is not initialized (run setup)', 3)
        config.read_string(text)
        if not config.has_section('waydroid'):
            raise Failure('waydroid.cfg has no [waydroid] section', 3)
        # Never freeze on focus loss; AndroDos stops the session itself when
        # the last app closes. Needs the hardware_manager patch from the build.
        config['waydroid']['suspend_action'] = 'none'
        if not config.has_section('properties'):
            config.add_section('properties')
        for key in ('persist.waydroid.width', 'persist.waydroid.height'):
            config.remove_option('properties', key)
        for key, value in self.waydroid_properties(settings).items():
            config['properties'][key] = value
        buffer = io.StringIO()
        config.write(buffer)
        self.write(WAYDROID_CFG, buffer.getvalue())

    def configure(self, display=None, width=None, height=None, keyboard=None):
        settings = self.settings()
        if display is not None:
            settings['display'] = display
        if width is not None:
            settings['width'] = width
        if height is not None:
            settings['height'] = height
        if keyboard is not None:
            settings['keyboard'] = parse_layouts(keyboard)
        self.waydroid_properties(settings)  # validates
        self.save_settings(settings)
        self.write(CONF + '/session.env', self.session_env(settings))
        self.write(CONF + '/weston.env', self.weston_env(settings))
        if self.exists(WAYDROID_CFG):
            self.write_waydroid_cfg(settings)
            # Regenerates waydroid_base.prop from [properties] without network.
            self.host.run(['waydroid', 'upgrade', '--offline'], timeout=300)
        return settings

    # ----- lifecycle -------------------------------------------------------
    @contextlib.contextmanager
    def lock(self, name):
        path = self.p(RUN + '/' + name + '.lock')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def start(self, timeout=180):
        with self.lock('start'):
            settings = self.settings()
            if self.session_running() and self.boot_completed():
                return {'started': False, 'boot_completed': True, 'post_boot': self.post_boot()}
            if not self.exists(WAYDROID_CFG):
                raise Failure('Waydroid is not initialized (run setup)', 3)
            if settings['display'] == 'direct' and not self.exists(WSLG_SOCKET):
                raise Failure('WSLg Wayland socket is missing: ' + WSLG_SOCKET, 3)
            self.apply_share(settings)
            self.host.run(['systemctl', 'start', 'waydroid-container.service'])
            if settings['display'] == 'nested':
                self.user_systemctl('start', WESTON_UNIT)
                socket_deadline = self.host.now() + 20
                while not self.exists(USER_RUNTIME + '/' + NESTED_SOCKET):
                    if self.host.now() > socket_deadline:
                        raise Failure('the nested Weston window did not start (%s)' % WESTON_UNIT)
                    self.host.sleep(0.5)
            self.user_systemctl('start', ANDROID_UNIT)
            deadline = self.host.now() + timeout
            while not self.boot_completed():
                if not self.session_running():
                    raise Failure('the Android session exited during boot; see `runuser -u androdos -- journalctl --user -u %s`' % ANDROID_UNIT)
                if self.host.now() > deadline:
                    raise Failure('Android did not reach sys.boot_completed=1 within %d s' % timeout)
                self.host.sleep(2)
            return {'started': True, 'boot_completed': True, 'post_boot': self.post_boot()}

    def stop(self):
        self.user_systemctl('stop', ANDROID_UNIT, check=False)
        self.user_systemctl('stop', WESTON_UNIT, check=False)
        if self.container_state() not in ('STOPPED', ''):
            self.host.run(['waydroid', 'session', 'stop'], check=False)
        self.unmount_share()
        return {'stopped': True}

    # ----- post-boot fixes (C5 network, crash dialogs) ---------------------
    def post_boot(self):
        results = {}
        # An app-error dialog fails to add its window in this setup and takes
        # system_server down with it (community report, WayDroid-Windows).
        current = self.android(['settings', 'get', 'global', 'hide_error_dialogs'], check=False).stdout.strip()
        if current != '1':
            self.android(['settings', 'put', 'global', 'hide_error_dialogs', '1'], check=False)
        results['hide_error_dialogs'] = True
        results['network'] = self.fix_route()
        return results

    def fix_route(self):
        """Give Android a default route through netd.

        netd's quota/BPF setup fails on a mainline kernel (xt_quota2 is an
        Android-only module), EthernetService never finishes, and the eth0
        network has no default route. Routes must be added through netd (ndc)
        into its per-network table; netd removes routes in `main` it does not own.
        """
        table = self.android(['ip', 'route', 'show', 'table', 'eth0'], check=False)
        if table.returncode == 0 and any(line.startswith('default') for line in table.stdout.splitlines()):
            return {'default_route': True, 'changed': False}
        address = self.host.run(['ip', '-4', '-o', 'addr', 'show', 'dev', 'waydroid0'], check=False).stdout
        match = re.search(r'inet (\d+\.\d+\.\d+\.\d+)/(\d+)', address)
        rules = self.android(['ip', 'rule', 'list'], check=False).stdout
        net_id = netd_network_id(rules)
        if not match or net_id is None:
            return {'default_route': False, 'changed': False, 'reason': 'no waydroid0 address or netd network'}
        gateway, prefix = match.group(1), int(match.group(2))
        subnet = network_of(gateway, prefix)
        # The connected route first: netd refuses an unreachable gateway.
        self.android(['ndc', 'network', 'route', 'add', str(net_id), 'eth0', subnet], check=False)
        self.android(['ndc', 'network', 'route', 'add', str(net_id), 'eth0', '0.0.0.0/0', gateway], check=False)
        self.android(['ndc', 'network', 'default', 'set', str(net_id)], check=False)
        table = self.android(['ip', 'route', 'show', 'table', 'eth0'], check=False)
        ok = any(line.startswith('default') for line in table.stdout.splitlines())
        return {'default_route': ok, 'changed': True, 'net_id': net_id, 'gateway': gateway}

    def net_check(self):
        checks = {}
        for name, command in (('ping_ip', ['ping', '-c', '1', '-W', '3', '1.1.1.1']),
                              ('ping_dns', ['ping', '-c', '1', '-W', '3', 'one.one.one.one'])):
            checks[name] = self.android(command, check=False, timeout=20).returncode == 0
        return checks

    # ----- keyboard (C4: Hebrew input) --------------------------------------
    def seed_keyboard(self, layouts):
        """Register keyboard layouts for Waydroid's keyboard (Android data store).

        Android only reads /data/system/input-manager-state.xml when it boots,
        so this must run while Android is stopped. Ctrl+Space then switches
        between the layouts inside Android. The first layout is current.
        """
        if self.container_state() == 'RUNNING':
            raise Failure('stop Android before changing keyboard layouts', 2)
        path = DATA + '/system/input-manager-state.xml'
        text = self.read(path)
        if text is None:
            raise Failure('Android has not booted once yet (no %s)' % path, 3)
        new = merge_keyboard_state(text, layouts)
        target = self.p(path)
        stat = os.stat(target)
        self.write(path, new, mode=stat.st_mode & 0o777)
        if os.geteuid() == 0:
            os.chown(target, stat.st_uid, stat.st_gid)
        return {'layouts': layouts, 'current': layouts[0]}

    # ----- shared Windows folder (C5) ----------------------------------------
    def share_target(self):
        return DATA + '/media/0/Windows'

    def apply_share(self, settings):
        source = settings.get('share') or ''
        if not source:
            return False
        if not self.exists(source):
            log('shared folder is missing, skipping: ' + source)
            return False
        if not self.exists(DATA + '/media/0'):
            return False  # created by Android on first boot; shared from the next start
        target = self.share_target()
        if self.host.run(['mountpoint', '-q', self.p(target)], check=False).returncode == 0:
            return True
        os.makedirs(self.p(target), exist_ok=True)
        self.host.run(['mount', '--bind', self.p(source), self.p(target)])
        return True

    def unmount_share(self):
        target = self.p(self.share_target())
        if os.path.isdir(target) and self.host.run(['mountpoint', '-q', target], check=False).returncode == 0:
            self.host.run(['umount', '-l', target], check=False)

    # ----- apps (C6) --------------------------------------------------------
    def apps(self):
        result = self.as_user(['waydroid', 'app', 'list'], check=False, timeout=60)
        return parse_app_list(result.stdout)

    def install(self, apk):
        if not self.exists(apk):
            raise Failure('APK not found: ' + apk, 2)
        with open(self.p(apk), 'rb') as file:
            package = apk_package(file.read())
        self.start()
        staging = DATA + '/local/tmp/androdos-install.apk'
        os.makedirs(os.path.dirname(self.p(staging)), exist_ok=True)
        shutil.copyfile(self.p(apk), self.p(staging))
        os.chmod(self.p(staging), 0o644)
        try:
            result = self.android(['pm', 'install', '-r', '/data/local/tmp/androdos-install.apk'], check=False, timeout=600)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self.p(staging))
        if 'Success' not in result.stdout:
            raise Failure('Android refused the APK: ' + (result.stdout + result.stderr).strip()[-400:], 4,
                          package=package)
        return {'package': package, 'label': self.wait_label(package), 'icon_png_base64': self.icon(package, wait=10)}

    def wait_label(self, package, wait=15):
        deadline = self.host.now() + wait
        while True:
            for app in self.apps():
                if app['package'] == package:
                    return app['name']
            if self.host.now() > deadline:
                return package
            self.host.sleep(1)

    def icon(self, package, wait=0):
        check_package(package)
        path = DATA + '/icons/' + package + '.png'
        deadline = self.host.now() + wait
        while not self.exists(path):
            if self.host.now() >= deadline:
                return None
            self.host.sleep(1)
        with open(self.p(path), 'rb') as file:
            return base64.b64encode(file.read()).decode('ascii')

    def remove(self, package):
        check_package(package)
        self.start()
        result = self.android(['pm', 'uninstall', package], check=False, timeout=120)
        if 'Success' not in result.stdout:
            raise Failure('uninstall failed: ' + (result.stdout + result.stderr).strip()[-300:])
        return {'package': package, 'removed': True}

    def open_tasks(self):
        result = self.android(['dumpsys', 'activity', 'activities'], check=False, timeout=30)
        return task_packages(result.stdout)

    def waiters(self):
        directory = self.p(RUN + '/waiters')
        alive = []
        for name in os.listdir(directory) if os.path.isdir(directory) else []:
            if name.isdigit() and self.host.pid_alive(int(name)):
                alive.append(int(name))
            else:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(os.path.join(directory, name))
        return alive

    def launch(self, package, wait=False, appear_timeout=60, poll=2.0, grace=20):
        check_package(package)
        self.start()
        result = self.as_user(['waydroid', 'app', 'launch', package], check=False, timeout=60)
        if result.returncode != 0:
            raise Failure('waydroid app launch failed: ' + result.stderr.strip()[-300:])
        if not wait:
            return {'package': package, 'launched': True}
        marker = self.p('%s/waiters/%d' % (RUN, self.host.getpid()))
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        open(marker, 'w').close()
        seen = False
        try:
            deadline = self.host.now() + appear_timeout
            while True:
                running = package in self.open_tasks()
                if running:
                    seen = True
                elif seen or self.host.now() > deadline:
                    break
                self.host.sleep(poll)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(marker)
        stopped = self.stop_if_idle(grace)
        if not seen:
            raise Failure('the app did not open a window: ' + package, 4, stopped=stopped)
        return {'package': package, 'launched': True, 'closed': True, 'session_stopped': stopped}

    def stop_if_idle(self, grace=20):
        """Stop Android when no app is open and no launcher waits (UX: the
        system goes away after the last app closes)."""
        deadline = self.host.now() + grace
        while True:
            if self.waiters():
                return False
            if not self.session_running():
                return True
            if self.open_tasks() - BACKGROUND_TASKS:
                return False
            if self.host.now() >= deadline:
                break
            self.host.sleep(min(5, grace) if grace else 0)
        with self.lock('start'):
            if self.waiters():
                return False
            self.stop()
        return True

    # ----- setup and diagnostics --------------------------------------------
    def setup(self, display='direct', keyboard=None, timeout=600):
        if not (self.exists(IMAGES + '/system.img') and self.exists(IMAGES + '/vendor.img')):
            raise Failure('Android images are missing in ' + IMAGES, 3)
        if not self.exists(WAYDROID_CFG):
            self.host.run(['waydroid', 'init'], timeout=900)
        self.host.run(['systemctl', 'enable', '--now', 'waydroid-container.service'])
        settings = self.configure(display=display, keyboard=keyboard)
        first = self.start(timeout=timeout)
        network = self.net_check()
        self.stop()
        for _ in range(30):
            if self.container_state() != 'RUNNING':
                break
            self.host.sleep(1)
        keyboard_result = self.seed_keyboard(settings['keyboard'])
        report = {'display': settings['display'], 'first_boot': first, 'network': network,
                  'keyboard': keyboard_result}
        self.write(STATE + '/setup.json', json.dumps(report, indent=2, sort_keys=True) + '\n')
        return report

    def import_images(self, tar_path):
        """Unpack the C3 image bundle (only system.img and vendor.img) into IMAGES."""
        import tarfile
        wanted = {IMAGES.lstrip('/') + '/system.img', IMAGES.lstrip('/') + '/vendor.img'}
        with tarfile.open(self.p(tar_path)) as archive:
            members = archive.getmembers()
            names = {member.name.lstrip('./') for member in members}
            if names != wanted or not all(member.isfile() for member in members):
                raise Failure('unexpected image bundle members: ' + ', '.join(sorted(names)), 2)
            os.makedirs(self.p(IMAGES), exist_ok=True)
            for member in members:
                target = self.p('/' + member.name.lstrip('./'))
                with archive.extractfile(member) as source, open(target + '.part', 'wb') as output:
                    shutil.copyfileobj(source, output, 1 << 20)
                os.chmod(target + '.part', 0o644)
                os.replace(target + '.part', target)
        return {'images': sorted(wanted)}

    def doctor(self):
        checks = []

        def add(name, ok, detail=''):
            checks.append({'name': name, 'ok': bool(ok), 'detail': detail})

        filesystems = self.read('/proc/filesystems', '')
        add('kernel_binderfs', 'binder' in filesystems, 'binder in /proc/filesystems')
        release = self.host.run(['uname', '-r'], check=False).stdout.strip()
        add('kernel_release', release.startswith('6.18.64.1-microsoft-standard-WSL2'), release)
        socket_ok, detail = False, 'missing'
        if self.exists(WSLG_SOCKET):
            owner = os.stat(self.p(WSLG_SOCKET)).st_uid
            socket_ok, detail = owner == UID, 'owner uid %d' % owner
        add('wslg_socket', socket_ok, detail)
        passwd = self.read('/etc/passwd', '')
        add('session_user', any(line.split(':')[:3] == [USER, 'x', str(UID)] for line in passwd.splitlines()), USER)
        add('linger', self.exists('/var/lib/systemd/linger/' + USER), 'user manager starts at boot')
        add('dnsmasq', self.host.which('dnsmasq') is not None, 'needed by waydroid-net.sh')
        add('suspend_patch', SUSPEND_PATCH_MARKER in (self.read(HW_MANAGER, '') or ''), HW_MANAGER)
        add('images', self.exists(IMAGES + '/system.img') and self.exists(IMAGES + '/vendor.img'), IMAGES)
        add('waydroid_initialized', self.exists(WAYDROID_CFG), WAYDROID_CFG)
        add('setup_done', self.exists(STATE + '/setup.json'), STATE + '/setup.json')
        return {'ok': all(c['ok'] for c in checks), 'checks': checks}

    def status(self):
        state = self.container_state()
        running = self.session_running()
        booted = running and state == 'RUNNING' and self.boot_completed()
        return {'container': state, 'session': 'RUNNING' if running else 'STOPPED',
                'boot_completed': booted, 'display': self.settings()['display'],
                'waiters': len(self.waiters()), 'open_apps': sorted(self.open_tasks() - BACKGROUND_TASKS) if booted else []}


# ----- pure helpers (unit tested) ---------------------------------------------
def check_package(package):
    if len(package) > 240 or not PACKAGE_RE.match(package):
        raise Failure('invalid Android package name: ' + package, 2)
    return package


def parse_layouts(text):
    layouts = [item.strip() for item in (text.split(',') if isinstance(text, str) else text) if item.strip()]
    if not layouts or any(item not in KNOWN_LAYOUTS for item in layouts) or len(set(layouts)) != len(layouts):
        raise Failure('keyboard layouts must be distinct names from: ' + ', '.join(sorted(KNOWN_LAYOUTS)), 2)
    return layouts


def merge_keyboard_state(text, layouts):
    root = ET.fromstring(text) if text.strip() else ET.Element('input-manager-state')
    if root.tag != 'input-manager-state':
        raise Failure('unexpected input-manager-state.xml root: ' + root.tag)
    devices = root.find('input-devices')
    if devices is None:
        devices = ET.SubElement(root, 'input-devices')
    device = next((d for d in devices.findall('input-device') if d.get('descriptor') == WAYDROID_KEYBOARD), None)
    if device is None:
        device = ET.SubElement(devices, 'input-device', {'descriptor': WAYDROID_KEYBOARD})
    for old in device.findall('keyboard-layout'):
        device.remove(old)
    # Android keeps layouts sorted; current is marked with current="true".
    wanted = sorted(LAYOUT_PREFIX + name for name in layouts)
    first = LAYOUT_PREFIX + layouts[0]
    for index, descriptor in enumerate(wanted):
        element = ET.Element('keyboard-layout', {'descriptor': descriptor})
        if descriptor == first:
            element.set('current', 'true')
        device.insert(index, element)
    return "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n" + ET.tostring(root, encoding='unicode') + '\n'


def netd_network_id(rules):
    # netd's per-network rules carry fwmark <netId>/0x1ffff (or 0xffff).
    for match in re.finditer(r'fwmark (0x[0-9a-f]+)/0x1?ffff\b.*lookup eth0', rules):
        net_id = int(match.group(1), 16) & 0xffff
        if net_id >= 100:
            return net_id
    return None


def network_of(address, prefix):
    value = struct.unpack('!I', bytes(int(part) for part in address.split('.')))[0]
    mask = (0xffffffff << (32 - prefix)) & 0xffffffff if prefix else 0
    return '%s/%d' % ('.'.join(str(b) for b in struct.pack('!I', value & mask)), prefix)


def parse_app_list(text):
    apps, current = [], None
    for line in text.splitlines():
        if line.startswith('Name: '):
            current = {'name': line[6:].strip(), 'package': ''}
            apps.append(current)
        elif line.startswith('packageName: ') and current is not None:
            current['package'] = line[13:].strip()
    return [app for app in apps if PACKAGE_RE.match(app['package'])]


TASK_RE = re.compile(r'\* Task\{[^}]*?\bA=(?:\d+:)?([A-Za-z0-9_.]+)')
REAL_ACTIVITY_RE = re.compile(r'realActivity=\{?([A-Za-z0-9_.]+)/')


def task_packages(text):
    """Packages with a task in `dumpsys activity activities` output."""
    packages = set(TASK_RE.findall(text))
    packages.update(REAL_ACTIVITY_RE.findall(text))
    return packages


def apk_package(data):
    """Read the package attribute of the binary AndroidManifest.xml in an APK."""
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            manifest = archive.read('AndroidManifest.xml')
    except (zipfile.BadZipFile, KeyError):
        raise Failure('not an APK (no AndroidManifest.xml)', 2)
    return check_package(axml_manifest_package(manifest))


def axml_manifest_package(blob):
    def bad(reason):
        return Failure('unreadable AndroidManifest.xml: ' + reason, 2)

    if len(blob) < 8 or struct.unpack_from('<HH', blob, 0) != (0x0003, 8):
        raise bad('not binary XML')
    strings, offset = None, 8
    while offset + 8 <= len(blob):
        kind, header, size = struct.unpack_from('<HHI', blob, offset)
        if size < 8 or offset + size > len(blob):
            raise bad('bad chunk size')
        if kind == 0x0001:
            strings = read_string_pool(blob, offset, header)
        elif kind == 0x0102:
            if strings is None:
                raise bad('element before string pool')
            name = struct.unpack_from('<I', blob, offset + 20)[0]
            attr_start, attr_size, attr_count = struct.unpack_from('<HHH', blob, offset + 24)
            if strings[name] != 'manifest':
                raise bad('first element is not <manifest>')
            for index in range(attr_count):
                base = offset + 16 + attr_start + index * attr_size
                ns, attr_name, raw = struct.unpack_from('<III', blob, base)
                if strings[attr_name] == 'package' and raw != 0xffffffff:
                    return strings[raw]
            raise bad('no package attribute')
        offset += size
    raise bad('no <manifest> element')


def read_string_pool(blob, offset, header):
    count, _styles, flags, start, _ = struct.unpack_from('<IIIII', blob, offset + 8)
    utf8 = bool(flags & 0x100)
    offsets = struct.unpack_from('<%dI' % count, blob, offset + header)
    result = []
    for item in offsets:
        position = offset + start + item
        if utf8:
            position += 2 if blob[position] & 0x80 else 1  # UTF-16 length
            length = blob[position]
            if length & 0x80:
                length = ((length & 0x7f) << 8) | blob[position + 1]
                position += 2
            else:
                position += 1
            result.append(blob[position:position + length].decode('utf-8', 'replace'))
        else:
            length = struct.unpack_from('<H', blob, position)[0]
            position += 2
            if length & 0x8000:
                length = ((length & 0x7fff) << 16) | struct.unpack_from('<H', blob, position)[0]
                position += 2
            result.append(blob[position:position + 2 * length].decode('utf-16-le', 'replace'))
    return result


# ----- command line -----------------------------------------------------------
def build_parser():
    parser = argparse.ArgumentParser(prog='androdos-session', description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    setup = sub.add_parser('setup', help='first-time init, first boot and keyboard layouts')
    setup.add_argument('--display', choices=['direct', 'nested'], default='direct')
    setup.add_argument('--keyboard', default='english_us,hebrew', help='Android layouts, first is current')
    setup.add_argument('--timeout', type=int, default=600)
    configure = sub.add_parser('configure', help='display mode, window size and keyboard layouts')
    configure.add_argument('--display', choices=['direct', 'nested'])
    configure.add_argument('--width', type=int)
    configure.add_argument('--height', type=int)
    configure.add_argument('--keyboard')
    start = sub.add_parser('start', help='start Android and wait for boot')
    start.add_argument('--timeout', type=int, default=180)
    sub.add_parser('stop', help='stop Android')
    idle = sub.add_parser('stop-if-idle', help='stop Android if no app is open')
    idle.add_argument('--grace', type=int, default=20)
    sub.add_parser('status')
    sub.add_parser('doctor')
    sub.add_parser('net-check', help='ping from inside Android')
    sub.add_parser('post-boot', help='re-apply network and dialog fixes')
    sub.add_parser('list', help='installed apps')
    keyboard = sub.add_parser('keyboard', help='set keyboard layouts (Android must be stopped)')
    keyboard.add_argument('layouts')
    install = sub.add_parser('install', help='install an APK')
    group = install.add_mutually_exclusive_group(required=True)
    group.add_argument('--apk')
    group.add_argument('--windows-path')
    launch = sub.add_parser('launch', help='open an app window')
    launch.add_argument('package')
    launch.add_argument('--wait', action='store_true', help='block until the app closes, then stop Android if idle')
    remove = sub.add_parser('remove', help='uninstall an app')
    remove.add_argument('package')
    icon = sub.add_parser('icon', help='app icon as base64 PNG')
    icon.add_argument('package')
    images = sub.add_parser('import-images', help='unpack the Android image tar (C3 bundle)')
    images_group = images.add_mutually_exclusive_group(required=True)
    images_group.add_argument('--tar')
    images_group.add_argument('--windows-path')
    share = sub.add_parser('share', help='share a Windows folder as Internal storage/Windows')
    share_group = share.add_mutually_exclusive_group(required=True)
    share_group.add_argument('--windows-path')
    share_group.add_argument('--clear', action='store_true')
    return parser


def to_linux_path(host, windows_path):
    return host.run(['wslpath', '-u', windows_path]).stdout.strip()


def dispatch(session, args):
    command = args.command
    if command == 'setup':
        return session.setup(args.display, parse_layouts(args.keyboard), args.timeout)
    if command == 'configure':
        return session.configure(args.display, args.width, args.height, args.keyboard)
    if command == 'start':
        return session.start(args.timeout)
    if command == 'stop':
        return session.stop()
    if command == 'stop-if-idle':
        return {'stopped': session.stop_if_idle(args.grace)}
    if command == 'status':
        return session.status()
    if command == 'doctor':
        return session.doctor()
    if command == 'net-check':
        return session.net_check()
    if command == 'post-boot':
        return session.post_boot()
    if command == 'list':
        session.start()
        return {'apps': session.apps()}
    if command == 'keyboard':
        layouts = parse_layouts(args.layouts)
        settings = session.settings()
        settings['keyboard'] = layouts
        session.save_settings(settings)
        return session.seed_keyboard(layouts)
    if command == 'install':
        path = args.apk or to_linux_path(session.host, args.windows_path)
        return session.install(path)
    if command == 'launch':
        return session.launch(args.package, args.wait)
    if command == 'remove':
        return session.remove(args.package)
    if command == 'import-images':
        return session.import_images(args.tar or to_linux_path(session.host, args.windows_path))
    if command == 'icon':
        return {'package': args.package, 'icon_png_base64': session.icon(args.package)}
    if command == 'share':
        settings = session.settings()
        settings['share'] = '' if args.clear else to_linux_path(session.host, args.windows_path)
        session.save_settings(settings)
        return {'share': settings['share'], 'applies': 'next start'}
    raise Failure('unknown command', 2)


def main(argv=None, host=None):
    args = build_parser().parse_args(argv)
    session = Session(host or Host())
    try:
        result = dispatch(session, args)
        print(json.dumps(dict(ok=True, command=args.command, result=result), ensure_ascii=True, sort_keys=True))
        return 0
    except Failure as error:
        print(json.dumps(dict(ok=False, command=args.command, error=str(error), **error.extra),
                         ensure_ascii=True, sort_keys=True))
        log(str(error))
        return error.code
    except subprocess.TimeoutExpired as error:
        print(json.dumps(dict(ok=False, command=args.command, error='timeout: %s' % error), ensure_ascii=True))
        return 4


if __name__ == '__main__':
    sys.exit(main())
