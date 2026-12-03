"""Package the Linux-only acquire-fence PR build, without publishing a release."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from package_bundle import driver_meta, license_files, verify, write_zip


def main():
    mesa = Path('mesa')
    mesa_commit = os.environ['MESA_COMMIT']
    mesa_version = (mesa / 'VERSION').read_text().strip()
    lib = Path('out/linux/libvulkan_freedreno.so')
    digest, _ = verify('linux', lib)
    binary = lib.read_bytes()
    assert b'DROIDDECK_GAME_FRAME_ACQUIRE' in binary
    assert b'droiddeck_game_frame_acquire_v1' in binary
    versions = subprocess.check_output(['readelf', '-V', '-W', str(lib)], text=True)
    symbol_versions = re.findall(r'Name: GLIBC_([0-9.]+)', versions)
    assert symbol_versions, 'No dynamic glibc version found'
    glibc = max(symbol_versions, key=lambda v: tuple(map(int, v.split('.'))))
    patch = Path('patches/linux/0007-dd-game-frame-acquire.patch')
    meta = driver_meta('linux', '1.2.0', mesa_version, mesa_commit, digest)
    meta.update(name='DD-Turnip v1.2.0 Acquire Fence Test',
                driverVersion='1.2.0-acquire-fence-test', minGlibc=glibc, kind='linux-vulkan-icd')
    provenance = {
        'mesaCommit': mesa_commit,
        'librarySha256': digest,
        'minGlibc': glibc,
        'driversRecipe': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
        'patchSha256': hashlib.sha256(patch.read_bytes()).hexdigest(),
    }
    out = Path('acquire-fence-test')
    out.mkdir()
    pack = out / 'DD-Turnip-v1.2.0-acquire-fence-test-linux.zip'
    print(write_zip(pack, {
        lib.name: binary,
        patch.name: patch.read_bytes(),
        'meta.json': (json.dumps(meta, indent=2) + '\n').encode(),
        'provenance.json': (json.dumps(provenance, indent=2) + '\n').encode(),
        **license_files(mesa),
    }), pack.name)


if __name__ == '__main__':
    main()
