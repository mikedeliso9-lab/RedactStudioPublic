REDACTSTUDIO
============

RedactStudio looks for faces in photos and videos and covers them. You choose
which faces are redacted and how: blurred, pixelated, covered with a solid oval,
or covered with a friendly sticker. The app can miss a face, so look at every
face before you save.

Everything happens on your own computer. Nothing is uploaded, and the app
never connects to the internet.

Every file the app saves has its hidden data removed (location, camera,
device, date and time), and the saved file is read again to check. Your
original files are never changed.

Screenshots and screen recordings can leave the app's window out, so your
photos never end up in one. This is OFF by default. To turn it on, go to
Settings > Screenshots and switch on "Block screenshots and screen recordings
of this window" (Windows 10 version 2004 or newer; on older Windows the window
shows as black). Switch it off again to take a screenshot of the app.


PRIVACY
-------
Everything stays on this computer. RedactStudio never connects to the
internet. Nothing is uploaded: not your photos, not your videos, not their
names. There is no account, no analytics, and no automatic crash reports. If
something goes wrong, the app shows what happened; the details only leave
your computer if you copy them and send them yourself (your file names,
folders and user name are taken out first).

How this is checked: before every release, a test (tests/test_no_network.py)
runs the whole workflow (open, edit and save a photo and a video, inspect
hidden data, the leak check, every screen) with every network attempt
blocked and recorded. It fails if there is even one attempt, if Windows lists
any network connection for the app, if FFmpeg is ever given an internet
address, or if the interface mentions one. The only channel the app opens is
a local, per-user pipe between two RedactStudio windows on this computer.

What it keeps: your settings, and the copies you save. No list of the files
you opened, no copies of your originals. It also remembers the window's size
and place, panel sizes and the last folder you opened files from (the
folder, never the files' names).
  Unzipped copy:   RedactStudio folder and settings.json next to the app.
  Installed copy:  photos in Pictures\RedactStudio, videos in
                   Videos\RedactStudio, settings in %APPDATA%\RedactStudio.
                   Uninstalling removes the settings; your photos and videos
                   only if you tick "Also delete my saved photos and videos".

What it removes from saved files: location (GPS), camera and phone details,
dates and times, names, captions, editing history and colour profiles. Each
saved file is read again to check, and searched again for faces (the leak
check). Your original files are never changed.

Captions and speech (with the captions pack): captions are made on this
computer by a speech model that is part of the app; it is never downloaded
or updated by itself, and the sound is not sent anywhere. The transcript is
kept in memory only. A caption track carries only the words, their times and
a language tag. Redacted words are left out of the captions, the caption
track and the .srt / .vtt files, and are muted or bleeped in the sound; the
saved video is listened to again at each redacted word (the speech check).
Voice disguise can sometimes be reversed; silence is the strongest choice.

What it can't protect: it redacts the faces it finds, and only those you
leave redacted. It can miss faces (small, far away, turned away, in shadow, partly
covered, on screens or posters). It does not redact anything else that can
identify someone: hair, tattoos, clothes, name tags, places, number plates,
text and signs, what is on screens. In videos, voices and sounds are kept
unless you redact words or replace the voice; the transcript can miss names.
CHECK EVERY RESULT BEFORE YOU SHARE IT. For high-risk material, use SOLID.


WHAT YOU NEED
-------------
- A PC with 64-bit Windows 10 or Windows 11.
- Nothing else. You do not need to install Python or any other software.


INSTALLING (the installer)
--------------------------
Run the Setup file you downloaded (its name starts with RedactStudio-). Choose "Install for me only" (no
administrator needed) or "Install for all users". You can also tick, if you
want (all are off unless you tick them): a desktop shortcut, "Redact with
RedactStudio" in the right-click menu of photos and videos, and RedactStudio
in "Open with". An installed copy saves photos to Pictures\RedactStudio and
videos to Videos\RedactStudio (each with an Input and an Output folder; a
Pictures or Videos folder moved to another drive or kept in OneDrive works
too), and keeps its settings in %APPDATA%\RedactStudio. To remove it:
Windows Settings > Apps > RedactStudio > Uninstall. This always removes the
settings. Your saved photos and videos are KEPT, unless you tick "Also delete
my saved photos and videos" on the first screen of the uninstaller (it is
not ticked unless you tick it).

Check the download first (recommended): in PowerShell, run
    Get-FileHash .\<the Setup file> -Algorithm SHA256
and compare the "Hash" with the line in SHA256SUMS.txt. They must match.


