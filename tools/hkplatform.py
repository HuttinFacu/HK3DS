"""What the build needs from the system it runs on, Linux or Windows (tools/build.py, tools/make_patch.py).

Linux: the distribution's packages, and devkitPro from its pacman (/opt/devkitpro; DEVKITPRO and DEVKITARM are set at
login). Windows: devkitPro from its installer (C:\\devkitPro, with its own MSYS2 that has make and bash; the installer
sets DEVKITPRO=/opt/devkitpro, which is MSYS2's name for that folder), Python and ffmpeg for Windows, and makerom.exe
and bannertool.exe in devkitPro's tools\\bin."""
import glob, os, platform, re, shlex, shutil, sys

IS_WINDOWS = os.name == 'nt'
SYSTEM = platform.system() or sys.platform          # 'Linux', 'Windows', 'Darwin'
_DKP_UNINSTALL = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\devkitProUpdater'
_SYS_ENV = r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'


def _reg(root, key, name, views=(0,)):
    """a value from the Windows registry, or None"""
    import winreg
    for view in views:
        try:
            with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            pass
    return None


def env(name):
    """an environment variable; on Windows also one that an installer set after this terminal was opened (it's in the
    registry, and only terminals opened later have it)"""
    v = os.environ.get(name)
    if v or not IS_WINDOWS:
        return v
    import winreg
    return _reg(winreg.HKEY_CURRENT_USER, 'Environment', name) or _reg(winreg.HKEY_LOCAL_MACHINE, _SYS_ENV, name)


def devkitpro():
    """devkitPro's folder as this system names it (/opt/devkitpro; C:\\devkitPro on Windows), or None"""
    if not IS_WINDOWS:
        for d in (os.environ.get('DEVKITPRO'), '/opt/devkitpro'):
            if d and os.path.isdir(d):
                return d
        return None
    import winreg
    v = env('DEVKITPRO')
    cands = [v] if v and re.match(r'[A-Za-z]:[\\/]', v) else []      # a Windows path (the installer's /opt/devkitpro is MSYS2's)
    # where the installer put it (a 32-bit installer: its key is in the 32-bit view of the registry)
    cands.append(_reg(winreg.HKEY_LOCAL_MACHINE, _DKP_UNINSTALL, 'InstallLocation', (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY)))
    cands += [os.environ.get('SystemDrive', 'C:') + '\\devkitPro', 'C:\\devkitPro']
    for d in cands:
        if d and os.path.isdir(d):
            return os.path.normpath(d)
    return None


def devkitarm(dkp):
    """devkitARM's folder (the compiler), or None"""
    if not IS_WINDOWS:
        d = os.environ.get('DEVKITARM')
        if d and os.path.isdir(d):
            return d
    return os.path.join(dkp, 'devkitARM') if dkp else None


def tool_dirs(dkp):
    """devkitPro's program folders: tools/bin (mkromfs3ds, 3dslink; makerom and bannertool go there too) and the
    compiler's"""
    return [os.path.join(dkp, 'tools', 'bin'), os.path.join(devkitarm(dkp), 'bin')] if dkp else []


def find(name, dkp=None):
    """a program on the PATH or in devkitPro's folders (.exe added on Windows), or None"""
    return shutil.which(name, path=os.pathsep.join(tool_dirs(dkp) + [os.environ.get('PATH', '')]))


def ffmpeg():
    """ffmpeg (sound and music): FFMPEG, the PATH, or on Windows where winget installs it (for a terminal opened
    before the install)"""
    p = os.environ.get('FFMPEG')
    if p and os.path.isfile(p):
        return p
    dirs = [os.environ.get('PATH', '')]
    if IS_WINDOWS and os.environ.get('LOCALAPPDATA'):
        wg = os.path.join(os.environ['LOCALAPPDATA'], 'Microsoft', 'WinGet')
        dirs += [os.path.join(wg, 'Links')] + sorted(glob.glob(os.path.join(wg, 'Packages', 'Gyan.FFmpeg*', '*', 'bin')))
    return shutil.which('ffmpeg', path=os.pathsep.join(dirs))


