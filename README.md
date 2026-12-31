# Corruption Studio 2.0

**Make glitched Minecraft worlds with RTC, automatically, then browse, compare and play them.**

*Made by Claude Opus 5.5 and Claude Fable 5.2 (Anthropic).*

Corruption Studio does the repetitive part of the RTC Java Corruptor method for you. Over and over, it:

1. Presses RTC's **Blast** button, which corrupts Minecraft's game files.
2. Starts Minecraft with that corrupted game in a fresh copy of your world, and checks it really is the corrupted one.
3. Waits for the terrain to appear and **takes pictures**.
4. Closes the game so the world is saved.
5. **Keeps** the run if it worked, or throws it away and tries again.

You end up with a gallery of corrupted worlds you can look through, compare with the normal game, play, and send to your normal Minecraft.

**Everything used here is free.**

> **New in version 2:** a new window with a gallery, a full-screen viewer and side-by-side comparison; pictures taken in the background (no more pause-menu pictures); runs take about 1 MB instead of 40 MB; Stop always works and no game is ever left running; a watchdog; and one Start file.

---

## Before you start

**What you need**

- A **Windows 10 or 11** PC.
- **Minecraft: Java Edition** owned on your account. Corruption Studio uses the game's files; it does not include or replace the game.
- An internet connection for the first-time downloads.
- About **1.5 GB** of free disk space to start, plus about **15 MB for each run you keep** (the world and its pictures).
- About **45 minutes** the first time, most of it waiting for downloads.

**What is in this folder**

