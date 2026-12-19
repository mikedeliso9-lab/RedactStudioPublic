import QtQuick
import "../theme"
import "../components"

// PRIVACY: what RedactStudio does with files, what it keeps and where, what it removes, and what it can't protect.
Item {
    readonly property var places: studio.privacyPlaces()

    Flickable {
        id: scroll
        anchors.fill: parent
        contentHeight: col.height + 96
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        Column {
            id: col
            x: 56
            y: 44
            width: Math.min(720, scroll.width - 112)
            spacing: 24
            Caps { text: qsTr("Privacy"); font.pixelSize: Theme.px(24) }

            Block {
                title: qsTr("Everything stays on this computer")
                body: qsTr("RedactStudio never connects to the internet. Nothing is uploaded: not your photos, not your videos, not their names. There is no account, no analytics, and no automatic crash reports. If something goes wrong, the app shows what happened; the details only leave your computer if you copy them and send them yourself (your file names, folders and user name are taken out first).")
            }
            Block {
                title: qsTr("What it keeps, and where")
                body: qsTr("Your settings, the copies you save, and the projects you save (below). Nothing else: no list of the files you opened, no history once you close a file, no copies of your originals.\n\nSaved copies: ") + places.library + qsTr("\nSettings: ") + places.settings + qsTr("\n\nRemembered between runs: the window's size and place, panel sizes, and the last folder you opened files from (the folder, never the files' names). Uninstalling an installed RedactStudio removes the settings. Your saved photos and videos are kept, unless you tick \"Also delete my saved photos and videos\" in the uninstaller.")
            }
            Block {
                title: qsTr("Projects and recovery files")
                body: qsTr("A project (.redact) holds your edit: the face choices, where each face is in each frame, areas, captions and styles, and the name, size and fingerprint of the original file. It never holds the video or photo, a frame, a thumbnail or what a face looks like. A project is always encrypted (AES-256) with your password. RedactStudio does not keep the password or a hint, so nobody can open the project without it. It is saved where you choose.

While you work, an encrypted recovery copy is kept, so your work can be restored after a crash or a power cut. A saved project's copy uses its password. Other work uses a key that only your user account on this computer can unlock. The copies are deleted when RedactStudio closes normally, after you restore or discard them, and after 7 days. You can turn them off in Settings.

Recovery copies: ") + places.recovery + qsTr("
The list of recent projects (their places on this computer) is kept in the settings; Home shows only their names.

Redacted preview pictures of frames you have seen are kept in memory while a file is open, so moving back over them is instant (Settings > Preview memory). They are never written to the disk.")
            }
            Block {
                title: qsTr("Proxies of large videos")
                body: qsTr("For a video larger than 1080p (or when you ask for one), RedactStudio makes a proxy: a small copy of its frames, so editing is quick. The proxy is encrypted (AES-256) with a key that exists only in memory while RedactStudio runs, so nobody can read it, and no plain picture or video is written. It is deleted when you close the video and when RedactStudio closes; one left by a crash cannot be read and is deleted at the next start. A saved project does not keep it. The export always uses the original video.

Proxies: ") + places.proxies
            }
            Block {
                title: qsTr("What it removes from saved files")
                body: qsTr("Every saved photo and video has its hidden data removed: location (GPS), camera and phone details (make, model, serial number), dates and times, names, captions, editing history and colour profiles. After saving, the saved file is read again to check, and it is searched for faces once more (the leak check). Your original files are never changed.")
            }
            Block {
                title: qsTr("Captions and speech")
                body: qsTr("Captions are made on this computer: the speech model is part of the app and is never downloaded or updated by itself. The sound of your video is not sent anywhere. The transcript is kept in memory only, while the video is open; it is not saved, except as the captions you choose to export.

A caption track in a saved video carries only the words, their times and a language tag. Words you redact are left out of the captions, the caption track and the .srt / .vtt files, and are muted or bleeped in the sound. After saving, the app listens to the saved video again at each redacted word (the speech check).

Voice disguise can sometimes be reversed. To keep a voice from being recognised, replace it with silence.")
            }
            Block {
                title: qsTr("What it can't protect")
                warn: true
                body: qsTr("RedactStudio redacts the faces it finds, and only those you leave redacted. It can miss faces: small, far away, turned away, in shadow, partly covered, or on screens, posters and reflections. It does not redact anything else that can identify someone: hair, tattoos, clothes, name tags, bodies, places, car number plates, text and signs, or what is on screens. In videos, voices and sounds are kept as they are, unless you redact words or replace the voice (Captions and speech). Names can be missed in the transcript: read it before you export.\n\nCheck every result before you share it. For high-risk material use Solid, and leave out anything you are not sure about.")
            }
            Block {
                title: qsTr("Screenshots")
                body: qsTr("The window can be kept out of screenshots and screen recordings: turn on \"Block screenshots and screen recordings of this window\" in Settings. It is off by default. Other apps on your computer can still see the files you open.")
            }
        }
    }

    component Block: Column {
        property string title
        property string body
        property bool warn: false
        width: col.width
        spacing: 8
        Row {
            spacing: 8
            Icon { visible: parent.parent.warn; name: "warning"; size: 16; color: Theme.danger; anchors.verticalCenter: parent.verticalCenter }
            Caps { text: parent.parent.title; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
        }
        Txt {
            width: parent.width
            text: parent.body
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere   // (long folder paths break too)
            elide: Text.ElideNone
            lineHeight: 1.25
            numbers: true
        }
    }
}
