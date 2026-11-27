"""Build/export a new local Dockge bundle. Never pushes or reads runtime data."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

import dockge
import instances

ROOT = Path(__file__).resolve().parents[1]
SKIP = {'node_modules', 'dist', '__pycache__', '.pytest_cache', '.ruff_cache',
        'test-results', 'playwright-report', '.venv', 'private', 'backups',
        '.git', '.runtime', 'data', 'coverage'}
TOP = ('.dockerignore', '.env.example', '.gitignore', 'AGENTS.md', 'CONTRACT.md',
       'README.md', 'compose.yaml', 'compose.test.yaml', 'hub')


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def source_files(root=ROOT):
    paths = [root / name for name in TOP]
    for name in ('backend', 'frontend', 'deploy', 'scripts', 'docs'):
        for directory, folders, files in os.walk(root / name):
            folders[:] = [n for n in folders if n not in SKIP]
            if any((Path(directory) / n).is_symlink() for n in folders):
                raise ValueError('Source directory symlink is not portable')
            paths.extend(Path(directory) / n for n in files)
    for path in sorted(paths):
        if path.is_symlink() or not path.is_file():
            raise ValueError('Unexpected missing source or source symlink')
        if (path.name.startswith('.env') and path.name != '.env.example'
                or path.suffix in {'.pyc', '.pem', '.crt', '.key', '.dump', '.enc', '.sqlite', '.zip', '.tsbuildinfo'}):
            continue
        yield path


def build(output, *, skip_build=False):
    if json.loads((ROOT/'compose.yaml').read_text()) != dockge.template():
        raise ValueError('Source Compose template differs from the tested generator')
    output = output.resolve()
    if output.exists():
        raise ValueError('Output must be a new directory')
    output.mkdir(parents=True)
    if not skip_build:
        for command in (
            ['docker','build','--target','base','-t',dockge.IMAGES['api'],'backend'],
            ['docker','build','-f','frontend/Dockerfile','-t',dockge.IMAGES['web'],'.'],
            ['docker','build','-f','deploy/Dockerfile.tools','-t',dockge.IMAGES['tools'],'.']):
            subprocess.run(command, cwd=ROOT, check=True)
    # Separate local alias; never retag another product's or operator's image.
    subprocess.run(['docker','image','tag',instances.POSTGRES,dockge.POSTGRES_LOCAL],check=True)
    refs = {**dockge.IMAGES, 'postgres': dockge.POSTGRES_LOCAL}
    manifest = {}
    for name, reference in refs.items():
        row = json.loads(subprocess.run(['docker','image','inspect',reference], check=True,
                         capture_output=True).stdout)[0]
        manifest[name] = {'reference': reference, 'id': row['Id'],
                          'platform': row['Os'] + '/' + row['Architecture']}
    if len({m['platform'] for m in manifest.values()}) != 1:
        raise ValueError('All images must target the same platform')
    stack = output / 'personal-hub-personal'
    stack.mkdir()
    hashes = {}
    for path in source_files():
        relative = path.relative_to(ROOT)
        target = stack / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        hashes[relative.as_posix()] = digest(target)
    (stack / 'hub').chmod(0o755)
    (stack / 'tools-image.txt').write_text(manifest['tools']['id'] + '\n', newline='\n')
    subprocess.run(['docker','image','save','--output',str(stack/'images.tar'),*refs.values()], check=True)
    metadata = {'product': 'personal-hub', 'version': dockge.VERSION,
                'images': manifest, 'source_sha256': hashes, 'images_tar_sha256': digest(stack/'images.tar'),
                'contains_credentials': False, 'registry_publication': False}
    (stack / 'images.json').write_text(json.dumps(metadata,indent=2)+'\n', newline='\n')
    archive = output / ('personal-hub-dockge-' + dockge.VERSION + '.tar.gz')
    with tarfile.open(archive,'w:gz') as bundle:
        bundle.add(stack, arcname=stack.name)
    archive.with_suffix(archive.suffix+'.sha256').write_text(digest(archive)+'  '+archive.name+'\n', newline='\n')
    print('Local bundle: ' + str(archive))
    return archive


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--skip-build',action='store_true')
    args=parser.parse_args()
    build(args.output,skip_build=args.skip_build)
