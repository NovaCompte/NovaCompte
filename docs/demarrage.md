# Démarrer avec NovaCompte

Ce document explique comment installer NovaCompte, le lancer, protéger vos données et les sauvegarder. Le [guide utilisateur](guide-utilisateur.md) décrit ensuite chaque onglet.

## Vos données

Vos comptes sont dans un dossier de votre choix, sur votre machine, dans une base chiffrée par votre mot de passe. Il n'y a ni inscription, ni publicité, ni mesure d'audience : l'auteur du logiciel ne reçoit rien.

NovaCompte ne se connecte à internet que pour les fonctions suivantes, et seulement si vous les utilisez :

| Fonction | Ce qui part | Vers |
| --- | --- | --- |
| Onglet Bourse, cours des placements | Les symboles ou codes ISIN de vos titres, le texte recherché. Jamais vos quantités ni vos montants. | Yahoo Finance |
| Connexion bancaire | Vos demandes de lecture, avec votre propre compte Enable Banking | Enable Banking, puis votre banque |
| Vérifier les mises à jour, à votre clic, ou une fois par jour si vous avez accepté d'être prévenu | Rien d'autre que la demande | GitHub |

Un assistant IA en ligne envoie à son éditeur ce qu'il lit dans vos comptes : le choix vous appartient.

**Vous êtes seul gardien de vos données.** Personne ne peut retrouver votre mot de passe ni votre clé de secours, et personne d'autre que vous n'a de copie de vos comptes. Faites des sauvegardes sur un autre disque.

## Installer sur Windows

Deux façons, au choix, toutes deux sans Python à installer :

- **L'installateur** `NovaCompte-Setup-<version>.exe` : double-clic, sans droits administrateur. Il installe NovaCompte dans `%LOCALAPPDATA%\Programs\NovaCompte`, ajoute un raccourci dans le menu Démarrer et, si vous le laissez coché, sur le bureau, puis propose de lancer NovaCompte.
- **Le zip** `NovaCompte-<version>.zip` : décompressez-le où vous voulez, puis double-cliquez sur `NovaCompte.bat` (une fenêtre noire apparaît un instant).

Le logiciel n'est pas signé : à la première ouverture de l'installateur, Windows (SmartScreen) peut afficher "Windows a protégé votre ordinateur". Cliquez sur "Informations complémentaires", puis sur "Exécuter quand même".

