"""Install Personal Hub from a single Compose file (no host-side preparation).

The released compose.yaml runs an `init` service from the tools image. On first
start it generates the instance identity, database roles, keys and ingress file
into Docker volumes; later starts only validate them. Nothing here touches the
Docker socket or any host path.

    python deploy/standalone.py render --out deploy/standalone   # regenerate the release files
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import urlparse
from uuid import uuid4
from zoneinfo import ZoneInfo

try:
    from . import instances
except ImportError:
    import instances

RELEASE = 'v1.2.0-dockge4'
REGISTRY = 'ghcr.io/selwyk'
API_UID = 10001
CONFIG = Path(os.environ.get('HUB_CONFIG_DIR', '/config'))
NGINX = Path(os.environ.get('HUB_NGINX_DIR', '/nginx'))
DATABASE = Path(os.environ.get('HUB_DATABASE_DIR', '/database'))
# (name in the volume, content key, owner uid). Everything is read-only for others.
CONFIG_FILES = (('db.env', 'private/db.env', 0), ('init.sql', 'private/init.sql', 0),
                ('backup.key', 'private/backup.key', 0), ('api.env', 'private/api.env', API_UID),
                ('migrate.env', 'private/migrate.env', API_UID))
# The wrappers source these files with sh, so every value must be shell-inert.
SAFE_VALUE = re.compile(r'[A-Za-z0-9_.:/@+=,-]*')


class SetupError(ValueError):
    """Messages are safe to display; never interpolate credentials."""


def read_settings(environ=os.environ):
    origin = environ.get('APP_PUBLIC_URL', '').strip().rstrip('/')
    timezone_name = environ.get('APP_TIMEZONE', '').strip() or 'Europe/Madrid'
    parsed = urlparse(origin)
    if (parsed.scheme != 'https' or not parsed.hostname
            or not re.fullmatch(r'https://[A-Za-z0-9.-]+(:[0-9]{1,5})?', origin)):
        raise SetupError('APP_PUBLIC_URL must be the exact public HTTPS origin, e.g. https://hub.example.org (no path).')
    if parsed.hostname.endswith('.invalid'):
        raise SetupError('Replace the example APP_PUBLIC_URL with your actual HTTPS origin.')
    try:
        ZoneInfo(timezone_name)
    except Exception:
        raise SetupError('APP_TIMEZONE is not a valid IANA time zone.') from None
    return origin, timezone_name


def has_content(path):
    return path.is_dir() and any(entry.name != 'lost+found' for entry in path.iterdir())


def write_file(path, content, mode, uid):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as output:
        output.write(content)
    # Mode first: after the hand-over this process no longer owns the file.
    path.chmod(mode)
    if hasattr(os, 'chown'):
        os.chown(path, uid, uid)


def initialize(origin, timezone_name):
    if has_content(DATABASE):
        raise SetupError('A database volume already exists but its configuration is missing. '
                         'Restore the config and nginx volumes of this stack, or remove all its volumes if it holds no data.')
    spec = dict(format=1, instance_id=str(uuid4()), domain='personal', origin=origin,
                timezone=timezone_name, synthetic=False, layout='standalone')
    contents = instances.profile_contents(spec, urlparse(origin))
    for key in ('private/api.env', 'private/migrate.env', 'private/db.env', 'private/backup.key'):
        for line in contents[key].splitlines():
            if not SAFE_VALUE.fullmatch(line.partition('=')[2] if key.endswith('.env') else line):
                raise SetupError('Generated value is not shell-safe.')
    staging = CONFIG / ('.staging-' + spec['instance_id'])
    staging.mkdir(mode=0o700)
    try:
        for name, key, uid in CONFIG_FILES:
            write_file(staging / name, contents[key], 0o400, uid)
        # Commit marker last; a half-written profile never has it.
        write_file(staging / 'instance.json', json.dumps(spec, indent=2) + '\n', 0o444, 0)
        for entry in sorted(staging.iterdir(), key=lambda item: item.name == 'instance.json'):
            entry.replace(CONFIG / entry.name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    CONFIG.chmod(0o755)
    ensure_nginx(spec)
    return spec


def ensure_nginx(spec):
    """The ingress file only derives from the origin, so it is always brought back in line.
    Docker also copies the image's own default.conf into a new empty volume, which this replaces."""
    expected = instances.nginx_for(spec)
    target = NGINX / 'default.conf'
    if target.is_file() and target.read_text(encoding='utf-8') == expected:
        return
    temporary = NGINX / '.default.conf.new'
    temporary.unlink(missing_ok=True)
    write_file(temporary, expected, 0o444, 0)
    NGINX.chmod(0o755)
    temporary.replace(target)


