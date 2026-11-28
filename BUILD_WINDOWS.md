# Building HK3DS on Windows and sending it to your 3DS over FTP

This guide goes step by step from a Windows 10/11 PC to the game running on a modded 3DS. You install the tools,
convert your copy of Hollow Knight, build the game, and copy it to the 3DS over Wi-Fi with FTP. It is the Windows
version of "Building it" and "Installing" in [README.md](README.md).

The build runs natively on Windows. `tools\build.py` checks which system it's on: on Windows it runs the converters
with your Windows Python, and compiles with devkitPro's own MSYS2 (which has `make`), so you never need to open a
Linux shell.

**What you end up with** (in your `HK3DS` folder)

| File | Size | Where it goes |
|---|---|---|
| `hk3ds_std.romfs` | about 1.4 GB | `SD:/3ds/hk3ds/`: the game data |
| `hk3ds.cia` | under 1 MB | installed with FBI, shows on the HOME Menu |
| `hk3ds.3dsx` | under 1 MB | `SD:/3ds/hk3ds/`: the same game for the Homebrew Launcher (you need this *or* the CIA) |
| `hk3ds_hd.romfs`, `hk3ds_hd.cia` | about 2.1 GB, under 1 MB | optional: the HD version for the New 3DS, New 3DS XL and New 2DS XL |

The first build converts all 480 rooms of the game and takes **hours**. After that, rebuilding after a code change is
quick, and you only send the small `.cia` / `.3dsx` again.

> The files you build contain Hollow Knight's art, music and text, converted from your own copy. Keep them for your
> own console and don't upload them anywhere (see README.md).

## What you need

- A Windows 10 or 11 PC (64-bit).
- **Hollow Knight for PC** from Steam, installed. This guide uses Steam's default folder,
  `C:\Program Files (x86)\Steam\steamapps\common\Hollow Knight`. Change the path if your copy is elsewhere.