| File | What it is |
|---|---|
| `Start Corruption Studio.bat` | **Double-click this to start.** The first time, it installs what the app needs |
| `README.html` / `README.md` | These instructions (the same text, two formats) |
| `EMERGENCY_STOP.pyw` | The big red safety button (Part 9) |
| `EMERGENCY_STOP_NOW.bat` | The same, instantly, with no window and no questions |
| `Uninstall_Corruption_Studio.pyw` | Removes Corruption Studio with a clickable window (Part 10) |
| `Clean_Up_Old_Version.pyw` | Removes the very old scripts from before Corruption Studio |
| `corruption_studio.py`, `cs_*.py`, `studio\` | The app itself. Keep them all together in this folder |
| `requirements.txt` | The list of Python add-ons the Start file installs |
| `tests\`, `tools\` | For developers: the automated tests and the README builder |

**Safe to know:** Corruption Studio never touches your normal Minecraft or Prism. It keeps its own private copy of the game in `C:\mc_corrupt`. The only time it writes anywhere else is when you press **Send world** (Part 6).

---

## Part 1: Install Python (5 minutes)

Python is the free program that runs Corruption Studio.

1. Go to **https://www.python.org/downloads/** and click the big yellow **Download Python** button.
2. Open the file you downloaded.
3. On the first installer screen, **tick "Add python.exe to PATH"**. This is the single most important click in the whole guide.
4. Click **Install Now**, then **Close**.

---

## Part 2: Install RTC with FileStub and the Java Corruptor (15 minutes)

RTC (the Real-Time Corruptor) is the program that does the corrupting.

1. Download the **RTC Launcher** from **https://redscientist.com/rtc**.
2. Put it in a folder where it can download files, for example `C:\RTC`. **Not** in a OneDrive folder.
3. Open the RTC Launcher and **install FileStub** from it.
4. In the launcher, open the **Package Downloader**, click **PLUGINS**, and download **Java Corruptor**. *The downloader sometimes crashes here; just open it and try again.*

---

## Part 3: Start Corruption Studio (5 minutes)

1. **Extract the zip first.** Right-click `Corruption_Studio.zip`, choose **Extract All...**, then **Extract**. Move the folder somewhere simple, for example `C:\CorruptionStudio`. Avoid OneDrive folders.
2. Double-click **`Start Corruption Studio.bat`**.
3. **The first time**, a black window installs the add-ons the app needs (about 100 MB, a few minutes). Then the app opens and the black window closes. From then on it opens straight away.

> If Windows shows a blue **"Windows protected your PC"** box, click **More info**, then **Run anyway**. The file is a short list of commands you can read in Notepad.

The app opens on the **Setup** page until everything is ready.

---

## Part 4: Setup (one time, about 20 minutes)

The **Setup** page lists the steps. Each one turns **green** when it's done, and the bottom of the side bar says **Ready to run** once they all are.

### 1. Install the game

Pick a **Version** (any release from 1.8 on; `1.20` is a good start, and older versions are explained just below) and click **Install**. It downloads Minecraft into `C:\mc_corrupt` (5 to 15 minutes the first time) and makes **target.jar**, the copy of the game that RTC corrupts.

> If the step ever says **"target.jar is Minecraft 1.21.1, not 1.20: press Reinstall"** (or "target.jar isn't Minecraft 1.8"), the target.jar no longer matches the version the app plays, and every attempt would crash. Press **Reinstall**, then load target.jar into FileStub again (step 3). The app refuses to start until this is fixed.

**Older versions (before 1.20).** Minecraft only learned to open a world straight from the launcher in 1.20. For older versions the app opens the world the way you would: the game starts on its title screen, and the app clicks **Singleplayer**, the world, then **Play Selected World**. The clicks are sent to the game's window, so your mouse doesn't move. Each older version runs from its own game folder (`C:\mc_corrupt\minecraft\older_versions\<version>`), and while it runs, that folder's world list holds only the world being opened, so nothing else can be opened by mistake.

- **Leave the game window alone while it loads.** A click of yours could land on the title screen.
- **Make the template world with that version** (step 2). An older game can't open a world saved by a newer one, and step 2 says so if you pick one.
- Checked on real 1.8: a full attempt (pictures, turned-around pictures, the F3 proof, saving), then Play corrupted and Play clean. Versions 1.9 to 1.19 use the same title screen, but haven't been tried.

### 2. Choose the template world

Every attempt starts from a fresh copy of this world, so it decides the seed and the terrain. Click **Make a new world...**: Minecraft opens. Click **Singleplayer › Create New World**, give it **any name** (and your favourite seed on the World tab), create it, then press **Esc › Save and Quit to Title** and close the game. The new world is picked for you. You can switch worlds in the list at any time.

*Tip: turn **Allow Cheats** on when you create it if you want the camera 180° option (Part 7).*

### 3. Set up RTC and FileStub (by hand)

1. Open **RTC** from the RTC Launcher, then open **FileStub**.
2. Click **Open its folder** in the app and drag **target.jar** onto FileStub's **Quick Load** drop zone.
3. In RTC, click **Custom Layouts** and choose **Load Java Corruptor**. Pick your engine settings.
4. **Don't press any corrupt button yourself.** The app does that.

The step shows whether RTC is running. **Each time you reopen RTC, do this step again**: RTC doesn't remember it.

### 4. Calibrate the Blast button

Put RTC and the app side by side. Click **Calibrate**, read the message, click **OK**, then within 5 seconds rest the mouse on RTC's **Blast Tools › Corrupt** button (not the corrupt button on the far left) and keep it still.

The app remembers the spot **on RTC's own window**, so you can move RTC afterwards. It refuses to save a spot that isn't on RTC.

### 5. Test it (optional, recommended)

Click **Test one blast + launch check**. It presses Blast once and checks that RTC made a new, different jar and that the game would start with it. The game doesn't open. The results appear on the **Log** page.

---

## Part 5: Run

Open the **Run** page, check **Stop after** (for example 5 good runs), and click **Start**. It waits 5 seconds, then works on its own.

What you see:

- **Where the attempt is:** Blast › Launch › Load world › Capture › Save, with the time spent in the current step.
- **The numbers:** attempts, good runs, kept for review, thrown away, success rate, time per attempt, and time left to reach your target.
- **The latest picture** as it's taken.
- **Why attempts failed**, grouped, with a hint when a pattern shows (for example "most attempts crash before the world loads: try a lower intensity in RTC").
- **Recent attempts**: click a kept one to open it in the gallery.

**While it runs** you can mostly keep using your PC: pictures are copied from the game's window in the background, and the game no longer pauses or jumps in front. Two things still take the screen briefly:

- **RTC is brought to the front for each blast.** If RTC accepts a press without the mouse, the mouse never moves; otherwise the app clicks the Blast button with the mouse.
- If Windows can't copy the game's picture in the background on your PC, the app says so once in the Log and brings the game to the front for its pictures from then on.

**To stop:** click **Stop**, press the Stop hotkey (Part 7), or, while the app is clicking with the mouse, slam the mouse into a screen corner. Stop always works: a run that doesn't finish politely within 15 seconds is ended together with its game.

### How it makes sure it ran the corrupted game

Every kept run is proven to have used the corrupted jar, never the clean one. Any check that fails throws the attempt away (twice in a row stops the loop):

| When | What it checks |
|---|---|
| After the blast | RTC really made a new jar, it differs from the clean game, and it's the Minecraft version the app plays |
| Before launching | The game is told to run that jar, and the clean jar isn't loaded |
| In the world | The running game has the corrupted jar open |

---

## Part 6: Your runs (the gallery)

The **Runs** page shows a card for every kept run, with its best picture. **⚠ REVIEW** marks runs that are kept to look at but weren't good runs: the game crashed after reaching the world, or every picture came out black or a loading screen.

- **Search** names, notes and codewords; filter **All / Good / For review / ★ Starred**; pick a **session** (by codeword); sort by date, starred, **most files changed**, or **most different from the clean game**.
- Click a run to see its details: give it a **name**, **★ star** it (or press **S**), write **notes**, see **what happened** if it crashed, and **how many game files were corrupted** (click **show list**; **Get readable names** downloads Mojang's list of real names once, about 9 MB).
- **Look closer** (or double-click, or Enter) opens the viewer:
  - **← →** pictures, **↑ ↓** runs, **scroll** to zoom, **drag** to move, **double-click** to zoom in or fit, **F11** full screen, **Esc** to close. Zoomed in, Minecraft's pixels stay sharp.
  - **Side by side with the clean game** (or **C**) shows the normal game's picture of the same moment next to the run's. For that, take **clean reference pictures** once: **Clean reference...** at the top of the Runs page starts the normal game on your template world for about a minute.
- **▶ Play corrupted** plays the world in the exact corrupted game that made it. **▶ Play clean** plays the same corrupted world, land and all, in the normal, uncorrupted game.
- Either way, what you do is saved into the run when you close the game (or press Stop), so the next Play carries on from where you left off. The first time, the world as the run made it is kept as well: **Put back the original** under the run's details brings it back.
- **Send world...** copies the world into your normal **Minecraft Launcher** saves or any **Prism** instance, under its own name. It warns you if that game runs a different Minecraft version.
- **Save jar...** saves the corrupted game jar, for example for Prism (**Edit instance › Version › Replace Minecraft.jar**, same Minecraft version). Then even new terrain generates corrupted.
- **Delete** removes runs for good, after asking.

**Shrink old runs:** runs made before version 2 still store the whole corrupted jar (about 42 MB each). The **Shrink old runs** button keeps only the game files the blast changed (about 1 MB). Each jar is deleted only after the small version has rebuilt it and every file inside was checked to be identical. Play corrupted works the same afterwards.

---

## Part 7: Settings explained

Everything is saved as you change it. Boxes only accept sensible values.

| Setting | What it does | Suggested |
|---|---|---|
| **Seconds in the world** | How long to stay after the terrain appears. Longer gives more terrain and picture time | 15 to 40 |
| **Stop after / Give up after** | Finish after this many good runs / attempts. 0 means no limit | 5 / 0 |
| **Codeword** | First word of every run name this session, e.g. `crow` in `crow.ash.fern`. Blank picks one each Start | blank |
| **Notes** | Saved with each kept run, e.g. your RTC engine settings | |
| **Screenshots per attempt** | Spread across the time in the world. 0 takes none | 3 |
| **Hide the hotbar** | Pictures without hotbar and crosshair | on |
| **Proof screenshot** | One extra picture with the F3 screen, showing the run's own version name | on |
| **Turn around 180°** | A second set of pictures facing the other way. Needs Allow Cheats in the template world | off |
| **Keep the corruption** | Keeps the changed game files (about 1 MB) so the run can be played corrupted | on |
| **Keep runs that crash after reaching the world** | Kept for review, never counted as good | on |
| **Memory limit** | The most memory the game may use | 2048 MB |
| **Window width / height** | The game window's size, so also the pictures' size | 1280 x 720 |
| **Render distance** | How far the game draws terrain | 16 |
| **Mute the game** | Silence while it runs | your choice |
| **Press without moving the mouse** | Presses RTC's button directly when RTC allows it; otherwise clicks with the mouse | on |
| **Watchdog** | Stops a run if the game uses too much memory, disk space runs low, or the game's log runs away | on |
| **Hotkeys** | Start and Stop from anywhere in Windows (default **Ctrl+Alt+Shift+S** / **Ctrl+Alt+Shift+P**) | |
| **Appearance** | Eight themes, accent colour, fonts, opacity, keep on top | Sunset |

**Tuning the corruption itself (in RTC):** if almost every attempt crashes at startup, lower the intensity. If every run survives and the worlds look normal, raise it. The Run page tells you which.

---

## Part 8: Troubleshooting

| What you see | What to do |
|---|---|
| Double-clicking the Start file says Python isn't installed | Do Part 1 and tick **Add python.exe to PATH** |
| The Start file says installing the add-ons failed | Check your internet connection and run it again. If it keeps failing, copy the red text and ask for help |
| The app opened the **classic window** with a note about PySide6 | The new window's add-on is missing. Close it and run the Start file again |
| Setup step 1 says **target.jar is ... : press Reinstall** | Press **Reinstall**, then drag target.jar into FileStub again |
| **"RTCV: didn't press Blast because the spot is covered by ..."** | Something covers RTC's Blast button, or RTC isn't open. Make sure RTC is open with nothing over its Blast Tools area |
| **"RTCV: RTC's window isn't open"** | Open RTC (with the Java Corruptor layout loaded) |
| **"RTCV: no new .jar appeared"** | Is target.jar loaded in FileStub, and the Java Corruptor layout loaded? Did you calibrate on the **Blast Tools** button? |
| **"RTCV: the blast left the jar identical"** | RTC changed nothing. Raise the intensity or check the engine settings |
| The Log says it **couldn't press Blast without the mouse** | Normal for some RTC versions: it clicks with the mouse instead. You can untick the setting |
| The Log says **Windows couldn't copy the game's picture in the background** | Normal on some PCs: the game comes to the front for its pictures instead |
| Almost every attempt **crashed while starting** | RTC's corruption is too strong: lower the intensity. The reason is in the Log and on the Run page |
| **Broke the game's data (Safe Mode)** | The blast broke data built into the game (1.20 offers "Safe Mode" then). Safe Mode can't fix a broken jar, so the app closes the game at once and tries the next blast. Many of these in a row: lower the intensity |
| Runs marked **No usable pictures** | The game showed only black or a loading screen. Try more **Seconds in the world** or a lower intensity |
| **Watchdog** stopped a run | It says why. The limits are in **Settings › Watchdog** |
| **Play corrupted** is greyed out | That run's corruption wasn't kept ("Keep the corruption" was off) |
| **Leftover files** question when the app starts | Interrupted attempts left temporary copies. Yes deletes them; your runs are never part of it |
| Something else | Copy the end of the **Log** page (**Copy all**), and note what you clicked |

---

## Part 9: Safety: Stop, the watchdog and Emergency Stop

Inside the app, **Stop** always works, and Windows ends the game whenever the app or its background helper ends, however they end. No Minecraft is left running on its own. The **watchdog** (Settings) stops runaway runs by itself.

For a separate safety net, double-click **`EMERGENCY_STOP.pyw`**: a small window that stays on top with a big red button. Pressing it (or **Ctrl + Alt + Shift + X** anywhere) force-stops the app's Minecraft, Corruption Studio and, if ticked, RTC; deletes the current attempt's temporary files; and deletes abnormally huge files in the app's folders. Its watchdog can press the button for you when memory, disk space or file sizes pass its limits.

**`EMERGENCY_STOP_NOW.bat`** does the same instantly, with no window. If your PC is too frozen for anything, press **Ctrl + Shift + Esc** for Task Manager and end `javaw.exe`.

---

## Part 10: Uninstall

Double-click **`Uninstall_Corruption_Studio.pyw`**, tick what to remove, and press **Uninstall selected**. Nothing is deleted before you confirm.

| Item | Default | What it is |
|---|---|---|
| Game files and working area | ticked | `C:\mc_corrupt`: the private game, settings, thumbnails, clean reference pictures |
| Your saved runs | **unticked** | `Documents\MC_Corruptor_Archive`. **This can't be undone** |
| Program files | ticked | This folder's files. Your own files in it are left alone |
| Python add-ons | unticked | PySide6, minecraft-launcher-lib and pyautogui |

It doesn't remove Python, RTC, Prism or your normal Minecraft.

---

## Part 11: Where everything lives

```
C:\mc_corrupt\                       the app's private working area
    minecraft\                       its own copy of the game
        older_versions\1.8\          game folder of each version before 1.20 (its own options)
    filestub\target.jar              the jar you load into FileStub
    settings.json                    your settings
    thumbs\  reference\  ui\         gallery thumbnails, clean pictures, window images (safe to delete)
    worker.log  window_errors.log    details for troubleshooting

