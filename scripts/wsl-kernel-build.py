#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build Microsoft's pinned WSL2 kernel with the AndroDos Android options (C1).

The source is fetched at the locked tag and its commit is verified. The base
Microsoft config is merged with wsl/kernel/androdos-android.config and every
requested option must survive Kconfig resolution; a silently dropped option
fails the build. A custom WSL kernel does not get Microsoft's module image, and
no modules are built, so every =m option is turned into =y (mod2yesconfig) and
the build fails if any =m remains or if an option Docker Desktop needs from the
shared kernel (wsl/kernel/docker-required.txt) is not built in. This produces build evidence only: a kernel that boots inside
WSL2 and starts an Android container still needs actual Windows WSL2 testing.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys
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
        raise SystemExit('wsl-kernel-build: ' + message)


def run(command, cwd=None, log=None):
    print('+', ' '.join(map(str, command)), flush=True)
    result = subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT if log else None, text=True)
    require(result.returncode == 0, 'command failed: ' + ' '.join(map(str, command)))


def fragment_options(path):
    options = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or (line.startswith('#') and ' is not set' not in line):
            continue
        match = re.fullmatch(r'(CONFIG_\w+)=(.*)', line)
        unset = re.fullmatch(r'# (CONFIG_\w+) is not set', line)
        require(match or unset, 'unparsed fragment line: ' + line)
        if match:
            options[match.group(1)] = match.group(2)
        else:
            options[unset.group(1)] = None
    return options


def resolved_options(config):
    values = {}
    for line in config.read_text().splitlines():
        match = re.fullmatch(r'(CONFIG_\w+)=(.*)', line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


def required_names(path):
    names = []
    for line in path.read_text().splitlines():
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        require(re.fullmatch(r'[A-Z0-9_]+', line), 'bad option name in ' + path.name + ': ' + line)
        names.append('CONFIG_' + line)
    return names


def module_options(values):
    """Options left as modules: they would never load under a custom WSL kernel."""
    return sorted(name for name, value in values.items() if value == 'm')


def missing_builtin(values, names):
    """Required options that are absent or not built in."""
    return {name: values.get(name) for name in names if values.get(name) != 'y'}


def check_config(config, fragment, docker_list):
    resolved = resolved_options(config)
    wanted = fragment_options(fragment)
    missing = {name: value for name, value in wanted.items() if resolved.get(name) != value}
    require(not missing, 'Kconfig dropped or changed requested options: ' + json.dumps(missing))
    modules = module_options(resolved)
    require(not modules, f'{len(modules)} options are still modules (=m): ' + ', '.join(modules[:40]))
    docker = missing_builtin(resolved, required_names(docker_list))
    require(not docker, 'options Docker needs are not built in: ' + json.dumps(docker))
    return wanted, resolved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', help='work directory for the kernel checkout')
    parser.add_argument('--output', help='new output directory')
    parser.add_argument('--check', metavar='CONFIG', help='only check an existing resolved .config and exit')
    parser.add_argument('--config-only', action='store_true', help='stop after resolving and checking .config')
    parser.add_argument('--jobs', type=int, default=os.cpu_count() or 2)
    args = parser.parse_args()
    lock_path = REPO / 'wsl/kernel/kernel.lock.json'
    lock = json.loads(lock_path.read_text())
    fragment = REPO / lock['fragment']
    docker_list = REPO / lock['docker_required']
    if args.check:
        _, resolved = check_config(Path(args.check), fragment, docker_list)
        print(json.dumps({'config': args.check, 'options': len(resolved), 'modules': 0, 'docker_required': 'built in'}))
        return
    require(args.source and args.output, '--source and --output are required')
    source = Path(args.source).resolve()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    if not (source / '.git').exists():
        source.mkdir(parents=True, exist_ok=True)
        run(['git', 'init', '-q', str(source)])
        run(['git', '-C', str(source), 'fetch', '--depth', '1', lock['repository'], 'refs/tags/' + lock['tag']])
        run(['git', '-C', str(source), 'checkout', '-q', 'FETCH_HEAD'])
    commit = subprocess.run(['git', '-C', str(source), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
    require(commit == lock['commit'], f'kernel commit {commit} does not match the lock')
    status = subprocess.run(['git', '-C', str(source), 'status', '--porcelain', '--untracked-files=no'], capture_output=True, text=True, check=True).stdout
    require(status == '', 'kernel checkout has local modifications')
    base = source / lock['base_config']
    require(base.is_file(), 'missing Microsoft base config')
    shutil.copyfile(base, source / '.config')
    with open(output / 'config.log', 'w') as log:
        run([str(source / 'scripts/kconfig/merge_config.sh'), '-m', '.config', str(fragment)], cwd=source, log=log)
        run(['make', 'olddefconfig'], cwd=source, log=log)
        run(['make', 'mod2yesconfig'], cwd=source, log=log)
    wanted, resolved = check_config(source / '.config', fragment, docker_list)
    shutil.copyfile(source / '.config', output / 'config')
    report = {
        'kind': 'AndroDos WSL2 Android kernel build',
        'tag': lock['tag'], 'commit': commit,
        'lock_sha256': sha(lock_path), 'fragment_sha256': sha(fragment),
        'base_config_sha256': sha(base), 'config_sha256': sha(output / 'config'),
        'docker_required_sha256': sha(docker_list), 'modules': 0,
        'docker_required_builtin': len(required_names(docker_list)),
        'requested_options': wanted,
        'built': False, 'booted_in_wsl2': False, 'android_container_started': False,
    }
    if not args.config_only:
        with open(output / 'build.log', 'w') as log:
            run(['make', f'-j{args.jobs}', 'bzImage'], cwd=source, log=log)
        image = source / 'arch/x86/boot/bzImage'
        require(image.is_file(), 'bzImage was not produced')
        shutil.copyfile(image, output / 'bzImage')
        version = subprocess.run(['make', '-s', 'kernelrelease'], cwd=source, capture_output=True, text=True, check=True).stdout.strip()
        report.update({'built': True, 'kernel_release': version, 'bzImage_bytes': (output / 'bzImage').stat().st_size,
                       'bzImage_sha256': sha(output / 'bzImage')})
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ('tag', 'commit', 'config_sha256', 'built')}))


if __name__ == '__main__':
    main()
