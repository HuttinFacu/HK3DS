#!/usr/bin/env python3
"""Run HK3DS in the Azahar emulator with no window, on Windows or Linux: scripted buttons, screenshots, and video with
sound. tools/emu/hkrec.c drives Azahar's libretro core (software renderer).

  python tools/emu/run_emu.py OUT [options]          everything the run makes goes into the folder OUT (emptied first)
    --script "350:;1:A;60:;1:A;2400:;300:RIGHT"   the buttons, as frames:KEYS segments (KEYS: A B X Y L R START SELECT UP
                                            DOWN LEFT RIGHT, joined with +). Default: 600 frames of nothing.
                                            350:;1:A;60:;1:A is Start Game, then New Game in the first slot (the HD
                                            title menu is ready about frame 300, the standard one about 150); King's
                                            Pass is playable about 2000 frames later.
    --shots 300,600   screenshots at these frames (OUT/e00300.png ...); --every N: also one every N frames
    --start "Room x y [options]"   a new game starts there (SD:/3ds/hk3ds/test_start.txt: x -1 for the room's entry,
                                   options such as boxes, pd:hasDash)
    --save FILE       start with this save file in slot 1
    --rec             record OUT/rec.mp4 with its sound; --rec-from F starts at frame F, --rec-len N records N frames
                      from the first one the room shows after F (skips the load's black screen)
    --hd              the HD version (hk3ds_hd.3dsx, hk3ds_hd.romfs); --old-3ds: an Old 3DS (64 MB)
    --res N           the picture N times the 3DS's size (--res 2 shows HD's 800 columns one to one)
  OUT also gets emu_log.txt (the emulator) and game_log.txt (the game's SD:/3ds/hk3ds/log.txt).

Each run starts from a clean emulated SD card (work/emu/saves/Azahar/sdmc): the game data file linked in, the
dspfirm.cdc of Azahar's own SD card (else a placeholder, enough for its HLE sound), no saves or settings.
Needs: the core, AZAHAR_CORE (default: the azahar_libretro.dll/.so built in ../azahar/build-libretro), Azahar's
source for libretro.h (AZAHAR_SRC, default ../azahar), and a C compiler for hkrec, built into work/emu the first time
(Visual Studio's on Windows, cc on Linux). tools/emu/azahar-wide-mode.patch on that source shows HD's 800px screen."""
import argparse, glob, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(TOP, 'tools'))
import hkplatform as P

W = os.path.join(TOP, 'work', 'emu')
WIN = P.IS_WINDOWS


def azahar_src():
    d = os.environ.get('AZAHAR_SRC') or os.path.join(os.path.dirname(TOP), 'azahar')
    return d if os.path.isdir(d) else None


def core_path():
    p = os.environ.get('AZAHAR_CORE')
    if p:
        return p if os.path.isfile(p) else None
    src = azahar_src()
    if not src:
        return None
    hits = glob.glob(os.path.join(src, 'build-libretro', '**', 'azahar_libretro.' + ('dll' if WIN else 'so')), recursive=True)
    return max(hits, key=os.path.getmtime) if hits else None


VSWHERE = os.path.join(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'), 'Microsoft Visual Studio',
                       'Installer', 'vswhere.exe')


