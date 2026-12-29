**Download `Chimpanzee-Setup.exe` below and run it.** Windows may say it's unrecognised: click **More info → Run anyway**. The first start downloads Python and its libraries (~150 MB, once).

- **Chat TTS:** reads your Twitch chat aloud, a voice per viewer (`!voice <name>`). Online, Phonon, Kokoro, Piper, Supertonic, Kitten and custom cloned voices.
- **Reels:** turns Twitch clips into captioned vertical reels and posts them to YouTube, TikTok, Instagram and Facebook.
- **Stream clips:** when your stream ends, the clips viewers made are ready to review and post.

`Chimpanzee-portable.zip`: same app, no installer.

**New in this version**

- **41 new Chat TTS voices: Phonon.** They sound more natural than Kokoro in blind listening votes, and include US and UK voices plus characters like a pirate, a wizard and a dragon. Find them in **Add voices → Offline (Phonon)**. It's one 76 MB download, works offline and leaves your graphics card free. Needs a processor from about 2013 or newer.
- The first start after this update takes a little longer while the new voice engine installs.

**Earlier (1.33)**

**Posting**
- **The right video goes up.** Two clips with the same title used to share one file, so one clip's video could be posted for the other. Every clip now has its own file.
- **Its posts:** Home has a **Posts** button on clips with something left to do. Try a failed post again, cancel one that's waiting for its time, or say it's up when the site didn't confirm it.
- Checking stats no longer closes a browser that's in the middle of posting; the two take turns.
- A post only counts as up when the site says so. An Instagram window closed too early used to count as shared.
- Closing Chimpanzee half way, cancelling, a failed face search or an AI that doesn't answer no longer leaves a clip stuck.
- Review never posts a clip again when an earlier post couldn't be confirmed.
- A TikTok caption with several lines no longer glues the words around each new line together.

**A/B tests**
- Versions still waiting when you close Chimpanzee keep their own title and video, and go up public when it's opened again.
- One version failing no longer locks the upload: **Make it again**, or post the others.
- The winner is only picked from numbers every version has, and a post is only given a link that's certainly its own.

**Chat TTS**
- Blocked words, mutes and ignored viewers also count for donations, cheers and subs.
- Short blocked words only match whole words, so "ass" doesn't block "class". Use * for any letters: *word*.
- Reconnects within seconds after a drop, however long you've been live. A viewer turned down to 0 is silent (they used to play at full volume).

**Titles and captions by AI**
- Use your own free Gemini key: **Editor → Post**. Without one the free AI is tried, and Chimpanzee tells you when it didn't answer.

**Also fixed**
- "Apply to the next clips" copies your face and game frames exactly as you drew them.
- Highlights and side-by-side videos are made even when a chat message or a name has a % in it.
- A frame can't end up outside the picture any more, which stopped the reel from being made.
- Find the best listens again to a stream that was still live the first time. A longer cut of the same moment is really longer.
- Two highlights videos with the same title no longer replace each other. Clip lists longer than 100 are read in full.
- Two cuts from the same place in a recording no longer replace each other, which could change the video of a clip you already had.
- **Stop** also works while waiting for another job on the same stream, and stopping no longer leaves half a file, or a stream saved without its chat.
- Chat lines read out in very busy moments are found for captions. They used to end at the first packed second.
- Renaming a voice to a name you already use says so. It used to replace the other voice.
- Emptying a number box in Chat TTS settings no longer stops every later change from being saved.
- A page asking for a lot at once on a busy PC no longer loses some of it.
- A vertical clip with no face found isn't stretched in the face half any more.
- Old working files are cleaned up by themselves. Your clips and reels are never touched.
- File boxes open in front of the window, questions can wait longer than a minute, and Chimpanzee no longer keeps reopening a window that can't start.

**Earlier (1.32.8)**

- **Chat TTS → Live → Try it reads the whole message**, however long. It used to be cut off at the **Longest message** setting (200 characters by default). Real chat messages are still cut off at that setting. The online, Windows and other voices are given more time for very long messages so they don't give up halfway.

**Earlier (1.32.7)**

- **Chat TTS is much quicker.** The Voices and Viewers lists were rebuilt from scratch almost every second, and every viewer's row held a dropdown of every voice (tens of thousands of entries with a long list), which made the page lag. Now only what changed is redrawn, and a viewer's voice list is filled in when you open it. **+ Add voices…** shows straight away and checks your list and downloads once instead of once per voice; clicking a voice no longer redraws the whole list.
- **Dropdowns stay open.** Menus such as a viewer's **More ▾** and **Mute ▾** were closing by themselves as the page updated. The same fix covers menus and sliders everywhere in the app (Upload's account menu, Review's look picker and the rest): live updates wait until the menu is closed or you've stopped typing.
- **Typing isn't wiped any more.** The Twitch channel box in Chat TTS reset itself while you typed, and the search box in Add voices lost the cursor after each result. Boxes like the API keys in Settings → Speech engines are also safe from live updates now.
- **Pages don't redraw on every chat message.** Each message in chat used to make whichever page was open (My clips, Upload, Review…) reload, which added up while streaming.
- **Voices → 📋 Copy list for viewers** replaces the **More** menu (Export list and the rest are gone). The copied list is one voice per line in a Twitch panel (panels used to join the lines into one paragraph), shows an example command with your own first voice, and marks subs-only and trusted-only voices.
- **Viewers' Copy / Paste is only on the Viewers tab** (it was in Settings too).

