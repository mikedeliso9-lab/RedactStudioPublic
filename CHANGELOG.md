# Changelog

All notable changes to RedactStudio. The newest version is at the top.

## 2.0.0

- **A calmer RedactStudio.** A new look in light and dark, easier to read, with plain words everywhere. It is made
  for anyone who shares photos and videos of their family and wants the faces covered first.
- **Simple mode is the start.** One panel holds everything: the faces found, Cover with, Strength, Hold to peek and
  Save. Tap a face to keep it visible; tap it again to cover it. "Cover everyone again" covers every face at once.
  Videos are analyzed by themselves. Settings > Show advanced tools brings back the full editor.
- **Stickers.** Cover a face with one of 9 emoji on a solid circle. It covers the face completely, turns with it and
  follows it through a video.
- **Strength: Light, Strong or Maximum** for Blur and Pixelate.
- **Check before saving.** Save first shows each covered face up close, one at a time. Small or unclear faces say
  "Look closely at this one", and "Missed one? Add a cover" is always there.
- **Honest about what it does.** RedactStudio looks for faces and can miss one, so it shows you each face before
  it saves. Location, camera details and dates are removed from every saved copy, and nothing is uploaded.
- **Safer saving.** Trimmed videos keep exactly the right frames. Photos with extra pictures inside (Motion Photos,
  Ultra HDR) are fully cleaned. Sound that starts after the picture stays in step. The check after saving is
  stricter.
- **Many fixes** for playback, projects, recovery copies and long videos.

## 1.3.0

- **Projects.** File > Save project keeps your whole edit (face choices, areas, captions, styles, cuts and crop) in
  one file, always encrypted with your password. It never holds the video or the photo. Open it again, even after
  the video moved: "Find the video" finds it by its fingerprint.
- **Your work is kept.** RedactStudio saves an encrypted recovery copy while you work. After a crash or a power cut it
  asks "Restore your last work?".
- **Smooth playback with sound.** Videos now play with their sound, in step with the picture, exactly as they will be
  exported (muted words are silent, bleeped words bleep). 60 fps videos play at 60. Speed 0.25x to 2x (the voice
  keeps its pitch), marks with I and O, loops with Ctrl L, M for the sound, and a short sound while you drag.
- **Move around a zoomed picture.** Drag an empty part of the picture, swipe with two fingers on a trackpad, pinch,
  or hold Space and drag. A small map shows where you are. The timeline zooms and scrolls the same way.
- **Cut a video.** Press I and O, then Shift Delete to remove a part: the rest closes up. S splits the video at the
  playhead; select a part on the new Video lane and remove it, or drag its ends. The sound and the captions are cut
  the same way, and every frame stays redacted exactly as before. (Splitting a caption is now Alt S.)
- **Crop.** The Crop tool (X): Free, 16:9, 9:16, 1:1 or 4:5. The saved copy is the box. A face at the box's edge stays
  redacted where it shows.
- **Reframe automatically.** For a 9:16, 1:1 or 4:5 crop of a video, the box follows the main people, smoothly. Drag
  it at a frame to correct it from there.
- **Large videos are quick to edit.** Videos larger than 1080p get a proxy: a small encrypted copy for editing (jumps
  in a 4K video: about 11 ms instead of 400 ms). The export always uses the original.
- **HDR videos** (from recent phones) are shown and saved as standard video with their colours adjusted, instead of
  grey and washed out.
- **HEIC photos** (iPhones and many Android phones) open directly. They are saved as JPG, with their hidden data
  removed.
- **The timeline shows the video and its sound**: small redacted pictures along a Video lane, and a Sound lane.
- **Faster captions on NVIDIA graphics**: about 8 times faster, with the same words (Settings > Captions). "Also make
  captions" now listens at the same time as the analysis runs, so the whole job takes less time.
- **Bigger text works everywhere.** RedactStudio follows Windows "Make text bigger", and nothing is cut off or
  squeezed at any size, scaling or window size.
- The taskbar button shows the progress of captions too, and a notification says when they are done.
- **The export queue's small pictures show the saved result**: your areas, crop and cuts too. A video's picture
  appears once its analysis is done (never before: it could show a face).
- **Safer video saving.** A video is only saved from an analysis of the whole video; anything less is analyzed
  again first. If the end of a video could not be analyzed, that part is left out and the receipt says so.
- A project reopened later keeps its scene cuts, so automatic reframe made again there never glides across a cut.

## 1.2.0

- **Same person?** When a face leaves the picture and comes back, the app used to show it as a new person. Now it
  suggests people that look like one person: their faces side by side under FACES. Click MERGE ALL (or uncheck the
  faces of someone else first) and they get one switch and one lane. NONE OF THESE keeps them apart. Merge any two
  people yourself with the button next to a person (Merge with...), and Separate them again later. A merge never
  shows a face: the surest of the merged faces decides. The face comparison runs on this computer and is never
  saved.
