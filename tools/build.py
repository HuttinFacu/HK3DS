#!/usr/bin/env python3
"""HK3DS: build the game from your own copy of Hollow Knight, start to finish, with one command, on Linux or Windows:
it sees which system it's on and uses that system's tools (on Windows, devkitPro's MSYS2 for make).

  python3 tools/build.py        (Linux; tools/build.sh does the same)        python tools\\build.py        (Windows)
      the standard version: romfs/, then hk3ds_std.romfs (the game data for the SD card), hk3ds.3dsx and hk3ds.cia
  ... --hd
      the HD version as well: romfs_hd/, then hk3ds_hd.romfs and hk3ds_hd.cia

It reads the game exports in HKDATA (default: the hkdata folder next to this repository's folder, or ./hkdata).
Every step writes its own log in work/logs/. When a step fails, the build stops and names the step and its log.
Steps (and rooms) that finished are remembered in work/done/, so running the same command again carries on from the
step that failed. Run it from anywhere; paths are relative to the repository.

Options:
  --hd             also build the HD version
  --check          only check the requirements and the exports, then stop
  --rooms FILE     convert only the rooms listed in FILE, one per line (default: tools/data/all_rooms.txt)
  --from STEP      forget STEP and every step after it, and run them again (see --list)
  --only STEP      run just STEP (again, if it was done)
  --no-compile     convert the game data, but don't build the .3dsx / .cia
  --jobs N, -j N   convert N rooms at once (much faster on a PC with several cores; each needs 1-2 GB of memory)
  --list           list the steps
  --make [ARGS]    only run make ARGS in the repository, the way this system needs it (on Windows through
                   devkitPro's MSYS2): --make cia rebuilds hk3ds.3dsx and hk3ds.cia after a code change,
                   --make HD=1 cia the HD ones, --make data the data file
"""
import argparse, glob, hashlib, os, re, shutil, subprocess, sys, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor

T = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(T)
sys.path.insert(0, T)
import hkplatform as P

W = os.path.join(TOP, 'work')
R = os.path.join(TOP, 'romfs')
RH = os.path.join(TOP, 'romfs_hd')
STEPS = ['check', 'index', 'lookups', 'objects', 'rooms', 'install', 'pack', 'particles', 'gamedata', 'compile']
HDSTEPS = ['hd_copy', 'hd_rooms', 'hd_objects', 'hd_gamedata', 'hd_compile']
PY = os.environ.get('PYTHON') or sys.executable      # the converters run with this Python (its packages)
WIN = P.IS_WINDOWS
GUIDE = 'BUILD_WINDOWS.md' if WIN else 'README.md'
WHERE = "BUILD_WINDOWS.md, 'Send the files to the 3DS'" if WIN else "README.md, 'Installing'"

# set by main()
HKDATA = ROOMS = DKP = FFMPEG = None
ROOM_LIST, JOBS, COMPILE = [], 1, True
ENV = {}                # the environment of every command


class Failed(Exception):
    """a command of a step failed (its output is in the step's or the room's log)"""


def say(*a):
    print(*a, flush=True)


# --------------------------------------------------------------------------------------------------------------------
# running things: every command's output goes to a log (an open binary file), the progress to the terminal

def run(log, args, cwd=TOP, extra=None):
    """run a command, its output into log; Failed if it fails"""
    env = dict(ENV)
    env.update(extra or {})
    try:
        r = subprocess.run([str(a) for a in args], cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL)
    except OSError as e:
        log.write(f'{args[0]}: {e}\n'.encode())
        raise Failed(str(e))
    if r.returncode:
        raise Failed(f'{os.path.basename(str(args[0]))} exited with {r.returncode}')


def py(log, script, *args, cwd=TOP, extra=None):
    """run one of the converters (tools/<script>)"""
    run(log, [PY, os.path.join(T, script), *args], cwd=cwd, extra=extra)


def make(log, *args):
    """make ARGS in the repository: the system's make on Linux, devkitPro's MSYS2 make on Windows"""
    cmd, extra = P.make_command(args, TOP, DKP)
    run(log, cmd, cwd=TOP, extra=extra)