**Earlier (1.32.6)**

- **"ore" is read as written again** (1.32.5 swapped it for "oar").
- **More kinds of laugh.** Six of each size, from a small "hah!" or "heh, ha!" to "oh ha ha ha, ha ha!", plus different ones inside a sentence ("Heh, that was bad", "that was sick, hah!") and giggles ("hee hee hee"). The same one is never used twice in a row.

**Earlier (1.32.4)**

- **Laughing sounds like laughing.** KEKW, LUL, lol, lmao, hahahaha, xD and 😂 are read as a real laugh ("ha ha!", "ah ha ha!") instead of a flat "haha", "laughing out loud" or "L M A O". The more someone laughs (several emotes, LMAO in caps, a long hahahahaha, 😂😂😂), the bigger the laugh, with a little variety so it doesn't sound like a recording. A laugh in a sentence is read in place: "lmao that was bad" → "Haha, that was bad", "that was sick KEKW" → "that was sick, haha!". "hehe" is read as a giggle ("hee hee").
- The old ready-made word swaps for lol, lmao and rofl are removed if you still had them exactly as they came. Swaps you set yourself stay and still win.

**Earlier (1.32.3)**

- **Chat TTS no longer leaves out real words.** It was skipping any word that shares a name with an emote. Lots of 7TV/BTTV/FFZ emotes are called things like "no", "what", "nice" or "Clap", and a few built-in ones like "hmm", so those words vanished from messages. Now only names that are clearly emotes (KEKW, peepoHappy, catJAM, Sadge…) are left out, and word-like ones only when a message is nothing but emotes. Twitch's own emotes are removed exactly as before.
- **See what was left out.** The chat log shows "(left out: …)" after a message when emotes were removed, so you can check without listening closely.
- **First and last words aren't clipped.** Messages now end with a full stop for the voice (offline voices like Piper and Kokoro could swallow the last word without one), the silence trim is gentler on quiet sounds, and each clip starts with a tiny lead-in so sound devices that wake up slowly don't eat the first word.
- **Bits messages keep words like "ps5" or "b4".** Only the Cheer100-style parts are taken out.

**Earlier (1.32.2)**

- **The downloads are called Chimpanzee now:** `Chimpanzee-Setup.exe` and `Chimpanzee-portable.zip`. Updating from inside the app works the same, and your settings stay put.
- **Voices → More → Export list… works again.** The "Save as" box was opening behind Chimpanzee's window, so it looked like nothing happened. It now opens in front, and once it's saved you get a message with **Show in folder**. Saving captions as .srt from the Editor gets the same fix, and neither times out while you're picking a folder.

**Earlier (1.32)**

- **YouTube posts go up public, not into drafts.** YouTube lets you press Publish while the video is still uploading, and closing the window then leaves it as a draft. Chimpanzee now waits for the upload to finish, makes sure **Public** is really ticked, and only closes the window once YouTube says it's published. TikTok and Facebook get the same care: any "Post now?" box is answered, and a post the site doesn't confirm is reported, with its window left open, instead of turning into a draft.
- **A/B versions are all different now, without touching the clip.** The A/B window starts on **Mixed**: each version gets its own caption font and style, its own caption spot, about half have the gameplay on top, and one opens with a preview of the best bit. Each channel's row shows what its version has. Timing, cuts, speed and your frames stay exactly the same.
- **🎲 Randomize.** In the A/B window, before or after making the versions: it picks a new random look for every version and makes them again. Titles stay as they are.

**Earlier (1.31)**

- **One A/B test window.** 🧪 A/B… on a clip, in Review or in the Editor, or **+ New A/B test** on Upload, opens one window that does everything. Pick the clip, the channels and **what differs**: each channel's own look, or just one thing (captions, a preview of the best bit, a title on screen, swapped frames, or the retention package). Titles for the other channels are written by themselves from your main title. Watch every version back to back, then **Upload all**: each one goes up public. The old Quick A/B test is now part of this window.
- **Checked automatically.** Each version is checked as soon as it's made: whole clip (nothing cut), own speed, frames as picked, every look setting in, and the right length. Each post is checked again once the site shows it: public, has its title, and the whole video is there. Anything that's off is flagged in the window and on the A/B test on Upload.
- **A/B versions never cut the clip.** Each one plays the whole clip at its own speed with your frames. A version may only add a preview of the best bit at the start, swap the top and bottom frames, or change the captions, the title on screen and the extras on top.
- **Posts are tracked by themselves.** Each post's link is caught as it goes up (TikTok, Instagram, Facebook, YouTube), so you never paste links back in. A missed one is found on the account's own page at the next stats check. A/B tests fill in their numbers and pick a winner from them.
