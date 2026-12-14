# ✂ Take Cutter

**Record yourself in one long take. Take Cutter cuts out the silences, the false starts and the retakes, and keeps your best version of each line.**

You talk to the camera, glance at your notes, try a line quietly, then say it properly (maybe two or three times). Take Cutter listens to the recording, finds every line you said, keeps the **last complete take** of each one and cuts everything else. You check the result, change anything you like, and export one finished video at the same quality as your original.

- **Everything stays on your computer.** No account, no sign-in, no fees, nothing is uploaded anywhere.
- **Your original video is never changed.** The finished video is saved next to it as *"name - cut.mp4"*.
- **Works with iPhone videos:** upright or sideways, 4K, 60 fps and HDR stay as they are.
- English speech only, for now. Windows 10 and 11 (64-bit).

![Your lines and the clip timeline](docs/5-timeline.png)

---

## Install (the easy way)

1. Go to the **[Releases page](https://github.com/johntsunami/take-cutter/releases)** and download **`Take-Cutter-Setup-….exe`** (about 600 MB, because everything is included inside).
2. Double-click it.
   - Windows may show a blue box saying *"Windows protected your PC"*. That's because this is a small free app without a paid publisher certificate. Click **More info**, then **Run anyway**.
3. Click **Install**. That's it. There's nothing else to install, and no account to make.

You'll find **Take Cutter** on your desktop and in the Start menu, with a scissors icon.

To remove it later: **Settings → Apps → Installed apps → Take Cutter → Uninstall**.

### Updates

From version 0.3 on, Take Cutter updates itself. When it opens, it asks GitHub whether a newer version exists (only the version list is fetched; nothing about you or your videos is sent). If there is one, a green bar says so: click **Update now** and Take Cutter downloads it (about 630 MB), checks it's the genuine file, closes, installs it, and opens again by itself in about a minute. You can also click **Check for updates** at the bottom of the start screen. Nothing installs without your click.

Have version 0.1 or 0.2? Download the newest installer from the Releases page once, the usual way. After that, the button does it.

---

## How to use it

1. **Open your video.** Drag an mp4 or mov file into the window, or click **Choose a video…**. Recordings up to about an hour are fine.
   - *Optional:* if you have a script, paste it in. It's only used to match your lines better and isn't needed.
2. **Wait while it listens.** It works out every word you said and when you said it. This happens on your computer: a 10-minute video takes roughly 1 to 3 minutes, depending on the computer.
3. **Check your lines.** Each row is one line it kept.
   - Press **▶** to hear it.
   - Rows marked **Please check** are ones it wasn't sure about.
   - **Other takes** lets you pick a different take of that line instead.
   - **Remove** drops a line, and **Bring back** returns it.
4. **Use the clip timeline** at the bottom. Each block is one clip of your finished video.
   - **▶ Play** (or the space bar, whatever you clicked last) plays and pauses the finished video without exporting. **⏮ Start** (or the Home key) goes back to the beginning.
   - Click a clip and press **Delete**, or right-click it and choose **Delete**. The clips either side join up.
   - Made a mistake? Click **Undo** (or press Ctrl+Z).
5. **Choose the pause between sentences** with the slider (60 ms is the usual setting; it goes down to 10 ms for very tight cuts), and press **▶ Hear this pause** to try it. Short pauses in the middle of a sentence are left alone; a silence longer than about a second is shortened too.
6. **Fine-tune on the timeline at the bottom.** Drag a clip's left or right edge to trim dead space. Each clip shows its **sound wave**, so you can see where your words start and stop; press **+** to zoom in for precise trims (or hold **Ctrl** and turn the mouse wheel), and **Fit** to see the whole video again. The red line shows where you are: click the strip above the clips (or drag the red line) to move it; drag it past the left or right edge and the timeline scrolls to the start or the end, press **▶ Play** / **⏸ Pause** to watch from there, and press **✂ Split here** (or **S**) to cut a clip in two, so you can delete one part. To choose several clips, Ctrl+click them, or press and drag along the dotted strip just above the clips (or the space below them). Need more room? Drag the grey bar on top of the timeline up to make it taller. Everything can be undone (Ctrl+Z).
7. **Camera moves (optional).** Press **✨ Mix for me** and every clip gets a zoom or a slow push-in aimed at your face, with variety, like a pro edit (**🔀 Shuffle** for a different mix). Or **right-click any clip** (or choose several and right-click them): the menu's **Zoom** list has every camera move (close-ups, off-centre with your face on the left or right, slow push-in and pull-out, push in or pull out then hold, jump closer halfway, push in and back out, and slow drifts left, right, up or down), and its **Depth** slider sets how far each one zooms (up to 200%; past about 130% the picture gets a little softer). The same list and slider are beside the video too. Tick **Keep zooms matched** if you'd rather every clip be either as filmed or the same one close-up, so the zooms don't jump around; the slider then sets all the close-ups at once. **🎯 Aim at my face** lets you click where the zooms should aim if the app guessed wrong. **Reset all** puts everything back as filmed.
8. **Make my voice clear and even (optional).** Takes out rumble and hiss, evens out loud and soft words, and sets the loudness YouTube and TikTok expect (−14 LUFS). You hear it in the preview straight away.
9. **Captions (optional).** Tick **Add captions** and choose **Bold pop** (big words that light up as you say them), **Clean** or **Minimal**, then change the font, size, colours, where they sit and how many words show at a time. A word heard wrong? Press **✎** on its line and type the right words. A subtitle file (`.srt`) for YouTube is saved next to the video.
10. **Upright copy (optional, sideways videos only).** Tick **Also make an upright copy** to get a tall 9:16 version for TikTok, Shorts and Reels that follows your face. The frame on the picture shows what it keeps.
11. **Want the video bigger?** Press **⤢ Bigger video** on the picture: it takes the whole height on the left (upright phone videos get taller, sideways ones wider). Making the timeline **Smaller** gives it even more room. You can also drag the thin line between the video and your lines.
12. **Click Export finished video** (top right). When it's done, click **Show in folder**.

![Right-click a clip to play or delete it](docs/5b-right-click.png)

**Tip:** Take Cutter keeps the *last complete* take of a line. If you mess up, just say the whole line again.

### The little scissors by the clock

While Take Cutter is open, it has a scissors icon at the bottom right of the taskbar. Right-click it to show the window, open a video, find your last finished video, or quit.

---

## Good to know

- **Your work is saved as you go.** Close the app (or update it) and open the same video again: it opens straight away, without listening again, and your edit is back. Press **Start over** under the summary to go back to the app's own cut (Undo brings your edit back). Saved work is kept on your computer for your 40 most recent videos.
- **Your settings are remembered.** Captions, clear voice, upright copy, matched zooms, the timeline height and the video size carry over to the next video. The pause between sentences always starts at 60 ms.
- **The first time you open a video**, loading the listening part takes a few extra seconds.
- **If your PC can't play iPhone (HEVC) videos**, Take Cutter makes a small preview copy by itself, so you can still see the picture while editing. Your export is always made from the original, at full quality.
- **HDR iPhone videos** export as HDR. Dolby Vision becomes regular HDR, which looks almost the same.
- **Exporting** makes a new video file, so it takes a while: roughly as long as the finished video, or longer for 4K.

---

## For developers

Running from the code (Windows):

1. Download or clone this repository.
2. Double-click **`Set up Take Cutter.bat`**. It installs Python 3.12 and FFmpeg if they're missing, installs everything else, downloads the English listening model (about 480 MB), and puts a shortcut on your desktop.

Or by hand:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -c "from faster_whisper import download_model; download_model('small.en', output_dir='models/small.en')"
.venv\Scripts\python run.py
```

FFmpeg must be on PATH, or its `ffmpeg.exe` and `ffprobe.exe` must be in a folder called `ffmpeg` here.

**Tests:** `.venv\Scripts\python -m pytest`. They make their own test recordings with Windows' built-in voice, so no sample files are needed. The screen tests use Microsoft Edge.

**Building the installer:** install PyInstaller (`pip install pyinstaller`) and [Inno Setup 6](https://jrsoftware.org/isinfo.php), then run `packaging\build-installer.bat` (it reads the version from `takecutter\__init__.py`).

### What's inside

| Part | What it does |
|---|---|
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) with the Whisper `small.en` model | Listens to your recording and times each word |
| [FFmpeg](https://ffmpeg.org) | Reads and writes the video. The installer includes a GPL build from [gyan.dev](https://www.gyan.dev/ffmpeg/builds/); its licence is in the `ffmpeg` folder of the installed app, and its source code is at [ffmpeg.org](https://ffmpeg.org/download.html) |
| [pywebview](https://pywebview.flowrl.com) | The app window |
| [pystray](https://github.com/moses-palmer/pystray) | The scissors icon by the clock |
| [UltraFace](https://github.com/onnx/models) face finder (MIT licence) | Finds your face so zooms and the upright copy aim at it |
| Caption fonts: Poppins, Anton, Bebas Neue, Archivo Black, Lilita One, DM Serif Display | Free fonts under the SIL Open Font License; the licences are in `takecutter/ui/fonts` |
