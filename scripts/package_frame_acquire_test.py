"""Package only the short-lived, Linux-only acquire fence test driver."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

from package_bundle import LIBRARY, driver_meta, license_files, verify, write_zip

BASE_RECIPE = '27d6917cf4243f04775b243769bd3e0cf09b3bdc'
MESA_COMMIT = '15c6fd6181711ab13fe71fe711085287027f80df'
PATCH_SHA256 = '93ec118a381d132df791286e5f125418be964db0016c0dacdf769f0f17bb8669'
PATCH = Path('patches/linux/0007-dd-game-frame-acquire.patch')
TAG = 'DD-Turnip-v1.1.0-frame-acquire-test-linux'


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def require(actual, expected, name):
    if actual != expected:
        raise SystemExit(f'{name}: {actual!r}, expected {expected!r}')


def as_json(value):
    return (json.dumps(value, indent=2) + '\n').encode()


def main():
    mesa = Path('mesa')
    source = Path('out/linux')
    library = source / LIBRARY
    patch = PATCH.read_bytes()
    require(git('rev-parse', 'HEAD^'), BASE_RECIPE, 'base recipe')
    require(git('-C', str(mesa), 'rev-parse', 'HEAD'), MESA_COMMIT, 'Mesa checkout')
    require((source / 'mesa-commit').read_text().strip(), MESA_COMMIT, 'Mesa build stamp')
    require(hashlib.sha256(patch).hexdigest(), PATCH_SHA256, 'diagnostic patch')
    mesa_version = (mesa / 'VERSION').read_text().strip()
    digest, _ = verify('linux', library)
    binary = library.read_bytes()
    for marker in (b'droiddeck_game_frame_acquire_v1', b'DROIDDECK_GAME_FRAME_ACQUIRE'):
        if marker not in binary:
            raise SystemExit(f'Diagnostic binary is missing {marker!r}')

    versions = subprocess.check_output(['readelf', '-V', '-W', str(library)], text=True)
    gcc_versions = {tuple(map(int, value.split('.'))) for value in re.findall(r'Name: GLIBC_([0-9.]+)', versions)}
    glibc = '.'.join(str(n) for n in max(gcc_versions)) if gcc_versions else ''
    if not glibc:
        raise SystemExit('Missing glibc version requirements')

    meta = driver_meta('linux', '1.1.0', mesa_version, MESA_COMMIT, digest)
    meta.update(name='DD-Turnip v1.1.0 Frame Acquire Test (Linux)',
                description='Temporary opt-in DroidDeck acquire-fence test, Linux only',
                driverVersion=TAG, kind='linux-vulkan-icd', minGlibc=glibc)
    provenance = {
        'purpose': 'temporary Linux-only acquire fence diagnostic',
        'baseRecipe': BASE_RECIPE, 'testRecipe': git('rev-parse', 'HEAD'),
        'mesaCommit': MESA_COMMIT, 'mesaVersion': mesa_version,
        'patchSha256': PATCH_SHA256, 'librarySha256': digest, 'minGlibc': glibc,
    }
    output = Path('dist-frame-acquire')
    output.mkdir()
    archive = output / f'{TAG}.zip'
    print(digest, LIBRARY)
    print(write_zip(archive, {LIBRARY: binary, 'meta.json': as_json(meta),
                              'provenance.json': as_json(provenance),
                              PATCH.name: patch, **license_files(mesa)}), archive.name)
    (output / 'provenance.json').write_bytes(as_json(provenance))


if __name__ == '__main__':
    main()
