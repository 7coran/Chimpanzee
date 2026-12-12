# Reel Studio

Windows app for Twitch streamers: reads chat aloud (a voice per viewer) and turns gaming clips into captioned vertical reels, then posts them.

**Chat TTS** (first tab) · `!voice <name>` per viewer · Microsoft online, Kokoro, Piper, Windows + local Supertonic (2 & 3), Kitten (incl. 2 Mini), Matcha · custom voices cloned from a 5–15 s recording (Pocket) · voice speed test (latency, realtime factor, CPU, RAM, GPU) · experimental: wait for streamer to stop talking, backlog speed-up (max 1.4×), copypasta skip.

**Reels** · import Twitch clips/VOD moments · facecam + gameplay split · per-speaker captions (Cohere Transcribe 2) · chat TTS lines captioned from chat replay · caption styles · presets per account · one-click A/B tests · clips viewers make during a stream gathered for review when it ends · posts to YouTube, TikTok, Instagram, Facebook via your own logged-in browser profiles.

## Install
1. Download this repo (Code → Download ZIP), extract it.
2. Run `Reel Studio.exe`. First run downloads uv, Python 3.12 and libraries (~150 MB), then offers FFmpeg.

Settings: `%APPDATA%\Reel Studio`, `%APPDATA%\Chat TTS`. Engines/models: `%LOCALAPPDATA%\Reel Studio`. Full guide: `How to use.txt`.

## Run from source
```
uv venv --python 3.12 .venv && uv pip install -r app/requirements-core.txt
.venv\Scripts\python app\run.pyw
```
Launcher: `launcher/launcher.c` (MinGW: `x86_64-w64-mingw32-windres res.rc -o res.o && x86_64-w64-mingw32-gcc -O2 -municode -mwindows launcher.c res.o -lshell32 -lole32 -o "Reel Studio.exe"`).

Third-party models and libraries: see `Third-party notices.txt`.
