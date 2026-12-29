<div align="center">

<img src="docs/logo.svg" width="112" alt="Chimpanzee logo: a chimp with a headset">

# Chimpanzee

**Turns your Twitch clips into short vertical videos, and posts them for you.**<br>
It also reads your chat out loud while you stream.

<a href="https://github.com/7coran/chimpanzee/releases/latest/download/Chimpanzee-Setup.exe"><img src="docs/download.svg" width="300" alt="Download for Windows"></a>

Free · Runs on your own PC · [What's new](https://github.com/7coran/chimpanzee/releases/latest)

<img src="docs/clip-to-reel.webp" width="100%" alt="A wide Twitch clip next to the vertical reel made from it, with the streamer on top, the game below and captions in between">

</div>

## What it does

### 1. Finds your best moments

Type your channel name. Chimpanzee gets the clips your viewers made. It can also go through your whole streams and find the big laughs, the screams and the times chat went wild. It gives those a score out of 99, so you can see the best ones first.

<img src="docs/home.webp" width="100%" alt="The Home page, with a list of clips and a reel playing">

### 2. Makes the video

Your face goes on top, the game goes below, and the captions light up word by word. Pick from 16 ready-made looks, or make your own.

<img src="docs/looks.webp" width="100%" alt="The same clip in four different looks">

### 3. Posts it and shows you how it did

Post to YouTube, TikTok, Instagram and Facebook together. The views and likes come back into the app by themselves.

Not sure which look works best? Post the same clip in different looks, and Chimpanzee tells you which one won.

<img src="docs/upload.webp" width="100%" alt="Four accounts, each with its own look and its views so far">

### 4. Reads your chat out loud

Every viewer can have their own voice. They pick one by typing `!voice` and its name in chat, like `!voice heart`. It can read out subs and donations too.

<img src="docs/chat-tts.webp" width="100%" alt="Live chat, with the name of each viewer's voice next to their message">

## Get started

1. **[Download Chimpanzee](https://github.com/7coran/chimpanzee/releases/latest/download/Chimpanzee-Setup.exe)** and open it. If Windows warns you, click **More info**, then **Run anyway**.
2. Wait for the first start. It downloads what it needs (about 150 MB, only once).
3. **To make videos:** go to **Clips → Upload** and add your accounts. Then go to **Clips → Home**, type your channel and click **Get the best 10**.
4. **To have chat read out:** go to **Chat TTS**, type your channel and click **Connect**.

A short tour shows you around the first time.

## Questions

**Do I need a powerful PC?**<br>
No, but an NVIDIA graphics card makes better captions, faster. The main caption tool is a 4.5 GB download. There are smaller ones under **Engines**.

**Will it post without asking me?**<br>
Not unless you want it to. You check each post first, until you turn that off in **Clips → Upload**. The one exception is a test of different looks: you watch every version first, then one click posts them all.

**Do I have to give it my passwords?**<br>
No. You sign in on each site's own page, in a normal browser window.

**What leaves my PC?**<br>
Your videos only go where you post them. Some features use online services:

| When you use | This gets sent | To |
|---|---|---|
| AI titles and clip scores | The clip's title, game, words and chat lines | Google if you add your own free Gemini key, otherwise pollinations.ai |
| Online voices | The message being read out | The voice service, such as Microsoft |
| Online caption tools | The clip's sound | The service you picked |

## More

<details>
<summary><b>More pictures</b></summary>
<br>

**Review:** keep or skip each clip with one key.

<img src="docs/review.webp" width="100%" alt="The Review page">

**Editor:** move the boxes, trim the clip and fix the captions.

<img src="docs/edit.webp" width="100%" alt="The Editor page">

**Look:** change the captions, the layout and the timing.

<img src="docs/look.webp" width="100%" alt="The Look page">

</details>

<details>
<summary><b>Everything else it can do</b></summary>
<br>

**Clips**
- Find moments about one thing, like "the boss fight".
- Collect the clips your viewers made as soon as your stream ends.
- Remove a green screen behind you (an extra download).

**Posting**
- Have AI write the title, caption and hashtags. For the best results, add a free Gemini key in **Editor → Post**.
- Try a failed post again, or cancel one that's waiting, from **Home → Posts**.

**Chat reading**
- Use Phonon, Microsoft, Kokoro, Piper and other voices, or copy your own voice from a 10 second recording.
- Set the volume for each viewer, mute people and block words.
- Skip or pause with a key, even while you're in a game.

</details>

<details>
<summary><b>Where your settings are saved</b></summary>
<br>

In `%APPDATA%\Reel Studio` and `%APPDATA%\Chat TTS`. (Reel Studio is Chimpanzee's old name.) **Settings → Export** makes a copy, without your keys or sign-ins.

</details>

<details>
<summary><b>For developers: run it from the code</b></summary>
<br>

```
uv venv --python 3.12 .venv && uv pip install -r app/requirements-core.txt
.venv\Scripts\python app\run.pyw
```

- **Window:** `shell/` (Tauri, `cargo tauri build`)
- **Launcher:** `launcher/launcher.c` (MinGW: `windres res.rc -o res.o && gcc -O2 -municode -mwindows launcher.c res.o -o "Reel Studio.exe"`)
- **Licences:** [Third-party notices](Third-party%20notices.txt)

</details>
