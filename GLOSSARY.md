# RedactStudio glossary

The words the app uses, and only these. Every user-visible text (interface, messages, receipts, README, release notes)
follows this list. One idea, one word: a reader should never wonder whether two words mean two things.

| Word | Means | Use | Don't use |
|---|---|---|---|
| **Redact** (verb), **redacted** | Cover a face so it can't be recognised, with Blur, Pixelate or Solid. A face is either *redacted* or *shown*. | "Face 2 redacted", "3 faces redacted", "Space to redact" | "hidden" / "hide" for faces (reserved for hidden data), "blurred" as the general word, "censored", "masked" |
| **Redaction** | The cover itself, as drawn on a face (its style, strength, edge). | "The redaction pops in", "Hardened redaction" | "effect", "filter" |
| **Shown** | A face left visible on purpose (the user's choice). | "Face 1 shown", "shown by your choice" | "unhidden", "visible" (as a state), "unredacted" |
| **Blur / Pixelate / Solid** | The three styles of redaction. Capitalised as names. | "Choose Blur, Pixelate or Solid" | "mosaic", "black box", "fill" |
| **Sticker** | A style of redaction: an opaque round disc with a friendly picture (an emoji) on it, covering the face as fully as Solid. Capitalised as a name. | "Style: Sticker", "Sticker: Smile" | "emoji" (in the interface), "badge", "icon", "avatar" |
| **Hardened** | Blur or Pixelate with the face shrunk and mixed with noise first, so it is much harder to sharpen back or match. | "Hardened" switch, "hardened" in the queue line | "secure blur", "strong mode" |
| **Face** | A face found in a photo, or in one frame of a video before it is analyzed. Numbered: "Face 1". | "Face 2 shown" | "detection", "box" |
| **Person** | One face followed through a whole analyzed video (a lane on the timeline). Numbered: "Person 1". | "Person 2, shown, 0:02 to 0:25" | "track", "ID" |
| **Merge** (people) | Make two or more people one person: one switch, one lane. The surest of them decides whether it is hidden by default, so a merge never shows a face. Undo it with Separate. | "5 people merged into Person 2", "Merge with Person 7", "Separate the merged faces" | "link", "combine", "identify", "recognize" |
| **Brief faces** | In a video, the people on screen for less than one second in all. Listed together at the end of Faces and in one lane on the timeline, with one switch for all of them. | "Brief faces · 377", "218 redacted", "List the brief faces" | "background faces", "short tracks", "noise" |
| **Same person?** | The app's suggestion that people may be one person (a face that left the picture and came back). Worked out on this computer, never saved. | "Same person?", "Merge all", "None of these" | "face match", "face recognition", "identity" |
| **Area** | A shape drawn by hand with Add area (an Oval or a Rectangle), always redacted, exactly where it is drawn. It can be moved, resized, turned, given its own style and, in a video, a time. Numbered: "Area 1". | "Area 1 removed", "Area 2, rectangle, 18% by 12%, rotated 15 degrees, redacted" | "box", "region", "manual face", "mask" |
| **Follow** (an area) | Move an area with what is under it, frame by frame, on this computer. A change made at a frame is followed from there. | "Follow this area", "Area 1 · follows" | "track", "motion tracking", "pin" |
| **Hidden data** | Information stored inside a file that you don't see in the picture: location, camera, dates, names, captions... | "Remove hidden data", "Inspect hidden data" | "metadata" (allowed only in developer text), "EXIF" |
| **Preview** | The result as it will be exported, without outlines. | "Preview" | "result view", "output" |
| **Hold to reveal** | Show the original for at most 3 seconds while a key or button is held. Never saved. | "Hold H to reveal", "Original · let go to redact" | "peek", "unblur" |
| **Analyze** | Look for the faces in a video and follow each one (makes the Persons). Every video is analyzed before the workspace shows it. | "Analyze video", "Analysis speed", "Analyze again" | "scan", "process", "track" |
| **Analyze screen** | Where a video opens first: the video, its details, Analyze video, and the progress while it runs. | "The Analyze screen shows first", "Start automatically from now on" | "loading screen", "pre-processing" |
| **Faces found** | While analyzing: how many faces the app is sure enough to follow so far (the final number can differ). | "Faces found so far: 3" | "detections", "hits" |
| **Export** (verb) | Make the redacted copy, with hidden data removed. | "Export", "Export queue", "Exporting..." | "render", "save" (as the action's name), "process" |
| **Saved copy** | What an export makes. The original is never changed. | "Saved copies only", "Your original is unchanged" | "output", "result file" |
| **Export queue** | Files waiting to be exported one after another. | "Add to the export queue" | "batch", "jobs" |
| **Receipt** | What the app shows after an export: what was redacted and removed, the checks made. | "Receipt" | "report", "log", "summary" |
| **Leak check** | After exporting, the saved copy is searched again for faces still visible. | "Leak check: 0 visible faces" | "verification", "scan" |
| **Cut** (a video) | Remove parts of a video: the rest closes up. The parts kept are shown on the Video lane. | "Removed a part of the video", "Put the whole video back" | "edit out", "delete frames", "ripple" |
| **Part** (of a video) | One piece of a video between two splits, on the Video lane. | "Part 2, selected", "Remove the part and close the gap" | "clip", "segment" |
| **Stretch** (of sound) | A time span where voice disguise or silence applies, set with the playhead. Not the same as a part. | "Add a stretch here", "Some stretches" | "part" (for this), "range", "region" |
| **Split** | Divide the video (or an area, or a caption) in two at the playhead. | "Split at the playhead (S)" | "cut" (for this), "blade", "razor" |
| **Marks** | The start (I) and end (O) of a part of a video, to loop it, keep only it or remove it. | "Mark in", "Mark out", "Clear the marks" | "in/out points", "selection" |
| **Crop** | The box that is saved; the rest of the picture is not. Its shape: Free, 16:9, 9:16, 1:1, 4:5. | "Crop: aspect", "Saved size: 1080 × 1920 pixels" | "trim" (for pictures), "resize", "frame" |
| **Reframe automatically** | In a video, the crop box follows the main people. A drag at a frame corrects it from there. | "Reframe automatically", "Corrections: 2" | "auto-crop", "smart crop", "tracking crop" |
| **Proxy** | A small encrypted copy of a large video's frames, used only while you edit, never exported. Deleted when the video closes. | "Making a proxy 40%", "Use proxies on / off" | "preview file", "cache", "low-res copy" |
| **HDR video** | A video with very bright parts (PQ or HLG). The app shows and saves it as standard video. | "This is an HDR video." | "high dynamic range" (in the interface), "10-bit" |
| **Clean only** | Export with hidden data removed and nothing redacted. | "Remove hidden data only" | "strip" |
| **Caption** | One short piece of the spoken text, shown on the video for its time (one or two lines). | "Captions made: 12 lines", "Split the caption" | "subtitle" (except for the .srt / .vtt file types), "title" |
| **Transcript** | Every word said in a video, with its time. Kept in memory only. | "Transcript", "Search the transcript" | "script", "text dump" |
| **Speech redaction** | Redacting words in what people say: hidden in the captions and muted or bleeped in the sound. | "Speech redaction", "Redacted: John Smith" | "audio censoring", "beeping out" |
| **Bleep** | A tone that covers a redacted word in the sound (the other choice is Mute). | "Mute / Bleep" | "beep", "censor tone" |
| **Voice disguise** | A change of the pitch and colour of a voice. It can sometimes be reversed; silence is the strongest choice. | "Voice disguise", "Can sometimes be reversed" | "voice changer", "anonymised voice" |
| **Text style** | How burned-in captions look: font, colour, effects, animation, position. | "Text style", "Text style: Neon Glow" | "theme", "skin", "look" |
| **Text box** | The frame the captions sit in: its place, width, height and turn, as parts of the picture. One shared box for all captions; a caption can have its own. | "Caption box", "Apply to this caption only", "Reset to the shared box" | "text frame", "container", "bounding box" |
| **Safe area** | The margins inside the picture edge: 5% (action-safe) and 10% (title-safe). The caption box snaps to them. | "Show safe areas" | "margins", "guides" (except the Red lines while dragging) |
| **Project** | A file (.redact) that keeps one edit: the face choices, the areas, the captions and the styles, and the name and fingerprint of the original. Never the video or photo, never a picture. Always encrypted with a password. | "Save project", "Open project", "Projects" (on Home) | "session", "workspace file", "document" |
| **Autosave** | The app keeps an encrypted copy of the work by itself: 30 s after a change (Settings) and after an analysis or when an export starts. | "Autosave after a change" | "auto-backup", "snapshot" |
| **Recovery** (copy) | The encrypted copy autosave keeps, so work can be restored after a crash. Deleted when the app closes normally, after Restore or Discard, and after 7 days. | "Recover your work", "Restore your last work?", "Keep a copy of my work" | "backup", "crash file", "temp file" |
| **Preset** | A ready-made text style in the gallery (Classic, Neon Glow...). The interface calls presets and the user's own styles simply *styles*; "preset" is for documentation. | "Save as my style" | "template" |

## Writing rules that go with it
- Plain words, short sentences. Say what happened, then what to do.
- Sentence case everywhere: titles, buttons and labels start with one capital letter.
- "Hide faces. Remove hidden data." stays as the brand headline (Home and the first tutorial slide): it is the
  promise in everyday words. Everywhere else faces are *redacted*.
- Numbers with their word: "1 face redacted", "3 faces redacted".