- **Free disk space on C:**. The build needs about 15 GB, and the AssetRipper exports need a lot more while you make
  them (step 2 deletes the parts that aren't used). 50 GB free is a comfortable margin.
- A **3DS or 2DS with custom firmware**: Luma3DS, the Homebrew Launcher and FBI, as set up by
  [3ds.hacks.guide](https://3ds.hacks.guide). If you followed that guide, you have all three, plus Universal-Updater.
- The PC and the 3DS on the **same Wi-Fi network**.

What gets installed:

| What | What for |
|---|---|
| Python 3.8 or newer, with numpy, Pillow, PyYAML and cryptography | the converters |
| [ffmpeg](https://ffmpeg.org) | sound and music |
| [devkitPro](https://github.com/devkitPro/installer/releases) with "3DS Development" | the 3DS compiler and libraries, and its own MSYS2 with `make` |
| [makerom](https://github.com/3DSGuy/Project_CTR/releases) and [bannertool](https://github.com/carstene1ns/3ds-bannertool/releases) | make the `.cia` |
| [AssetRipper](https://github.com/AssetRipper/AssetRipper/releases) | exports the game's files from your Hollow Knight install |
| [WinSCP](https://winscp.net) (optional) | an FTP client you drag files into |
| [ftpd](https://github.com/mtheall/ftpd), on the 3DS | an FTP server, so the PC can copy files to the SD card over Wi-Fi |

The commands below are for **PowerShell** (Start menu → type `PowerShell`).

---

## 1. Install the tools

1. **Python.** Run `python --version`. If it shows 3.8 or newer, you have it. If not, install it with
   `winget install Python.Python.3.13`, then open a new PowerShell window. Then add the packages the converters use:
   ```powershell
   python -m pip install numpy pillow pyyaml cryptography
   ```
2. **ffmpeg:**
   ```powershell
   winget install Gyan.FFmpeg
   ```
   Open a new PowerShell window afterwards. `ffmpeg -version` should then print its version.
3. **devkitPro.** Download `devkitProUpdater-3.0.3.exe` from
   [devkitPro's installer releases](https://github.com/devkitPro/installer/releases) and run it. When it asks what to
   install, tick **3DS Development**, and keep its folder, `C:\devkitPro` (the path must not have spaces). It
   downloads everything, so it takes a while. When it's done, open a new PowerShell window.

   The installer also puts `C:\devkitPro\msys2\usr\bin` at the front of Windows' PATH, so a few commands in new
   windows (`find`, `sort`, ...) become the Unix versions. That's devkitPro's normal setup.
4. **makerom and bannertool**, which turn the program into a `.cia` (without them you only get the `.3dsx`). They go
   in devkitPro's `tools\bin` folder:
   ```powershell
   $bin = "C:\devkitPro\tools\bin"
   Invoke-WebRequest https://github.com/3DSGuy/Project_CTR/releases/download/makerom-v0.19.0/makerom-v0.19.0-win_x86_64.zip -OutFile $env:TEMP\makerom.zip
   Expand-Archive $env:TEMP\makerom.zip $bin -Force
   Invoke-WebRequest https://github.com/carstene1ns/3ds-bannertool/releases/download/1.2.3/bannertool-1.2.3-windows.zip -OutFile $env:TEMP\bannertool.zip
   Expand-Archive $env:TEMP\bannertool.zip $env:TEMP\bannertool -Force
   Copy-Item $env:TEMP\bannertool\bannertool-1.2.3-windows\bannertool.exe $bin
   ```
   If that says access is denied, run PowerShell as administrator. You can also unzip the two downloads yourself and
   copy `makerom.exe` and `bannertool.exe` into `C:\devkitPro\tools\bin`. (Older instructions link to
   `Steveice10/bannertool`, which no longer exists; `carstene1ns/3ds-bannertool` is the maintained copy.)
5. **Long paths (recommended).** Windows normally limits paths to 260 characters, and Python can't open longer ones.
   Some files deep in the game export can come close to that limit. To lift it, run this once in PowerShell
   *as administrator*:
   ```powershell
   New-ItemProperty -Path HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem -Name LongPathsEnabled -Value 1 -PropertyType DWord -Force
   ```
   If you skip this, the build's check tells you whether any path in your export is too long.

## 2. Export the game

1. Download **`AssetRipper_win_x64.zip`** from [AssetRipper's releases](https://github.com/AssetRipper/AssetRipper/releases)
   (the menu names below are from version 2.0.0). Unzip it into a folder of its own, for example
   `C:\Tools\AssetRipper`, and run **`AssetRipper.GUI.Free.exe`**. If Windows SmartScreen stops it, click
   **More info → Run anyway**. A console window opens, and AssetRipper appears in your web browser. Leave the console
   window open while you use it.
2. **Don't change anything in Settings.** The defaults are what the converters need: PNG textures, YAML sprites, and
   the game's scripts decompiled to C#.
3. **File → Open Folder**, and choose the game's data folder:
   ```
   C:\Program Files (x86)\Steam\steamapps\common\Hollow Knight\hollow_knight_Data
   ```
   Wait until it has finished loading (a few minutes).
4. **Export → Export All Files.** In the path box, type a folder called `hkdata\_unity` **next to your `HK3DS` folder**,
   for example `C:\Users\<you>\Documents\GitHub\hkdata\_unity`. Leave **Create Subfolder** unticked, and click
   **Export Unity Project**. Wait for **Export Complete!**. This one takes a while.
5. **Export → Export All Files** again. This time type `...\hkdata\_primary` (same place, `_primary` instead of
   `_unity`) and click **Export Primary Content**. Wait for **Export Complete!**.

> ⚠️ AssetRipper **deletes everything in the export folder** before it writes. Always give it a new, empty folder,
> and a different one for each export, or the second export erases the first.

6. Put the parts the converters use where they look for them. In PowerShell, in your `HK3DS` folder:
   ```powershell
   cd $HOME\Documents\GitHub\HK3DS            # your HK3DS folder
   $hk = "..\hkdata"
   Move-Item "$hk\_unity\ExportedProject\Assets" "$hk\ex"
   Copy-Item "$hk\ex\Scripts\Assembly-CSharp" "$hk\Assembly-CSharp" -Recurse
   New-Item -ItemType Directory "$hk\hs" | Out-Null
   Move-Item "$hk\_primary\Assets\Texture2D" "$hk\hs\Texture2D"
   Remove-Item "$hk\_unity", "$hk\_primary" -Recurse -Force      # the rest of the exports isn't used
   ```
   Moving within one drive is instant. When you're done, `hkdata` looks like this:
   ```
   hkdata\
     ex\               everything that was in _unity\ExportedProject\Assets\
                       (Scenes, GameObject, MonoBehaviour, Texture2D, Sprite, AudioClip, Font, Resources, Scripts, ...)
     Assembly-CSharp\  the game's scripts
     hs\Texture2D\     every texture as a .png (from the Primary Content export)
   ```
   If you keep `hkdata` somewhere else, tell the build where: `$env:HKDATA = "D:\somewhere\hkdata"`.

## 3. Build

1. **Check** that everything is in place:
   ```powershell
   cd $HOME\Documents\GitHub\HK3DS
   python tools\build.py --check
   ```
   The first line shows the system and where it looks for the export. Each item should say `ok`, and the last line
   should be `All requirements found.` If something is marked `MISSING`, the line says how to fix it; see also
   [Troubleshooting](#troubleshooting). With long paths off, the first check measures every path in the export once;
   that takes a little while.

2. **Build:**
   ```powershell
   python tools\build.py --jobs 10          # the standard version
   python tools\build.py --hd --jobs 10     # or: the standard version and the HD one
   ```
   - `--jobs N` converts N rooms at once. Each one needs 1 to 2 GB of memory, so use about one job per 3 GB of RAM:
     10 on a 32 GB PC, 5 on a 16 GB one.
   - The first build takes **hours**. Leave the window open, and keep the PC from going to sleep
     (Settings → System → Power).
   - It runs faster if Windows Security doesn't scan every file it writes: Windows Security → Virus & threat
     protection → Manage settings → Exclusions, and add the `HK3DS` and `hkdata` folders. That's optional, and only
     for folders you trust.
   - If a step fails, the build stops and shows the end of that step's log (`work\logs\<step>.log`). Fix the problem
     and run **the same command again**: it carries on from where it stopped, and rooms it already converted aren't
     redone.
   - You can build the standard version now and HD later: running with `--hd` afterwards only does the HD steps.
   - The `lookups` step finds the music and ambience cues, state machine templates, glow materials and a few sprites in
     *your* export (AssetRipper gives assets new IDs on every export, so the repository's copies don't fit it). If the
     build says some tables are incomplete, read the `WARNING` lines in `work\logs\lookups.log`.

3. When it prints **Done.**, the files are in your `HK3DS` folder, and it lists where each one goes on the SD card.

## 4. Prepare the 3DS (once)

1. **Sound** needs `SD:/3ds/dspfirm.cdc`. If you don't have it, open the Rosalina menu (**L + Down + SELECT**) and
   choose **Miscellaneous options → Dump DSP firmware**.
2. **Install ftpd**, the FTP server, in one of these ways:
   - **Universal-Updater**: search for `ftpd` and install it.
   - **FBI → Remote Install → Scan QR Code**: point the camera at the QR code on [ftpd's GitHub page](https://github.com/mtheall/ftpd).
   - With an SD card reader: copy `ftpd.3dsx` from [its releases](https://github.com/mtheall/ftpd/releases) to
     `SD:/3ds/` and start it from the Homebrew Launcher.
3. **Space on the SD card:** about 1.5 GB for the standard version, plus 2.1 GB for HD.
4. **If HK3DS was on this 3DS before** (a release or an update zip):
   - Delete `SD:/3ds/hk3ds/patch/`. An update's files in there would be used instead of the data you built.
   - Delete the folders `000400000F4C3D00` and `000400000F4C3E00` in `SD:/luma/titles/` if they exist.
   - Keep the rest of `SD:/3ds/hk3ds/`: your saves are in there.

## 5. Send the files to the 3DS

### Start ftpd

Start **ftpd** on the 3DS: from the HOME Menu, or from the Homebrew Launcher if you used the `.3dsx`. The top screen
shows its address, something like `192.168.1.42:5000`. That's the 3DS's IP address and the port; note them both.

While files are copying:
- Keep the 3DS open. Closing it puts it to sleep, and the Wi-Fi drops.
- Plug in the charger for the big file. **SELECT** turns the screen off to save battery.
- When everything has arrived, press **START** to quit ftpd.

> The data file is big and the 3DS's Wi-Fi is slow, so sending `hk3ds_std.romfs` can take an hour or so. If you have
> an SD card reader, copying that one file with the card in the PC is much faster. FTP is best for the small
> `.cia` / `.3dsx`, which is what you'll send again after each rebuild.

### What goes where

| File (in your `HK3DS` folder) | Path on the SD card | Notes |
|---|---|---|
| `hk3ds_std.romfs` | `/3ds/hk3ds/hk3ds_std.romfs` | required; the name must be exactly this |
| `hk3ds.cia` | `/cias/` (any folder works) | install it with FBI (step 6) |
| `hk3ds.3dsx` | `/3ds/hk3ds/hk3ds.3dsx` | instead of the CIA: starts from the Homebrew Launcher |
| `hk3ds_hd.romfs` | `/3ds/hk3ds/hk3ds_hd.romfs` | HD only; the same folder as the standard data, not one of its own |
| `hk3ds_hd.cia` | `/cias/` | HD only; install it with FBI |

Both versions look for their data file in `/3ds/hk3ds/`, and keep their saves, settings and log there, so they share
your saves. A `.3dsx` can be in any folder under `/3ds/`, but the `.romfs` files can't: in another folder the game
says its data is missing.

### Option A: WinSCP (drag and drop)

1. Install it: `winget install WinSCP.WinSCP`, or download it from [winscp.net](https://winscp.net).
2. In WinSCP's **Login** window, set:
   - **File protocol:** FTP
   - **Encryption:** No encryption
   - **Host name:** the 3DS's IP, for example `192.168.1.42`
   - **Port number:** the port ftpd shows (5000)
   - Tick **Anonymous login**.

   Click **Save** (so next time it's one click), then **Login**.
3. The right side is the 3DS's SD card. Open the `3ds` folder. If there's no `hk3ds` folder in it, make one (**F7**),
   then open it.
4. On the left side, go to your `HK3DS` folder. Drag `hk3ds_std.romfs` to the right side, and also `hk3ds.3dsx` if you
   want the Homebrew Launcher version.
5. On the right side, go back to the top of the SD card (`/`). Make a `cias` folder if there isn't one, and drag
   `hk3ds.cia` into it.
6. When the transfers have finished, check that `hk3ds_std.romfs` has the same size on both sides. A cut-off upload
   leaves a shorter file, and the game won't find its data.

Send one file at a time: the 3DS can only handle a few connections at once.

### Option B: curl (no clicking; handy for repeated tests)

Windows comes with `curl.exe`. In PowerShell, in your `HK3DS` folder:

```powershell
$ip = "192.168.1.42"                                   # the IP that ftpd shows
curl.exe --disable-epsv --ftp-create-dirs -T hk3ds_std.romfs "ftp://${ip}:5000/3ds/hk3ds/"
curl.exe --disable-epsv --ftp-create-dirs -T hk3ds.3dsx      "ftp://${ip}:5000/3ds/hk3ds/"
curl.exe --disable-epsv --ftp-create-dirs -T hk3ds.cia       "ftp://${ip}:5000/cias/"
```

- Type `curl.exe`, not `curl`: in Windows PowerShell, `curl` is another command.
- `--ftp-create-dirs` makes any folders that are missing.
- `--disable-epsv` is there because ftpd only supports the older PASV passive mode.
- To check that a file arrived whole, compare the `Content-Length` from
  `curl.exe --disable-epsv -sI "ftp://${ip}:5000/3ds/hk3ds/hk3ds_std.romfs"` with the file's size on the PC
  (`(Get-Item hk3ds_std.romfs).Length`).

## 6. Install and play

- **The CIA** (recommended; it gets an icon on the HOME Menu). Quit ftpd (START), open **FBI**, go to
  **SD → cias → hk3ds.cia → Install and delete CIA**, and confirm with **A**. *Hollow Knight 3DS* then shows on the
  HOME Menu. Installing a newer CIA later replaces the old one, and your saves stay.
- **The `.3dsx`** (standard version only). Open the Homebrew Launcher and start *Hollow Knight 3DS*. The HD version
  needs its CIA, because it needs the New 3DS's full 124 MB of memory.

You can also install the CIA without FTP, with the repository's QR installer. Double-click
`install\Install with FBI (QR).bat` (it serves the `hk3ds.cia` in your `HK3DS` folder; let Python through the firewall
if Windows asks), then scan the QR code with **FBI → Remote Install → Scan QR Code**.

## 7. Testing your changes

After the first build, you only redo the part you changed. In your `HK3DS` folder:

| You changed | Rebuild | Send to the 3DS |
|---|---|---|
| the game's code (`source\`) | `python tools\build.py --make cia`: rebuilds `hk3ds.3dsx` and `hk3ds.cia` (HD: `--make HD=1 cia`) | just the `.cia` or `.3dsx` (under 1 MB) |
| the converters (`tools\`) | `python tools\build.py --from <step> --jobs 10`: redoes that step and everything after it, including the compile. `python tools\build.py --list` lists the steps. | the data file again, plus the CIA |
| files in `romfs\` directly | `python tools\build.py --make data`: rebuilds `hk3ds_std.romfs` (HD: `--make HD=1 data`) | the data file again |

`--make` runs `make` through devkitPro's MSYS2 for you. You can also open **MSYS2** from devkitPro's Start-menu folder
and run `make cia` there yourself.

Some shortcuts:

- **Run a `.3dsx` without copying it.** In the Homebrew Launcher, press **Y**: it waits for a program over the network
  and shows its IP. Then, in PowerShell:
  ```powershell
  C:\devkitPro\tools\bin\3dslink.exe -a 192.168.1.42 hk3ds.3dsx
  ```
  The game starts straight away. The data file still has to be on the SD card.
- **Read the game's log** after a test. Start ftpd, then:
  ```powershell
  curl.exe --disable-epsv "ftp://${ip}:5000/3ds/hk3ds/log.txt"
  ```
  The log records memory at boot, every room load and any allocation failures. `log_prev.txt` has the run before.
- README.md's "Testing without a 3DS" (the PC stand-in in `host\`) needs gcc and pthreads, so it's still a Linux
  thing: run it in WSL if you want it (see the last section).

## Troubleshooting

| Problem | What to do |
|---|---|
| `python` is not recognized | Install Python (step 1) and open a new PowerShell window. |
| `--check`: a Python package is missing | `python -m pip install <package>`, with the same `python` you start the build with. |
| `--check`: devkitPro is missing | Install it (step 1). The build finds it in `C:\devkitPro`, or wherever its installer put it. |
| `--check`: makerom or bannertool `not found` | Put `makerom.exe` and `bannertool.exe` in `C:\devkitPro\tools\bin` (step 1). |
| `--check`: `paths under 260 characters` is missing | Turn on long paths (step 1), then open a new PowerShell window. Or move `hkdata` to a shorter folder and set `$env:HKDATA` to it. |
| `--check`: an `ex/...` folder is missing | The Unity project export isn't in `hkdata\ex` (step 2). `dir ..\hkdata\ex` should list Scenes, GameObject, MonoBehaviour, Texture2D, Sprite, AudioClip, Font, Resources, Scripts and more. |
| `--check`: `hs/Texture2D/atlas0_325.png` is missing | `hs\Texture2D` has to be the **Primary Content** export's `Assets\Texture2D` folder. If that's right and only this file is missing, your export names files differently from the one the tools were made with (another game or AssetRipper version). That file is the Knight's sprite atlas. Find the `atlas0_*.png` that shows the Knight's animation frames and copy it to that name. |
| `--check`: the repository path has spaces | `make` can't build in a folder whose path has spaces. Move the `HK3DS` folder. |
| A room or step fails | Read its log: `work\logs\<step>.log`, or with `--jobs`, `work\logs\<step>\<room>.log`. Fix it and run the same command again. |
| The build says the lookup tables changed | You re-exported the game (or updated the repository) after converting rooms: run `python tools\build.py --from objects --jobs 10` so every room uses the new tables. |
| Rooms fail with `MemoryError`, or the PC becomes unresponsive | Too many jobs for the memory: use a lower `--jobs`. |
| The build is very slow | Use `--jobs`, and add the folders as Windows Security exclusions (step 3). |
| WinSCP or curl can't connect | Check that the 3DS and the PC are on the same Wi-Fi, that the IP and port are exactly as ftpd shows, and that you're using plain FTP (no encryption). ftpd must still be running and the 3DS awake. A VPN on the PC can block connections to local devices. |
| WinSCP warns it couldn't set a file's timestamp or permissions | The file was still copied: ftpd just doesn't support setting those. Turn off **Preserve timestamp** in the transfer settings to stop the warning. |
| The 3DS says "The game data is missing" | The file must be exactly `SD:/3ds/hk3ds/hk3ds_std.romfs` (`hk3ds_hd.romfs` for HD) and complete. Compare its size with the PC's copy. |
| No sound | `SD:/3ds/dspfirm.cdc` is missing (step 4). |
| HD: art missing or popping in, and line 2 of `SD:/3ds/hk3ds/log.txt` says `low memory` | Turn off Luma3DS's **New 3DS CPU** setting: hold SELECT while turning the 3DS on. |

## Building in WSL instead

The build also runs in Ubuntu inside WSL, with README.md's Linux steps. If you go that way:
- use Ubuntu 24.04 (the Linux makerom and bannertool need its newer glibc);
- clone the repository inside Ubuntu rather than building the Windows checkout through `/mnt/c`, which is much
  slower;
- put `hkdata` inside Ubuntu too.

## Quick reference

Once everything is set up, the usual loop after changing code is:

```powershell
cd $HOME\Documents\GitHub\HK3DS
python tools\build.py --make cia                     # HD: --make HD=1 cia
$ip = "192.168.1.42"                                 # start ftpd on the 3DS first
curl.exe --disable-epsv --ftp-create-dirs -T hk3ds.cia "ftp://${ip}:5000/cias/"
# on the 3DS: START to quit ftpd, then FBI → SD → cias → hk3ds.cia → Install and delete CIA
```