GETTING STARTED (the unzipped copy)
-----------------------------------
1. Unzip the whole RedactStudio folder to somewhere like your Desktop or
   Documents. Do NOT put it in "Program Files": the app saves its folders and
   settings next to itself and cannot start from there.

2. Keep these three things together in the folder:
       RedactStudio.exe
       _internal     (a folder)
       ffmpeg.exe

3. Double-click RedactStudio.exe. (You can also open a photo or video with it
   from Explorer: right-click the file, Open with.)

4. The first time, Windows may show a blue box saying "Windows protected your
   PC". This appears because this test build is not signed. Click "More info",
   then "Run anyway".

The first time it runs, the app creates a RedactStudio folder next to
RedactStudio.exe, with four folders inside:
    Photos\Input   and  Photos\Output     for photos
    Videos\Input   and  Videos\Output     for videos
It also creates settings.json, which remembers your choices (the style and
sliders, saved file names, analysis speed, the screenshot setting).

Coming from Face Blur: if the old folders (input_pic, output_pic, input_vid,
output_vid) are next to the app, their files are moved into the new folders
the first time it starts. Files are only moved, never opened or changed.


THE SCREENS
-----------
The left side lists Home, Export queue, Guide and Settings. In the workspace,
the RedactStudio name at the top left takes you back Home.

HOME
  OPEN PHOTO        Pick one photo to work on (Ctrl O).
  OPEN VIDEO        Pick one video to work on. It opens on the ANALYZE screen:
                    ANALYZE VIDEO (Enter) finds and follows the faces first,
                    then the workspace opens. "Start automatically from now
                    on" (also in Settings > Video) skips the click.
  DROP FILES HERE   Drag files onto the window. One file opens; several go
                    straight to the export queue.
  RECENT            Your latest SAVED files (never your originals). Click one
                    to open it; right-click to show it in its folder.

WORKSPACE (where you choose what is redacted)
  Top        File, Edit, View and Help menus; "Search commands" (Ctrl K) finds
             every action and shows its shortcut; EXPORT on the right.
  Left       Tools: Select, Add area, Hand, Zoom; the eye is Hold to reveal.
             MEDIA lists the files you have open. HISTORY lists every change.
  Middle     The picture, as it will be saved.
  Right      PROPERTIES: style, sliders, detection and the list of faces.
             For videos also TRANSCRIPT and TEXT STYLE (captions).
  Bottom     The TIMELINE (videos only), with a Captions lane.

CAPTIONS (videos; needs the captions pack, an installer option, about 1.5 GB)
  TRANSCRIPT   MAKE CAPTIONS (Ctrl Shift C) listens to the video on this
               computer (about 2x faster than real time on a recent laptop).
               Every word with its time; the word being spoken is marked;
               click a word to go there. Names, places, dates, phone numbers
               and addresses are marked in colour with the reason (names,
               places and dates in English only). REDACT (Ctrl R), REDACT
               EVERYWHERE, OK TO KEEP; F8 goes to the next word to check.
               Redacted words: a black bar or [redacted] in the captions,
               muted or bleeped in the sound. Voice disguise (can sometimes
               be reversed) or silence (the strongest choice).
  TEXT STYLE   14 styles drawn live on your video; font, colour, effects
               (outline, shadow, glow, background, 3D), animation, position.
               Save, rename, import and export your own styles.
  Export       Burned into the video, a caption track (MP4 or MKV), and .srt /
               .vtt files. Tracks and .srt / .vtt keep words and times only,
               not the text style. The receipt shows the speech check.

EXPORT QUEUE
  Files wait here and are saved one after another. START QUEUE begins,
  PAUSE QUEUE pauses (even in the middle of a video) and RESUME goes on. The
  X on a row cancels it. Select a finished file to see its RECEIPT.

GUIDE, SETTINGS, ABOUT
  The Guide explains everything on this page. Settings holds saved file names,
  the screenshot setting and the defaults for new files.


ON THE PICTURE
--------------
Every face the app finds gets an outline: the oval that will be covered.
    solid teal oval      = this face is redacted
    dashed oval          = this face is shown
Click a face to switch it. Every change is listed in HISTORY: click an earlier
step to go back to it, or press Ctrl Z (undo) and Ctrl Shift Z (redo).

  PREVIEW          Hides the outlines, so you see just the result (or press \).
                   Click the picture to go back to choosing faces.
  HOLD TO REVEAL   Hold the eye button (or the H key) to see the original for a
                   moment. The faces are redacted again when you let go, or after
                   3 seconds at most. Saving never uses this.
  ZOOM AND MOVE    Mouse wheel or pinch to zoom; drag with the Hand tool, the
                   middle mouse button or a two-finger swipe to move. FIT shows
                   the whole picture.