- **Brief faces.** People on screen for less than a second (a crowd going by) are listed together at the end of
  FACES and share one lane on the timeline, with one switch for all of them. The long list is gone: the sample
  video lists 138 people and "Brief faces · 377" instead of 515 rows.
- **Notifications** after an analysis in the background only come when it took 10 seconds or more, as for exports.
- **Narrow windows:** the PROPERTIES / TRANSCRIPT / TEXT STYLE tab names no longer run into each other.
- **Fast camera pans are no longer scene cuts.** A quick pan used to start every face over on each frame, so one
  face became many people (a 45-second crowd video: 777 people, now 515).
- **Fixed: areas on screen could belong to another file.** After "Analyze again", then opening another file, the
  picture and the timeline could still show the last file's areas (they were not in the export). Areas now always
  follow the file on screen, and "Analyze again" keeps the areas you drew (only face choices start over).
- **New areas on a video start at the playhead** and last to the end of the video.
- **Change an area after drawing it.** Click an area to select it: drag it, resize it from its squares, turn it with
  the round handle, make it an Oval or a Rectangle (with rounded corners), give it its own style, or type its place
  and size under AREA. It snaps to the centre, the edges and the other areas. Every change can be undone.
- **Areas on videos.** Draw areas on videos too. Each one has a lane on the timeline: drag its ends to set when it is
  there. "Follow this area" moves it with what is under it.

## 1.1.0

- **Analyze first.** A video now opens on the ANALYZE screen: the video, its length and size, and one button,
  ANALYZE VIDEO (or press Enter). While it runs you see the progress, the time left, the faces found so far and the
  latest frames, every face already redacted in them. When it is done, the workspace opens with every person on the
  timeline. "Start automatically from now on" (also in Settings > Video) starts it as soon as a video opens.
- **Keep working while it runs.** Go to Home or open other files: the analysis goes on, MEDIA shows its progress,
  and a notification tells you when it is done (never with a file name). Several videos are analyzed one after
  another, also in the export queue.
- **Captions fill in while they are made**, and "Also make captions" (MORE OPTIONS on ANALYZE) makes them right
  after the analysis.
- **Fixed:** the PROPERTIES, TRANSCRIPT and TEXT STYLE tabs could not be clicked.
- **Fixed:** in a narrow window (a small screen, or 150-200% scaling) the export queue's list showed only pictures.

## 1.0.0

The first release of the new RedactStudio.

- **A new interface.** Home, a workspace for photos and videos, an export queue, and a command search (Ctrl K) with
  every action and its shortcut. The whole keyboard works; press Ctrl + / for the list of shortcuts.
- **Choose each face.** Click a face to hide or show it. Videos are followed frame by frame; each person gets a lane on
  the timeline, and a click can change one frame, from here on, or the whole video.
- **Hardened Blur and Pixelate.** Before hiding, each face is shrunk and covered with fresh random noise, so a hidden
  face can't be sharpened back or matched against a guess. In a video each face keeps one pattern, so it doesn't
  flicker. Switch it per file with HARDENED under Style. For high-risk material, use Solid.
- **Leak check.** After saving, the saved file is searched again for faces, every frame of a video. The receipt says
  what it found.
- **Receipts.** Every saved file shows what was removed (location, camera, dates), that your original is unchanged, and
  the check made on the saved file.
- **Inspect hidden data** (Ctrl I) lists everything hidden in a photo or video.
- **Captions.** MAKE CAPTIONS listens to a video on this computer (nothing is uploaded) and writes what is said, in
  many languages. Correct the words in TRANSCRIPT, split or join captions, and export them burned into the video,
  as a caption track, or as an .srt file.
- **Redact what is said.** Select words in TRANSCRIPT and redact them: a bleep, silence, or a disguised voice. Names,
  places, dates and numbers are marked for you to check (F8 goes to the next one). After the export, each redacted
  word is listened to again to make sure it is gone.
- **Text styles.** 14 caption styles, each shown on your own video, plus fonts, colours, outlines, shadows, glow,
  backgrounds and animations. Save your own styles. Captions move up off redacted faces by themselves.
- **Caption box.** Click the captions on the picture to move, resize and turn them; they snap to the centre and the
  safe areas. Works for upright phone videos too.
- **Try a sample** on Home opens a photo or video to try everything on, with fake hidden data to remove.
- **Privacy.** Nothing is uploaded, ever. The Privacy page says what RedactStudio keeps, where, and what it can't
  protect.
- **Installer** for Windows 10 and 11, for one user or everyone, with optional "Redact with RedactStudio" and
  "Open with" for photos and videos. Installed copies save photos to Pictures\RedactStudio and videos to
  Videos\RedactStudio. Uninstalling removes the settings; saved photos and videos only if you tick "Also delete my
  saved photos and videos". "Captions and speech tools" (about 1.5 GB) is part of the installer and can be
  unticked; a smaller installer without captions is there too.