def validate_existing(origin, timezone_name):
    spec = json.loads((CONFIG / 'instance.json').read_text(encoding='utf-8'))
    if spec.get('layout') != 'standalone' or spec.get('domain') != 'personal':
        raise SetupError('The config volume belongs to a different profile.')
    if origin != spec['origin'] or timezone_name != spec['timezone']:
        raise SetupError('APP_PUBLIC_URL / APP_TIMEZONE differ from the first start (' + spec['origin']
                         + ', ' + spec['timezone'] + '). Changing origin or time zone needs a reviewed migration; '
                         'restore the original values, or remove all volumes of this stack if it holds no data.')
    missing = [name for name, _, _ in CONFIG_FILES if not (CONFIG / name).is_file()]
    if missing:
        raise SetupError('The config volume is incomplete (' + ', '.join(missing)
                         + '). Restore it from your backup of the volumes.')
    ensure_nginx(spec)
    return spec


def init():
    origin, timezone_name = read_settings()
    if (CONFIG / 'instance.json').exists():
        spec = validate_existing(origin, timezone_name)
        print('Existing instance ' + spec['instance_id'] + ' validated.')
    elif has_content(CONFIG):
        raise SetupError('The config volume has files but no instance.json (interrupted or foreign). '
                         'Remove the volumes of this stack if it holds no data.')
    else:
        spec = initialize(origin, timezone_name)
        print('Created instance ' + spec['instance_id'] + ' for ' + origin + '. Back up the config volume.')


def loader(file):
    return 'set -a; . /config/' + file + '; set +a; '


