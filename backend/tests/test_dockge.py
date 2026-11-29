"""Manual package preparation/upgrade, synthetic profiles and mocked Docker only."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.fixture
def dockge(monkeypatch):
    directory = Path('/deploy')
    if not directory.exists():
        directory = Path(__file__).resolve().parents[2] / 'deploy'
    monkeypatch.syspath_prepend(str(directory))
    sys.modules.pop('dockge', None)
    import dockge
    monkeypatch.setattr(dockge, 'resolve_image', lambda reference, component=None:
                        'sha256:' + ('a' if component == 'api' else 'b' if component == 'web' else 'c') * 64)
    monkeypatch.setattr(dockge, 'assert_new_project', lambda project: None)
    monkeypatch.setattr(dockge, 'docker', lambda *args:
                        subprocess.CompletedProcess(args, 0, stdout=b'[]'))
    return dockge


def stack(tmp_path, name='personal-fixture'):
    root = tmp_path / name
    root.mkdir()
    (root / '.env').write_text('APP_PUBLIC_URL=http://localhost:15495\nHUB_HTTP_PORT=15495\n')
    return root


def test_initialization_keeps_roles_keys_and_tasks_and_uses_dockge_layout(dockge, tmp_path):
    root = stack(tmp_path)
    dockge.initialize(root, synthetic=True)
    spec = dockge.instances.preflight(root)
    compose = json.loads((root / 'compose.yaml').read_text())
    assert spec['domain'] == 'personal' and spec['project'] == root.name
    assert compose['name'] == root.name and not (root / 'compose.json').exists()
    assert compose['services']['api']['env_file'] == ['./private/api.env']
    assert 'ports' not in compose['services']['db'] and 'ports' not in compose['services']['api']
    assert compose['networks']['data']['internal']
    assert set(compose['volumes']) == {'database'}
    assert compose['services']['api']['restart'] == 'unless-stopped'
    api = dockge.instances.read_env(root / 'private/api.env')
    assert api['TASKS_ENABLED'] == 'true'
    assert 'MIGRATION_DATABASE_URL' not in api and 'POSTGRES_PASSWORD' not in api
    assert api['ISOLATION_REQUIRED'] == 'true'
    assert (root / 'private/backup.key').read_bytes() != api['TOTP_ENCRYPTION_KEY'].encode()
    assert 'COMPOSE_PROJECT_NAME=' + root.name in (root / '.env').read_text()
    assert compose['services']['db']['volumes'][1]['target'] == '/run/hub-init.sql'
    assert 'chown postgres:postgres' in compose['services']['db']['entrypoint'][2]
    assert not list(root.glob('.hub-init-*'))


def test_reinitialization_never_replaces_owner_identity_or_keys(dockge, tmp_path):
    root = stack(tmp_path)
    dockge.initialize(root, synthetic=True)
    before = (root / 'instance.json').read_bytes(), (root / 'private/backup.key').read_bytes()
    with pytest.raises(dockge.SetupError, match='already exists'):
        dockge.initialize(root, synthetic=True)
    assert before == ((root / 'instance.json').read_bytes(), (root / 'private/backup.key').read_bytes())


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX permission model')
def test_public_nginx_readability_does_not_relax_secret_permissions(dockge, tmp_path):
    root = stack(tmp_path)
    dockge.initialize(root, synthetic=True)
    assert (root / 'nginx.conf').stat().st_mode & 0o777 == 0o644
    assert root.stat().st_mode & 0o777 == 0o700
    assert (root / 'private/api.env').stat().st_mode & 0o777 == 0o600
    (root / 'private/api.env').chmod(0o644)
    with pytest.raises(ValueError, match='owner-only'):
        dockge.instances.preflight(root)


def test_direct_port_and_bind_are_configurable(dockge, tmp_path):
    root = stack(tmp_path)
    (root / '.env').write_text('APP_PUBLIC_URL=http://localhost:15511\nHUB_HTTP_PORT=15511\nHUB_HTTP_BIND=0.0.0.0\n')
    dockge.initialize(root, synthetic=True)
    compose = json.loads((root / 'compose.yaml').read_text())
    assert compose['services']['web']['ports'] == ['0.0.0.0:15511:8080']


@pytest.mark.parametrize('text', ['DATABASE_URL=foreign\n', 'APP_PUBLIC_URL=$(foreign)\n',
                                  'HUB_HTTP_PORT=80\nAPP_PUBLIC_URL=https://a.invalid\n',
                                  'APP_PUBLIC_URL=https://a.invalid\nAPP_PUBLIC_URL=https://b.invalid\n',
                                  'APP_PUBLIC_URL="unfinished\n', 'HUB_HTTP_BIND=::1\n'])
def test_unexpected_or_unsafe_env_is_not_executed(dockge, tmp_path, text):
    root = stack(tmp_path)
    (root / '.env').write_text(text)
    with pytest.raises(dockge.SetupError):
        dockge.read_options(root)
    assert not (root / 'private').exists()


def test_real_example_is_rejected_without_creating_secrets(dockge, tmp_path):
    root = stack(tmp_path)
    (root / '.env').write_text('APP_PUBLIC_URL=https://personal.example.invalid\n')
    with pytest.raises(dockge.SetupError, match='actual HTTPS'):
        dockge.initialize(root)
    assert not (root / 'private').exists()


def test_proxy_only_connects_web_without_host_ports(dockge, tmp_path):
    root = stack(tmp_path)
    with (root / '.env').open('a') as target:
        target.write('HUB_PROXY_NETWORK=synthetic-proxy\n')
    dockge.initialize(root, synthetic=True)
    compose = json.loads((root / 'compose.yaml').read_text())
    assert 'ports' not in compose['services']['web']
    assert set(compose['services']['web']['networks']) == {'edge','proxy'}
    assert compose['services']['api']['networks'] == ['edge','data']
    assert compose['services']['db']['networks'] == ['data']


@pytest.mark.parametrize('fail', [False, True])
def test_upgrade_backs_up_first_keeps_identity_and_closes_ingress_on_failure(dockge, tmp_path, monkeypatch, fail):
    root = stack(tmp_path)
    dockge.initialize(root, synthetic=True)
    before = json.loads((root / 'instance.json').read_text())
    key = (root / 'private/backup.key').read_bytes()
    calls = []
    class Operations:
        def __init__(self, directory, *, upgrading=False):
            self.spec = json.loads((directory / 'instance.json').read_text())
        def encrypted_backup(self, name):
            calls.append(['backup'])
        def call(self, *args):
            calls.append(list(args))
            if fail and args[0] == 'up':
                raise RuntimeError('synthetic migration failure')
        def runtime_resources(self):
            pass
        def verify(self):
            pass
    monkeypatch.setattr(dockge.instances, 'InstanceOperations', Operations)
    if fail:
        with pytest.raises(RuntimeError, match='synthetic'):
            dockge.upgrade(root)
        assert calls[-1] == ['stop','web','api']
    else:
        dockge.upgrade(root)
    after = json.loads((root / 'instance.json').read_text())
    assert calls[0] == ['backup'] and calls[1] == ['stop','web','api']
    assert after['instance_id'] == before['instance_id'] and after['project'] == before['project']
    assert (root / 'private/backup.key').read_bytes() == key
    assert any('--force-recreate' in c for c in calls)


def newer_templates(dockge, monkeypatch):
    compose_for, nginx_for = dockge.instances.compose_for, dockge.instances.nginx_for

    def compose(spec, root):
        result = compose_for(spec, root)
        result['services']['web']['labels'] = {'synthetic': 'newer'}
        return result

    monkeypatch.setattr(dockge.instances, 'compose_for', compose)
    monkeypatch.setattr(dockge.instances, 'nginx_for', lambda spec: nginx_for(spec) + '# newer\n')


def offline_operations(dockge, monkeypatch):
    # Keep the real constructor and its preflight; replace only Docker access.
    for name in ('encrypted_backup', 'call', 'runtime_resources', 'verify'):
        monkeypatch.setattr(dockge.instances.InstanceOperations, name, lambda self, *args, **kwargs: None)


@pytest.mark.parametrize('recorded', [True, False])
def test_upgrade_accepts_untouched_profile_from_older_template(dockge, tmp_path, monkeypatch, recorded):
    root = stack(tmp_path)
    dockge.initialize(root, synthetic=True)
    offline_operations(dockge, monkeypatch)
    if not recorded:
        # Profile from a build without the record: upgrading unchanged templates adds it.
        spec = json.loads((root / 'instance.json').read_text())
        del spec['rendered']
        dockge.write_json(root / 'instance.json', spec)
        dockge.upgrade(root)
    initializer = (root / 'private/init.sql').read_bytes()
    newer_templates(dockge, monkeypatch)
    with pytest.raises(ValueError, match='Compose differs'):
        dockge.instances.preflight(root)
    dockge.upgrade(root)
    dockge.instances.preflight(root)
    assert json.loads((root / 'compose.yaml').read_text())['services']['web']['labels'] == {'synthetic': 'newer'}
    assert (root / 'nginx.conf').read_text().endswith('# newer\n')
    assert (root / 'private/init.sql').read_bytes() == initializer
    assert list(root.glob('private/update-*/nginx.conf'))


@pytest.mark.parametrize('name', ['compose.yaml', 'nginx.conf', 'private/init.sql'])
def test_upgrade_rejects_modified_profile_before_touching_it(dockge, tmp_path, monkeypatch, name):
    root = stack(tmp_path)
    dockge.initialize(root, synthetic=True)
    path = root / name
    if name == 'compose.yaml':
        compose = json.loads(path.read_text())
        compose['services']['db']['ports'] = ['5432:5432']
        path.write_text(json.dumps(compose))
    else:
        path.write_text(path.read_text() + '# modified\n')
    before = path.read_bytes()
    offline_operations(dockge, monkeypatch)
    with pytest.raises(dockge.SetupError, match=f'{name} was modified') as rejected:
        dockge.upgrade(root)
    assert 'Nothing was changed' in str(rejected.value)
    assert path.read_bytes() == before
    assert not list(root.glob('private/update-*'))


def run_command(dockge, monkeypatch, capsys, root, action):
    monkeypatch.setattr(sys, 'argv', ['dockge', '--root', str(root), action])
    assert dockge.main() == 1
    return capsys.readouterr().out


def test_rejection_names_unreadable_file_without_its_content(dockge, tmp_path, monkeypatch, capsys):
    root = stack(tmp_path)
    dockge.initialize(root, synthetic=True)
    (root / 'compose.yaml').write_text('services: synthetic-private-value\n')
    output = run_command(dockge, monkeypatch, capsys, root, 'upgrade')
    assert 'Rejected: compose.yaml was modified' in output
    assert 'synthetic-private-value' not in output and 'keep api/web stopped' not in output


@pytest.mark.parametrize('action,advice', [('check', 'run sh hub upgrade'),
                                           ('upgrade', 'no record of the original')])
def test_rejection_without_record_does_not_claim_an_edit(dockge, tmp_path, monkeypatch, capsys, action, advice):
    root = stack(tmp_path)
    dockge.initialize(root, synthetic=True)
    if action == 'upgrade':
        spec = json.loads((root / 'instance.json').read_text())
        del spec['rendered']
        dockge.write_json(root / 'instance.json', spec)
    newer_templates(dockge, monkeypatch)
    output = run_command(dockge, monkeypatch, capsys, root, action)
    assert 'Rejected: compose.yaml differs' in output and advice in output
    assert 'was modified' not in output


def test_source_bundle_excludes_runtime_and_existing_secrets(tmp_path, dockge):
    module_spec = importlib.util.spec_from_file_location('package_dockge', Path(dockge.__file__).with_name('package-dockge.py'))
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    for name in module.TOP:
        (tmp_path / name).write_text('public fixture')
    for directory in ('backend','frontend','deploy','scripts','docs'):
        (tmp_path / directory).mkdir()
    (tmp_path / 'backend/.env').write_text('private')
    (tmp_path / 'frontend/node_modules').mkdir()
    (tmp_path / 'frontend/node_modules/private.js').write_text('private')
    (tmp_path / 'backend/source.py').write_text('public fixture')
    selected = [p.relative_to(tmp_path).as_posix() for p in module.source_files(tmp_path)]
    assert 'backend/source.py' in selected
    assert 'backend/.env' not in selected and not any('node_modules' in p for p in selected)


@pytest.mark.parametrize('domain,architecture,valid', [('personal','amd64',True),
                                                      ('work','amd64',False),
                                                      ('personal','arm64',False)])
def test_only_personal_images_for_host_architecture_are_accepted(dockge, monkeypatch, domain, architecture, valid):
    spec = importlib.util.spec_from_file_location('dockge_image_validation', Path(dockge.__file__))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    row={'Os':'linux','Architecture':architecture,'Id':'sha256:'+'a'*64,
         'Config':{'Labels':{'io.personal-hub.product':domain,'io.personal-hub.component':'api'}}}
    monkeypatch.setattr(module,'docker',lambda *args:subprocess.CompletedProcess(args,0,
        stdout=json.dumps([row]).encode() if args[0]=='image' else b'x86_64\n'))
    if valid:
        assert module.resolve_image('fixture','api')==row['Id']
    else:
        with pytest.raises(module.SetupError):
            module.resolve_image('fixture','api')


def test_foreign_product_profile_cannot_be_upgraded(dockge, monkeypatch, tmp_path):
    class ForeignProfile:
        def __init__(self, root, *, upgrading=False):
            self.spec={'layout':'dockge','domain':'work'}
    monkeypatch.setattr(dockge.instances,'InstanceOperations',ForeignProfile)
    with pytest.raises(dockge.SetupError,match='personal Dockge'):
        dockge.upgrade(tmp_path)