Documents\MC_Corruptor_Archive\      your kept runs, one folder each
    2026-11-15_18-11-45_hunt.brook.glacier\
        world\  screenshots\  corruption.patch  console.log  info.json
    failures.log                     one line for every failed attempt
```

**To play a run in your normal game without the app**, use **Send world...** (Part 6), or copy the run's `world` folder into your game's `saves` folder yourself.

---

## Part 12: Good to know

- **Games crash on purpose.** Corrupted game files are unpredictable: crashes, hangs and strange worlds are the expected outcome.
- **The app plays offline.** It starts its private game in single player with no login.
- **The screen stays on during a run.** The app watches the game through its picture, so while a run is going it asks Windows to keep the display on and not start the screen saver (as video players do). If the screen saver or lock screen comes on anyway, the run waits until it's gone instead of failing attempts.
- **Not affiliated.** RTC is made by Redscientist Labs and contributors. Minecraft belongs to Mojang and Microsoft.
- **The old window** is still there if you need it: open a command prompt in this folder and run `py corruption_studio.py --classic`.
- **What has been tested, honestly:** 153 automated tests run the app's real code against a fake RTC and a fake game in a sandbox folder. On this PC, the real game was run through the app: launching, the corrupted-jar checks, Stop, background pictures, the hidden hotbar, the F3 proof picture, Play corrupted and Play clean all worked on 1.20, and a full run plus both Plays worked on 1.8. **Not yet tried with the real RTC:** pressing RTC's Blast button without the mouse (the mouse click is the fallback). Clean reference pictures, Shrink old runs and the readable-names download were tested only in the sandbox.

---

## What's new in 2.0

Version 2 is a rebuild of the first Corruption Studio:

- **A new window that doesn't freeze.** Everything slow runs in a separate process, so the window stays responsive. Stop works within seconds, and ending the app always ends its game too.
- **A gallery of every run.** Thumbnails, search, filters, sessions, stars, names and notes. A viewer with zoom, and side by side with the normal game. What crashed, and which game files were corrupted, in plain words.
- **Play your corrupted worlds.** Play corrupted uses the exact corrupted game; Play clean opens the same corrupted world in the normal game. Both keep what you do, and the original can be put back. Send any world to your normal Minecraft or Prism.
- **Better runs.** Pictures are taken without stealing focus and checked for black or loading screens. Waits adapt to your PC, the Blast press is checked against RTC's window, and 1.20's Safe Mode dead end ends an attempt at once.
- **Much smaller archive.** Runs keep only the changed game files (about 1 MB instead of 42 MB), and Shrink old runs converts older ones safely.
- **Older Minecraft versions** (from 1.8), opened from the title screen automatically.
- **Safer.** A watchdog, leftover clean-up, a screen that stays on during runs, and a check that the jar really is the corrupted one, at every step.

---

## Credits

**Corruption Studio 2.0 was made by Claude Opus 5.5 and Claude Fable 5.2**, AI models by Anthropic, working in Claude Code. RTC is made by Redscientist Labs and contributors. Minecraft belongs to Mojang and Microsoft. Corruption Studio isn't affiliated with any of them.