def compose(proxy=False):
    def image(component):
        return f'{REGISTRY}/personal-hub-{component}:${{HUB_VERSION:-{RELEASE}}}'
    health = {'interval': '2s', 'timeout': '3s', 'retries': 30}
    keep = {'restart': 'unless-stopped',
            'logging': {'driver': 'json-file', 'options': {'max-size': '10m', 'max-file': '3'}}}
    config = {'type': 'volume', 'source': 'config', 'target': '/config', 'read_only': True}

    def wrapped(file):
        return ['sh', '-c', loader(file) + 'exec "$$@"', '--']
    api_command = ['uvicorn', 'app.main:app', '--host', '0.0.0.0', '--port', '8000',
                   '--no-proxy-headers', '--no-access-log']
    web = {'image': image('web'), 'volumes': [{'type': 'volume', 'source': 'nginx',
                                                'target': '/etc/nginx/conf.d', 'read_only': True}],
           'depends_on': {'api': {'condition': 'service_healthy'}},
           'security_opt': ['no-new-privileges:true'], 'cap_drop': ['ALL'],
           'healthcheck': {**health, 'test': ['CMD', 'wget', '-q', '-O', '/dev/null', 'http://127.0.0.1:8080/healthz']},
           **keep}
    networks = {'edge': {}, 'data': {'internal': True}}
    if proxy:
        # Only web joins the existing proxy network; no host port is published.
        web['networks'] = {'edge': {}, 'proxy': {'aliases': ['personal-hub']}}
        networks['proxy'] = {'external': True,
                             'name': '${HUB_PROXY_NETWORK:?Set HUB_PROXY_NETWORK to the Docker network of your proxy}'}
    else:
        web['networks'] = ['edge']
        web['ports'] = ['${HUB_HTTP_BIND:-127.0.0.1}:${HUB_HTTP_PORT:-15473}:8080']
    backups = {'type': 'bind', 'source': './backups', 'target': '/backups'}
    pg_env = 'export PGPASSWORD="$$POSTGRES_PASSWORD"; '
    services = {
        'init': {
            'image': image('tools'), 'entrypoint': ['python', '/opt/hub/deploy/standalone.py', 'init'],
            'user': '0:0', 'network_mode': 'none', 'restart': 'no',
            'environment': {'APP_PUBLIC_URL': '${APP_PUBLIC_URL:?Set APP_PUBLIC_URL to your public HTTPS origin}',
                            'APP_TIMEZONE': '${APP_TIMEZONE:-Europe/Madrid}'},
            'volumes': [{'type': 'volume', 'source': 'config', 'target': '/config'},
                        {'type': 'volume', 'source': 'nginx', 'target': '/nginx'},
                        {'type': 'volume', 'source': 'database', 'target': '/database', 'read_only': True}],
            'security_opt': ['no-new-privileges:true'], 'cap_drop': ['ALL'],
            'cap_add': ['CHOWN', 'DAC_READ_SEARCH'],
        },
        'db': {
            'image': instances.POSTGRES, 'networks': ['data'],
            'command': ['postgres', '-c', 'log_statement=none', '-c', 'log_min_error_statement=panic',
                        '-c', 'log_parameter_max_length_on_error=0', '-c', 'log_error_verbosity=terse'],
            'volumes': [{'type': 'volume', 'source': 'database', 'target': '/var/lib/postgresql'}, config],
            'depends_on': {'init': {'condition': 'service_completed_successfully'}},
            'healthcheck': {**health, 'test': ['CMD-SHELL', loader('db.env') + 'pg_isready -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"']},
            # Root at entrypoint: copy the one-time initializer where the image expects it.
            'entrypoint': ['sh', '-c', loader('db.env')
                           + 'cp /config/init.sql /docker-entrypoint-initdb.d/10-instance.sql '
                             '&& chown postgres:postgres /docker-entrypoint-initdb.d/10-instance.sql '
                             '&& chmod 600 /docker-entrypoint-initdb.d/10-instance.sql '
                             '&& exec docker-entrypoint.sh "$$@"', '--'],
            **keep},
        'migrate': {
            'image': image('api'), 'networks': ['data'], 'volumes': [config],
            'entrypoint': wrapped('migrate.env'), 'command': ['alembic', 'upgrade', 'head'],
            'depends_on': {'db': {'condition': 'service_healthy'}}},
        'api': {
            'image': image('api'), 'networks': ['edge', 'data'], 'volumes': [config],
            'entrypoint': wrapped('api.env'), 'command': api_command,
            'depends_on': {'migrate': {'condition': 'service_completed_successfully'}},
            'security_opt': ['no-new-privileges:true'], 'cap_drop': ['ALL'],
            'healthcheck': {**health, 'test': ['CMD', 'python', '-c',
                            "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health')"]},
            **keep},
        'web': web,
        # `docker compose run --rm backup` writes an encrypted dump to ./backups.
        'backup': {
            'image': instances.POSTGRES, 'networks': ['data'], 'volumes': [config, backups],
            'profiles': ['tools'], 'depends_on': {'db': {'condition': 'service_healthy'}},
            'entrypoint': ['sh', '-ec', loader('db.env') + pg_env
                           + 'umask 077; file=/backups/personal-hub-$$(date -u +%Y%m%dT%H%M%SZ).dump.enc; '
                             'pg_dump -h db -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --format=custom '
                             '| openssl enc -aes-256-cbc -pbkdf2 -salt -pass file:/config/backup.key -out "$$file"; '
                             'echo "Backup written: $$file"', '--']},
        # `docker compose run --rm restore personal-hub-XXXX.dump.enc` (see docs/DOCKGE.md first).
        'restore': {
            'image': instances.POSTGRES, 'networks': ['data'],
            'volumes': [config, {**backups, 'read_only': True}],
            'profiles': ['tools'], 'depends_on': {'db': {'condition': 'service_healthy'}},
            'entrypoint': ['sh', '-ec', loader('db.env') + pg_env
                           + 'case "$$1" in */*|"") echo "Give a backup file name from ./backups"; exit 1;; esac; '
                             'openssl enc -d -aes-256-cbc -pbkdf2 -pass file:/config/backup.key -in "/backups/$$1" '
                             '| pg_restore -h db -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --clean --if-exists '
                             '--exit-on-error --single-transaction; echo "Restored $$1"', '--']},
    }
    return {'services': services, 'networks': networks,
            'volumes': {'config': {}, 'nginx': {}, 'database': {}}}


def render(out):
    for name, proxy in (('compose.yaml', False), ('compose.proxy.yaml', True)):
        (out / name).write_text(json.dumps(compose(proxy), indent=2) + '\n', encoding='utf-8', newline='\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('init')
    render_parser = sub.add_parser('render')
    render_parser.add_argument('--out', type=Path, default=Path(__file__).parent / 'standalone')
    args = parser.parse_args()
    try:
        if args.action == 'init':
            init()
        else:
            render(args.out)
    except SetupError as error:
        print(str(error))
        return 1
    except Exception:
        print('Initialization failed. Nothing was started; check the volumes of this stack.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
