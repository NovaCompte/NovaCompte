"""The menu bar of NovaCompte on a Mac (macOS only).

Without the Edition menu, Cmd+C and Cmd+V do nothing in the window: macOS reads the shortcuts from the
menus. An item with no target goes to whatever has the focus, or to the application.
"""

from AppKit import (
    NSEventModifierFlagCommand, NSEventModifierFlagControl, NSEventModifierFlagOption, NSEventModifierFlagShift, NSMenu,
    NSMenuItem,
)

from launcher.texts import tr

CMD = NSEventModifierFlagCommand
SEPARATOR = None
OURS = True
"""Marks the items answered by the window of NovaCompte (see MacWindow); the others are macOS's own."""

MENUS = (
    ("NovaCompte", (
        ("À propos de NovaCompte", "orderFrontStandardAboutPanel:", "", 0, False),
        SEPARATOR,
        ("Verrouiller NovaCompte", "lockNow:", "l", CMD, OURS),
        SEPARATOR,
        ("Masquer NovaCompte", "hide:", "h", CMD, False),
        ("Masquer les autres", "hideOtherApplications:", "h", CMD | NSEventModifierFlagOption, False),
        ("Tout afficher", "unhideAllApplications:", "", 0, False),
        SEPARATOR,
        ("Quitter NovaCompte", "terminate:", "q", CMD, False),
    )),
    ("Édition", (
        ("Annuler la saisie", "undo:", "z", CMD, False),
        ("Rétablir", "redo:", "z", CMD | NSEventModifierFlagShift, False),
        SEPARATOR,
        ("Couper", "cut:", "x", CMD, False),
        ("Copier", "copy:", "c", CMD, False),
        ("Coller", "paste:", "v", CMD, False),
        ("Tout sélectionner", "selectAll:", "a", CMD, False),
    )),
    ("Affichage", (
        ("Actualiser", "reloadPage:", "r", CMD, OURS),
        SEPARATOR,
        ("Agrandir", "zoomPageIn:", "+", CMD, OURS),
        ("Réduire", "zoomPageOut:", "-", CMD, OURS),
        ("Taille normale", "zoomPageReset:", "0", CMD, OURS),
        SEPARATOR,
        ("Plein écran", "toggleFullScreen:", "f", CMD | NSEventModifierFlagControl, False),
    )),
    ("Fenêtre", (
        ("Placer dans le Dock", "performMiniaturize:", "m", CMD, False),
        ("Fermer", "performClose:", "w", CMD, False),
        SEPARATOR,
        ("NovaCompte", "showWindow:", "", 0, OURS),
    )),
)
"""Menus, then items: text, action, key, modifiers, answered by us or not."""


def install(app, target) -> None:
    """Give app the menu bar above, translated; target answers the items marked OURS."""
    bar = NSMenu.alloc().init()
    for title, items in MENUS:
        menu = NSMenu.alloc().initWithTitle_(tr(title))
        for entry in items:
            if entry is SEPARATOR:
                menu.addItem_(NSMenuItem.separatorItem())
                continue
            text, action, key, modifiers, ours = entry
            item = menu.addItemWithTitle_action_keyEquivalent_(tr(text), action, key)
            item.setKeyEquivalentModifierMask_(modifiers)
            if ours:
                item.setTarget_(target)
        holder = NSMenuItem.alloc().init()
        holder.setSubmenu_(menu)
        bar.addItem_(holder)
    app.setMainMenu_(bar)
