"""Build and push the Personal Hub images (single app image plus api/web/tools) to GitHub Container Registry for a release tag.

    python deploy/publish-images.py v1.2.0-dockge3

Run it from a clean checkout whose HEAD carries that tag and whose `hub` script names the
same release. Requires `docker login ghcr.io` with a token that has write:packages.
Pushes only these images; it never touches a server or a running stack.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = 'ghcr.io/selwyk'
SOURCE = 'https://github.com/Selwyk/Personal-Hub'
PLATFORM = 'linux/amd64'


def run(*command, capture=False):
    result = subprocess.run(command, cwd=ROOT, check=True, capture_output=capture, text=True)
    return result.stdout.strip() if capture else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', help='Git tag, e.g. v1.2.0-dockge3')
    release = parser.parse_args().release
    if not re.fullmatch(r'v\d+\.\d+\.\d+(-[a-z0-9.]+)?', release):
        sys.exit('Release must look like v1.2.0-dockge3.')
    if run('git', 'status', '--porcelain', capture=True):
        sys.exit('Working tree is not clean; commit first.')
    if run('git', 'rev-list', '-n1', release, capture=True) != run('git', 'rev-parse', 'HEAD', capture=True):
        sys.exit('HEAD is not the commit tagged ' + release + '.')
    if ('release=' + release) not in (ROOT / 'hub').read_text(encoding='utf-8').splitlines():
        sys.exit('hub names a different release; set release=' + release + ' and tag again.')
    image = {name: f'{REGISTRY}/personal-hub-{name}:{release}' for name in ('api', 'web', 'tools')}
    image['app'] = f'{REGISTRY}/personal-hub:{release}'
    labels = ['--label', 'org.opencontainers.image.source=' + SOURCE,
              '--label', 'org.opencontainers.image.version=' + release,
              '--provenance=false', '--sbom=false', '--platform', PLATFORM]
    run('docker', 'build', *labels, '-t', image['app'], '.')
    run('docker', 'build', '--target', 'base', *labels, '-t', image['api'], 'backend')
    run('docker', 'build', '-f', 'frontend/Dockerfile', *labels, '-t', image['web'], '.')
    run('docker', 'build', '-f', 'deploy/Dockerfile.tools', *labels,
        '--build-arg', 'API_IMAGE=' + image['api'], '-t', image['tools'], '.')
    digests = {}
    for name, reference in image.items():
        run('docker', 'push', reference)
        info = json.loads(run('docker', 'image', 'inspect', reference, capture=True))[0]
        digests[name] = (info.get('RepoDigests') or ['?'])[0]
    print(json.dumps({'release': release, 'platform': PLATFORM, 'images': digests}, indent=2))


if __name__ == '__main__':
    main()
