# CLAUDE.md — Live Scripture Detection

Listens to a sermon live, works out which Bible verse the preacher is quoting,
referencing or paraphrasing, and lets an operator send it to a full-screen
display and to ProPresenter with one click.

Target machines: the owner's Apple Silicon Mac (M4), and the church's older Intel Macs
(one of them also records with OBS). Same app on both; the speech engine is chosen
per machine.

## Stack

| Concern | Choice |
|---|---|
| Language | Python 3.11+ (backend) |
| Speech to text | Apple Silicon: MLX Whisper `whisper-large-v3-turbo` (always handed decoded samples: mlx reads a path through the `ffmpeg` command, which the Dock app can't find). Intel: faster-whisper (int8 CPU), `small.en` live + `large-v3-turbo` after Stop (`SCRIPTURE_WHISPER_ENGINE=auto`). Backup models, automatic on a load/download/memory failure: after Stop `large-v3-turbo` → `distil-large-v3` → `small.en`; live `small.en` → `base.en`; MLX → faster-whisper chain if installed. The panel shows "Using backup model (x)"; the installer pre-downloads them (`scripts/download_models.py`) |
| Audio input | `sounddevice`; a virtual mic such as BlackHole when fed from the desk. Files: our 16 kHz 16-bit WAV read directly, anything else decoded + resampled by PyAV (`av`, own FFmpeg libraries) |
| Scripture data | Public-domain Bible (KJV by default, WEB/ASV etc. supported) in SQLite |
| Exact quote matching | `rapidfuzz` |
| Paraphrase matching | `BAAI/bge-small-en-v1.5` (CLS pooling, L2-normalised), index of every verse. Every Mac (not 10.12-10.14): the official ONNX export (`onnx/model.onnx` in the same repo) through `onnxruntime` + `tokenizers`, 1 thread, numpy brute-force index (`data/verses.npy`, built by the installer, ~8 min on the iMac); same vectors as sentence-transformers gave (cosine 1.0000). No PyTorch import (mlx-whisper still installs torch). `SCRIPTURE_SEMANTIC_ENGINE=auto\|onnx\|off` (an old `torch` value means onnx). Anything missing, or no index: paraphrase is off and the app still starts |
| Reference spotting | Regex + book-name/alias list ("turn to John 3", "first Corinthians thirteen four") |
| Server | FastAPI with WebSockets |
| Operator panel and display | Plain HTML + JS in `app/static/` (no build step) |
| ProPresenter output | ProPresenter 7 HTTP API (7.9+) or ProPresenter 6 Remote WebSocket |

## Build order

1. [x] Plan and stack in this file.
2. [x] Live transcription from the mic (`app/audio.py`, `app/transcribe.py`).
3. [x] Verse database and exact reference spotting (`scripts/build_bible_db.py`, `app/bible.py`, `app/references.py`).
4. [x] Paraphrase matching with a confidence score (`app/quotes.py`, `app/semantic.py`, `app/detector.py`).
5. [x] Operator panel with a "send live" button, plus the full-screen display (`app/server.py`, `app/static/`).
6. [x] ProPresenter output (`app/propresenter.py` for 7, `app/propresenter6.py` for 6).
7. [ ] Test on real service recordings and tune the threshold (`scripts/evaluate.py`).

Steps 2–6 are scaffolded and unit-tested on Linux; they still need a run on the
Mac with real audio. Step 7 needs real recordings.

## Product decisions (from the owner)

- **Operator:** whoever is on the desk that Sunday, so the panel must stay simple for
  a non-technical volunteer. For now the owner runs it to prove it works. Verses
  wait for a click on **Send live**; no auto-live by default.
- **Recording:** services are recorded, not livestreamed (for now), audio only, and the
  point of the recording is the transcript. So the app records the desk feed itself
  (`data/logs/<start>.wav`, aligned to the service clock, silence-padded across
  stop/restart) and, on Stop or New service, transcribes the whole file in the
  background into `<start>.final.txt/.srt/.vtt/.scriptures.txt`. The operator only
  presses Start and Stop. No video, so no sync offset needed.
- **Audio:** a feed from the desk goes into the Mac (an audio interface or the desk's
  USB out shows up as an input device; BlackHole is only needed for routing between
  apps). Untested so far.
- **Translation:** the pastor preaches from the KJV, which is the default and public
  domain, so exact quote matching is the primary signal and no licence is needed.
- **Preaching style:** a mix. Sometimes the reference is announced ("in Romans 9:8"),
  sometimes a verse is quoted or paraphrased with no reference at all. So all three
  signals matter; paraphrase matching stays on but with a high threshold (tune with
  real recordings) so the panel stays uncluttered.
- **Screens:** the church already runs ProPresenter for the screens, so ProPresenter is
  the main output and the app's `/display` page is a preview/backup. First Mac test
  uses `/display` only; switch ProPresenter on (`SCRIPTURE_PROPRESENTER_ENABLED`) once
  detection and Send live work. The screens Mac runs **ProPresenter 6**; Scripture runs on the recording iMac, linked to it by
  an Ethernet cable. PP6 verses go through a Message the church makes by hand once.
  Scripture is shown full screen. Several Macs each drive a different screen; each can
  open `/display` (all update together). Whether those Macs' screens are driven by
  ProPresenter (so the app should send to several ProPresenter hosts) is still open. One
  Mac runs ProPresenter 6, which has no official network API (the app's output needs
  7.9+): options are upgrading it, using ProPresenter 6's own Bible feature, /display, or
  the unofficial ProPresenter 6 remote protocol (stage display / existing slides only).
  It is a different Mac from the recording one (the recording Mac has the desk feed, so
  the app runs there). Plan: start with ProPresenter 6's own Bible feature (operator types
  the suggested verse), upgrade that Mac to 7.9+ later for one-click Send live. Don't
  build the 6 link until asked.