def cia_tools():
    return P.find('makerom', DKP) and P.find('bannertool', DKP)


def retry(fn, *a):
    """fn(*a), again a few times if Windows reports the file in use (an antivirus scanning a file just written)"""
    for i in range(6):
        try:
            return fn(*a)
        except PermissionError:
            if not WIN or i == 5:
                raise
            time.sleep(0.25 * (i + 1))


def copy(src, dst):
    """cp src dst (an existing dst is overwritten in place, like cp)"""
    retry(shutil.copyfile, src, dst)


def replace(src, dst):
    """dst replaced by a copy of src; the old dst is removed first, so a hard link to romfs/ is never written through"""
    if os.path.lexists(dst):
        retry(os.remove, dst)
    copy(src, dst)


def copy_text(src, dst):
    """a text file copied with LF line endings, whatever the checkout has (Git for Windows may give CRLF)"""
    with open(src, 'rb') as f:
        data = f.read().replace(b'\r\n', b'\n')
    with open(dst, 'wb') as f:
        f.write(data)


def touch(p):
    open(p, 'ab').close()


def lookup(name):
    """a lookup table: make_lookups.py's from this export, else the repository's copy"""
    p = os.path.join(HKDATA, 'lookups', name)
    return p if os.path.isfile(p) else os.path.join(T, 'data', name)


def is_done(step):
    return os.path.exists(os.path.join(W, 'done', step))


def progress(n, tot, room):
    sys.stdout.write('\r  %4d/%d  %-50s' % (n, tot, room))
    sys.stdout.flush()


def attempt(fn, log, room):
    """fn(log, room); False when it failed (an unexpected error's traceback goes into the log)"""
    try:
        fn(log, room)
        return True
    except Failed:
        return False
    except Exception:
        log.write(traceback.format_exc().encode())
        return False


def run_rooms(log, step, fn):
    """fn(log, room) for every room not done yet in STEP (one marker per room, so a long step that stops halfway
    carries on from the room it stopped at). With --jobs, that many rooms at once, each with its own log
    (work/logs/<step>/<room>.log); after a failure no new room starts, and the first failed room's log goes into the
    step's log."""
    tot = len(ROOM_LIST)
    done, logs = os.path.join(W, 'done', step + '.rooms'), os.path.join(W, 'logs', step)
    os.makedirs(done, exist_ok=True)
    os.makedirs(logs, exist_ok=True)
    todo = [(n, r) for n, r in enumerate(ROOM_LIST, 1) if not os.path.exists(os.path.join(done, r))]
    if JOBS <= 1:
        for n, r in todo:
            progress(n, tot, r)
            log.write(f'== {r}\n'.encode())
            if not attempt(fn, log, r):
                log.write(f'room {r} failed\n'.encode())
                say(f'\n  room {r} failed')
                raise Failed(f'room {r}')
            touch(os.path.join(done, r))
    else:
        failed, lock, slots = [], threading.Lock(), threading.Semaphore(JOBS)

        def one(r):
            try:
                with open(os.path.join(logs, r + '.log'), 'wb', buffering=0) as rl:
                    ok = attempt(fn, rl, r)
                if ok:
                    touch(os.path.join(done, r))
                else:
                    with lock:
                        failed.append(r)
            finally:
                slots.release()

        with ThreadPoolExecutor(max_workers=JOBS) as pool:
            for n, r in todo:
                while not slots.acquire(timeout=0.5):      # (with a timeout, so Ctrl+C gets through on Windows)
                    pass
                if failed:
                    slots.release()
                    break
                progress(n, tot, r)
                pool.submit(one, r)
        if failed:
            r = failed[0]
            log.write(f'== {r}\n'.encode())
            with open(os.path.join(logs, r + '.log'), 'rb') as f:
                log.write(f.read())
            log.write(f'room {r} failed\n'.encode())
            say(f'\n  room {r} failed')
            raise Failed(f'room {r}')
    sys.stdout.write('\r  %4d/%d  %-50s\n' % (tot, tot, 'rooms done'))
    sys.stdout.flush()


