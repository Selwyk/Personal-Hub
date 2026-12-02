"""Compose-only installation: first-start initialization and the released Compose files."""
import json
import os
from pathlib import Path
import sys

import pytest


@pytest.fixture
def standalone(monkeypatch, tmp_path):
    directory = Path('/deploy')
    if not directory.exists():
        directory = Path(__file__).resolve().parents[2] / 'deploy'
    monkeypatch.syspath_prepend(str(directory))
    sys.modules.pop('standalone', None)
    import standalone
    for name in ('config', 'nginx', 'database'):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(standalone, 'CONFIG', tmp_path / 'config')
    monkeypatch.setattr(standalone, 'NGINX', tmp_path / 'nginx')
    monkeypatch.setattr(standalone, 'DATABASE', tmp_path / 'database')
    if hasattr(os, 'chown'):
        monkeypatch.setattr(os, 'chown', lambda *args: None)
    monkeypatch.setenv('APP_PUBLIC_URL', 'https://hub.example.org')
    monkeypatch.delenv('APP_TIMEZONE', raising=False)
    return standalone


def read(path):
    return {line.split('=', 1)[0]: line.split('=', 1)[1]
            for line in path.read_text().splitlines()}


def test_first_start_writes_isolated_identity_and_files(standalone, tmp_path):
    standalone.init()
    config = tmp_path / 'config'
    spec = json.loads((config / 'instance.json').read_text())
    assert spec['domain'] == 'personal' and spec['origin'] == 'https://hub.example.org'
    api, migrate, db = (read(config / name) for name in ('api.env', 'migrate.env', 'db.env'))
    # The API never receives the administrator or migration credentials.
    assert 'MIGRATION_DATABASE_URL' not in api and 'POSTGRES_PASSWORD' not in api
    assert migrate['MIGRATION_DATABASE_URL'] != migrate['DATABASE_URL']
    assert api['ISOLATION_REQUIRED'] == 'true' and api['TASKS_ENABLED'] == 'true'
    assert api['INSTANCE_ID'] == spec['instance_id'] and api['WEBAUTHN_RP_ID'] == 'hub.example.org'
    assert db['POSTGRES_PASSWORD'] not in (config / 'api.env').read_text()
    assert spec['instance_id'].replace('-', '') in db['POSTGRES_DB']
    assert (config / 'backup.key').read_text().strip() not in (config / 'api.env').read_text()
    assert 'hub.example.org' in (tmp_path / 'nginx' / 'default.conf').read_text()
    assert not [p for p in config.iterdir() if p.name.startswith('.staging')]
    if os.name == 'posix':
        assert (config / 'db.env').stat().st_mode & 0o777 == 0o400


def test_second_start_validates_without_changing_anything(standalone, tmp_path, capsys):
    standalone.init()
    before = {p.name: p.read_bytes() for p in (tmp_path / 'config').iterdir()}
    standalone.init()
    assert {p.name: p.read_bytes() for p in (tmp_path / 'config').iterdir()} == before
    assert 'validated' in capsys.readouterr().out


@pytest.mark.parametrize('name,value', [('APP_PUBLIC_URL', 'https://other.example.org'),
                                        ('APP_TIMEZONE', 'Europe/London')])
def test_changed_origin_or_timezone_is_rejected_after_first_start(standalone, monkeypatch, name, value):
    standalone.init()
    monkeypatch.setenv(name, value)
    with pytest.raises(standalone.SetupError, match='differ from the first start'):
        standalone.init()


def test_existing_database_without_configuration_never_gets_a_new_identity(standalone, tmp_path):
    (tmp_path / 'database' / '18').mkdir()
    with pytest.raises(standalone.SetupError, match='database volume already exists'):
        standalone.init()
    assert not (tmp_path / 'config' / 'instance.json').exists()


def test_interrupted_or_incomplete_configuration_is_not_silently_regenerated(standalone, tmp_path):
    (tmp_path / 'config' / 'db.env').write_text('x=y\n')
    with pytest.raises(standalone.SetupError, match='no instance.json'):
        standalone.init()
    (tmp_path / 'config' / 'db.env').unlink()
    standalone.init()
    (tmp_path / 'config' / 'api.env').unlink()
    with pytest.raises(standalone.SetupError, match='incomplete'):
        standalone.init()


def test_image_default_nginx_file_is_replaced_with_the_origin_file(standalone, tmp_path):
    (tmp_path / 'nginx' / 'default.conf').write_text('server { listen 8080; }\n')
    standalone.init()
    assert 'server_name hub.example.org' in (tmp_path / 'nginx' / 'default.conf').read_text()
    (tmp_path / 'nginx' / 'default.conf').unlink()
    (tmp_path / 'nginx' / 'default.conf').write_text('tampered\n')
    standalone.init()
    assert 'server_name hub.example.org' in (tmp_path / 'nginx' / 'default.conf').read_text()


@pytest.mark.parametrize('origin', ['http://hub.example.org', 'https://hub.example.org/app', '',
                                    'https://personal.example.invalid', 'https://user@hub.example.org',
                                    'https://hub.example.org;touch'])
def test_origin_must_be_an_exact_https_origin(standalone, monkeypatch, origin):
    monkeypatch.setenv('APP_PUBLIC_URL', origin)
    with pytest.raises(standalone.SetupError):
        standalone.init()


def test_released_compose_files_are_the_generated_ones(standalone):
    directory = Path(standalone.__file__).parent / 'standalone'
    for name, proxy in (('compose.yaml', False), ('compose.proxy.yaml', True)):
        assert json.loads((directory / name).read_text()) == standalone.compose(proxy)


def test_compose_runs_only_pinned_release_images_and_never_the_docker_socket(standalone):
    for proxy in (False, True):
        spec = standalone.compose(proxy)
        text = json.dumps(spec)
        assert 'docker.sock' not in text and 'privileged' not in text
        images = {s['image'] for s in spec['services'].values()}
        assert all('@sha256:' in i or i.endswith('${HUB_VERSION:-' + standalone.RELEASE + '}') for i in images)
        # Only the init service writes configuration; the others mount it read-only.
        for name, service in spec['services'].items():
            for volume in service.get('volumes', []):
                if volume['source'] == 'config' and name != 'init':
                    assert volume['read_only'] is True
        assert spec['networks']['data']['internal'] is True
        assert ('ports' in spec['services']['web']) is (not proxy)
        assert ('proxy' in spec['networks']) is proxy


def test_release_tag_matches_the_pull_script(standalone):
    hub = Path(standalone.__file__).parents[1] / 'hub'
    if not hub.exists():
        pytest.skip('hub script is not part of this image')
    assert 'release=' + standalone.RELEASE in hub.read_text().splitlines()