- **Testimonies:** the tech lead wants testimonies documented as well as the Word, from a
  mic or the mixer. The operator marks sections with buttons. Testimony and announcement
  times are announced out loud, so spoken cues switch to them; the Word never is, so
  it is a click, and cues never end it. The document (`/api/document.docx|.txt`) holds
  only the Word and the testimonies, each testimony under its testifier's name (heard or
  typed; typed wins). Raw text stays at `/api/final/plain.txt`.
- **Downloads:** organised, never messy. One folder per service, named and dated by its
  day; every file name carries the date. Zip download, plus a copy kept on disk
  (`SCRIPTURE_EXPORT_DIR`). Tests must never write to the real ~/Documents (conftest
  patches `settings.export_dir`).
- **Machines:** the M4 is the owner's personal Mac, so the app must also run on the
  church's older Intel Macs, possibly next to OBS (replacing Wirecast) on the Mac that
  records. Backup models (config.py `*_fallback_models`) keep a transcript coming if a model fails; the background worker saves progress under the model it loaded and the tail pass only continues with that same model, else redoes the whole file (never two models in one transcript); a backup run also writes `<base>.model.txt`. Intel: light model live, the same large-v3-turbo after the service (accuracy
  first, speed second), half the CPU cores, live skips ahead instead of lagging,
  paraphrase matching through ONNX instead of PyTorch (no PyTorch for Intel Macs; one thread, ~10 ms per embed on an M4 core pair, an estimated 30-60 ms on the iMac; none on macOS 10.12-10.14, which has no onnxruntime). Screens Mac: Mac mini Late 2014,
  i7 dual-core, 8 GB, macOS 10.13 (ProPresenter 6 only; too weak to run Scripture live).
  Recording Mac: iMac Late 2013, i5 quad-core, 32 GB, macOS 10.15 (has the sound; runs
  Scripture). OBS with the hardware encoder (Apple VT H264) instead of Wirecast if video.
  A church Apple Silicon Mac may come later, budget permitting.
- **Music:** worship songs are on the same desk feed, but handling them is deferred.
  The owner wants the main features (listen, detect, send live, transcript) working
  first. Don't build music handling (e.g. a "pause detection" toggle) until asked.

## Layout

