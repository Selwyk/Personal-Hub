"""Local manual Dockge setup. Reuses instance guards, migrations and encrypted recovery."""
import argparse
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlparse

try:
    from . import instances
except ImportError:
    import instances

VERSION = '1.2.0-dockge1'
IMAGES = {key: f'personal-hub-{key}:{VERSION}' for key in ('api', 'web', 'tools')}
POSTGRES_LOCAL = 'personal-hub-postgres:18.6-dockge1'
ALLOWED_ENV = {'APP_PUBLIC_URL', 'APP_TIMEZONE', 'HUB_HTTP_BIND', 'HUB_HTTP_PORT',
               'HUB_PROXY_NETWORK', 'HUB_API_IMAGE', 'HUB_WEB_IMAGE', 'COMPOSE_PROJECT_NAME'}


class SetupError(ValueError):
    """Messages are safe to display; never interpolate credentials."""


def template():
    spec = dict(format=1, instance_id='00000000-0000-0000-0000-000000000000',
                domain='personal', root='.', project='personal-hub-personal',
                origin='https://personal.example.invalid', port=15473,
                layout='dockge', bind_address='127.0.0.1', synthetic=False,
                images={'api': IMAGES['api'], 'web': IMAGES['web']})
    return instances.compose_for(spec, Path('.'))


def print_summary(spec):
    print('Stack: ' + spec['project'] + '; instance: ' + spec['instance_id'])
    print('Origin: ' + spec['origin'] + '; Tasks: enabled; MFA: required')
    if spec.get('proxy_network'):
        print('Proxy upstream: personal-hub-' + spec['instance_id'].replace('-', '')
              + ':8080 on network ' + spec['proxy_network'] + '; host ports: none')
    else:
        print('Host bind: ' + spec.get('bind_address', '127.0.0.1') + ':' + str(spec['port']))


def read_options(root):
    path = root / '.env'
    if path.is_symlink() or not path.is_file():
        raise SetupError('Copy .env.example to .env and set APP_PUBLIC_URL first.')
    result = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, separator, value = line.partition('=')
        if not separator or key not in ALLOWED_ENV or key in result:
            raise SetupError('Unknown, duplicate or malformed .env setting.')
        if value.startswith(('"', "'")):
            if len(value) < 2 or value[-1] != value[0]:
                raise SetupError('Unclosed quote in .env.')
            value = value[1:-1]
        if any(char in value for char in ('\n', '\r', '$')):
            raise SetupError('Use literal .env values without shell interpolation.')
        result[key] = value
    origin = result.get('APP_PUBLIC_URL', '').rstrip('/')
    try:
        port = int(result.get('HUB_HTTP_PORT', '15473'))
        address = result.get('HUB_HTTP_BIND', '127.0.0.1')
        # IPv4 avoids ambiguous host:port notation; proxy mode needs no host bind.
        if ipaddress.ip_address(address).version != 4 or not 1024 <= port <= 65535:
            raise ValueError()
    except ValueError:
        raise SetupError('Use an IPv4 bind address and port 1024..65535.') from None
    if not origin:
        raise SetupError('APP_PUBLIC_URL is required.')
    return dict(origin=origin, port=port, bind_address=address,
                proxy_network=result.get('HUB_PROXY_NETWORK') or None,
                timezone_name=result.get('APP_TIMEZONE', 'Europe/Madrid'),
                api=result.get('HUB_API_IMAGE', IMAGES['api']),
                web=result.get('HUB_WEB_IMAGE', IMAGES['web']))


def docker(*arguments):
    return subprocess.run(['docker', *arguments], check=True, capture_output=True)


def resolve_image(reference, component=None):
    row = json.loads(docker('image', 'inspect', reference).stdout)[0]
    if row['Os'] != 'linux':
        raise SetupError('Linux images are required.')
    architecture = docker('info', '--format', '{{.Architecture}}').stdout.decode().strip()
    architecture = {'x86_64': 'amd64', 'aarch64': 'arm64'}.get(architecture, architecture)
    if row['Architecture'] != architecture:
        raise SetupError('Image architecture differs from host. Rebuild locally; no automatic emulation.')
    if component:
        labels = row['Config'].get('Labels') or {}
        if (labels.get('io.personal-hub.product') != 'personal'
                or labels.get('io.personal-hub.component') != component):
            raise SetupError('Use the Personal Hub images built with this package.')
    return row['Id']


