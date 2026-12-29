"""English of the texts the launcher shows by itself: message boxes, icon menu, waiting page, menus of the Mac window.

Same rule as the interface (frontend/js/i18n.js): the French text is its own key, and a text without
English stays French. The language is read each time, so a choice made in NovaCompte applies to the
next message; the menus and the icon follow it at the next start.
"""

import logging

logger = logging.getLogger(__name__)

ENGLISH = {
    # Message boxes of both launchers
    "NovaCompte n'a pas pu démarrer : installation incomplète. Réinstallez NovaCompte.":
        "NovaCompte could not start: the installation is incomplete. Install NovaCompte again.",
    "Vous avez fermé la fenêtre de NovaCompte. Voulez-vous quitter NovaCompte ?\n\n"
    "Oui : quitter NovaCompte.\n"
    "Non : le réduire dans la zone de notification, près de l'horloge. "
    "Cliquez sur son icône pour rouvrir la fenêtre.\n"
    "Annuler : rouvrir la fenêtre.":
        "You closed the NovaCompte window. Do you want to quit NovaCompte?\n\n"
        "Yes: quit NovaCompte.\n"
        "No: keep it in the notification area, near the clock. "
        "Click its icon to open the window again.\n"
        "Cancel: open the window again.",
    "NovaCompte démarre déjà ou ne répond pas. Patientez quelques secondes, puis relancez-le.":
        "NovaCompte is already starting, or does not answer. Wait a few seconds, then start it again.",
    "NovaCompte ne trouve aucun port libre entre 8000 et 8010 sur cet ordinateur. "
    "Fermez le programme qui les occupe, puis relancez NovaCompte.":
        "NovaCompte finds no free port between 8000 and 8010 on this computer. "
        "Close the program that uses them, then start NovaCompte again.",
    "NovaCompte n'a pas pu démarrer. Le détail est dans le journal : {log}":
        "NovaCompte could not start. The details are in the log: {log}",
    "NovaCompte n'a pas pu redémarrer : relancez-le. Le détail est dans le journal : {log}":
        "NovaCompte could not restart: start it again. The details are in the log: {log}",
    # Icon near the clock
    "Ouvrir NovaCompte": "Open NovaCompte",
    "Verrouiller": "Lock",
    "Quitter": "Quit",
    # Mac
    "NovaCompte n'a pas pu démarrer : installation incomplète. "
    "Téléchargez NovaCompte de nouveau et remplacez l'application.":
        "NovaCompte could not start: the installation is incomplete. "
        "Download NovaCompte again and replace the application.",
    "NovaCompte n'est pas encore installé. Faites glisser l'icône NovaCompte dans le dossier Applications, "
    "puis ouvrez NovaCompte depuis ce dossier.":
        "NovaCompte is not installed yet. Drag the NovaCompte icon to the Applications folder, "
        "then open NovaCompte from that folder.",
    "NovaCompte s'est arrêté à cause d'une erreur : relancez-le. Le détail est dans le journal : {log}":
        "NovaCompte stopped because of an error: start it again. The details are in the log: {log}",
    "Une saisie n'est pas enregistrée dans NovaCompte. Si vous continuez, elle sera perdue.":
        "Something you typed is not saved in NovaCompte. If you continue, it will be lost.",
    "Le fichier n'a pas pu être enregistré. {reason}": "The file could not be saved. {reason}",
    "Choisissez le dossier où NovaCompte range vos données": "Choose the folder where NovaCompte keeps your data",
    "Choisir": "Choose",
    "Continuer": "Continue",
    "Annuler": "Cancel",
    "À propos de NovaCompte": "About NovaCompte",
    "Verrouiller NovaCompte": "Lock NovaCompte",
    "Masquer NovaCompte": "Hide NovaCompte",
    "Masquer les autres": "Hide Others",
    "Tout afficher": "Show All",
    "Quitter NovaCompte": "Quit NovaCompte",
    "Édition": "Edit",
    "Annuler la saisie": "Undo",
    "Rétablir": "Redo",
    "Couper": "Cut",
    "Copier": "Copy",
    "Coller": "Paste",
    "Tout sélectionner": "Select All",
    "Affichage": "View",
    "Actualiser": "Reload",
    "Agrandir": "Zoom In",
    "Réduire": "Zoom Out",
    "Taille normale": "Actual Size",
    "Plein écran": "Full Screen",
    "Fenêtre": "Window",
    "Placer dans le Dock": "Minimise",
    "Fermer": "Close",
}


def language() -> str:
    """Return "fr" or "en"; French without a choice, or when the settings cannot be read."""
    try:
        from backend import app_settings  # here: a broken install must still be able to say so

        return app_settings.read_language() or "fr"
    except Exception:
        logger.exception("The language could not be read")
        return "fr"


def tr(text: str) -> str:
    """Return text in the language of NovaCompte; its {fields} are left for the caller to fill."""
    return ENGLISH.get(text, text) if language() == "en" else text
