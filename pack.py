"""Second half of the build: puts the program, its uninstaller and its source into one installer."""
import os, subprocess, sys, zipfile
CSC = r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
def csc(out, manifest, *more):
    subprocess.run([CSC, '/nologo', '/target:winexe', '/platform:x64', '/optimize', '/out:' + out, r'/win32manifest:setup\%s.manifest' % manifest, r'/win32icon:src\reelabel.ico', '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll', '/r:Microsoft.CSharp.dll', '/r:System.Core.dll', *more, r'setup\Setup.cs'], check=True)
level = 'test' if '--test' in sys.argv else 'admin'; out = r'dist\ReelabelSetup%s.exe' % ('-test' if level == 'test' else '')
csc(r'dist\Uninstall.exe', level)
with zipfile.ZipFile(r'dist\payload.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    z.write(r'dist\Uninstall.exe', 'Uninstall.exe')
    for base, to, keep in ((r'dist\Reelabel', '', None), ('src', 'source/src', ('.py', '.ico', '.css', '.js', '.svg', '.html')), ('setup', 'source/setup', ('.cs', '.png', 'admin.manifest')), ('licenses', 'source/licenses', None)):
        for d, ds, fs in os.walk(base):
            ds[:] = [x for x in ds if x != '__pycache__']
            for f in fs:
                if not keep or f.endswith(keep): z.write(os.path.join(d, f), '/'.join(filter(None, [to, os.path.relpath(os.path.join(d, f), base).replace('\\', '/')])))
    for f in ('build.bat', 'pack.py', 'logo.py', 'version.txt'): z.write(f, 'source/' + f)
csc(out, level, r'/resource:dist\payload.zip,payload.zip', r'/resource:setup\logo.png,logo.png'); print(out, round(os.path.getsize(out) / 1e6, 1), 'MB')