def assert_new_project(project):
    rows = docker('ps', '-aq', '--filter', 'label=com.docker.compose.project=' + project).stdout
    volumes = docker('volume', 'ls', '--format', '{{.Name}}').stdout.decode().splitlines()
    networks = docker('network', 'ls', '--format', '{{.Name}}').stdout.decode().splitlines()
    if rows.strip() or project + '_database' in volumes or any(
            project + '_' + name in networks for name in ('data', 'edge')):
        raise SetupError('Stack resources already exist. Use a new empty stack directory/name.')


def write_text(path, content, mode=0o600):
    if path.is_symlink():
        raise SetupError('Refuse configuration symlink.')
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     prefix='.hub-', delete=False) as output:
        temporary = Path(output.name)
        output.write(content)
    temporary.chmod(mode)
    temporary.replace(path)


def write_json(path, value):
    write_text(path, json.dumps(value, indent=2) + '\n')


def initialize(root, *, synthetic=False):
    if root.is_symlink() or root.resolve() == Path('/'):
        raise SetupError('Use a new ordinary stack directory.')
    root = root.resolve()
    if any((root / name).exists() or (root / name).is_symlink()
           for name in ('instance.json', 'private', 'backups', 'nginx.conf', 'auxiliary')):
        raise SetupError('Profile already exists. Never regenerate identity or secrets; use check/upgrade.')
    if not root.name or root.name.startswith(('.', '_', '-')):
        raise SetupError('Use a lowercase Dockge stack directory name.')
    options = read_options(root)
    if not synthetic and (urlparse(options['origin']).hostname or '').endswith('.invalid'):
        raise SetupError('Replace the example APP_PUBLIC_URL with your actual HTTPS origin.')
    images = {key: resolve_image(options[key], key) for key in ('api', 'web')}
    images['postgres'] = resolve_image(POSTGRES_LOCAL)
    assert_new_project(root.name)
    if options['proxy_network']:
        docker('network', 'inspect', options['proxy_network'])
    # Existing profile generator remains the source of roles, identity and keys.
    with tempfile.TemporaryDirectory(prefix='.hub-init-', dir=root) as temporary:
        staging = Path(temporary) / root.name
        if not staging.resolve().is_relative_to(root):
            raise SetupError('Unsafe staging directory.')
        spec = instances.generate(staging, 'personal', options['origin'], options['port'],
            synthetic=synthetic, api_image=images['api'], web_image=images['web'],
            proxy_network=options['proxy_network'], layout='dockge',
            bind_address=options['bind_address'], timezone_name=options['timezone_name'])
        spec.update(root=str(root), project=root.name, images=images)
        root.chmod(0o700)
        for name in ('private', 'backups', 'auxiliary', 'nginx.conf'):
            shutil.move(str(staging / name), str(root / name))
        (root / 'nginx.conf').chmod(0o644)
        # A stopped/interrupted partial setup is deliberately not silently retried.
        write_json(root / 'compose.yaml', instances.compose_for(spec, root))
        spec['rendered'] = instances.rendered_digests(root)
        write_json(root / 'instance.json', spec)
    env_path = root / '.env'
    lines = [line for line in env_path.read_text().splitlines()
             if not line.startswith('COMPOSE_PROJECT_NAME=')]
    env_path.write_text('\n'.join(lines) + '\nCOMPOSE_PROJECT_NAME=' + root.name + '\n')
    env_path.chmod(0o600)
    instances.preflight(root)
    print_summary(spec)
    print('Prepared. In Dockge scan the stack directory and click Deploy. No services started.')


def open_profile(root, *, upgrading=False):
    """Validate an existing profile before any change, naming a file that differs."""
    try:
        return instances.InstanceOperations(root, upgrading=upgrading)
    except instances.ProfileMismatch as error:
        if error.recorded:
            reason = ' was modified after this tool wrote it. Restore the original file and retry.'
        elif upgrading:
            reason = (' differs from this template and the profile has no record of the original'
                      ' (edited, or written by an older tool). Restore the original file and retry.')
        else:
            reason = (' differs from this template. If you just copied a newer tool, run sh hub upgrade;'
                      ' otherwise restore the original file.')
        raise SetupError('Rejected: ' + error.name + reason
                         + ' Nothing was changed and services were not touched.') from None


