# Reel Studio

**[⬇ Download Reel Studio for Windows (.exe)](https://github.com/7coran/reel-studio/releases/latest/download/Reel-Studio-Setup.exe)** — reads your Twitch chat aloud and turns clips into captioned vertical reels. Free, runs on your PC.

![Chat TTS](docs/chat-tts.png)

## What it does
- **Chat TTS:** reads chat aloud with a voice per viewer (`!voice <name>`). Microsoft online voices, Kokoro, Piper, Windows, plus newer local voices (Supertonic, Kitten, Matcha) and custom voices copied from a 5–15 s recording.
- **Reels:** imports Twitch clips or the best moments from VODs, puts the facecam on top and gameplay below, adds word-by-word captions (Cohere Transcribe 2) and posts to YouTube Shorts, TikTok, Instagram and Facebook.
- **Stream clips:** while chat is connected, the clips viewers make are gathered when your stream ends, ready to review and post.

## How to use it
1. Run `Reel-Studio-Setup.exe`. If Windows says it's unrecognised, click **More info → Run anyway**.
2. First start: it downloads Python and its libraries (~150 MB, once), then offers FFmpeg.
3. **Chat TTS** tab: type your channel, press **Connect**.
4. **Home** tab: type the channel, pick accounts, press **Import and post**.

![Voices](docs/voices.png)

## Good to know
- **Accounts:** you sign in to each site normally in its own browser window. No API keys or developer accounts.
- **Captions:** the speech engine (~4.5 GB) installs the first time captions are made. Best with an NVIDIA card.
- **Voice speed test** (Chat TTS → Settings) shows what each voice costs your PC.
- **Your data:** settings in `%APPDATA%\Reel Studio` and `%APPDATA%\Chat TTS`; nothing is uploaded except the posts you make.
- **Full guide:** `How to use.txt`. **Licences:** `Third-party notices.txt`.

<details><summary>Run from source</summary>

```
uv venv --python 3.12 .venv && uv pip install -r app/requirements-core.txt
.venv\Scripts\python app\run.pyw
```
The launcher is `launcher/launcher.c` (MinGW: `windres res.rc -o res.o && gcc -O2 -municode -mwindows launcher.c res.o -o "Reel Studio.exe"`).
</details>