```
app/
  config.py        settings (env vars prefixed SCRIPTURE_)
  access.py        only the Mac running the app may operate it; other devices get /display
  audio.py         sounddevice capture -> fixed-length overlapping windows; `load_audio` (PyAV, no ffmpeg CLI)
  cleanup.py       `clean_text()` on every Whisper text (LiveStepper, `offline.clean_segments`, so also incremental,
                   Transcribe/Test a recording, transcribe_file): strips [Music]/(applause)/♪ tags and music-only text,
                   caps a word/phrase (1-6 words) repeated >3x at 3; an empty segment is dropped
  speech.py        Apple Silicon after-Stop pass: Silero VAD (onnxruntime; model + MIT licence + sha256 in
                   assets/silero/) cuts non-speech of 2 s or more before Whisper, then puts segment times
                   back on the recording's clock. Cautious (threshold 0.35, 0.8 s padding); missing model,
                   error or <10% speech -> whole file; digital silence -> empty. `SCRIPTURE_SPEECH_FILTER=false`
                   turns it off. Singing counts as speech: it is not a music filter. Live path untouched. The same pass also
                   runs with `condition_on_previous_text` off (`whisper_condition_on_previous`)
  transcribe.py    engine choice (MLX / faster-whisper), live transcribers, FakeTranscriber
  bible.py         SQLite verse store
  books.py         66 books, aliases, spoken-number parsing
  references.py    explicit reference spotting ("John 3:16", "turn to Romans 8")
  quotes.py        rapidfuzz exact/near-exact quote matching
  semantic.py      bge-small embeddings (ONNX, `choose_engine`) + numpy paraphrase search;
                   everything that can go wrong raises ParaphraseUnavailable, so the app starts without it
  detector.py      combines the three signals into ranked candidates with confidence
  propresenter6.py ProPresenter 6 Remote client (unofficial ws://host:port/remote protocol): finds
                   the "Scripture" message by title, maps ${Verse}/${Reference}, shows/hides it;
                   same interface as propresenter.py. Connect tries PP7 first, then PP6.
  propresenter.py  ProPresenter 7 API client: finds it, lists themes, creates the "Scripture"
                   message, shows/clears verses. Set up from Menu > Connect ProPresenter;
                   saved to data/propresenter.json (version 6|7, mode 0600, PP6 password never sent to the
                   browser; files without a version are PP7; tests patch the path).
  backgrounds.py   /display backgrounds: built-in (static/backgrounds/manifest.json) + own uploads (data/backgrounds/),
                   chosen one in data/display.json, broadcast to every /display; clearing a verse never removes it
  sound.py         is sound arriving: remembered input (data/audio.json, by name), input picking,
                   plain-English open errors, the 5 s "Test sound"; Hub.sound_info() feeds the
                   `sound` WebSocket message (idle|starting|receiving|silent|error)
  recorder.py      WAV recorder for the desk feed (header patched as it goes; crash-safe)
  service_log.py   timestamped log of every scripture mentioned / sent live, plus the
                   live transcript (data/logs/<start>.json, <start>.transcript.jsonl)
  sections.py      parts of the service (word / testimony / announcements / other), spoken
                   cues ("it's testimony time"), testifier-name guessing
  document.py      service document: only the Word + testimonies (named), txt and docx with the same content:
                   details block, scripture index, stretches headed by time + announced scripture (never an
                   invented topic), each certain verse shown after the paragraph where it was preached (first
                   time; later `[Ref]` inline), full list at the end, then "Possible matches, please check"
                   (quote-only below `document_quote_min_confidence`; never put in the sermon). Overlapping
                   ranges and lookalike verses ("also similar to") are folded; paraphrase guesses left out.
                   Word: Heading 1/2, header, "Page X of Y", Georgia/Arial. Layout only: words are never changed
  package.py       one dated folder per service ("Transcriptions - Sunday 13 December
                   2026/": document, Testimonies/, The Word/, Full transcript/, Scriptures/ = "Read or quoted" then
                   "Possible paraphrases", one entry per reference, + .csv with how_found/group);
                   /api/download.zip and ~/Documents/Service Transcriptions/
  transcript.py    transcript -> sentences -> paragraphs of ~60-130 words (pauses, sentence ends), wrapped text
                   with [MM:SS] + [scripture] tags (certain ones only), `Marker`/`is_sure`, SRT, VTT
  incremental.py   Intel: low-priority worker process transcribes the growing WAV in ~5 min chunks
                   (cut at quiet points, same model/beam 5) into <start>.partial.json(l); paused
                   (SIGSTOP) while live lags; Stop then only does the tail (falls back to whole file)
  words.py         Menu > Word list: data/words.json (`settings.words_path`), one name per line; `parse()` drops lines
                   with digits/spelled-out numbers/chapter-verse words or that the reference spotter reads as a
                   reference, caps the list (`MAX_CHARS`), `effective_prompt()` = `whisper_prompt` + the words.
                   Used by LiveStepper, incremental worker (passed as `--prompt`), offline pass, Transcribe a
                   recording; `offline.state_key` hashes it so saved background progress is not reused when it changes
  recording_job.py Menu > Transcribe a recording helpers: service date (X-Date, default today, no future), dated
                   label, size message, `guess_sections()` (all Word unless spoken cues). The worker is
                   `Hub._job_worker` in server.py: upload -> `settings.transcribe_dir` -> `post_service` (no incremental
                   pass, progress callback) -> `save_folder` into export_dir; upload deleted afterwards
  testrun.py       "Test with a recording": upload filename checks + the timing summary text;
                   audio.py FileAudioSource is the mic's twin that plays a file at real speed
  offline.py       post-service whole-file Whisper pass + scripture detection + exports
                   (`post_service()` runs automatically after Stop)
  window.py        Scripture.app's own Mac window (`python -m app.window [url]`, pywebview, lazy import):
                   Dock/menu say "Scripture"; closing/Cmd+Q while listening asks "Stop listening and quit?"
                   (native NSAlert; the `closing` event runs on the main thread, so pywebview's own dialog would
                   deadlock) and POSTs /api/stop; the server keeps running. Falls back to Chrome/Edge/Brave
                   --app, else `open URL`
  server.py        FastAPI app, WebSocket hub, pipeline lifecycle
  static/          operator.html, display.html, js, css
scripts/
  build_bible_db.py  download a public-domain Bible CSV into data/bible.sqlite
  build_index.py     embed every verse (ONNX), write data/verses.npy
  install_mac.sh     one-time setup on any Mac (chip + macOS version -> right engine);
                     "Install Scripture.command" double-clicks it
  make_app.sh        builds Scripture.app (starts the server if needed, then `exec`s app.window so the
                     process is "Scripture"; NSMicrophoneUsageDescription so the mic works)
  compare_filters.py Apple Silicon: one recording (--start/--length) through the after-Stop pass with each
                     filter variant; report of run time, words, words outside speech, repeats, scriptures,
                     differing passages, and WER only with --reference. Write it outside the repo
  transcribe_file.py post-service transcript of a recording (txt/srt/vtt/scriptures);
                     --live-sim reproduces the live windows for evaluate.py
  evaluate.py        score detector against labelled transcripts, sweep thresholds
tests/               pytest; no Mac, no model downloads needed
```