def upgrade(root):
    # The existing files may come from an earlier template than this tool's.
    ops = open_profile(root, upgrading=True)
    if ops.spec.get('layout') != 'dockge' or ops.spec['domain'] != 'personal':
        raise SetupError('Only this personal Dockge profile can be upgraded.')
    options = read_options(root)
    if (options['origin'] != ops.spec['origin']
            or options['timezone_name'] != ops.spec.get('timezone', 'Europe/Madrid')):
        raise SetupError('Changing origin/RP or timezone requires a separate reviewed migration.')
    images = {key: resolve_image(options[key], key) for key in ('api', 'web')}
    spec = {**ops.spec, 'images': {**ops.spec['images'], **images},
            'port': options['port'], 'bind_address': options['bind_address']}
    spec.pop('proxy_network', None)
    if options['proxy_network']:
        docker('network', 'inspect', options['proxy_network'])
        spec['proxy_network'] = options['proxy_network']
    instances.validate_spec(spec, root)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    ops.encrypted_backup('before-update-' + stamp + '.enc')
    saved = root / 'private' / ('update-' + stamp)
    saved.mkdir(mode=0o700)
    for name in ('instance.json', 'compose.yaml', 'nginx.conf'):
        shutil.copyfile(root / name, saved / name)
        (saved / name).chmod(0o600)
    ops.call('stop', 'web', 'api')
    try:
        write_json(root / 'compose.yaml', instances.compose_for(spec, root))
        write_text(root / 'nginx.conf', instances.nginx_for(spec), 0o644)
        spec['rendered'] = instances.rendered_digests(root)
        write_json(root / 'instance.json', spec)
        updated = instances.InstanceOperations(root)
        # Nginx resolves its API upstream on start: recreate web even when only
        # the API image changed, so it never retains a former container address.
        updated.call('up', '-d', '--wait', '--force-recreate', 'web')
        updated.runtime_resources()
        updated.verify()
    except Exception:
        # Do not roll schema/configuration back automatically after a migration.
        ops.call('stop', 'web', 'api')
        raise
    print('Update verified. Identity, database, keys and volume preserved; pre-update backup retained.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    sub = parser.add_subparsers(dest='action', required=True)
    init = sub.add_parser('init')
    init.add_argument('--synthetic', action='store_true', help=argparse.SUPPRESS)
    for action in ('check', 'verify', 'create-user', 'upgrade'):
        sub.add_parser(action)
    backup = sub.add_parser('backup')
    backup.add_argument('--file', required=True)
    restore = sub.add_parser('restore')
    restore.add_argument('--file', required=True)
    restore.add_argument('--confirm-instance', required=True)
    args = parser.parse_args()
    try:
        if args.root.is_symlink():
            raise SetupError('Use an ordinary stack directory, not a symlink.')
        root = args.root.resolve()
        if args.action == 'init':
            initialize(root, synthetic=args.synthetic)
        elif args.action == 'upgrade':
            upgrade(root)
        else:
            ops = open_profile(root)
            if ops.spec.get('layout') != 'dockge' or ops.spec['domain'] != 'personal':
                raise SetupError('This tool only operates its own personal Dockge profile.')
            if args.action == 'check':
                print_summary(ops.spec)
            elif args.action == 'verify':
                ops.runtime_resources()
                ops.verify()
            elif args.action == 'create-user':
                ops.verify()
                flags = [] if sys.stdin.isatty() else ['-T']
                ops.call('run', '--rm', '--no-deps', *flags, 'api', 'python', '-m', 'app.cli',
                         'create-user', stderr=None)
            elif args.action == 'backup':
                ops.encrypted_backup(args.file)
            else:
                ops.encrypted_restore(args.file, args.confirm_instance, 'personal')
        print('Dockge ' + args.action + ': PASS')
        return 0
    except SetupError as error:
        print(str(error))
    except Exception:
        print('Operation failed. Preserve private configuration and backup. If restore/update began, keep api/web stopped; investigate before Deploy.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
