import zipfile
import os

base = 'dist/Doloawerd'
output = 'Doloawerd-v15.0-Windows.zip'

with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as zf:
    for root, dirs, files in os.walk(base):
        arcroot = os.path.relpath(root, base)
        if arcroot == '.':
            arcroot = ''
        for f in files:
            filepath = os.path.join(root, f)
            arcname = os.path.join(arcroot, f)
            zf.write(filepath, arcname)

size = os.path.getsize(output)
print(f'ZIP created: {output}')
print(f'Size: {size:,} bytes ({size/1024/1024:.1f} MB)')
