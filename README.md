# Live Scripture

Listens to a sermon, works out which Bible verse is being read, quoted or
paraphrased, and puts it on screen when the operator clicks **Send live**.
It runs locally: fastest on an Apple Silicon Mac, and also on an older Intel Mac
(see [Intel Macs](#running-on-an-intel-mac-next-to-obs)).

- **Speech to text:** Whisper large-v3-turbo (MLX on Apple Silicon; faster-whisper on Intel)
- **Detection:** spoken references ("turn to John 3:16"), exact quotes (rapidfuzz) and paraphrases (bge-small embeddings through ONNX on every Mac), merged into one confidence score
- **Output:** operator panel, full-screen browser display, ProPresenter network API (versions 6 and 7)

**Operator panel** (`http://localhost:8000/`): live transcript, suggested verses with
**Send live**, preview, what's on screen, service log with timestamps.

![Operator panel](docs/operator-panel.png)

**Display** (`/display`, open it on every Mac that drives a screen): the verse full screen.

![Display](docs/display-screen.png)

## What it does

1. **Listens** to the service through the desk feed (or a mic) and writes down what is said.
2. **Spots scripture**: a reference that is announced ("turn with me to Romans 8:28"), a
   verse that is read or quoted, or a verse that is paraphrased.
3. **Suggests** the verse on the operator panel, best match first. Nothing goes on screen
   until the operator clicks **Send live**.
4. **Shows** it full screen on `/display` (every Mac that opens it) and in ProPresenter.
5. **Records** the service and, after **Stop**, writes a clean transcript and a
   **service document** with the Word and each testimony under the testifier's name.
6. **Saves** everything in one dated folder per service, ready to download or share.

## How to run a Sunday service (operator)

Before the service:

1. Turn on the Mac with the desk feed plugged in and double-click **Scripture** (in the
   Dock or Applications). The panel opens in its own window.
2. Check the **ProPresenter** pill at the top is green. If not, click it (see
   [ProPresenter](#propresenter)).
3. Check the date at the top is today's. If the last service is still showing, use
   **Menu → New service**.
4. Check the sound: **Menu → Sound input…**, pick the desk's input if it isn't already
   chosen, and press **Test sound**. The bar should move when someone speaks. While
   listening, the line next to the button says **Sound OK**, or **No sound** if nothing
   has come in for 20 seconds (check the desk cable or the input).

During the service:

1. Click **Start listening**. The level bar moves when sound comes in and the clock starts.
2. When the pastor starts preaching, click **The Word**. Testimony and announcement times
   usually switch on their own when they are announced; click the button if not.
3. During testimonies, check the name in the **Testifier's name** box; type to correct it.
   Click **Next testifier** when the next person comes up.
4. When a verse is suggested, click it, check it on the right and click **Send live** (or
   press **Enter**). **Clear** (**Esc**) takes it off. **Prev / Next** (**← / →**) step
   through the passage while it is being read.
5. A verse that wasn't suggested: type it in the **Look up** box above the preview and click **Find** (e.g. `John 3:16`).

After the service:

1. Click **Stop**. The full transcript is written in the background (a few minutes on an
   M-chip Mac, longer on an Intel Mac); keep the app open until it is done.
2. **Menu → Download folder** for everything (add **+ recording** for the audio). A copy is
   also kept in `~/Documents/Service Transcriptions/`.
3. **Menu → Quit Scripture** when you're finished (it waits until the transcript is done).
4. Next week, use **Menu → New service** before starting.

The control panel only works on the Mac running Scripture. Other devices on the Wi-Fi
can open `/display` to show the verses, but can't control anything.

To practise without a service, type sentences into **Rehearse** at the bottom of the panel.

See [CLAUDE.md](CLAUDE.md) for the architecture, build order and conventions.

## Install (once per Mac)

Open Terminal and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/tolearnscode/depth-zero/main/install.sh | bash
```

That's all: it downloads the app to `~/Scripture`, fetches its own Python, and asks two
questions (Return = put it in the Dock). Paste the same line again to update.

Or, with the project folder already on the Mac: double-click **Install Scripture.command**
(if macOS says it can't be opened, right-click it → **Open**).

It checks the chip and macOS version, installs the right parts (see
[the table](#running-on-an-intel-mac-next-to-obs)), downloads the KJV and prepares it.
Then it makes the **Scripture** app in Applications and asks whether to put it in the
Dock and open it at login. Run it again to update; if the project folder moves, run it
again (or `bash scripts/make_app.sh`) so the icon points at the new place.

## Start the app

Double-click **Scripture**. It starts in the background and opens the operator panel in
its own Mac window (the Dock and menu bar say Scripture). If that window can't be used
(pywebview isn't installed), it opens in Chrome/Edge/Brave or the default browser instead.
The first time, allow the microphone when macOS asks. Closing the window (or Cmd+Q) while
it is listening asks **Stop listening and quit?**; the recording is kept and the final
transcript is still made, and opening Scripture again picks up where it was. **Menu → Quit
Scripture** stops the background app.

- Operator panel: <http://localhost:8000/>
- Backup display: <http://localhost:8000/display> (or **Menu → Open backup display**).
  Double-click for full screen; `?bg=glow` or `?bg=none` changes the background.
- Settings that aren't in the panel (audio device, thresholds) go in `.env`
  (`cp .env.example .env`). Server output goes to `data/logs/server.log`.
- By hand: `.venv/bin/uvicorn app.server:app --host 0.0.0.0 --port 8000`.

The first Start downloads the speech model once (about 1.6 GB on an M-chip Mac, 500 MB
plus 1.6 GB on Intel), so do that before the first Sunday.

By hand instead of the installer (M-chip Mac):

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-mac.txt
python scripts/build_bible_db.py --translation KJV   # public-domain KJV -> data/bible.sqlite
python scripts/build_index.py                        # verse embeddings -> data/verses.npy
```

Keys in the panel: **Enter** sends the selected suggestion live, **Esc** clears the screen,
**↑/↓** move through suggestions, **←/→** step to the previous or next verse.

### Service log and timestamps

Every scripture that is detected is logged with the time it was mentioned, counted from
the start of the service. Verses sent to the screen get a "live" time too. The log
appears under the transcript, and each session is saved to `data/logs/`. To export it:

- **Timestamps** (`/api/log.txt`): `12:34 John 3:16` lines you can paste as YouTube
  chapters or sermon notes. Add `?live_only=true` to list only what went on screen.
- **CSV** (`/api/log.csv`): the full log, with wall-clock times, every repeat mention and
  confidence.

Click **New service** before each service to reset the clock.

### Transcripts

**During the service**, everything that is heard is saved to `data/logs/` and can be
downloaded from the links above the transcript panel:

- **Text:** paragraphs with `[MM:SS]` markers and `[John 3:16]` tags where scriptures came up
- **SRT / VTT:** subtitle files

The live text is assembled from short clips, so expect some rough punctuation where the
clips join.

**After the service** you get a clean transcript automatically. The app records the
desk feed it is listening to (`data/logs/<start>.wav`, about 115 MB an hour). When you
press **Stop** or **New service**, it runs Whisper once over the whole recording in the
background. The header shows *Writing final transcript…* and then *Final transcript
ready*, and links appear under the transcript panel.

The recording always lines up with the service clock. If you stop and start again
mid-service, the gap is filled with silence, so the timestamps still match. Stopping
again later re-runs the transcription on the longer recording.

On an Intel Mac the app does most of this work *during* the service: a low-priority
background process transcribes the recording in about 5-minute pieces (cut at a quiet
moment), with the same accurate model, and pauses whenever the live transcript falls
behind. After **Stop** only the last few minutes are left, so the final transcript is
ready a few minutes later instead of hours. If anything goes wrong it simply transcribes
the whole recording as before. Switch it off with `SCRIPTURE_BACKGROUND_TRANSCRIBE=false`.

To turn these off, set `SCRIPTURE_RECORD_AUDIO=false` or `SCRIPTURE_POST_TRANSCRIBE=false`.
To transcribe any other recording, run:

```bash
python scripts/transcribe_file.py recordings/2026-11-29.m4a --semantic
```

Either way, these files are written (from the app, as `<start>.final.*` in `data/logs/`):

| File | Contents |
|---|---|
| `.txt` | Paragraphs with timestamps and scripture tags |
| `.plain.txt` | The same text without timestamps or tags |
| `.srt` / `.vtt` | Subtitles for YouTube, Facebook or Vimeo |
| `.scriptures.txt` | `MM:SS Reference` lines, ready to paste as YouTube chapters |
| `.scriptures.csv` | Every scripture with its times and confidence |

On an M4, an hour-long sermon takes a few minutes.
On an M-chip Mac long stretches without speech are skipped first, so Whisper does not
invent words over them (`SCRIPTURE_SPEECH_FILTER=false` turns this off). Singing counts
as speech, so worship songs are still transcribed. To compare filter settings on a
recording: `python scripts/compare_filters.py recording.wav --out some-folder`.

### Testimonies and the Word (the service document)

The bar under the header marks which part of the service is happening:
**The Word**, **Testimony**, **Announcements** or **Other**. Each click is timed on the
service clock and shown in the strip below it.

- **Spoken cues switch it for you.** When someone says "it's testimony time" or "a few
  announcements", the section changes on its own (marked *heard*). Nobody announces the
  Word, so **The Word is always a click**. Once it is on, spoken cues are ignored until
  the operator clicks something else, because a sermon can mention "testimony" too. For
  20 seconds after a click, cues are ignored as well, so the operator always wins.
- **Testifier names.** During a testimony the name is picked up from what is said ("my
  name is Grace Okafor", "come up Sister Grace"). Type in the name box to correct it, or
  click a testimony in the strip to rename it later. **Next testifier** starts the next
  testimony. A new name heard a minute or more into a testimony starts the next one
  automatically.
- **Document:** **Word doc** (`/api/document.docx`) and **Text** (`/api/document.txt`)
  hold only the testimonies (numbered, each under its testifier's name) and the Word.
  Both have the date and length, a list of the scriptures with their times, the sermon in
  timed stretches with each verse shown where it was preached, and the full verses at the
  end. Verses that only resemble what was said are listed apart under "Possible matches,
  please check". The preacher's words are never changed. Once the final
  transcript is ready they are rebuilt from it and saved as
  `data/logs/<start>.final.document.docx` and `.txt`. The raw transcript of everything is
  still under **Final transcript → Plain / Text**.

### Downloading: one folder per service

**Download folder** gives a zip that unzips to one folder named after the day:

```
Transcriptions - Sunday 13 December 2026/
  Service document - Sunday 13 December 2026.docx / .txt   the Word + testimonies
  Testimonies/   Testimony 1 - Grace Okafor.docx, Testimony 2 - ...   one per testifier
  The Word/      The Word - Sunday 13 December 2026.docx
  Full transcript/  everything said (with times, and plain), subtitles .srt/.vtt
  Scriptures/    every scripture with its time (.txt, .csv)
  About these files.txt
```

**+ audio** adds `Recording/` with the service recording (large). The same folder is
also kept on the Mac in `~/Documents/Service Transcriptions/` (change with
`SCRIPTURE_EXPORT_DIR`). It is refreshed after Stop, once the final transcript is
written, and on every download. A second service on the same day gets
`... (2)`. Anything you add to a folder yourself is left alone. Every file and every
document title carries the service's date.

### Transcribe a recording on a faster Mac, and the word list

The church iMac is slow; a faster Mac gives a more accurate transcript (for example the M4
with its own after-service model). On the iMac: **Menu → Download folder → + recording**, and
copy the zip across. On the fast Mac: **Menu → Transcribe a recording…**, choose the file
(wav, m4a, mp3, mp4…, up to about 2 GB), check the **service date** (it names the dated
folder; default today) and an optional title, then **Start transcribing**. It works through the
whole file at full speed, shows the percentage where the engine can tell, and ends with the same
folder a service makes (also kept in `~/Documents/Service Transcriptions/`) and a **Download
folder** button. Nothing is marked, so the document treats everything as the Word unless
someone said "it's testimony time" out loud. It won't start while listening, while a test is
playing, or while another transcription runs.

**Menu → Word list…** is one name or word per line (Habakkuk, your pastor's name, "Holy Ghost"),
saved in `data/words.json` and given to Whisper everywhere: live, the background worker, the
after-service pass and Transcribe a recording. Lines with numbers, chapter or verse words, or
anything that looks like a reference are left out (and the dialog says which), so Whisper
echoing its prompt can never show up as a scripture. The list holds about 40 names. A change
applies from the next Start listening or transcription.

### Feeding audio from the desk (or a mic)

Any input the Mac sees works: a USB mic, an audio interface, or the mixer's USB out.
Pick one in **Menu → Sound input…** (remembered by name in `data/audio.json`; it can only
be changed while stopped). `GET /api/devices` lists them; or put the name in `.env` as
`SCRIPTURE_AUDIO_DEVICE="Behringer UMC204HD"` (part of the name is enough). With nothing
chosen the Mac's default input is used. [BlackHole](https://existential.audio/blackhole/) is only
needed to route audio from another app on the same Mac.

### Running on an Intel Mac (next to OBS)

The same app, same features, with a different speech engine
(faster-whisper instead of MLX, chosen automatically). One installer for every Mac:
it checks the chip and macOS version and installs the right parts.

Paste the install line above into Terminal (or double-click **Install Scripture.command**),
then open **Scripture**.

To see which row a Mac is on: Apple menu → **About This Mac** (chip or processor, and
the macOS version). The installer works this out by itself; the table is for planning.

| Mac | macOS | Installs | What you get |
|---|---|---|---|
| Apple Silicon (M1–M4) | 13 Ventura or later (older: update first; every M-chip Mac can) | `requirements-mac.txt` (MLX) | everything, fastest; large-v3-turbo live and after the service |
| Intel | 10.15 Catalina – 15 Sequoia | `requirements-intel.txt` (faster-whisper) | everything; small.en live, large-v3-turbo after the service. Paraphrase matching runs through ONNX (the installer prepares it, a few minutes once) |
| Intel | 10.12 Sierra, 10.13 High Sierra, 10.14 Mojave | `requirements-intel-old.txt`, then `faster-whisper` without extras | the same except no paraphrase matching (no onnxruntime), and after the service it can't skip silence and music, so the documents take longer (same words) |
| Intel | 10.11 El Capitan or older | nothing; the installer stops | not supported: these Macs (about 2009 or older) are too slow for speech recognition. Check Software Update first; many can go to 10.13 |

All versions need Python 3.10 or later from python.org (3.11 recommended); the installer
says so if it is missing. Everything is installed from ready-made builds, so no Xcode or
compiler is needed.

An Intel Mac can't run the big model fast enough to keep up live, so the work is split:

| | Model | Why |
|---|---|---|
| Live (scripture suggestions) | `small.en` | keeps up; enough to catch "Romans 8:28" and quoted verses |
| After Stop (documents, transcript) | `large-v3-turbo` | the same model as the M-chip Macs, so the same accuracy; it just takes longer |

- It uses half the CPU cores (`SCRIPTURE_CPU_THREADS`), leaving the rest for OBS.
- If the live text can't keep up, it skips ahead to the newest audio instead of
  falling behind. The recording keeps everything, so the documents are complete.
- Paraphrase matching (every Mac) uses the bge-small model through onnxruntime, on one CPU
  thread; no PyTorch. The installer downloads it and reads all the verses once (about 5-10
  minutes on an Intel Mac). On macOS 10.12-10.14, or if that step fails,
  paraphrase matching is simply off: references and quotes work as usual.
- Most accurate (slowest) documents: `SCRIPTURE_FINAL_MODEL=large-v3`.
  Lighter live model if it lags: `SCRIPTURE_WHISPER_MODEL=base.en`.
- Models download once, by the installer (small.en about 500 MB, large-v3-turbo about 1.6 GB). The installer also fetches backup models (base.en, distil-large-v3), so if a model ever fails to load, Scripture switches to the next one by itself and the panel says "Using backup model"; a transcript made with a backup says so in a `.model.txt` file next to it.

**With OBS on the same Mac:** both apps can take the same audio input at once.
To keep OBS smooth, record with the hardware encoder (Settings → Output →
Encoder: "Apple VT H264 Hardware Encoder", if listed), so OBS hardly uses the CPU.

### Without a Mac / without audio

```bash
pip install -r requirements.txt
python scripts/build_bible_db.py
SCRIPTURE_FAKE_TRANSCRIBER=1 uvicorn app.server:app --port 8000
```

Use the panel's **Rehearse** box (or `POST /api/inject {"text": "..."}`) to feed text as if
it were spoken.

### Testing on the church Mac

To find out how the iMac copes without waiting for a service: open **Menu → Test with a
recording…**, choose a sermon file (`.wav`, `.m4a`, `.mp3` or `.mp4`) and press **Start test**.
Scripture plays it at normal speed through everything a service uses: live transcript,
suggestions, **Send live** (to ProPresenter too), the recording, the background transcript and
the live "skip ahead if behind" guard. The bar under the header shows the playing time and
whether live is keeping up. When the file ends (or you press Stop) the final transcript is made
as usual; the bar then shows how long that took. Everything is marked **TEST** (the folder is
"Transcriptions - TEST - <day>"), so it never mixes with a real service. The summary is saved
next to the transcripts as `data/logs/<start>.timing.txt` and inside the TEST folder as
"Timing - TEST - <day>.txt": audio length, seconds of audio live skipped, how much of the
background transcript was done at Stop, seconds from Stop to the final transcript, and the models
used. The chosen file is copied to `data/test/` (one at a time), not to Documents. Don't run it
while a real service is listening.

### Screens on other Macs

Any computer on the same network can show the display. On each Mac that drives a
screen, open `http://<sound-desk-mac>.local:8000/display` (the name is in System
Settings → General → Sharing → Local hostname), then double-click it for full screen.
**Menu → Display background…** picks the picture behind the verses (built-in, or add your own JPG/PNG/WebP); every display changes together, and Clear only removes the verse. ProPresenter keeps its own look.

Every display updates on the same Send live, and a display that connects late shows
whatever is already live. If macOS asks whether to allow incoming connections for
Python on the sound-desk Mac, click Allow.

To open it full screen with no browser bars (e.g. at login), use Chrome's kiosk mode:

```bash
open -na "Google Chrome" --args --kiosk http://<sound-desk-mac>.local:8000/display
```

### ProPresenter

Verses go to the screens through a ProPresenter **Message** called `Scripture`
(ProPresenter's Bible panel can't be controlled from outside). The app sets it up for you:

1. In ProPresenter 7.9 or later, turn on **Settings → Network → Enable Network**.
2. In the operator panel, open **Menu → Connect ProPresenter** (or click the ProPresenter pill):
   1. **Find ProPresenter**: "This Mac" or the other Mac's IP. Leave the port empty and the
      app tries the usual ones.
   2. **Choose how verses look**: pick the theme your Bible slides use. The app creates (or
      updates) the `Scripture` message with the tokens `{Text}` and `{Reference}`.
   3. **Send test verse**: John 3:16 shows for 8 seconds.

**If the screens run ProPresenter 6** (the church's Mac mini does), the app can't make the
message for you, so do this once, on the ProPresenter 6 Mac:

1. Open **Preferences → Network**. Tick **Enable Network** and the **Remote** (control) box,
   set a **control password**, and write down the **port** it shows.
2. Make a **Message** named `Scripture`. Put `${Verse}` and `${Reference}` in its text and
   style it like your Bible slides. (Make sure the Messages layer shows on the audience screen.)
3. In Scripture, open **Menu → Connect ProPresenter**, choose **Another Mac**, type that
   Mac's IP address (on the Ethernet cable link; ProPresenter shows it in Preferences →
   Network), the **port** and the **password**, and press **Connect**. The app finds out by
   itself that it's ProPresenter 6, then press **Send test verse**.

If it says *wrong password*, re-type the control password. If it says it can't find the
Scripture message, check the name and that it has `${Verse}`. If it can't reach the Mac,
check the cable and that Enable Network is ticked. The password is kept only on this Mac, in
`data/propresenter.json` (readable by you only), and is never shown again.

It's saved in `data/propresenter.json` and reconnects on the next start. If the test verse
doesn't show, the audience Look probably hides Messages (**Screens → Edit Looks**); the dialog
warns about this. Setting `SCRIPTURE_PROPRESENTER_ENABLED=true` with a host and port in `.env`
still works; to show verses on the stage display only, set `SCRIPTURE_PROPRESENTER_MODE=stage`.

### Tuning on real services

```bash
python scripts/transcribe_file.py recordings/2026-11-29.m4a --live-sim   # -> .live.transcript.jsonl
# write recordings/2026-11-29.labels.csv:  time_seconds,reference
python scripts/evaluate.py recordings/2026-11-29.live.transcript.jsonl recordings/2026-11-29.labels.csv --semantic
```

The script prints precision, recall and latency for each threshold and recommends a value for
`SCRIPTURE_AUTO_SUGGEST_THRESHOLD`.

## Tests

```bash
pytest -q
```