def vcvars():
    """Visual Studio's vcvars64.bat (sets up its C compiler), or None"""
    vswhere = VSWHERE
    if not os.path.isfile(vswhere):
        return None
    r = subprocess.run([vswhere, '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                        '-property', 'installationPath'], capture_output=True, text=True)
    p = os.path.join(r.stdout.strip(), 'VC', 'Auxiliary', 'Build', 'vcvars64.bat')
    return p if r.stdout.strip() and os.path.isfile(p) else None


def frontend():
    """work/emu/hkrec(.exe), compiled again when hkrec.c or emu_compat.h is newer"""
    exe = os.path.join(W, 'hkrec.exe' if WIN else 'hkrec')
    src = os.path.join(HERE, 'hkrec.c')
    newest = max(os.path.getmtime(p) for p in (src, os.path.join(HERE, 'emu_compat.h')))
    if os.path.isfile(exe) and os.path.getmtime(exe) >= newest:
        return exe
    inc = os.path.join(azahar_src() or '', 'externals', 'libretro-common', 'libretro-common', 'include')
    if not os.path.isfile(os.path.join(inc, 'libretro.h')):
        sys.exit(f"libretro.h not found in {inc}: set AZAHAR_SRC to Azahar's source folder")
    os.makedirs(W, exist_ok=True)
    print('compiling hkrec', flush=True)
    if WIN:
        vc = vcvars()
        if not vc:
            sys.exit("Visual Studio's C compiler (Desktop development with C++) wasn't found")
        # (one string: cmd /s /c "..." keeps the inner quotes as they are; the .obj lands in work/emu; vcvars64.bat
        # looks for vswhere.exe on the PATH)
        line = (f'"{os.environ.get("ComSpec", "cmd.exe")}" /d /s /c ""{vc}" >nul && cl /nologo /O2 /std:c11 /W3 '
                f'/D_CRT_SECURE_NO_WARNINGS /D_CRT_NONSTDC_NO_WARNINGS /I"{inc}" "{src}" /Fe:"{exe}""')
        env = dict(os.environ, PATH=os.path.dirname(VSWHERE) + os.pathsep + os.environ.get('PATH', ''))
        r = subprocess.run(line, cwd=W, env=env)
    else:
        r = subprocess.run(['cc', '-O2', '-std=gnu11', '-I', inc, src, '-o', exe, '-ldl'], cwd=W)
    if r.returncode or not os.path.isfile(exe):
        sys.exit('compiling hkrec failed')
    return exe


def link_or_copy(src, dst):
    """the game data file into the emulated SD card: a hard link (instant, no extra space), else a copy"""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def dspfirm():
    """the DSP firmware for the emulated SD card: DSPFIRM, else the one on Azahar's own SD card, else None"""
    own = (os.path.join(os.environ.get('APPDATA', ''), 'Azahar', 'sdmc', '3ds', 'dspfirm.cdc') if WIN else
           os.path.expanduser('~/.local/share/azahar-emu/sdmc/3ds/dspfirm.cdc'))
    for p in (os.environ.get('DSPFIRM'), own):
        if p and os.path.isfile(p):
            return p
    return None


def prepare_sd(a):
    sd = os.path.join(W, 'saves', 'Azahar', 'sdmc')
    hk = os.path.join(sd, '3ds', 'hk3ds')
    shutil.rmtree(hk, ignore_errors=True)        # saves, settings, logs and test files of the last run
    os.makedirs(hk)
    data = 'hk3ds_hd.romfs' if a.hd else 'hk3ds_std.romfs'
    if not os.path.isfile(os.path.join(TOP, data)):
        sys.exit(f'{data} not found in {TOP}: build the game first (tools/build.py)')
    link_or_copy(os.path.join(TOP, data), os.path.join(hk, data))
    fw = os.path.join(sd, '3ds', 'dspfirm.cdc')
    if not os.path.isfile(fw):           # ndspInit needs it to exist; Azahar's HLE sound doesn't run it
        src = dspfirm()
        if src:
            shutil.copyfile(src, fw)
        else:
            with open(fw, 'w', newline='\n') as f:
                f.write('Placeholder: Azahar HLE sound does not run DSP firmware.\n')
    if a.start:
        with open(os.path.join(hk, 'test_start.txt'), 'w', newline='\n') as f:
            f.write(a.start + '\n')
    if a.save:
        shutil.copyfile(a.save, os.path.join(hk, 'save1.dat'))
    return hk


def mux_sound(out, rate, ffmpeg):
    """rec.mp4 (video) + rec.s16 (the sound, raw) -> rec.mp4 with sound"""
    v, s = os.path.join(out, 'rec.mp4'), os.path.join(out, 'rec.s16')
    if not (os.path.isfile(v) and os.path.isfile(s) and os.path.getsize(s) and rate and ffmpeg):
        return
    both = os.path.join(out, 'rec_sound.mp4')
    r = subprocess.run([ffmpeg, '-loglevel', 'error', '-y', '-i', v, '-f', 's16le', '-ar', str(rate), '-ac', '2', '-i', s,
                        '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest', both])
    if r.returncode == 0:
        os.replace(both, v)
        os.remove(s)


def main():
    ap = argparse.ArgumentParser(prog='run_emu.py', description=__doc__.split('\n\n')[0])
    ap.add_argument('out')
    ap.add_argument('--script', default='600:')
    ap.add_argument('--shots', default='')
    ap.add_argument('--every', type=int, default=0)
    ap.add_argument('--start')
    ap.add_argument('--save')
    ap.add_argument('--rec', action='store_true')
    ap.add_argument('--rec-from', type=int, default=0)
    ap.add_argument('--rec-len', type=int, default=0)
    ap.add_argument('--hd', action='store_true')
    ap.add_argument('--old-3ds', action='store_true')
    ap.add_argument('--res', type=int, default=1)
    a = ap.parse_args()

    out = os.path.abspath(a.out)
    if os.path.exists(os.path.join(out, '.git')) or out in (TOP, os.path.dirname(TOP)):
        sys.exit(f'{out}: not emptying that folder')
    core = core_path()
    if not core:
        sys.exit("Azahar's libretro core wasn't found: build it (Azahar's build-hk3ds.cmd libretro), or set AZAHAR_CORE")
    game = os.path.join(TOP, 'hk3ds_hd.3dsx' if a.hd else 'hk3ds.3dsx')
    if not os.path.isfile(game):
        sys.exit(f'{game} not found: build it (python tools/build.py --make{" HD=1" if a.hd else ""})')
    exe = frontend()
    ffmpeg = P.ffmpeg()
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    hk = prepare_sd(a)

    env = dict(os.environ, HK_EMUDIR=W, HK_SCRIPT=a.script)
    if ffmpeg:
        env['FFMPEG'] = ffmpeg
    if a.shots:
        env['HK_SHOTS'] = a.shots
    if a.every:
        env['HK_EVERY'] = str(a.every)
    if a.old_3ds:
        env['HK_EMU_O3DS'] = '1'
    if a.res > 1:
        env['HK_EMU_RES'] = str(a.res)
    if a.rec:
        if not ffmpeg:
            sys.exit('--rec needs ffmpeg')
        env.update(HK_REC=os.path.join(out, 'rec'), HK_REC_FROM=str(a.rec_from))
        if a.rec_len:
            env['HK_REC_LEN'] = str(a.rec_len)
    print(f'running {os.path.basename(game)} in {os.path.basename(core)}', flush=True)
    with open(os.path.join(out, 'emu_log.txt'), 'w', encoding='utf-8', errors='replace') as log:
        r = subprocess.run([exe, core, game, out], env=env, stdout=log, stderr=subprocess.STDOUT)
    emu_log = open(os.path.join(out, 'emu_log.txt'), encoding='utf-8', errors='replace').read()

    from PIL import Image
    for p in sorted(glob.glob(os.path.join(out, '*.ppm'))):
        Image.open(p).save(p[:-4] + '.png')
        os.remove(p)
    m = re.search(r'sound ([\d.]+) Hz', emu_log)
    mux_sound(out, round(float(m.group(1))) if m else 0, ffmpeg)
    if os.path.isfile(os.path.join(hk, 'log.txt')):
        shutil.copyfile(os.path.join(hk, 'log.txt'), os.path.join(out, 'game_log.txt'))
    made = sorted(f for f in os.listdir(out))
    print(f'exit {r.returncode}; in {out}: ' + ', '.join(made))
    return r.returncode


if __name__ == '__main__':
    sys.exit(main())