# --------------------------------------------------------------------------------------------------------------------
# the requirements

def check():
    bad = []
    def ok(what): say('  %-34s ok' % what)
    def no(what, fix): say('  %-34s MISSING: %s' % (what, fix)); bad.append(what)
    def note(what, msg): say('  %-34s %s' % (what, msg))
    def pyok(code):
        return subprocess.run([PY, '-c', code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=ENV).returncode == 0

    pyname = 'python' if WIN else 'python3'
    say(f'Checking the requirements ({P.SYSTEM})')
    if pyok('import sys; sys.exit(sys.version_info < (3, 8))'):
        ok('Python 3.8+')
    else:
        no('Python 3.8+', 'install Python 3 (python.org, or: winget install Python.Python.3.13)' if WIN else 'install Python 3 (python3)')
    for mod, pkg, deb in (('numpy', 'numpy', 'python3-numpy'), ('PIL', 'Pillow', 'python3-pil'), ('yaml', 'PyYAML', 'python3-yaml'),
                          ('cryptography', 'cryptography', 'python3-cryptography')):
        if pyok(f'import {mod}'):
            ok(f'Python package {pkg}')
        else:
            no(f'Python package {pkg}', f'{pyname} -m pip install {pkg}' if WIN else f'sudo apt install {deb}  (or: {pyname} -m pip install {pkg})')
    if pyok('import yaml') and not pyok('import yaml; yaml.CSafeLoader'):
        note('PyYAML with LibYAML', 'not found: the build works, but reads the scenes much more slowly')
    if FFMPEG:
        ok('ffmpeg')
    else:
        # (Linux / WSL: the snap ffmpeg isn't on WSL's PATH and can't read Windows drives: the apt one, issue #9)
        no('ffmpeg', 'winget install Gyan.FFmpeg, then open a new terminal (sound and music)' if WIN else
           'sudo apt update && sudo apt install ffmpeg (sound and music; not the snap)')

    say(f'Checking the exports in {HKDATA}')
    for d in ('ex/Scenes', 'ex/GameObject', 'ex/MonoBehaviour', 'ex/Texture2D', 'ex/Sprite', 'ex/AudioClip', 'ex/Font',
              'ex/Resources/languages', 'hs/Texture2D', 'Assembly-CSharp'):
        p = os.path.join(HKDATA, *d.split('/'))
        has = False
        if os.path.isdir(p):
            with os.scandir(p) as it:
                has = next(it, None) is not None
        if has:
            ok(d + '/')
        else:
            no(d + '/', f"see {GUIDE}, 'Export the game'")
    if os.path.isfile(os.path.join(HKDATA, 'hs', 'Texture2D', 'atlas0_325.png')):
        ok('hs/Texture2D/atlas0_325.png')
    else:
        no('hs/Texture2D/atlas0_325.png', f"the Knight's atlas: the texture dump looks different from the one {GUIDE} describes")
    if WIN and os.path.isdir(HKDATA) and not P.long_paths_ok():
        # Windows without long paths: Python can't open a path over 259 characters (an export's deepest files can be)
        mark = os.path.join(W, 'done', 'paths_ok')
        seen = open(mark, encoding='utf-8').read() if os.path.isfile(mark) else None
        if seen != HKDATA:
            say("  (Windows' long paths are off: checking the length of every path in the export, once)")
            long = P.too_long(HKDATA)
            if long:
                no('paths under 260 characters', f'{len(long)} are longer, e.g. {long[0]}. Turn on long paths (PowerShell '
                   'as administrator: New-ItemProperty HKLM:\\SYSTEM\\CurrentControlSet\\Control\\FileSystem -Name '
                   'LongPathsEnabled -Value 1 -PropertyType DWord -Force, then a new terminal), or move hkdata to a '
                   'shorter folder (and set HKDATA)')
            else:
                with open(mark, 'w', encoding='utf-8', newline='\n') as f:
                    f.write(HKDATA)
                seen = HKDATA
        if seen == HKDATA:
            ok('paths under 260 characters')

    if COMPILE:
        say('Checking devkitPro (to build the .3dsx / .cia; --no-compile skips this)')
        dkp_fix = ("install it with devkitPro's installer, ticking 3DS Development: "
                   'https://github.com/devkitPro/installer/releases' if WIN else
                   "install devkitPro in this terminal (README.md, 'Install the tools'), then open a new one")
        dev_fix = ("run devkitPro's installer again with 3DS Development ticked (or, in its MSYS2: pacman -S 3ds-dev)"
                   if WIN else 'sudo dkp-pacman -S 3ds-dev')
        if not DKP:
            no('devkitPro', dkp_fix)
        else:
            ok(f'devkitPro ({DKP})')
            gcc = os.path.join(P.devkitarm(DKP), 'bin', 'arm-none-eabi-gcc' + ('.exe' if WIN else ''))
            if os.path.isfile(gcc):
                ok('devkitARM compiler')
            else:
                no('devkitARM compiler', dev_fix)
            mk = "make (devkitPro's MSYS2)" if WIN else 'make'
            if P.has_make(DKP):
                ok(mk)
            else:
                no(mk, 'reinstall devkitPro (its MSYS2 has make)' if WIN else 'sudo apt install make')
            if P.find('mkromfs3ds', DKP):
                ok('mkromfs3ds (the data file)')
            else:
                no('mkromfs3ds (the data file)', dev_fix)
            for lib in ('libctru', 'citro2d', 'citro3d'):
                name = lib if lib.startswith('lib') else 'lib' + lib
                if glob.glob(os.path.join(DKP, 'libctru', 'lib', name + '*.a')):
                    ok(lib)
                else:
                    no(lib, dev_fix)
            where = (f'put makerom.exe and bannertool.exe in {os.path.join(DKP, "tools", "bin")} ({GUIDE})' if WIN else
                     f'{GUIDE} says where to get it')
            for t in ('makerom', 'bannertool'):
                if P.find(t, DKP):
                    ok(f'{t} (for the .cia)')
                else:
                    note(f'{t} (for the .cia)', f'not found: you get the .3dsx only ({where})')
        if ' ' in TOP:
            no('a repository path without spaces', f'make can\'t build in "{TOP}": move the repository to a folder whose path has no spaces')
    return not bad


# --------------------------------------------------------------------------------------------------------------------
# the steps (each one's output goes to work/logs/<step>.log)

def step_index(log):
    # indexes of the export the converters read (written into HKDATA)
    py(log, 'index_export.py', cwd=T)
    py(log, 'alpha_cache.py', cwd=T)
    py(log, 'match_textures.py', '--all', cwd=T)
    # the caches the converters would otherwise make on first use, made here once
    run(log, [PY, '-c', 'import hkcommon as H, uanim; '
              "[print(f, len(H.metamap(f))) for f in ('AudioClip', 'GameObject', 'Material', 'MonoBehaviour', 'Sprite', 'Texture2D')]; "
              'uanim.index()'], cwd=T)


def step_lookups(log):
    # the tables that go by asset guids, made from this export (AssetRipper gives assets new guids every export, issue
    # #6): music and ambience cues, FSM templates, lit / additive materials, a few sprites -> HKDATA/lookups/
    L = os.path.join(HKDATA, 'lookups')

    def tables():
        if not os.path.isdir(L):
            return None
        h = hashlib.sha1()
        for f in sorted(os.listdir(L)):
            if not os.path.isfile(os.path.join(L, f)):
                continue
            with open(os.path.join(L, f), 'rb') as fp:
                h.update(f.encode() + b'\0' + fp.read())
        return h.hexdigest()

    old = tables()
    py(log, 'make_lookups.py', cwd=T)
    if old and old != tables() and is_done('objects'):
        say('  the lookup tables changed: run tools/build.py --from objects to convert the rooms with them')
    elif not old and is_done('objects'):
        say("  rooms converted before this step existed: tools/build.py --from objects converts them with this export's tables")
    with open(os.path.join(W, 'logs', 'lookups.log'), 'rb') as f:
        if any(l.startswith(b'WARNING') for l in f.read().splitlines()):
            say('  some tables are incomplete: see the WARNING lines in work/logs/lookups.log')


def step_objects(log):
    # every room's live objects: enemies, NPCs, interactables, their state machines and the prefabs they spawn;
    # and the Knight's own (build_knight.py)
    obj = os.path.join(W, 'obj')
    py(log, 'build_knight.py', obj, cwd=T)
    run_rooms(log, 'objects', lambda l, r: py(l, 'build_objs.py', obj, r))


def step_rooms(log):
    # collision, exits, entities and the baked parallax art of every room (the slowest step)
    run_rooms(log, 'rooms', lambda l, r: py(l, 'build_room.py', os.path.join(W, 'rooms'), r))


def install_one(log, r):
    """tools/install_rooms.sh for one room, without the exit linking (done once after)"""
    B, RR = os.path.join(W, 'rooms'), os.path.join(R, 'rooms')
    if os.path.isfile(os.path.join(B, r + '.room')):
        py(log, 'patch_room_audio.py', B, r)
    parts = [r + e for e in ('.room', '.lyr', '_ents.spr', '_enemies.spr')]
    for f in parts:
        if os.path.isfile(os.path.join(B, f)):
            copy(os.path.join(B, f), os.path.join(RR, f))
    lyr = os.path.join(RR, r + '.lyr')
    if os.path.isfile(lyr):
        py(log, 'lyr_v2.py', lyr)
    for f in parts:
        if os.path.isfile(os.path.join(RR, f)):
            py(log, 'zwrap.py', os.path.join(RR, f))
    # invisible tiles dropped, one-colour tiles drawn as rectangles (the Old 3DS's tile cache holds a screen of them)
    if os.path.isfile(lyr):
        py(log, 'lyr_solidify.py', lyr)
    py(log, 'camlocks.py', RR, r)
    py(log, 'masks.py', RR, r)
    msk = os.path.join(RR, r + '_msk.spr')
    if os.path.isfile(msk):
        py(log, 'zwrap.py', msk)


def step_install(log):
    # into romfs/rooms: HKL2 layers, zlib wrapping, camera locks, secret masks; then link every exit to its room
    RR = os.path.join(R, 'rooms')
    os.makedirs(RR, exist_ok=True)
    run_rooms(log, 'install', install_one)
    py(log, 'fill_gate_targets.py', RR, os.path.join(W, 'rooms'), cwd=T)
    py(log, 'patch_gate_conditions.py', RR, *ROOM_LIST, cwd=T)


def pack_one(log, r):
    """objects and sprites, then the particle systems and the per-frame collider tables"""
    RR = os.path.join(R, 'rooms')
    py(log, 'pack_objs.py', os.path.join(W, 'obj'), R, r)
    spr = os.path.join(RR, r + '_objs.spr')
    if os.path.isfile(spr):
        py(log, 'zwrap.py', spr)
    # pack_objs.py writes a fresh <Room>.obj: these two have to run again after it, every time
    py(log, 'obj_particles.py', R, r)
    obj = os.path.join(RR, r + '.obj')
    if os.path.isfile(obj):
        py(log, 'tk_colliders.py', obj)


def step_pack(log):
    sfx = os.path.join(R, 'sfx')
    os.makedirs(sfx, exist_ok=True)
    for p in glob.glob(os.path.join(sfx, '*.tmp')):     # sounds a stopped pack left half made: make data would pack them
        retry(os.remove, p)
    log.write(b'== _Knight\n')
    pack_one(log, '_Knight')
    run_rooms(log, 'pack', pack_one)


def step_particles(log):
    # the rooms' own particle systems (<Room>.ptc) and the area particles (_zones.ptc)
    run_rooms(log, 'particles', lambda l, r: py(l, 'particles.py', os.path.join(R, 'rooms'), r))
    py(log, 'particles.py', '--zones', R, cwd=T)


def step_gamedata(log):
    G, X = os.path.join(R, 'gfx'), os.path.join(R, 'text')
    for d in (G, X, os.path.join(R, 'music')):
        os.makedirs(d, exist_ok=True)
    langs = os.path.join(HKDATA, 'ex', 'Resources', 'languages')
    for script, *args in (('build_sprites.py', G, 'knight', 'enemies', 'hud'), ('build_ui.py', G), ('build_ui.py', G, 'dialog'),
                          ('build_icons.py', G), ('build_areas.py', G), ('build_stagmenu.py', G),
                          ('build_map.py', R), ('build_journal.py', R),
                          ('build_vignette.py', R), ('build_herolight.py', R, ROOMS),
                          ('text_sheets.py', langs, X, 'EN'), ('text_sheets.py', langs, X, 'ES'),
                          ('port_text.py', X),
                          ('darkness.py', R, ROOMS), ('nonslider.py', R, ROOMS),
                          ('pantheons.py', R), ('gg_doors.py', R),
                          ('additive.py', os.path.join(X, 'additive.txt')), ('area_titles.py', os.path.join(X, 'area_titles.txt'))):
        py(log, script, *args, cwd=T)
    # (as LF text, whatever the checkout's line endings); the music cues are this export's (make_lookups.py)
    copy_text(os.path.join(T, 'data', 'gg_statues.txt'), os.path.join(X, 'gg_statues.txt'))
    copy_text(lookup('music_cues.txt'), os.path.join(X, 'music_cues.txt'))
    py(log, 'build_music.py', os.path.join(R, 'music'), cwd=T)
    py(log, 'zwrap.py', *(os.path.join(G, f + '.spr') for f in ('knight', 'enemies', 'hud', 'ui', 'dialog', 'font_text',
                                                                'font_menu', 'font_big', 'stagmenu')), cwd=T)


def step_compile(log):
    if not COMPILE:
        say('  (--no-compile: skipped)')
        return
    py(log, 'make_icons.py', TOP)        # icon.png / banners of your own if there are none yet
    make(log)                            # hk3ds.3dsx (the code)
    make(log, 'data')                    # hk3ds_std.romfs (the game data)
    if cia_tools():
        make(log, 'cia')


# HD: romfs_hd/ starts as a hard-linked copy of romfs/; these steps replace files in it with twice-the-detail ones
def step_hd_copy(log):
    if os.path.lexists(RH):
        shutil.rmtree(RH)
    linked = copied = 0
    for d, _, files in os.walk(R):
        out = os.path.join(RH, os.path.relpath(d, R))
        os.makedirs(out, exist_ok=True)
        for f in files:
            src, dst = os.path.join(d, f), os.path.join(out, f)
            try:
                os.link(src, dst)
                linked += 1
            except OSError:          # a drive without hard links: a copy (takes the space twice)
                shutil.copyfile(src, dst)
                copied += 1
    log.write(f'{linked} files linked, {copied} copied\n'.encode())


def hd_room(log, r):
    """the room's art again at twice the detail, in a copy of its standard build (collision and exits stay)"""
    src, out = os.path.join(W, 'rooms'), os.path.join(W, 'rooms_hd')
    os.makedirs(out, exist_ok=True)
    if not os.path.isfile(os.path.join(src, r + '.room')):     # boss and other add-on scenes have no art of their own
        return
    copy(os.path.join(src, r + '.room'), os.path.join(out, r + '.room'))
    py(log, 'rebake_layers.py', out, r, extra={'HK_XD': '2'})
    lyr = os.path.join(out, r + '.lyr')
    if not os.path.isfile(lyr):
        return
    py(log, 'lyr_v2.py', lyr)
    py(log, 'zwrap.py', lyr)
    py(log, 'lyr_solidify.py', lyr)
    replace(lyr, os.path.join(RH, 'rooms', r + '.lyr'))


def step_hd_rooms(log):
    run_rooms(log, 'hd_rooms', hd_room)


def step_hd_objects(log):
    run_rooms(log, 'hd_objects', lambda l, r: py(l, 'pack_objs_hd.py', R, RH, r))


def step_hd_gamedata(log):
    d = os.path.join(W, 'hd_sprites')
    os.makedirs(d, exist_ok=True)
    sheets = [os.path.join(d, f + '.spr') for f in ('knight', 'enemies')]
    py(log, 'build_sprites.py', d, 'knight', 'enemies', cwd=T, extra={'HK_XD': '2'})
    py(log, 'spr_to_rgba4.py', *sheets, cwd=T)
    py(log, 'zwrap.py', *sheets, cwd=T)
    for f in ('knight', 'enemies'):
        replace(os.path.join(d, f + '.spr'), os.path.join(RH, 'gfx', f + '.spr'))
    py(log, 'build_ui_hd.py', R, RH, cwd=T)
    py(log, 'zwrap.py', *(os.path.join(RH, 'gfx', f + '.spr') for f in ('hud', 'ui', 'dialog', 'font_text', 'font_menu',
                                                                        'font_big')), cwd=T)


def step_hd_compile(log):
    if not COMPILE:
        say('  (--no-compile: skipped)')
        return
    py(log, 'make_icons.py', TOP)
    make(log, 'HD=1')
    make(log, 'HD=1', 'data')
    if cia_tools():
        make(log, 'HD=1', 'cia')


# --------------------------------------------------------------------------------------------------------------------

def fail(what, log=None):
    say()
    say(f'FAILED: {what}')
    if log:
        say(f'  log: {log}')
        say('  its last lines:')
        try:
            with open(log, 'rb') as f:
                lines = f.read().decode('utf-8', 'replace').splitlines()[-15:]
        except OSError:
            lines = []
        for l in lines:
            say('    ' + l)
    say()
    say('Fix that and run the same command again: it carries on from there.')
    sys.exit(1)


def setup():
    """the folders, tools and environment every command gets"""
    global HKDATA, DKP, FFMPEG, ENV
    hk = os.environ.get('HKDATA')
    if not hk:      # the exports: ../hkdata (next to the repository), else ./hkdata
        hk = os.path.join(TOP, '..', 'hkdata') if os.path.isdir(os.path.join(TOP, '..', 'hkdata')) else os.path.join(TOP, 'hkdata')
    HKDATA = os.path.abspath(hk)
    DKP, FFMPEG = P.devkitpro(), P.ffmpeg()
    ENV = dict(os.environ)
    ENV['HKDATA'] = HKDATA
    ENV['PYTHONUTF8'] = '1'        # the converters read and write UTF-8, as on Linux (Windows' default is another code page)
    if FFMPEG:
        ENV['FFMPEG'] = FFMPEG
    dirs = P.tool_dirs(DKP)        # makerom, bannertool, mkromfs3ds, the compiler
    if dirs:
        ENV['PATH'] = os.pathsep.join(dirs + [ENV.get('PATH', '')])
    if DKP and not WIN:            # (a terminal opened before devkitPro was installed doesn't have these yet)
        ENV.setdefault('DEVKITPRO', DKP)
        ENV.setdefault('DEVKITARM', P.devkitarm(DKP))


def forget(step):
    for p in (os.path.join(W, 'done', step), os.path.join(W, 'done', step + '.rooms')):
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.lexists(p):
            os.remove(p)


def parse(argv):
    ap = argparse.ArgumentParser(prog='build.py', add_help=False, usage='%(prog)s [options] (--help)')
    ap.add_argument('-h', '--help', action='store_true')
    ap.add_argument('--hd', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--rooms')
    ap.add_argument('--from', dest='frm')
    ap.add_argument('--only')
    ap.add_argument('--no-compile', action='store_true')
    ap.add_argument('-j', '--jobs', default='1')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--make', nargs=argparse.REMAINDER)
    return ap.parse_args(argv)


def main(argv=None):
    global ROOMS, ROOM_LIST, JOBS, COMPILE
    try:
        sys.stdout.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass
    a = parse(argv)
    if a.help:
        print(__doc__.strip())
        return 0
    if a.list:
        print('steps:', ' '.join(STEPS))
        print('HD steps (--hd):', ' '.join(HDSTEPS))
        return 0
    setup()
    if a.make is not None:             # just make, the way this system needs it
        if WIN and not P.msys2(DKP):
            say("devkitPro's MSYS2 wasn't found: install devkitPro (BUILD_WINDOWS.md)")
            return 1
        subprocess.run([PY, os.path.join(T, 'make_icons.py'), TOP], env=ENV, stdout=subprocess.DEVNULL)    # stand-in icons, if none yet
        cmd, extra = P.make_command(a.make, TOP, DKP)
        env = dict(ENV)
        env.update(extra)
        return subprocess.run(cmd, cwd=TOP, env=env).returncode

    COMPILE = not a.no_compile
    ROOMS = os.path.abspath(a.rooms) if a.rooms else os.path.join(T, 'data', 'all_rooms.txt')
    if not os.path.isfile(ROOMS):
        say(f'no room list {ROOMS}')
        return 2
    with open(ROOMS, encoding='utf-8') as f:
        ROOM_LIST = [l.strip() for l in f if l.strip()]
    for d in ('logs', 'done', 'obj', 'rooms'):
        os.makedirs(os.path.join(W, d), exist_ok=True)
    for d in ('rooms', 'text/es', 'gfx', 'music', 'sfx'):          # every tool can count on its output folder
        os.makedirs(os.path.join(R, *d.split('/')), exist_ok=True)

    ALL = STEPS + (HDSTEPS if a.hd else [])
    for s in (a.frm, a.only):
        if s and s not in STEPS + HDSTEPS:
            say(f"no step '{s}' (tools/build.py --list)")
            return 2
    if a.frm:
        on = False
        for s in ALL:
            on = on or s == a.frm
            if on:
                forget(s)
    if a.only:
        forget(a.only)
        ALL = [a.only]
    if not re.fullmatch(r'[0-9]+', a.jobs) or int(a.jobs) == 0:
        say('--jobs needs a number of rooms, like --jobs 4')
        return 2
    JOBS = int(a.jobs)

    say(f'HK3DS build ({P.SYSTEM}): exports in {HKDATA}, rooms from {ROOMS} ({len(ROOM_LIST)}), {JOBS} at a time')
    if not check():
        fail("requirements: install what's marked MISSING above")
    if a.check:
        say('All requirements found.')
        return 0
    steps = {s: globals()['step_' + s] for s in STEPS[1:] + HDSTEPS}
    for s in ALL:
        if s == 'check':
            continue
        if os.path.exists(os.path.join(W, 'done', s)):
            say(f'== {s} (done before)')
            continue
        say(f'== {s}')
        logp = os.path.join(W, 'logs', s + '.log')
        with open(logp, 'wb', buffering=0) as log:
            ok = attempt(lambda l, _: steps[s](l), log, s)
        if not ok:
            fail(f"step '{s}'", logp)
        touch(os.path.join(W, 'done', s))

    say()
    say('Done.')
    std = os.path.join(TOP, 'hk3ds_std.romfs')
    if os.path.isfile(std):
        say(f'On your SD card ({WHERE}):')
        say(f'  SD:/3ds/hk3ds/hk3ds_std.romfs     <- {std}  (the game data)')
        say(f'  SD:/3ds/hk3ds/hk3ds.3dsx          <- {os.path.join(TOP, "hk3ds.3dsx")}  (for the Homebrew Launcher)')
        if os.path.isfile(os.path.join(TOP, 'hk3ds.cia')):
            say(f'  install with FBI                    {os.path.join(TOP, "hk3ds.cia")}')
    hd = os.path.join(TOP, 'hk3ds_hd.romfs')
    if a.hd and os.path.isfile(hd):
        say(f'  SD:/3ds/hk3ds/hk3ds_hd.romfs      <- {hd}  (the HD game data)')
        if os.path.isfile(os.path.join(TOP, 'hk3ds_hd.cia')):
            say(f'  install with FBI                    {os.path.join(TOP, "hk3ds_hd.cia")}')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print('\nStopped. Run the same command again: it carries on from where it stopped.', flush=True)
        sys.exit(130)