Au premier lancement, NovaCompte vous demande où ranger vos données (`Documents\NovaCompte` est proposé), puis un assistant vous fait créer votre mot de passe et vous remet une clé de secours (et, si vous cochez "Je viens de Microsoft Money", reprendre votre fichier Money à la fin). NovaCompte s'ouvre dans sa propre fenêtre, avec une icône près de l'horloge ; **fermer la fenêtre arrête NovaCompte**. Pour reprendre votre historique Microsoft Money, voir "Reprendre votre historique Microsoft Money" dans le [guide utilisateur](guide-utilisateur.md#reprendre-votre-historique-microsoft-money).

Désinstaller (Paramètres Windows, Applications) supprime le programme, jamais vos données ni le réglage `%APPDATA%\New Money\settings.json`. Mettre à jour : lancez le nouvel installateur par-dessus. Détails et dépannage dans le [guide utilisateur](guide-utilisateur.md#installer-et-lancer-novacompte).

## Installer sur un Mac (bêta)

Il faut un Mac à puce Apple (M1 ou plus récent) et macOS 14 ou plus récent.

1. Ouvrez `NovaCompte-<version>-mac.dmg` et glissez NovaCompte dans Applications.
2. Ouvrez-le depuis Applications. macOS refuse la première fois, car le logiciel n'est pas signé.
3. Allez dans Réglages Système > Confidentialité et sécurité, puis cliquez sur "Ouvrir quand même".

Le dossier proposé pour vos données est `NovaCompte` dans votre dossier personnel. Le bouton rouge cache la fenêtre ; Cmd+Q arrête NovaCompte. Détails dans le [guide utilisateur](guide-utilisateur.md#sur-un-mac-beta).

## Installer sur un serveur (Docker)

Le même code se livre en image Docker, publiée à chaque version sous le nom `ghcr.io/novacompte/novacompte`, pour les processeurs Intel, AMD et ARM 64 bits. Le fichier `packaging/docker/compose.yaml` suffit : `docker compose up -d` télécharge et démarre NovaCompte. La marche à suivre est dans [docs/installation-web.md](installation-web.md).

Pour un service derrière un reverse proxy HTTPS, voir la section « Installer NovaCompte sur un serveur » du [guide utilisateur](guide-utilisateur.md) et le chapitre « Mode serveur » de la [documentation développeur](developpeur.md).

Pour qui préfère construire le programme chez soi, `python packaging/build_web.py` prépare le paquet `NovaCompte-Web-<version>.zip`, avec la même marche à suivre sous le nom `INSTALLATION.md`.

## Lancer depuis le code source

Pour développer ou essayer le code sans installateur.

### Prérequis

- Windows.
- Python 3 installé et disponible dans le terminal (commande `python`).

Au premier lancement, le script crée un environnement Python dans le dossier `.venv` et installe les dépendances listées dans `requirements.txt`, aux versions exactes de `constraints.txt`. Une connexion internet est nécessaire pour cette installation. Tout le reste, polices et icônes de l'interface comprises, fonctionne hors ligne, sauf les cours de l'onglet Bourse.

### Lancer, arrêter, redémarrer

| Action | Double-clic | PowerShell |
| --- | --- | --- |
| Lancer | `start.bat` | `.\start.ps1` |
| Arrêter | `stop.bat` | `.\stop.ps1` |
| Redémarrer | `restart.bat` | `.\restart.ps1` |

Le lancement ouvre le navigateur sur http://127.0.0.1:8000. Laissez la fenêtre du serveur ouverte tant que vous utilisez l'application. Les scripts PowerShell acceptent un autre port : `.\start.ps1 -Port 8001`.

#### Accéder à l'application depuis un autre appareil

Par défaut, le serveur n'accepte que les connexions venant du PC lui-même (`127.0.0.1`). Pour l'ouvrir à un autre appareil du réseau local (portable, téléphone) :

- `start.bat 0.0.0.0` (ou `restart.bat 0.0.0.0`) ;
- ou `.\start.ps1 -ListenHost 0.0.0.0` (ou `.\restart.ps1 -ListenHost 0.0.0.0`).

Ouvrez ensuite `http://<adresse IP du PC>:8000` sur l'autre appareil. Le script PowerShell affiche les adresses possibles. Si la page ne répond pas, le pare-feu Windows bloque le port : autorisez le port 8000 en entrée pour le profil réseau "Privé" (PowerShell administrateur : `New-NetFirewallRule -DisplayName "NovaCompte" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private`).

Attention : le mot de passe protège les données, mais le trafic n'est pas chiffré (HTTP). Chaque appareil doit saisir le mot de passe pour accéder aux données. À réserver à un réseau domestique de confiance. Le premier lancement (création du mot de passe) se fait sur le PC lui-même, pas depuis un autre appareil. Utilisez l'adresse IP du PC ou son nom Windows : une autre adresse est refusée ("Adresse non autorisée"). Le point d'accès MCP (`/mcp`) reste réservé à `127.0.0.1` et `localhost`, et exige un jeton.

L'arrêt ne coupe que le serveur NovaCompte. Si un autre programme utilise le port, le script le signale et ne l'arrête pas.

Un seul NovaCompte tourne à la fois : `start.bat` refuse de démarrer quand NovaCompte est déjà lancé (installé ou non), et aussi quand le port 8000 est occupé, souvent par un NovaCompte d'avant 2.1 resté ouvert : arrêtez-le avec `stop.bat`, qui reconnaît toutes les versions (et le lanceur), puis relancez. Sous `start.bat`, NovaCompte ne s'arrête pas quand on ferme l'onglet : seule la fenêtre du serveur compte. Au premier lancement, même depuis le dépôt, NovaCompte demande le dossier des données ; si une base se trouve dans `data/` à côté du code, laissez cochée la case "Déplacer ma base actuelle". NovaCompte s'arrête alors et il faut relancer `start.bat`.

## Mot de passe et clé de secours

Depuis la version 2.0.0, la base est chiffrée et un mot de passe est demandé à chaque démarrage. Au premier lancement, un assistant vous fait choisir ce mot de passe (12 caractères au moins) et vous remet une **clé de secours** : imprimez-la ou téléchargez-la, et rangez-la hors de l'ordinateur. Sans elle, un mot de passe oublié signifie des données perdues. Une base existante en clair est chiffrée sur place par l'assistant. Détails dans le [guide utilisateur](guide-utilisateur.md#securite-et-mot-de-passe).

## Où sont les données

Le dossier des données est choisi au premier lancement (`Documents\NovaCompte` par défaut) et se change ensuite dans Options > Sécurité > Emplacement des données. Son chemin est enregistré dans `%APPDATA%\New Money\settings.json` (sur un Mac : `NovaCompte` dans le dossier personnel, et `~/Library/Application Support/NovaCompte/settings.json` ; changer ce fichier de place : variable d'environnement `NEWMONEY_SETTINGS`). Il ne peut pas être à l'intérieur du dossier du programme.

| Dans le dossier des données | Contenu |
| --- | --- |
| `data\newmoney.db` | La base de données (un seul fichier SQLite, chiffré). |
| `data\newmoney.keys.json` | Le fichier de clés : la clé de la base, protégée par votre mot de passe. À sauvegarder avec la base. |
| `data\import_cache\` | Les fichiers en cours d'import, entre l'analyse et la validation. |
| `backups\` | Les sauvegardes automatiques et manuelles (`newmoney_<date>_<heure>.db`), chiffrées comme la base. |
| `imports\` | Une copie chiffrée de chaque fichier importé (`.enc`), renommée avec la date et l'heure de l'import. |
| `logs\` | Le journal du lanceur (`newmoney.log`), sans mot de passe. |

Ces dossiers sont créés au démarrage s'ils n'existent pas, mais seulement dans un dossier de données qui existe : si le dossier choisi est introuvable (disque externe débranché, partage réseau éteint), NovaCompte le dit et n'en crée jamais un autre à la place.

## Sauvegarder et restaurer

Une sauvegarde de la base est faite automatiquement :

- à chaque démarrage ;
- juste avant chaque import ;
- juste avant chaque restauration.

Vous pouvez aussi sauvegarder à la main dans l'onglet Options, section "Sauvegarde et restauration". Pour tout sauvegarder, il suffit de copier le dossier des données entier, NovaCompte fermé. Gardez toujours la base et le fichier de clés ensemble (dossier `data`) : la copie reste illisible sans votre mot de passe ou votre clé de secours. Mettez cette copie sur un autre disque ou sur le réseau, mais gardez la base elle-même sur un disque de cet ordinateur : une base posée sur un partage réseau peut s'abîmer si la connexion coupe pendant une écriture.

Pour restaurer, choisissez une sauvegarde dans la liste de l'onglet Options ou envoyez un fichier `.db`, puis redémarrez l'application (installée : icône près de l'horloge, Quitter, puis relancez ; depuis le code source : `restart.bat`).

## Utiliser un assistant IA avec NovaCompte

L'application peut donner à Claude (Claude Code, Claude Desktop), ou à un autre assistant qui accepte MCP (LM Studio, Cursor, VS Code), un accès à vos finances : questions sur le mois, recherche d'opérations, propositions de catégories que vous validez ensuite. Cet accès est désactivé par défaut. Il s'active dans l'onglet Options, où l'on crée aussi le jeton d'accès, puis la configuration à copier (elle contient le jeton). Voir le [guide utilisateur](guide-utilisateur.md#assistants-ia).

## Documentation

La documentation est aussi lisible dans l'application, onglet Aide, avec une recherche.

- [Guide utilisateur](guide-utilisateur.md) : se servir du logiciel, onglet par onglet, glossaire et FAQ.
- [Architecture](architecture.md) : vue d'ensemble technique, modèle de données, API, serveur MCP.
- [Documentation développeur](developpeur.md) : fonctionnement détaillé, conventions et recettes pour faire évoluer le code.

## Lancer les tests

Depuis le dossier, environnement activé :

```bash
python -m pytest
```

Les tests n'utilisent jamais le vrai dossier de données ni le vrai fichier de réglages. Pour construire l'installateur, voir la [documentation développeur](developpeur.md#distribution-windows).

## Licence

NovaCompte est un logiciel libre, sous licence GNU AGPL version 3 (texte complet dans le fichier `LICENSE`), fourni **sans aucune garantie**. Les composants d'autres auteurs et leurs licences sont listés dans le dossier `licenses` du logiciel installé.