## Pipeline

audio window (~6 s, 3 s hop; at most `live_max_tokens` per window) -> Whisper text -> rolling transcript (last ~30 s)
-> detector:
  1. **Reference** (regex): explicit "Book chapter:verse" -> confidence 0.95–0.99.
     Chapter-only ("turn to John 3") -> chapter suggestion, lower confidence.
  2. **Quote** (rapidfuzz `partial_ratio` against verses, prefiltered by rare-word
     inverted index) -> confidence = score/100, scaled.
  3. **Paraphrase** (cosine similarity from FAISS on bge-small embeddings)
     -> confidence mapped from similarity via `semantic_floor`/`semantic_ceiling`. Only the best
     verse, and only if it beats the next-best by `semantic_min_margin` (generic praise talk is
     equally close to many psalms; a real paraphrase isn't).
-> candidates merged per verse (max + small bonus when signals agree)
-> pushed to operator panel over WebSocket. Above `auto_suggest_threshold` they
   are highlighted; nothing goes on screen until the operator clicks **Send live**
   (unless `auto_live_threshold` is set).
-> every suggestion and every send-live is written to the service log with its
   time since the service started (clock starts on first Start listening or
   first detection; "New service" restarts it). Export: `/api/log`,
   `/api/log.csv`, `/api/log.txt` (MM:SS lines, `?live_only=true`).
-> while listening the panel gets a `sound` message every 0.5 s (state, device, level, plain line:
   "No sound for 20 seconds" after `silence_warn_seconds`, or why the input won't open); the input
   is chosen in Menu > Sound input (`/api/devices`, `/api/audio/device`, `/api/audio/test`).
-> the live transcript is saved too: `/api/transcript.txt|.srt|.vtt`.
-> the feed is recorded to `data/logs/<start>.wav`; after Stop the whole recording is
   transcribed in the background (better punctuation and accuracy than live windows):
   `/api/final/txt|plain.txt|srt|vtt|scriptures.txt|scriptures.csv`, `/api/recording.wav`.
   `scripts/transcribe_file.py` does the same for any other recording.
   On Intel, `app/incremental.py` already transcribed most of it during the service
   (`SCRIPTURE_BACKGROUND_TRANSCRIBE`, on by default), so the final transcript is ready minutes after Stop.
-> Menu > "Transcribe a recording…" (`POST /api/transcribe/start`: raw body up to `upload_max_bytes` ~2 GB, X-Filename,
   X-Date, X-Title; `hub.job` idle|uploading|running|done|error, `transcribe` in state + WebSocket; zip at
   `/api/transcribe/download.zip`) runs the whole file through the after-service path at full speed (final model chain,
   backups, MLX progress via its tqdm bar, faster-whisper via segment ends) into the same dated folder, one at a
   time, refused while listening / testing / the service's own final transcript. Menu > Download > "+ recording" is
   `/api/download.zip?audio=true`, how the iMac hands its recording to the faster Mac.
-> Menu > "Word list…" (`GET|PUT /api/words`) feeds Whisper's initial prompt on every path; never verse references.
-> Menu > "Test with a recording…" plays an uploaded file (data/test/, one at a time) through this
   same pipeline via `FileAudioSource` (same windows, recorder sink, skip-ahead and governor as
   the mic), marked TEST in the log, document and folder name ("Transcriptions - TEST - <date>").
   `<start>.timing.txt` (also in the folder as "Timing - TEST - <date>.txt") reports audio length,
   live skipped seconds, background progress at Stop, Stop-to-final-ready time and models, plus this Mac
   (model, macOS, processor, memory) and how busy it was every 5 s (whole Mac %, Scripture's %, swap,
   OBS/ProPresenter/Wirecast running), split into while playing and after Stop (testrun.LoadSampler).

## Conventions

- Verse ids are `book_id*1_000_000 + chapter*1_000 + verse` (e.g. John 3:16 = 43003016).
- Heavy/optional deps (mlx_whisper, faster_whisper, onnxruntime, av, faiss, sounddevice) are
  imported lazily inside functions so tests and the server run without them.
- Keep the front end dependency-free; no bundler.
- Tests: `pytest -q`. Add a test with every detector change. Do not lower tests to pass.
- Never put verse references in `whisper_prompt`: Whisper can echo the prompt on
  silence, which would be detected as a scripture.
- Thresholds live in `app/config.py`; tune them with `scripts/evaluate.py`, not by hand-editing code.

## Run (on the Mac)

`curl -fsSL https://raw.githubusercontent.com/tolearnscode/depth-zero/main/install.sh | bash`
(downloads to ~/Scripture, gets Python via uv) or `bash scripts/install_mac.sh` picks the parts for the chip and macOS version
(requirements-mac.txt / requirements-intel.txt / requirements-intel-old.txt for
Intel on 10.12–10.14, which has no onnxruntime). `requirements-window.txt` (pywebview) is a
separate optional step: its `proxy_tools` dependency is source-only, so it can't go through
`--only-binary :all:`; not installed on 10.12–10.14 (browser fallback). By hand on an M-chip Mac:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-mac.txt
python scripts/build_bible_db.py --translation KJV
python scripts/build_index.py
uvicorn app.server:app --host 0.0.0.0 --port 8000
# operator: http://localhost:8000/   display: http://localhost:8000/display
```