HIDE FACES IN ONE PHOTO
-----------------------
1. On Home, click OPEN PHOTO and pick a photo.
2. Click a face to switch it. With Add area (R), drag over a face the app did
   not find; click an added area to remove it.
3. Change the look on the right if you want (see STYLE AND ADJUST below).
4. Click EXPORT. The export queue shows the receipt; SHOW IN FOLDER opens the
   folder with the saved file selected.

The result is saved in Photos\Output with a new, neutral name, for example
IMG_4821.jpg (see SAVED FILE NAMES below).


HIDE FACES IN ONE VIDEO
-----------------------
1. On Home, click OPEN VIDEO and pick a video.
2. Click ANALYZE VIDEO and wait. The app looks for the faces and follows each one
   through the whole video. Each person gets a lane on the timeline:
       teal    the person is redacted there
       faint   the person is shown there
       empty   the person is not in the picture
   Small diamonds mark moments worth a second look (a face the app was not
   sure of, or a face that was followed for a while without being seen).
   Choose the speed first under DETECTION if you want:
       BEST      looks for faces in every frame (the safest)
       FASTER    looks in every 2nd frame and follows the faces between them
       FASTEST   looks in every 3rd frame
3. Move through the video:
       the playhead      drag it on the timeline
       Left / Right      one frame back or on
       Space             play or pause (the faces are redacted as they will be
                         saved; change the style or a slider while it plays)
       J K L             play backwards, stop, play forwards (press again to
                         go faster)
4. Click a face to switch it. "A click on a face changes" decides how far your
   click reaches:
       FRAME        only the frame you are looking at
       FROM HERE    from this frame to the end
       ALL          everywhere that person appears
   The switches under FACES change a whole person.
5. Click EXPORT. Long videos take a while; the queue shows the progress.

The result is saved in Videos\Output as an .mp4 with a neutral name, for
example VID_4821.mp4. The sound is kept.

Play also works before ANALYZE VIDEO: the app first finds the faces in the
next few seconds, then plays them.


MANY FILES AT ONCE
------------------
Drop several files on Home, or use ADD FILES or ADD FOLDER in the export
queue, then START QUEUE. Files added this way are saved with your default
style and settings (Settings > Defaults for new files).


REMOVE HIDDEN DATA WITHOUT HIDING FACES
---------------------------------------
Photos and videos often carry hidden data: where they were taken, the camera
or phone, dates, and more. When you open a file, the workspace tells you what
it contains.

  In the export queue, turn on "Remove hidden data only" before adding files,
  or choose File > Remove hidden data only in the workspace.

No face is redacted. A copy is saved in the Output folder with a neutral name.
(Saved files never keep hidden data anyway, so you do not need to do this to
them as well.)


THE RECEIPT
-----------
Every saved file gets a receipt in the export queue:
  - how many faces were redacted
  - what was really removed: location, camera and device, date and time (or
    "No ... data" if the original had none)
  - "Original unchanged"
  - the saved name and size
  - the check after saving: the saved file is read again, and must carry no
    hidden data
  - the leak check: the saved file is searched again for faces, every frame
    of a video. "Leak check: 0 visible faces in 780 frames" is what you want
    to see. A face found outside the redacted areas (that you did not choose to
    show) is listed with its time; check it before sharing. Something that is
    only possibly a face is listed as "worth a look". (Settings > Leak check;
    it makes saving a video take longer.)
If the check fails, the receipt says so in red. Do not share that file.


HARDENED BLUR AND PIXELATE
--------------------------
On by default (Settings > Hardened redaction). Before blurring or
pixelating, each face is shrunk a lot and covered with random noise that is
new every time, so a redacted face is much harder to sharpen back or to
match against a guessed face. It looks the same at normal viewing. For high-risk material,
use SOLID or STICKER: they cover the face completely.


INSPECT HIDDEN DATA
-------------------
File > Inspect hidden data... (Ctrl I) lists everything hidden in the file on
screen: location, camera and phone details, dates, captions and names,
editing history, colour profile and more, each with its value.


SAVED FILE NAMES
----------------
A saved file never gets the original name, because names often contain the
date a photo was taken. Choose a style in Settings:
  LIKE A PHONE PHOTO   IMG_4821.jpg, VID_4821.mp4 (the usual choice)
  RANDOM LETTERS       a8f3c2e1.jpg
  CUSTOM START         Family_a8f3c2e1.jpg (letters, numbers, _ and - only,
                       at most 16)
A name never contains the date, the time, the original name or the app's name.
If a name is already in the folder, the app picks another one.


