# Chimpanzee

**[⬇ Download Chimpanzee for Windows (.exe)](https://github.com/7coran/chimpanzee/releases/latest/download/Chimpanzee-Setup.exe)** · free, runs on your PC · for Twitch streamers and their clippers

Reads your chat aloud, finds the best moments in your streams, and turns them into captioned vertical reels for Shorts, TikTok, Instagram and Facebook. Then it tracks how they do.

![Home](docs/home.png)

## What it does
- **Finds the moments:** pulls your viewers' clips and scans whole streams for the best bits. Chat spikes, laughs, "clip it", fights and AI ratings go into a 0–99 score. Pick 15 s, 1 min or 3 min, or ask for a topic ("the boss fight"). Cuts start and end on full sentences.
- **Makes the reel:** facecam on top and game below (or any of 16 looks), with word-by-word captions in styles like Hormozi, Beast and Karaoke. Every look previews on an example reel before you use it.
- **Editor built for speed:** free face, game and chat boxes (found for you) and a live reel preview that plays with the clip. Split and trim on the timeline, then jump to the next clip without leaving the editor.
- **Review in seconds:** keep or skip each clip, and swap the face and game boxes with one key.
- **Optional green screen:** CorridorKey 2.0 keys your facecam (one-click download).
- **Posts it:** to YouTube, TikTok, Instagram and Facebook. You sign in to each site normally, with no API keys. An AI writes the caption in your chosen style (add a free Gemini key in **Editor → Post** for the best results). Posts that fail can be tried again, and waiting ones cancelled, from **Home → Posts**.
- **A/B tests across channels:** one clip to several channels, each in its own look or with one thing changed, each with its own title (AI writes them from yours). Nothing is cut and your frames stay as picked. Watch every version back to back, then one click posts them all, public. Each version and each post is checked by itself.
- **Tracks results:** each post's link is caught as it goes up, and its views, likes, shares and retention are read back by themselves every few hours. A/B tests pick their own winner.
- **Chat TTS:** a voice per viewer (`!voice <name>`) from Microsoft, Kokoro, Piper and newer local voices, or your own voice from a 10 s recording. Reads subs and donos (Twitch and Streamlabs), with per-viewer volume, mutes and badges.

![Editor](docs/edit.png)

## How to use it
1. Run `Chimpanzee-Setup.exe`. If Windows says it's unrecognised: **More info → Run anyway**.
2. First start downloads Python and its libraries (~150 MB, once) and offers FFmpeg.
3. **Clips → Upload:** add your accounts and pick a look.
4. **Clips → Home:** type your channel → **Get the best 10** (tick **and post them** to go hands-free).
5. Streamers: **Chat TTS** → your channel → **Connect**.

| | |
|---|---|
| ![Review](docs/review.png) | ![Look](docs/look.png) |
| ![Upload](docs/upload.png) | ![Chat TTS](docs/chat-tts.png) |

## Good to know
- **Captions:** Cohere Transcribe 2 (~4.5 GB) installs the first time; best with an NVIDIA card. **Engines** shows how every speech and voice engine scored and installs the others.
- **Keys:** YouTube-style (K/Space, J/L, < >) with ←/→ = 1 s, Shift = 10 s. Chat TTS skip/pause hotkeys work in-game.
- **Your data:** settings live in `%APPDATA%\Reel Studio` and `%APPDATA%\Chat TTS`. Your videos only go where you post them. When the AI writes titles or rates stream moments, the clip's title, game, words and chat lines are sent to it (Google with your own Gemini key, otherwise pollinations.ai). Online voices and cloud speech engines, if you use them, get what they read or listen to. **Settings → Export** never includes keys or sign-ins.
- **Guide:** a short tour runs on first start (replay it from Settings → General). Licences: `Third-party notices.txt`.

<details><summary>Run from source</summary>

```
uv venv --python 3.12 .venv && uv pip install -r app/requirements-core.txt
.venv\Scripts\python app\run.pyw
```
Window: `shell/` (Tauri, `cargo tauri build`). Launcher: `launcher/launcher.c` (MinGW: `windres res.rc -o res.o && gcc -O2 -municode -mwindows launcher.c res.o -o "Reel Studio.exe"`).
</details>
