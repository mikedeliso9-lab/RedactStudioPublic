import QtQuick
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// GUIDE: how to use the app, in Simplified Technical English (see the note on the sections).
Item {
    id: guide
    readonly property bool mac: studio.system() === "mac"
    // Written in ASD-STE100 Simplified Technical English: instructions are imperative, one instruction in each
    // sentence, at most 20 words; descriptions at most 25 words; active voice; one word for one meaning (GLOSSARY.md).
    readonly property var sections: [
        [qsTr("Start"), [
            qsTr("When you start RedactStudio for the first time, a tutorial with three slides shows. To see it again, select Help > Tutorial."),
            qsTr("To try the app safely, click Sample photo or Sample video on Home."),
            qsTr("The samples contain made-up hidden data, so you can see what the app removes.")]],
        [qsTr("Redact faces the simple way"), [
            qsTr("When Show advanced tools is off, the panel on the right shows the main controls."),
            qsTr("The app redacts every face that it finds."),
            qsTr("Click a face on the picture to keep it visible. Click it again to redact it."),
            qsTr("Under Faces, each face shows the button Covered or Visible."),
            qsTr("To redact all faces again, click Cover everyone again."),
            qsTr("If the app did not find a face in a photo, click Missed a face? Add a cover. Then drag over the face."),
            qsTr("In a video, turn on the switch next to Brief faces to cover all brief faces at once."),
            qsTr("Brief faces are people that are on the screen for less than 1 second."),
            qsTr("Under Cover with, select Blur, Pixelate, Solid or Sticker."),
            qsTr("When you select Sticker, select a sticker below it."),
            qsTr("Solid and Sticker cover the face fully."),
            qsTr("Under Strength, select Light, Strong or Maximum. Strength applies to Blur and Pixelate."),
            qsTr("Light is softer to look at. Use Strong or Maximum for sensitive material."),
            qsTr("To see the original for a short time, hold Hold to peek at the original."),
            qsTr("The original shows for 3 seconds at most. Saved copies are always redacted."),
            qsTr("Look at every face before you save. The app can miss a face."),
            qsTr("Click Save to make the saved copy. The location and the hidden data are removed.")]],
        [qsTr("Redact faces in a photo"), [
            qsTr("Click Pick photos on Home, or press Ctrl O. Then select a photo."),
            qsTr("You can also drop a photo on the window."),
            qsTr("The app puts an outline on each face that it finds. A solid outline shows that the face is redacted."),
            qsTr("A dashed outline shows that the face is shown."),
            qsTr("Click a face to change it from redacted to shown, or from shown to redacted."),
            qsTr("If the app did not find a face, select Add area (R). Then drag over the face."),
            qsTr("To change or remove an area, see Add and change an area."),
            qsTr("Under Style, select Blur, Pixelate, Solid or Sticker."),
            qsTr("When you select Sticker, select one of the stickers below it."),
            qsTr("A sticker covers the face as fully as Solid does."),
            qsTr("Under Adjust, use the sliders to change the strength, the edge and the size of the redaction."),
            qsTr("Click Export, or press Ctrl E. The app adds the file to the export queue.")]],
        [qsTr("Add and change an area"), [
            qsTr("Use an area to redact a thing that is not a face, or a face the app did not find."),
            qsTr("Select Add area (R). Then drag on the picture. To draw a circle or a square, hold Shift."),
            qsTr("The new area is selected. Drag it to move it. It snaps to the centre, to the edges and to other areas."),
            qsTr("To move it freely, hold Ctrl while you drag it."),
            qsTr("Drag a square to change the size. Hold Shift to keep the proportions."),
            qsTr("To change the size from the centre, hold Alt while you drag a square."),
            qsTr("Drag the round handle to turn the area. Hold Shift to turn it in steps of 15 degrees."),
            qsTr("To make the area straight again, double-click the round handle."),
            qsTr("Press O for an oval or R for a rectangle. You can also select Oval (O) or Rectangle (R) under Shape in Properties."),
            qsTr("In Properties, type the position, the size or the rotation of the area. You can also drag on a number to change it."),
            qsTr("To give the area its own style, select Use its own style. Then select the style for that area."),
            qsTr("To make a copy, click Duplicate or press Ctrl D. To remove the area, click Delete or press Delete."),
            qsTr("Use the arrow keys to move a selected area. Hold Alt to change its size. Hold Ctrl to turn it."),
            qsTr("To select the next area or face, press Tab. To release the area, press Esc or click the picture."),
            qsTr("If an area is on a face, the first click selects the area. The next click goes to the face."),
            qsTr("In a video, a new area starts at the playhead and continues to the end of the video."),
            qsTr("In a video, each area has a lane on the timeline. Drag the ends of the lane to set its start and its end."),
            qsTr("To split an area at the playhead, press S."),
            qsTr("To move the area with a thing that moves, select Follow this area. The app follows it on this computer."),
            qsTr("If you move the area at a frame, the app follows it again from that frame."),
            qsTr("A small diamond on the lane shows a moment where the app was not sure. Look at that moment again.")]],
        [qsTr("Analyze a video"), [
            qsTr("Open a video in the same way as a photo. The Analyze video screen shows first."),
            qsTr("The app must find and follow each face before you can change the video."),
            qsTr("Click Analyze video, or press Enter."),
            qsTr("To start the analysis each time that a video opens, select Start automatically from now on."),
            qsTr("You can also set this in Settings > Video."),
            qsTr("To change the speed or how sure the app must be, click More options before you start."),
            qsTr("To make captions too, select Also make captions under More options."),
            qsTr("The app makes the captions at the same time as the analysis. This takes less time in total."),
            qsTr("During the analysis, the screen shows the progress, the time left and the number of faces found."),
            qsTr("The small pictures show the most recent frames. The app redacts each face in them."),
            qsTr("To stop the analysis, click Cancel. The app does not change the video."),
            qsTr("You can go to Home or open other files. The analysis continues."),
            qsTr("When the analysis is complete, the workspace opens. Each person has a lane on the timeline."),
            qsTr("If you change the analysis settings later, click Analyze again. Your face choices for this video start again.")]],
        [qsTr("Redact faces in a video"), [
            qsTr("Open a video and analyze it. The app follows each face through the full video."),
            qsTr("Each person gets a lane on the timeline. The coloured part of a lane shows where the person is covered."),
            qsTr("A small diamond on a lane shows a moment that you must look at again."),
            qsTr("To move through the video, drag the playhead. You can also press the Left and Right arrow keys."),
            qsTr("Press Space to play or stop the video. Press J, K or L to play backward, stop or play forward."),
            qsTr("Press L again to play faster: 2 times, then 4 times. The voices keep their normal pitch."),
            qsTr("To set the normal speed, click the speed button next to the time. Select a speed from 0.25 times to 2 times."),
            qsTr("Press Shift and the Left or Right arrow key to go back or forward 1 second."),
            qsTr("To play one part again and again, press I at its start and O at its end. Then press Ctrl L."),
            qsTr("To stop the loop, press Ctrl L again. To remove the marks, press Alt X."),
            qsTr("Click a caption on the timeline to play from it. Right-click it and select Loop this caption to examine it."),
            qsTr("When you drag the playhead, you hear a short part of the sound. To stop this, go to Settings > Playback quality."),
            qsTr("The video plays with its sound. You hear the sound as the app exports it."),
            qsTr("Muted words are silent and bleeped words have a bleep, as in the saved video."),
            qsTr("To turn the sound off or on, press M or click the speaker button next to the time. Use the slider to change the volume."),
            qsTr("Each frame shows only after its redaction. If the computer is too slow, the app does not show some frames."),
            qsTr("If the computer is too slow, the video plays with smaller pictures. Then the timeline shows Preview: half quality."),
            qsTr("When you stop the video, the full picture comes back. The export always uses the full picture."),
            qsTr("To change this, go to Settings > Playback quality."),
            qsTr("Under A click on a face changes, select how much one click changes: Frame, From here or All."),
            qsTr("Frame changes only this frame. From here changes all frames to the end. All changes all frames of that person."),
            qsTr("To change a person in all frames, use the switch next to the person under Faces."),
            qsTr("Brief faces are people that are on the screen for less than 1 second. They are together at the end of Faces and of the timeline."),
            qsTr("Use the switch of Brief faces to redact or show all of them. To see each one, click List the brief faces."),
            qsTr("If a face goes out of the picture and comes back, the app can show it as a new person."),
            qsTr("Same person? under Faces shows people that look like one person. Click a face that is someone else to remove its check."),
            qsTr("Click Merge all or Merge checked. The merged people then have one switch and one lane."),
            qsTr("Click None of these if they are all other people. The app does not show them together again."),
            qsTr("To merge two people yourself, click the button next to a person under Faces. Then select Merge with."),
            qsTr("To make a merged person into separate people again, select Separate the merged faces in the same menu."),
            qsTr("Click Export. The Export queue shows the progress. You can pause or cancel the export.")]],
        [qsTr("Cut a video"), [
            qsTr("The Video lane on the timeline shows the parts of the video that the app saves."),
            qsTr("To remove a part, press I at its start and O at its end. Then press Shift Delete."),
            qsTr("The rest of the video moves up to close the gap. The timeline shows the shorter video."),
            qsTr("To keep only the part between the marks, select Edit > Keep only the part between the marks."),
            qsTr("To split the video at the playhead, press S. Then click a part on the Video lane and press Shift Delete to remove it."),
            qsTr("When an area is selected, S splits the area, not the video."),
            qsTr("To make a part shorter or longer, drag its start or its end on the Video lane."),
            qsTr("To get the full video back, select Edit > Put the whole video back. You can also undo each cut."),
            qsTr("The app redacts each frame that it saves in the same way as before the cut."),
            qsTr("The sound and the captions are cut at the same places as the picture.")]],
        [qsTr("Crop a photo or a video"), [
            qsTr("Click the Crop tool in the tool strip, or press X. A box shows on the picture."),
            qsTr("Drag the box to move it. Drag a square to change its size. Drag the round handle to turn it."),
            qsTr("Under Crop in Properties, select a shape: Free, 16:9, 9:16, 1:1 or 4:5."),
            qsTr("The dark part of the picture is not saved. The saved copy has the size of the box."),
            qsTr("To see the result, click Preview or press \\. To remove the crop, click Reset under Crop."),
            qsTr("The app redacts the full picture before it cuts out the box. A face at the edge of the box stays redacted."),
            qsTr("For a video, set Reframe automatically to on. The box follows the main people in the video."),
            qsTr("To correct the box, drag it at a frame. The correction applies from that frame."),
            qsTr("To remove all corrections, click Remove corrections.")]],
        [qsTr("Large videos, HDR videos and HEIC photos"), [
            qsTr("For a video larger than 1080p, the app makes a proxy. A proxy is a small copy for quick changes."),
            qsTr("Media shows the progress. The export always uses the original video, never the proxy."),
            qsTr("The proxy is encrypted. The app deletes it when you close the video and when you close the app."),
            qsTr("To use the original video for all pictures, select View > Use proxies on / off."),
            qsTr("To make a proxy for any video, select View > Make a proxy of this video."),
            qsTr("The app shows and saves HDR videos as standard videos. It adjusts the colours and the bright parts."),
            qsTr("The app opens HEIC and HEIF photos, for example from a phone. It saves them as JPG files without hidden data.")]],
        [qsTr("Captions"), [
            qsTr("Captions show the words that people say in a video."),
            qsTr("To make captions, open a video. Then click the Transcript tab, at the right of Properties."),
            qsTr("Select the language, or keep Find automatically. Then click Make captions, or press Ctrl Shift C."),
            qsTr("The app listens to the video on this computer. It does not send the sound to the internet."),
            qsTr("A long video takes some time. You can stop it in the card that shows the progress."),
            qsTr("With an NVIDIA graphics card, the app makes captions much faster. A small number of words can be different."),
            qsTr("The installer adds this as Faster captions on NVIDIA graphics. Settings > Captions shows what the app uses."),
            qsTr("To use the processor only, set Use the graphics card when available to off in Settings > Captions."),
            qsTr("The captions show on the video and in the Captions lane on the timeline. Press C to show or hide them."),
            qsTr("To move a caption, drag it in the lane. To make it shorter or longer, drag its edge."),
            qsTr("To split a caption at the playhead, press Alt S. To change the words, double-click the caption."),
            qsTr("Right-click a caption to merge it with the next caption or to give it its own style."),
            qsTr("Under Export captions as, select how the export keeps the captions."),
            qsTr("Burned into the video: the words are part of the picture, with the text style."),
            qsTr("A caption track: viewers can switch the captions on or off in their video player."),
            qsTr("The .srt and .vtt files: two small text files next to the saved video."),
            qsTr("A caption track and the .srt and .vtt files keep the words and the times only. They do not keep the font, the colours or the effects."),
            qsTr("The transcript stays in memory only. The app does not save it, except in the captions that you export.")]],
        [qsTr("Speech redaction"), [
            qsTr("The Transcript tab shows all words. The word that is spoken now has a white frame."),
            qsTr("Click a word to go to that time in the video. Use the search field to find a word."),
            qsTr("The app marks sensitive words with a coloured background, for example names, places, dates, phone numbers and addresses."),
            qsTr("Put the pointer on a marked word to see why the app marked it."),
            qsTr("Names, places and dates are found in English only. In other languages the app finds only patterns, for example phone numbers."),
            qsTr("Press F8 to go to the next word to check. Press Shift F8 to go to the previous word."),
            qsTr("Click a word, then click Redact or press Ctrl R. Shift-click a second word to select all words between them."),
            qsTr("Click Redact everywhere to redact the same words at each place in the video."),
            qsTr("If a marked word is safe, click OK to keep."),
            qsTr("A redacted word shows as a black bar or as [redacted] in the captions. In the sound, the app mutes it or puts a bleep on it."),
            qsTr("Voice disguise changes the pitch and the colour of the voice. Somebody can sometimes reverse a voice disguise."),
            qsTr("Replace the voice with silence removes the voice and keeps the captions. This is the strongest option."),
            qsTr("Voice disguise and silence apply to the whole video or to one or more stretches that you set with the playhead."),
            qsTr("Before the export, the app tells you if words that you did not check remain."),
            qsTr("After the export, the app listens to the saved video again at each redacted word. The receipt shows the result of this speech check."),
            qsTr("The app also measures the sound where you replaced the voice with silence. Voice disguise gets no check.")]],
        [qsTr("Text style"), [
            qsTr("Click the Text style tab to change how the burned-in captions look."),
            qsTr("At the top, each style shows on the current frame of your video. Click a style to use it."),
            qsTr("Under Font, select a font, its weight, its size and the space between the letters and the lines."),
            qsTr("Click the font name to see all fonts, each in its own font. Click the tick to add a font to Favorites."),
            qsTr("Under Color, click a colour to open the colour picker. Click Pick from the video to use a colour from the picture."),
            qsTr("Under Effects, add an outline, a shadow, a glow, a background or a 3D edge."),
            qsTr("Under Animation, select how each caption comes in, and its speed."),
            guide.mac ? qsTr("If Reduce motion is on in macOS, the preview does not move. The export always has the animation.")
                      : qsTr("If animations are off in Windows, the preview does not move. The export always has the animation."),
            qsTr("Under Position, put the captions at the bottom, at the top or at a place that you set."),
            qsTr("The captions move up automatically when they would cover a redacted face."),
            qsTr("To keep a style for later, click Save as my style. You can also export your styles to a file and import them again.")]],
        [qsTr("Move and resize a caption"), [
            qsTr("The captions are in a text box. Click the captions on the picture to select the box."),
            qsTr("A thin white frame with eight squares and a round handle shows the selected box."),
            qsTr("To move the box, drag it. To change its size, drag a square."),
            qsTr("When you change the width, the text goes onto more lines or fewer lines. The text size does not change."),
            qsTr("To make the text bigger or smaller with the box, hold Alt while you drag a square."),
            qsTr("To turn the box, drag the round handle. Hold Shift to turn it in steps of 15 degrees."),
            qsTr("To make the box straight again, double-click the round handle."),
            qsTr("The box snaps to the centre lines, the safe areas and the edges. Coloured lines show where it snaps."),
            qsTr("To move the box freely, hold Ctrl while you drag it. Then it does not snap."),
            qsTr("To see the safe areas all the time, select View > Show safe areas."),
            qsTr("Press Esc to release the box."),
            qsTr("With the keyboard, press Tab until the box has the focus. Then use the arrow keys to move it 1 pixel."),
            qsTr("Hold Shift to move it 10 pixels. Hold Alt to change its size."),
            qsTr("Under Position & size in the Text style tab, type the position, the size and the rotation."),
            qsTr("The values are percentages of the picture. Thus the box stays in the same place on a different video size."),
            qsTr("The box applies to all captions. To change one caption only, set Apply to this caption only to on."),
            qsTr("A small red dot on the Captions lane shows a caption with its own box or style."),
            qsTr("To go back to the shared box, set Apply to this caption only to off, or click Reset."),
            qsTr("The app does not move a box that you put in a position. If the box covers a redacted face, the picture shows Covers a redaction.")]],
        [qsTr("Use the keyboard"), [
            qsTr("Press Tab to go to the next control. Press Shift Tab to go back."),
            qsTr("Press Tab until a face on the picture has the focus. A white ring shows the face that has the focus."),
            qsTr("Press the arrow keys to go from one face to the next face."),
            qsTr("Press Space or Enter to redact or show the face that has the focus."),
            qsTr("Press Ctrl / to see all shortcuts. Press Ctrl K to find a command.")]],
        [qsTr("Many files at the same time"), [
            qsTr("Drop two or more files on Home. The files go to the export queue."),
            guide.mac ? qsTr("In Finder, select two or more files. Drag them to the RedactStudio icon in the Dock.")
                      : qsTr("In File Explorer, select two or more files. Right-click them, then select Redact with RedactStudio."),
            guide.mac ? qsTr("The files go to the export queue.")
                      : qsTr("This menu item is available only if you selected it when you installed RedactStudio. The files go to the export queue."),
            qsTr("In the export queue, use Add files or Add folder to add more files."),
            qsTr("The queue uses your default style and settings for each file."),
            qsTr("To remove only the hidden data and redact no face, set Remove hidden data only to on. Then add the files."),
            qsTr("Click Start queue to start. Click Pause queue to stop for a short time. Click Resume queue to continue."),
            guide.mac ? qsTr("While the queue runs, the RedactStudio icon in the Dock shows the progress.")
                      : qsTr("While the queue runs, the RedactStudio button on the taskbar shows the progress."),
            guide.mac ? qsTr("When a long export ends while RedactStudio is in the background, the RedactStudio icon in the Dock jumps.")
                      : qsTr("When a long export ends while RedactStudio is in the background, Windows shows a notification."),
            guide.mac ? qsTr("To stop this, go to Settings > Notifications.")
                      : qsTr("The notification never shows file names. To stop these notifications, go to Settings > Notifications.")]],
        [qsTr("Examine the result"), [
            qsTr("Click Preview, or press \\. The outlines go away and you see only the result."),
            qsTr("To go back from the preview, click the picture."),
            qsTr("To see the original, hold the eye button or the H key. The original shows for 3 seconds at most."),
            qsTr("When you release the button or the key, the redaction comes back immediately. The export never uses the original view."),
            qsTr("To zoom or move the picture, see Zoom and move the picture."),
            qsTr("History shows each change. Click a step to go back to it."),
            qsTr("Press Ctrl Z to undo a change. Press Ctrl Shift Z to redo it.")]],
        [qsTr("Zoom and move the picture"), [
            qsTr("To zoom in or out, turn the mouse wheel. The picture zooms around the pointer."),
            qsTr("You can also press Ctrl + and Ctrl −. After you click the picture, the + and − keys also zoom."),
            qsTr("To see the full picture, click Fit, press 0, or double-click an empty part of the picture."),
            qsTr("To see the picture at its real size, press 1."),
            qsTr("To move a zoomed picture, drag an empty part of it."),
            qsTr("A drag that starts on a face, an area or the caption box changes that item. The picture does not move."),
            qsTr("You can also hold Space and drag, drag with the middle mouse button, or use the Hand tool (G)."),
            qsTr("A short press on Space starts or stops the video, as before."),
            qsTr("On a trackpad or a touchscreen, move two fingers to move the picture. Pinch to zoom."),
            qsTr("After you click the picture, press Alt and an arrow key to move it. Hold Shift for larger steps."),
            qsTr("When you zoom in, a small copy of the picture shows in the lower-right corner. Its frame shows the part on the screen."),
            qsTr("Drag the frame to move the picture. Click the small copy to go to that part."),
            qsTr("On the timeline, move two fingers to the left or right to move through the video. Pinch to zoom the timeline."),
            qsTr("With a mouse, hold Shift and turn the wheel to move through the timeline. Hold Ctrl to zoom it."),
            qsTr("To change what the mouse wheel and the trackpad do, go to Settings > Navigation.")]],
        [qsTr("Hidden data"), [
            qsTr("Photos and videos often contain hidden data. Examples are the location, the camera or phone, and the date."),
            qsTr("The app removes the hidden data from each saved copy. Then it reads the saved copy again to make sure."),
            qsTr("The app does not change your original files."),
            qsTr("To see all hidden data in the file on the screen, press Ctrl I."),
            qsTr("A saved copy does not get the original name, because a name often contains a date."),
            qsTr("To change how the app names saved copies, go to Settings > Saved file names.")]],
        [qsTr("Hardened redaction"), [
            qsTr("Hardened is under Style in Properties. It is on by default."),
            qsTr("When Hardened is on, the app makes each face smaller and adds random noise. Then it blurs or pixelates the face."),
            qsTr("Because of this, nobody can make the face sharp again or compare it with a guess."),
            qsTr("In a video, each face keeps the same noise. Thus the redaction does not flicker."),
            qsTr("When it is important that nobody knows a face, use Solid or Sticker. They cover the face fully.")]],
        [qsTr("After the export"), [
            qsTr("The receipt shows what the app redacted and removed. It also shows the checks on the saved copy."),
            qsTr("The leak check searches the saved copy for faces that are still visible."),
            qsTr("If the leak check finds a face, the receipt shows a warning with the time of the face."),
            qsTr("If you see a warning, open the file again. Then examine the faces at that time."),
            qsTr("The app can miss a face. Examine each result before you share it.")]],
        [qsTr("Save and open a project"), [
            qsTr("A project keeps your work in a file: the face choices, the areas, the captions and the styles."),
            qsTr("A project does not contain the video or the photo. It contains no pictures of faces."),
            qsTr("To save a project, select File > Save project, or press Ctrl S."),
            qsTr("Type a password two times. The app encrypts the project with this password."),
            qsTr("The app does not keep the password. If you forget the password, nobody can open the project."),
            qsTr("To save a copy with a different name, select File > Save project as..."),
            qsTr("To open a project, select File > Open project..., or press Ctrl Shift O. Then type the password."),
            qsTr("Home shows the names of your recent projects under Projects. Click a name to open that project."),
            qsTr("If the video moved, the app asks you to find it. Click Find the file, then select the video."),
            qsTr("The app opens the project only with the same video. It compares the fingerprint of the file.")]],
        [qsTr("Recover your work"), [
            qsTr("While you work, the app keeps an encrypted copy of your work. This copy is the recovery file."),
            qsTr("The app updates the copy 30 seconds after a change, and after an analysis or an export starts."),
            qsTr("If RedactStudio stops unexpectedly, the next start asks: Restore your last work?"),
            qsTr("Click Restore to continue your work. Click Discard to delete the copy."),
            qsTr("To restore a saved project, type the password of that project."),
            qsTr("The app deletes the copies when it closes correctly, and after 7 days."),
            qsTr("To change the time, select Settings > Autosave and recovery."),
            qsTr("To stop the copies, turn off Keep a copy of my work. The app then deletes the copies.")]],
        [qsTr("Where your files go"), [
            guide.mac ? qsTr("Installed app: photos go to a RedactStudio folder in your Pictures folder. Videos go to one in your Movies folder.") : qsTr("Installed app: photos go to a RedactStudio folder in your Pictures folder. Videos go to one in your Videos folder."),
            qsTr("If the app is not installed, the files go to the RedactStudio folder next to the app."),
            qsTr("Each folder has an Input folder and an Output folder. Saved copies go to the Output folder."),
            qsTr("To open the folder of the file on the screen, select File > Show saved files in folder."),
            guide.mac ? qsTr("To remove your settings, delete the RedactStudio folder in Application Support.") : qsTr("When you uninstall RedactStudio, it removes your settings."),
            guide.mac ? qsTr("Your saved photos and videos stay in the RedactStudio folders in Pictures and Movies.") : qsTr("Your saved photos and videos stay, unless you select \"Also delete my saved photos and videos\".")]],
        [qsTr("Shortcuts"), [
            qsTr("Ctrl K: find a command.   Ctrl O: open.   Ctrl E: export.   Ctrl Z / Ctrl Shift Z: undo / redo."),
            qsTr("Space: play or stop.   J K L: backward, stop, forward.   M: sound on or off.   Left / Right: one frame.   B P Shift S Shift K: Blur, Pixelate, Solid, Sticker."),
            qsTr("Ctrl Shift C: make captions.   C: show or hide captions.   Alt S: split a caption.   Ctrl R: redact the selected words.   F8 / Shift F8: next or previous word to check."),
            qsTr("[ and ]: smaller or larger redaction.   \\ : preview.   H (hold): original.   V R X G Z: Select, Add area, Crop, Hand, Zoom.   S: split.   Shift Delete: remove a part.")]],
        [qsTr("If you have a problem"), [
            qsTr("If the app did not find a face, decrease How sure, or set Find more faces to on."),
            qsTr("For a video, set Analysis speed to Best. For a photo, use Add area."),
            qsTr("If the app redacted something that is not a face, click its outline to show it. You can also increase How sure."),
            qsTr("If a video has no sound after the export, put the FFmpeg program in the same folder as the app."),
            qsTr("If a screenshot of the app is black, the switch in Settings is on. This keeps faces private."),
            qsTr("This switch is off by default. To take a screenshot of the window, go to Settings > Screenshots. Set \"Block screenshots and screen recordings of this window\" to off.")]]
    ]

    Flickable {
        id: scroll
        anchors.fill: parent
        contentHeight: col.height + 96
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        clip: true
        Column {
            id: col
            x: 56
            y: 44
            width: Math.min(760, scroll.width - 112)
            spacing: 24
            Caps { text: qsTr("Guide"); font.pixelSize: Theme.px(24) }
            Repeater {
                model: guide.sections
                delegate: Column {
                    required property var modelData
                    width: col.width
                    spacing: 12
                    Caps { text: modelData[0]; color: Theme.text2 }
                    Repeater {
                        model: modelData[1]
                        delegate: Row {
                            required property string modelData
                            required property int index
                            width: col.width
                            spacing: 12
                            Txt { text: (index + 1) + "."; numbers: true; color: Theme.text3; width: 24; elide: Text.ElideNone; verticalAlignment: Text.AlignTop }
                            Txt {
                                width: parent.width - 36
                                text: studio.keyWords(modelData)
                                wrapMode: Text.WordWrap
                                elide: Text.ElideNone
                                lineHeight: 1.2
                                verticalAlignment: Text.AlignTop
                            }
                        }
                    }
                }
            }
            QuietButton { text: qsTr("About RedactStudio"); iconName: "info"; onClicked: studio.go("about") }
        }
    }
}