STYLE AND ADJUST
----------------
STYLE (keys B, P, S)
  BLUR       Softens the face.
  PIXELATE   Turns it into blocks.
  SOLID      Covers it with a dark oval.

ADJUST (drag the slider, or drag left and right on the number, or click the
number and type; the picture changes while you drag)
  BLUR STRENGTH       Higher makes faces harder to recognize. With PIXELATE
  (BLOCK SIZE)        this is the size of the blocks. Not used by SOLID.
  EDGE SOFTNESS       Higher fades the edge of the redacted area more gently.
  COVERAGE            The size of the redacted area around each face ([ and ]).

DETECTION
  HOW SURE            Faces the app is at least this sure of start redacted.
                      Lower redacts more, but may also redact things that are not
                      faces.
  KEEP FOLLOWING      Videos only. Lower keeps following a face when it is
                      hard to see. Changing it needs a new ANALYZE VIDEO.
  FIND MORE FACES     About 3 times slower. Finds smaller and more distant
                      faces.

Each face is redacted as strongly as its own size needs, so a big face next to
small ones is redacted just as well.


KEYBOARD
--------
  Ctrl K   search commands         Ctrl O   open           Ctrl E   export
  Ctrl /   all the shortcuts       Ctrl I   inspect hidden data
  Ctrl Z   undo                    Ctrl Shift Z  redo
  Space    play / pause            J K L    shuttle        Left / Right  one frame
  B P S    Blur / Pixelate / Solid [ ]      coverage       \        Preview
  H (hold) reveal the original     V R G Z  Select / Add area / Hand / Zoom
Tab moves between all controls; Enter or Space presses the one in focus.

Animations follow the Windows setting "Show animations in Windows"
(Settings > Accessibility > Visual effects).


FILES IT CAN OPEN
-----------------
  Photos   .jpg  .jpeg  .png  .bmp  .webp  .heic  .heif  .hif
           (HEIC / HEIF: iPhone and Android photos; saved results are .jpg)
  Videos   .mp4  .mov  .avi  .mkv  .m4v


NEW HERE?
---------
The first time RedactStudio starts, a three-slide tutorial shows how it works
(Help > Tutorial shows it again). On Home, SAMPLE PHOTO and SAMPLE VIDEO open
pictures with drawn faces (not real people) and fake hidden data, to try
everything safely.

Keyboard: Tab reaches every control, including the faces on the picture: arrow
keys move between faces and Space redacts or shows one. Ctrl / lists every
shortcut. Windows contrast themes are followed (the app uses the theme's own
colours then).

While RedactStudio exports in the background, its taskbar button shows the
progress; when a long export finishes it can tell you with a Windows
notification ("Export complete", never file names; Settings > Notifications).
Right-click the taskbar button for Open photo / Open video and your recent saved
copies. Several files selected and opened together (right-click > Redact with
RedactStudio) go to the export queue together.


IF SOMETHING GOES WRONG
-----------------------
"Something went wrong"
  Your original files are safe. Close the window and try again. COPY DETAILS
  puts a description on the clipboard (your file names, folders and user name
  are taken out), if you want to send it; nothing is sent by the app.

Opening a file while RedactStudio is already open
  It opens in the window that is already open (several files go to the
  export queue).

The app does not open
  Check that the folder is not inside "Program Files", and that _internal is
  still next to RedactStudio.exe. Unzip the whole folder again if unsure.

A face was missed
  Lower HOW SURE, or turn on FIND MORE FACES. For a video, use BEST. You can
  also click the dashed oval on that face. On a photo, drag with Add area.

Something that is not a face got redacted
  Click its oval to switch it off, or raise HOW SURE.

A video was saved without sound, or videos can't be cleaned
  ffmpeg.exe is missing. It must be in the same folder as RedactStudio.exe.

A screenshot of the app is empty or black
  The setting "Block screenshots and screen recordings of this window" is on.
  It is off by default. To keep your photos out of screenshots, turn it on in
  Settings > Screenshots. Turn it off again while you take a screenshot of the
  app.


FEEDBACK FOR THIS TEST
----------------------
If you hit a problem, it helps to send:
  - what you clicked just before it happened
  - what the receipt or the message at the bottom of the window said
  - whether it was a photo or a video, and the file type (for example .jpg)

Please do not send the photo or video itself unless you are asked to.


--
The lettering is Nunito (SIL Open Font License, see _internal\fonts\nunito\OFL.txt).
Sticker covers use Noto Emoji pictures (see THIRD-PARTY-NOTICES.txt).

RedactStudio is open source, made by the RedactStudio authors.
Project page: https://github.com/<account>/RedactStudio
