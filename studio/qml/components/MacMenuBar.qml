import QtQuick
import Qt.labs.platform as Platform

// macOS: the menu bar at the top of the screen, made from the same list as the title bar's menus on Windows
// (studio.menuBar()). About, Settings and Quit go to the app menu (RedactStudio) with ⌘ , and ⌘ Q, by their roles.
// Every item runs through the window's runCommand, so it does exactly what the menus and Ctrl K do.
Platform.MenuBar {
    id: bar
    required property var host        // Main.qml: commandAvailable(id), runCommand(id), menusFree

    Instantiator {
        model: studio.menuBar()
        onObjectAdded: (index, object) => bar.insertMenu(index, object)
        onObjectRemoved: (index, object) => bar.removeMenu(object)
        delegate: Platform.Menu {
            id: macMenu
            required property var modelData
            title: modelData.title

            Instantiator {
                model: macMenu.modelData.items
                onObjectAdded: (index, object) => macMenu.insertItem(index, object)
                onObjectRemoved: (index, object) => macMenu.removeItem(object)
                delegate: Platform.MenuItem {
                    required property var modelData
                    text: modelData.label
                    shortcut: modelData.shortcut
                    role: modelData.role === "about" ? Platform.MenuItem.AboutRole
                        : modelData.role === "settings" ? Platform.MenuItem.PreferencesRole
                        : modelData.role === "quit" ? Platform.MenuItem.QuitRole
                        : Platform.MenuItem.NoRole      // never guessed from the text
                    enabled: bar.host.commandAvailable(modelData.id) && (bar.host.menusFree || modelData.id === "palette")
                    onTriggered: bar.host.runCommand(modelData.id)
                }
            }
        }
    }
}
