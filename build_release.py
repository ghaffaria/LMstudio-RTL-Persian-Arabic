#!/usr/bin/env python3
"""Build only explicitly allowed public files, preserving the launcher mode."""
from pathlib import Path
import hashlib
import zipfile

base = Path(__file__).resolve().parent
version = (base / 'VERSION').read_text().strip()
output = base / 'dist'
output.mkdir(exist_ok=True)
archive = output / f'LM-Studio-RTL-Manager-mac-v{version}.zip'
files = ['manager.py', 'LM Studio RTL Manager.command', 'payload-hashes.json',
         'README.md', 'README.fa.md', 'README.ar.md', 'VERIFICATION.md', 'LICENSE',
         'VERSION', 'CHANGELOG.md', 'test_manager.py', 'build_release.py',
         'payload/lmstudio-local-rtl.css', 'payload/lmstudio-local-rtl.js',
         'payload/lmstudio-local-vazirmatn.ttf', 'payload/OFL.txt',
         'docs/images/lmstudio-macos-rtl-vazirmatn.png']
with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
    for name in files:
        z.write(base / name, Path('LM-Studio-RTL-Manager') / name)
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    assert (z.getinfo('LM-Studio-RTL-Manager/LM Studio RTL Manager.command').external_attr >> 16) & 0o111
sums = output / 'SHA256SUMS.txt'
sums.write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name + '\n')
print(archive)
print(sums)