def msys2(dkp):
    """the bash of devkitPro's MSYS2 on Windows (make runs in it), or None"""
    p = os.path.join(dkp, 'msys2', 'usr', 'bin', 'bash.exe') if dkp else None
    return p if p and os.path.isfile(p) else None


def has_make(dkp):
    """make is there: the system's on Linux, devkitPro's MSYS2 one on Windows"""
    if not IS_WINDOWS:
        return shutil.which('make') is not None
    return bool(msys2(dkp)) and os.path.isfile(os.path.join(dkp, 'msys2', 'usr', 'bin', 'make.exe'))


def msys_path(p):
    """how MSYS2 names a Windows folder: C:\\Users\\x -> /c/Users/x"""
    drive, rest = os.path.splitdrive(os.path.abspath(p))
    if not re.fullmatch(r'[A-Za-z]:', drive):
        raise ValueError(f'{p}: make needs a folder on a drive letter, not a network path')
    return '/' + drive[0].lower() + rest.replace('\\', '/')


def _msys_devkitpro(dkp):
    """DEVKITPRO as make sees it in devkitPro's MSYS2: what the installer set (/opt/devkitpro, mounted in its fstab),
    else the folder's own MSYS2 path"""
    v = env('DEVKITPRO')
    if v and v.startswith('/'):
        return v.rstrip('/')
    try:
        fstab = open(os.path.join(dkp, 'msys2', 'etc', 'fstab'), encoding='utf-8', errors='replace').read()
    except OSError:
        fstab = ''
    return '/opt/devkitpro' if re.search(r'^\s*\S+\s+/opt/devkitpro/?\s', fstab, re.M) else msys_path(dkp)


def make_command(args, cwd, dkp):
    """(command, environment to add) that run make ARGS in the folder cwd: make itself on Linux; on Windows devkitPro's
    MSYS2 make in its login shell, as in the MSYS2 window of devkitPro's start menu (DEVKITPRO and the PATH as make
    expects them)"""
    if not IS_WINDOWS:
        extra = {}
        if dkp:
            extra['DEVKITPRO'] = os.environ.get('DEVKITPRO') or dkp
            extra['DEVKITARM'] = os.environ.get('DEVKITARM') or os.path.join(dkp, 'devkitARM')
        return ['make'] + list(args), extra
    bash = msys2(dkp)
    if not bash:
        raise FileNotFoundError("devkitPro's MSYS2 (msys2\\usr\\bin\\bash.exe) wasn't found: install devkitPro")
    d = _msys_devkitpro(dkp)
    script = f'cd {shlex.quote(msys_path(cwd))} && exec make ' + ' '.join(shlex.quote(str(a)) for a in args)
    # MSYS2_PATH_TYPE=inherit keeps Windows' PATH after MSYS2's own (makerom.exe may be on it); MSYSTEM=MSYS: the only
    # environment devkitPro's MSYS2 has (a Git Bash parent would pass MINGW64)
    return [bash, '--login', '-c', script], {'DEVKITPRO': d, 'DEVKITARM': d + '/devkitARM', 'MSYSTEM': 'MSYS',
                                              'MSYS2_PATH_TYPE': 'inherit', 'CHERE_INVOKING': '1'}


def long_paths_ok():
    """False on a Windows that limits paths to 260 characters (Python can't open longer ones there)"""
    if not IS_WINDOWS:
        return True
    import winreg
    return _reg(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\FileSystem', 'LongPathsEnabled') == 1


def too_long(root, limit=259):
    """the paths under root longer than Windows allows without long paths (a folder that can't be listed counts too)"""
    bad = []
    for d, _, files in os.walk(root, onerror=lambda e: bad.append(e.filename)):
        bad += [p for p in (os.path.join(d, f) for f in files) if len(p) > limit]
    return bad
