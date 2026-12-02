"""Rehearse the compose-only install with new synthetic Docker resources, removed at the end.

    python deploy/rehearse-standalone.py [compose.yaml|compose.proxy.yaml]

Needs local images ghcr.io/selwyk/personal-hub-{api,web,tools}:<RELEASE> (pull or build and tag
them) and starts nothing outside its own throwaway project. Set DOCKER_CONTEXT if needed.
"""
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

kind = sys.argv[1] if len(sys.argv) > 1 else 'compose.yaml'
token = uuid4().hex[:8]
project = 'phs-' + token
port = '15583'
root = Path(tempfile.mkdtemp(prefix=project + '-'))
source = Path(__file__).resolve().parent / 'standalone' / kind
env = {**os.environ, 'APP_PUBLIC_URL': 'https://localhost:' + port,
       'HUB_HTTP_PORT': port}
if kind == 'compose.proxy.yaml':
    env['HUB_PROXY_NETWORK'] = project + '_proxy'


def run(args, data=None, expected=0, extra=None):
    r = subprocess.run(args, input=data, capture_output=True, env={**env, **(extra or {})}, cwd=root)
    if r.returncode != expected:
        print((r.stdout + r.stderr).decode(errors='replace')[-2500:])
        raise SystemExit(f'unexpected exit {r.returncode} for ' + ' '.join(args[:8]))
    return (r.stdout + r.stderr).decode(errors='replace')


def compose(*args, **kw):
    return run(['docker', 'compose', '-f', 'compose.yaml', '-p', project, *args], **kw)


def docker(*args, **kw):
    return run(['docker', *args], **kw)


shutil.copy(source, root / 'compose.yaml')
ids = docker('network', 'ls', '-q').split()
used = [ipaddress.ip_network(c['Subnet']) for n in json.loads(docker('network', 'inspect', *ids))
        for c in (n.get('IPAM', {}).get('Config') or []) if c.get('Subnet')]
block = next(b for b in (ipaddress.ip_network(f'10.253.{i}.0/24') for i in range(250))
             if not any(n.version == 4 and n.overlaps(b) for n in used))
names = ['edge', 'data'] + (['proxy'] if kind == 'compose.proxy.yaml' else [])
for name, subnet in zip(names, block.subnets(new_prefix=28)):
    labels = [] if name == 'proxy' else ['--label', 'com.docker.compose.project=' + project,
                                          '--label', 'com.docker.compose.network=' + name]
    docker('network', 'create', '--subnet', str(subnet), *labels, *(['--internal'] if name == 'data' else []),
           project + '_' + name)
result = 'failed'
try:
    # Missing origin must fail with a readable message before anything starts.
    out = compose('up', '-d', extra={'APP_PUBLIC_URL': ''}, expected=1)
    assert 'APP_PUBLIC_URL' in out, out
    print('1 missing origin rejected')
    try:
        compose('up', '-d', '--wait', 'web')
    except SystemExit:
        print(compose('logs', 'init'))
        raise
    print('2 first deploy healthy')
    print(compose('logs', 'init').strip().splitlines()[-1])
    print(compose('exec', '-T', 'web', 'wget', '-qO-', 'http://127.0.0.1:8080/api/v1/health').strip())
    pw = 'Synthetic standalone owner password 2026!'
    out = compose('run', '--rm', '--no-deps', '-T', 'api', 'python', '-m', 'app.cli', 'create-user',
                  data=f'synthetic-owner\n{pw}\n{pw}\n'.encode())
    assert 'Usuario creado' in out, out
    print('3 create-user ok')
    before = compose('exec', '-T', 'db', 'sh', '-c', 'ls -l /config').strip()
    print(before)
    compose('up', '-d', '--wait', 'web')
    again = compose('logs', 'init')
    assert 'validated' in again, again
    print('4 second deploy validated existing instance')
    out = compose('up', '-d', extra={'APP_PUBLIC_URL': 'https://other.example.org'}, expected=1)
    assert 'differ from the first start' in compose('logs', 'init') or 'differ' in out, out
    print('5 origin change rejected')
    compose('up', '-d', '--wait', 'web')
    compose('--profile', 'tools', 'run', '--rm', 'backup')
    files = [p.name for p in (root / 'backups').iterdir()]
    assert len(files) == 1 and files[0].endswith('.dump.enc'), files
    print('6 backup', files[0])
    compose('stop', 'web', 'api')
    compose('--profile', 'tools', 'run', '--rm', 'restore', files[0])
    compose('run', '--rm', '--no-deps', 'migrate')
    compose('run', '--rm', '--no-deps', 'api', 'python', '-m', 'app.cli', 'security', 'invalidate-after-restore')
    compose('up', '-d', '--wait', 'web')
    print('7 restore + invalidate + up healthy')
    print(compose('ps', '--format', '{{.Service}} {{.Status}}').strip())
    result = 'passed'
finally:
    try:
        compose('down', '-v')
    except SystemExit:
        pass
    for name in names:
        subprocess.run(['docker', 'network', 'rm', project + '_' + name], env=env, capture_output=True)
    shutil.rmtree(root, ignore_errors=True)
print('RESULT', result, project)
