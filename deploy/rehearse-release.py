"""Rehearse the release compose.yaml with new synthetic Docker resources, removed at the end.

    python deploy/rehearse-release.py

Needs the image ghcr.io/selwyk/personal-hub:<tag in compose.yaml> locally (pulled or built
with `docker build -t ... .`). Set DOCKER_CONTEXT if needed. Touches nothing else.
"""
import base64
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import urllib.request
from uuid import uuid4

project = 'phr-' + uuid4().hex[:8]
port = '15585'
root = Path(tempfile.mkdtemp(prefix=project + '-'))
shutil.copy(Path(__file__).resolve().parent / 'release' / 'compose.yaml', root / 'compose.yaml')
(root / '.env').write_text('\n'.join([
    'APP_PUBLIC_URL=https://localhost:' + port, 'HUB_HTTP_PORT=' + port,
    'POSTGRES_PASSWORD=' + secrets.token_hex(32),
    'TOTP_ENCRYPTION_KEY=' + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()]) + '\n')


def run(args, data=None, expected=0):
    r = subprocess.run(args, input=data, capture_output=True, cwd=root)
    if r.returncode != expected:
        print((r.stdout + r.stderr).decode(errors='replace')[-2500:])
        raise SystemExit(f'unexpected exit {r.returncode} for ' + ' '.join(args[:8]))
    return r.stdout


def compose(*args, **kw):
    return run(['docker', 'compose', '-p', project, *args], **kw)


# Docker Desktop may have no free default address pool: give the network an explicit subnet.
ids = run(['docker', 'network', 'ls', '-q']).decode().split()
used = [ipaddress.ip_network(c['Subnet']) for n in json.loads(run(['docker', 'network', 'inspect', *ids]))
        for c in (n.get('IPAM', {}).get('Config') or []) if c.get('Subnet')]
subnet = next(b for b in (ipaddress.ip_network(f'10.254.{i}.0/28') for i in range(250))
              if not any(n.version == 4 and n.overlaps(b) for n in used))
run(['docker', 'network', 'create', '--subnet', str(subnet), '--label', 'com.docker.compose.project=' + project,
     '--label', 'com.docker.compose.network=default', project + '_default'])
result = 'failed'
try:
    compose('up', '-d', '--wait')
    print('1 deploy healthy')
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/') as page:
        assert b'<html' in page.read().lower()
        assert page.headers['Content-Security-Policy'].startswith("default-src 'self'")
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/v1/health') as page:
        assert json.loads(page.read()) == {'status': 'ok'}
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/tareas/algo') as page:
        assert b'<html' in page.read().lower()
    print('2 frontend, SPA fallback, headers and API served from one container')
    pw = 'Synthetic release owner password 2026!'
    out = compose('exec', '-T', 'app', 'python', '-m', 'app.cli', 'create-user',
                  data=f'synthetic-owner\n{pw}\n{pw}\n'.encode()).decode()
    assert 'Usuario creado' in out, out
    print('3 create-user ok')
    compose('up', '-d', '--wait', '--force-recreate')
    print('4 redeploy keeps data:', compose('exec', '-T', 'db', 'psql', '-U', 'personalhub', '-tAc',
                                            'select count(*) from users').decode().strip(), 'user')
    dump = root / 'backup.dump'
    dump.write_bytes(compose('exec', '-T', 'db', 'pg_dump', '-U', 'personalhub', '-Fc', 'personalhub'))
    compose('stop', 'app')
    compose('exec', '-T', 'db', 'pg_restore', '-U', 'personalhub', '-d', 'personalhub', '--clean',
            '--if-exists', '--single-transaction', data=dump.read_bytes())
    compose('run', '--rm', '--no-deps', 'app', 'python', '-m', 'app.cli', 'security', 'invalidate-after-restore')
    compose('up', '-d', '--wait')
    print('5 backup, restore and credential invalidation ok')
    print(compose('ps', '--format', '{{.Service}} {{.Status}}').decode().strip())
    result = 'passed'
finally:
    subprocess.run(['docker', 'compose', '-p', project, 'down', '-v'], cwd=root, capture_output=True)
    subprocess.run(['docker', 'network', 'rm', project + '_default'], capture_output=True)
    shutil.rmtree(root, ignore_errors=True)
print('RESULT', result, project)
