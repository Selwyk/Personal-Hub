"""Single-image install: settings derived from APP_PUBLIC_URL, frontend served by the API process."""
import base64
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.core.frontend import install

KEY = base64.urlsafe_b64encode(b'k' * 32).decode()


def derived(url):
    return Settings(app_public_url=url, webauthn_rp_id=None, webauthn_origins=None, cookie_secure=None,
                    database_url='postgresql+psycopg://u:p@db/x', totp_encryption_key=KEY)


def test_webauthn_and_cookies_derive_from_the_public_origin():
    config = derived('https://hub.example.org')
    assert config.webauthn_rp_id == 'hub.example.org'
    assert config.origins == ['https://hub.example.org']
    assert config.cookie_secure is True
    assert config.session_cookie == '__Host-hub_session'
    local = derived('http://localhost:5173')
    assert (local.webauthn_rp_id, local.origins, local.cookie_secure) == ('localhost', ['http://localhost:5173'], False)


def test_explicit_insecure_cookies_are_still_rejected_for_https():
    with pytest.raises(ValueError):
        Settings(app_public_url='https://hub.example.org', webauthn_rp_id=None, webauthn_origins=None,
                 cookie_secure=False, database_url='postgresql+psycopg://u:p@db/x', totp_encryption_key=KEY)


@pytest.fixture
def client(tmp_path):
    (tmp_path / 'assets').mkdir()
    (tmp_path / 'assets' / 'app.js').write_text('console.log(1)')
    (tmp_path / 'index.html').write_text('<html>index</html>')
    (tmp_path / 'favicon.svg').write_text('<svg/>')
    (tmp_path.parent / 'secret.txt').write_text('outside')
    app = FastAPI()

    @app.get('/api/v1/ping')
    def ping():
        return {'pong': True}
    install(app, tmp_path)
    return TestClient(app)


def test_frontend_files_spa_fallback_and_headers(client):
    page = client.get('/tareas/123')
    assert page.text == '<html>index</html>' and page.headers['cache-control'] == 'no-cache'
    assert page.headers['content-security-policy'].startswith("default-src 'self'")
    assert page.headers['x-frame-options'] == 'DENY'
    asset = client.get('/assets/app.js')
    assert asset.text == 'console.log(1)' and 'max-age=31536000' in asset.headers['cache-control']
    assert client.get('/favicon.svg').text == '<svg/>'
    assert client.get('/healthz').text == 'ok'


def test_api_is_untouched_and_missing_assets_are_not_index(client):
    response = client.get('/api/v1/ping')
    assert response.json() == {'pong': True} and response.headers['x-content-type-options'] == 'nosniff'
    assert client.get('/api/v1/nope').status_code == 404
    assert client.get('/assets/missing.js').status_code == 404


@pytest.mark.parametrize('path', ['/../secret.txt', '/%2e%2e/secret.txt', '/assets/../../secret.txt'])
def test_no_file_outside_the_frontend_directory(client, path):
    assert 'outside' not in client.get(path).text


def test_release_compose_uses_the_release_tag():
    root = Path(__file__).resolve().parents[2]
    if not (root / 'hub').exists():
        pytest.skip('repository files are not part of this image')
    release = next(line.split('=', 1)[1] for line in (root / 'hub').read_text().splitlines()
                   if line.startswith('release='))
    assert 'personal-hub:${HUB_VERSION:-' + release + '}' in (root / 'deploy/release/compose.yaml').read_text()
