# Architecture

Vue d'ensemble technique de NovaCompte. Pour le fonctionnement détaillé des algorithmes et les recettes pour faire évoluer le code, voir la [documentation développeur](developpeur.md).

## Principes

- **Un seul dossier de données, séparé du programme.** La base SQLite chiffrée (`data/newmoney.db`) et son fichier de clés (`data/newmoney.keys.json`), les sauvegardes (`backups/`), les fichiers importés (`imports/`) et le journal (`logs/`) vivent dans un dossier choisi au premier lancement (`Documents\NovaCompte` par défaut), noté dans `%APPDATA%\New Money\settings.json`, qui garde aussi la liste nommée de vos dossiers de comptes (voir [Dossiers de comptes](#dossiers-de-comptes)) : un seul est ouvert à la fois. Le programme peut être réinstallé sans toucher aux données. Copier le dossier de données suffit à tout sauvegarder, et la copie reste illisible sans le mot de passe ou la clé de secours.
- **Local et mono-utilisateur, protégé par un mot de passe.** Le serveur écoute par défaut sur `127.0.0.1` uniquement. Écouter sur le réseau local est un choix explicite (`start.bat 0.0.0.0`, voir le [document de démarrage](demarrage.md)) ; le trafic reste alors en HTTP, non chiffré. Chaque navigateur doit saisir le mot de passe (voir [Sécurité](#securite)) ; le point `/mcp` reste limité à `127.0.0.1` et `localhost` et exige en plus un jeton. Les "personnes" sont de simples propriétaires de comptes, pas des comptes utilisateur.
- **Deux façons de livrer le même code.** L'installateur Windows (lanceur, fenêtre Edge, `127.0.0.1`) reste la livraison par défaut et ne change pas. Une **image Docker** fait tourner le même serveur en permanence derrière un reverse proxy : c'est le [mode serveur](#mode-serveur), activé par `NEWMONEY_MODE=server`. Sans cette variable, rien ne diffère de l'exe.
- **Interface découplée de la base.** Le navigateur ne parle qu'à l'API REST. L'interface peut être remplacée sans toucher au reste.
- **Une seule implémentation par règle métier.** La logique vit dans `backend/services/`. Les routes REST et les outils MCP sont de minces enveloppes autour des mêmes services.
- **Rien n'est perdu.** Sauvegarde automatique au démarrage, avant chaque import et avant chaque restauration.

## Stack

| Couche | Choix |
| --- | --- |
| Serveur | Python, FastAPI, Uvicorn |
| Base de données | SQLite chiffrée par SQLCipher (`sqlcipher3`), via SQLModel (SQLAlchemy + Pydantic) |
| Clés et mot de passe | `argon2-cffi` (Argon2id), `cryptography` (AES-256-GCM) |
| Interface | HTML, CSS et JavaScript sans framework ni étape de build |
| Police et icônes | Inter Variable et Lucide, copiés dans `frontend/assets/` |
| Graphiques | Chart.js et ses extensions chartjs-chart-sankey (0.19.1, licence MIT) et chartjs-plugin-zoom (3.0.2, licence MIT), copiés dans `frontend/assets/` |
| Aide | marked, DOMPurify et Mermaid, copiés dans `frontend/assets/` |
| Accès Claude | SDK Python `mcp`, transport HTTP sur `/mcp` |
| Distribution Windows | Python embarqué, lanceur (`pystray`, Pillow), fenêtre Edge `--app`, installateur Inno Setup |
| Distribution Mac (bêta) | Python portable (python-build-standalone), démarreur en C, fenêtre WKWebView par `pyobjc`, image disque ; Apple silicon |
| Distribution serveur | Image Docker (`python:3.13-slim-bookworm`, plus une étape Java `eclipse-temurin:21.0.13_9-jdk-noble` pour la reprise Money), utilisateur non root, `compose.yaml` d'exemple |
| Tests | pytest, `TestClient` de FastAPI |

Les versions exactes des dépendances Python directes sont dans `requirements.txt`, celles de toutes les bibliothèques installées avec elles dans `constraints.txt`.

## Arborescence

```text
backend/
  main.py            application FastAPI : démarrage, routeurs, fichiers statiques
  database.py        moteur SQLite chiffré (créé au déverrouillage), chemins des dossiers, migrations
  security/          clés, pilote SQLCipher, conversion, état verrouillé/déverrouillé, garde des routes, jeton MCP
  models.py          tables (SQLModel)
  schemas.py         schémas d'entrée et de sortie de l'API (Pydantic)
  routers/           une route REST par fichier et par domaine
  services/          règles métier, partagées par REST et MCP
    data/            liste de catégories par défaut (categories_seed.csv) et ses noms anglais (categories_seed_en.csv)
  mcp/               serveur MCP : interrupteur, session, outils, rappel du dossier ouvert (folder_note.py)
  app_settings.py    liste des dossiers de comptes, dossier ouvert, empreintes des jetons de Claude (%APPDATA%\New Money\settings.json)
  runtime.py         demandes d'arrêt et de redémarrage du processus
  serve.py           lancement du serveur pour start.bat (python -m backend.serve)
  app_lifecycle.py   présence des pages ouvertes : quand arrêter le serveur (lanceur seulement)
  platforms.py       le système sur lequel tourne NovaCompte (is_mac, nom donné à la page)
launcher/            lanceur Windows (instance unique, fenêtre Edge, icône près de l'horloge) et lanceur Mac (mac_*.py : fenêtre, menus, Dock)
packaging/           build.ps1, installateur Inno Setup, contrôle du dossier livré ; mac/ : application et image disque du Mac
tools/mny/           lecteur de fichiers Money (Java, MnyExtract), lancé par le serveur pour l'import ; embarqué dans money\ de l'application installée
frontend/
  index.html         page unique : menu latéral, un panneau par onglet
  css/style.css      design system : jetons, composants, pages
  js/                un fichier par onglet, plus api.js (client REST), ui.js (composants communs) et tabs.js (navigation)
  assets/            bibliothèques, police (fonts/) et icônes (icons.svg) copiées localement
docs/                documentation (ce dossier)
scripts/gen_docs.py  régénère les parties automatiques de ce document
tests/               tests pytest
tests/fixtures/      fichiers d'exemple fictifs (QIF, OFX)
<dossier de données>/    data/ backups/ imports/ logs/, hors du dépôt, choisi au premier lancement
```

## Couches

```mermaid
flowchart TB
    subgraph Navigateur
        UI["index.html + js/*.js"]
        API_JS["api.js (window.api)"]
        UI --> API_JS
    end
    subgraph Claude
        CC["Claude Code / Claude Desktop"]
    end
    subgraph Serveur["Serveur FastAPI (127.0.0.1:8000)"]
        R["routers/*.py (REST)"]
        M["mcp/ (outils MCP sur /mcp)"]
        S["services/*.py (règles métier)"]
        DB[("SQLite chiffré data/newmoney.db")]
        R --> S
        M --> S
        S --> DB
    end
    API_JS -- HTTP JSON --> R
    CC -- MCP HTTP --> M
```

Les erreurs métier sont des exceptions `ServiceError` (et sous-classes `NotFoundError`, `ConflictError`, `ValidationError`). `main.py` les convertit en réponse JSON `{"detail": ...}` avec leur code HTTP, et `detail_fr` quand la phrase française est différente ; le MCP montre leur message en français à Claude.

## Démarrage

Au chargement de `backend.database`, le réglage du dossier de données est lu **une seule fois** (`app_settings.read_data_dir`) : `DATA_ROOT`, `DATA_DIR`, `BACKUPS_DIR`, `IMPORTS_DIR`, `LOGS_DIR` et `DB_PATH` en découlent, ou valent `None` tant qu'aucun dossier n'est choisi. Au lancement (`lifespan` dans `backend/main.py`), le serveur démarre verrouillé et n'ouvre aucune base :

1. création des dossiers `data/`, `backups/`, `imports/` et `logs/`, **seulement dans un dossier de données qui existe** (jamais à la place d'un dossier absent), et journal d'un avertissement si une base est restée dans le dossier du code alors qu'un autre dossier est utilisé ;
2. démarrage de la tâche qui verrouille après inactivité (vérification toutes les 30 secondes) ;
3. démarrage, **sous le lanceur seulement** (`NEWMONEY_LAUNCHER=1`), de la tâche qui arrête le serveur quand plus aucune page n'est ouverte (vérification toutes les 2 secondes, voir [Lanceur et arrêt](#lanceur-et-arret)) ;
4. démarrage du gestionnaire de sessions MCP, dont la garde des routes refuse les appels tant que l'application est verrouillée.

Les étapes qui touchent la base s'exécutent au **déverrouillage** (`SecurityState.unlock_with_key`), et seulement là : création du moteur avec la clé, `init_db` (contrôle du numéro de schéma, migrations, création des tables manquantes, puis écriture du numéro), lecture du délai d'inactivité, et sauvegarde de la base, une fois par démarrage du serveur et non à chaque déverrouillage. Pour les états et la garde, voir [Sécurité](#securite).

### Lanceur et arrêt

Le logiciel installé est lancé par `launcher/newmoney_launcher.py` (`pythonw.exe`, sans console) : verrou d'instance unique (verrou nommé `Local\NewMoneySingleInstance`, partagé avec `start.bat` et `backend/serve.py`), choix du port (8000, sinon le premier libre jusqu'à 8010, toujours sur `127.0.0.1`), `uvicorn` dans un thread, fenêtre Edge `--app`, icône près de l'horloge. Un second lancement retrouve le premier par `GET /health` (`"app": "new-money"`) et ouvre une fenêtre sur lui.

Chaque page envoie `POST /app/heartbeat` toutes les 20 secondes et `POST /app/closing` quand on la ferme. Sous le lanceur, 3 secondes après la fermeture de la dernière page, le lanceur demande à l'utilisateur s'il faut quitter NovaCompte ou le garder en arrière-plan avec son icône (sans icône, il s'arrête 10 secondes après, comme avant) ; il s'arrête aussi après 3 minutes sans signal (sauf en arrière-plan), jamais pendant une requête en cours ni dans les 5 minutes qui suivent un appel MCP accepté. Sous `start.bat` (`NEWMONEY_LAUNCHER` absent), le serveur ne s'arrête jamais de lui-même. Le détail est dans la [documentation développeur](developpeur.md#distribution-windows).

L'interface est servie sur `/` (`index.html`) et `/static/` (le dossier `frontend/`).
Ces réponses portent `Cache-Control: no-cache` : le navigateur garde les fichiers mais vérifie auprès du serveur avant de les réutiliser (réponse 304 s'ils n'ont pas changé). Sans cela, il pouvait garder d'anciens scripts après une mise à jour.

### Lanceur Mac

```mermaid
flowchart LR
    A["NovaCompte.app (démarreur C)"] --> P["Python dans le même processus"]
    P -->|"thread principal"| W["mac_window : fenêtre WKWebView, menus, Dock"]
    P -->|"thread"| L["mac_launcher : verrou, port, redémarrage"]
    L -->|"thread"| U["uvicorn 127.0.0.1:8000-8010"]
    W -->|"charge"| U
    L -->|"affiche, ferme"| W
```

`launcher/mac_launcher.py` suit les mêmes étapes que le lanceur Windows, dans un seul processus. La fenêtre est la nôtre, pas celle d'un navigateur :

- la fermer la cache ; le serveur continue (`app_lifecycle.stay_open`) et seul Cmd+Q, le Dock ou l'arrêt du Mac l'arrête, après confirmation si la page protège une saisie ;
- elle n'affiche que l'adresse de NovaCompte (`mac_navigation.verdict`) ; tout autre lien part dans le navigateur habituel ;
- l'instance unique est un verrou `flock`, libéré par le système même après un plantage.

`GET /health` renvoie `platform` (`windows`, `mac` ou `linux`). `frontend/js/platform.js` pose la classe `mac` sur `body` : les éléments `mac-only` et `windows-only` donnent les mots justes (Finder ou Explorateur, Dock ou horloge).

Protections propres au Mac, où le système laisse remplacer un fichier ouvert : avant tout remplacement ou toute suppression d'une base, `backend/services/database_file.py` demande à `lsof` si un autre programme la tient, et répond « occupée » en cas de doute. Les dossiers créés sont réservés à leur propriétaire. Le délai de verrouillage lit une horloge qui compte la veille (`backend/security/clock.py`).

### Migrations

`SQLModel.metadata.create_all()` crée les tables manquantes mais ne modifie jamais une table existante. Chaque évolution de schéma sur une base déjà en service est donc une fonction `migrate_*` dans `backend/database.py`, appelée par `init_db` avant `create_all`. Une migration :

- détecte si elle est nécessaire (`PRAGMA table_info`) et ne fait rien sinon ;
- préserve les données ;
- refuse de continuer si elle trouve la trace d'une exécution interrompue, plutôt que de risquer une perte.

### Numéro de schéma

La base porte le numéro du schéma qui l'a écrite (`PRAGMA user_version`), comparé à `SCHEMA_VERSION` (`backend/database.py`) par `check_schema_version` avant toute écriture :

| Numéro de la base | Ce que fait `init_db` |
|---|---|
| 0 (base d'avant le numéro : 3.1.0 et antérieures) | Accepte la base, passe les migrations, écrit le numéro. |
| Inférieur à celui du programme | Pareil. |
| Égal | Passe les migrations (sans effet), n'écrit rien. |
| Supérieur | Lève `NewerDatabaseError` (409) : ni migration, ni sauvegarde, ni fichier modifié. |

Le numéro s'écrit en dernier : une migration qui échoue ne laisse pas une base marquée à jour. Les migrations passent quel que soit le numéro, car une version sans contrôle (3.1.0 et antérieures) peut avoir ouvert la base entre-temps. Ces versions ignorent le numéro : le refus ne protège qu'à partir de la 3.2.0.

Avant les migrations d'une base au numéro inférieur, `unlock_with_key` en fait une copie nommée « avant mise à jour de la base », qui tient lieu de sauvegarde de démarrage. Une sauvegarde prise après porterait le nouveau numéro : la version précédente la refuserait. Si la copie ne peut pas être écrite, la base n'est pas ouverte (`UpdateBackupError`, 507) et reste intacte.

Le même contrôle précède toute écriture là où une base entre par un autre chemin : `validate_backup_schema` (sauvegarde du dossier, fichier envoyé, conversion d'une base en clair : 409 ; export complet et base existante au premier lancement : 400 comme leurs autres refus) et la récupération par clé de secours (409, le fichier de clés n'est pas réécrit).

`tests/test_schema_version.py` garde une empreinte des tables et des migrations par numéro : changer le schéma sans augmenter `SCHEMA_VERSION` fait échouer le test.

## Sécurité

Depuis la version 2.0.0, la base est chiffrée (SQLCipher) et il n'existe pas de mode sans mot de passe. Le code est dans `backend/security/` (clés, pilote, conversion, état, garde, jeton MCP) et `backend/routers/security.py`.

### Clés

- **Clé de la base** : 32 octets aléatoires, passés à SQLCipher comme clé brute (`PRAGMA key = "x'<hex>'"`), sans dérivation à chaque ouverture.
- **Clé de secours** : la clé de la base elle-même, encodée en Base32 majuscules en 14 groupes de 4 caractères séparés par des tirets, avec 3 octets de contrôle (début du SHA-256) qui détectent une faute de frappe avant d'essayer d'ouvrir la base. La saisie ignore la casse, les espaces et les tirets, et lit 0 comme O et 8 comme B (deux chiffres hors de l'alphabet, faciles à confondre en recopiant ; 1 n'est pas corrigé car il peut valoir I ou L). Elle ouvre donc la base et toutes ses sauvegardes, même sans fichier de clés.
- **Fichier de clés** `data/newmoney.keys.json` : version du format (1), paramètres Argon2id (sel, `time_cost` 3, `memory_cost` 65536 Kio, `parallelism` 4) et la clé de la base chiffrée en AES-256-GCM par une clé dérivée du mot de passe (nonce aléatoire). Écriture atomique : fichier temporaire vidé sur le disque (`fsync`) puis `os.replace` ; en cas d'échec le temporaire est supprimé et l'ancien fichier reste intact. Changer le mot de passe réécrit ce fichier sans toucher à la base ni à ses sauvegardes.
- Le mot de passe (12 caractères au moins), la clé de la base et la clé de secours ne sont jamais écrits en clair sur le disque ni dans un log. La clé de secours n'est renvoyée qu'une fois, par la route qui crée la base.

### États

`security_state.status()` (`backend/security/state.py`) lit le disque et la mémoire :

```mermaid
stateDiagram-v2
    [*] --> choose_folder: aucun dossier de données choisi
    choose_folder --> [*]: dossier enregistré, redémarrage
    [*] --> data_dir_missing: dossier choisi introuvable
    data_dir_missing --> [*]: dossier retrouvé ou autre dossier, redémarrage
    [*] --> setup: ni base ni fichier de clés
    [*] --> convert: base en clair
    [*] --> locked: base chiffrée et fichier de clés
    setup --> unlocked: assistant, mot de passe créé
    convert --> unlocked: assistant, base chiffrée
    locked --> unlocked: mot de passe ou clé de secours
    unlocked --> locked: inactivité, bouton Verrouiller
```

Deux états précèdent tous les autres, y compris `unlocked`, parce qu'ils décrivent le dossier de données et non la base :

- `choose_folder` : aucun dossier de données n'est enregistré (premier lancement). L'interface propose un dossier (`default_data_dir`, le dossier Documents de Windows + `NovaCompte`) et, quand une base existe dans le dossier du code, de la déplacer (`legacy_data`, `legacy_path`). Rien d'autre ne répond (423 ou 409).
- `data_dir_missing` : le dossier enregistré n'existe pas (disque externe débranché, partage réseau éteint). Message : "Le dossier de données est introuvable : <chemin>. Branchez le disque ou choisissez un autre dossier." Le serveur ne crée **jamais** un dossier ou une base vide à la place ; "Choisir un autre dossier" efface le réglage (`POST /security/data-dir/reset`). L'existence du dossier est contrôlée au plus une fois toutes les 2 secondes (`FOLDER_CHECK_SECONDS`), sauf quand on s'apprête à créer quelque chose.

Les chemins du dossier (`default_data_dir`, `legacy_path`, `data_dir`) ne sont donnés qu'à un client de bouclage : ils révèlent le nom de l'utilisateur Windows.

Deux états d'erreur laissent le serveur verrouillé : `keyfile_missing` (base chiffrée sans fichier de clés : la clé de secours permet de la rouvrir et de recréer le fichier) et `database_missing` (fichier de clés sans base).

- **Verrouillé** : aucune connexion ouverte, `backend.database.engine` vaut `None`. Un accès à la base lève `DatabaseLocked`, converti en réponse 423 par `main.py`.
- **Déverrouillé** : la clé est en mémoire du processus et le moteur SQLAlchemy existe. Au verrouillage, `engine.dispose()`, la clé est oubliée (Python ne garantit pas l'effacement de la mémoire : limite acceptée) et toutes les sessions sont invalidées.
- Tout cet état (clé, sessions, minuteur, délais entre essais) vit dans la mémoire d'**un seul processus**. Plusieurs workers ne sont pas pris en charge.

### Sessions navigateur

Le déverrouillage du serveur ne suffit pas : le mot de passe ouvre une session liée au navigateur qui l'a saisi, par un cookie `nm_session` (`HttpOnly`, `SameSite=Strict`, sans date d'expiration). Le serveur n'en garde que le hachage, en mémoire. Un second navigateur ou appareil saisit le mot de passe à son tour, sans reverrouiller le premier.

Chaque session expire d'elle-même après le délai d'inactivité sans activité **dans son navigateur** (`POST /security/activity`), même si un autre appareil ou un assistant garde l'application déverrouillée ; ce navigateur retrouve alors l'écran du mot de passe. Un travail long du serveur que la page attend (reprise Money) garde les sessions en vie (`keep_sessions_alive`).

Les saisies erronées sont freinées par adresse du client : 1, 2, 4, 8, 16 puis 30 secondes, jamais de blocage définitif (réponse 429 avec `Retry-After`). Un seul essai à la fois par adresse. Une adresse IPv6 compte pour tout son /64 (un abonné en possède autant d'adresses). Quatre dérivations Argon2id au plus tournent en même temps (64 Mo chacune), et un fichier de clés qui demande des coûts démesurés est refusé sans dérivation.

Un **plafond global** s'ajoute au délai par adresse, pour qu'un attaquant qui change d'adresse n'ait pas un nombre d'essais illimité : sur `unlock` et `recover`, les navigateurs inconnus partagent 30 essais faux, puis un essai revient toutes les 10 secondes (429, attente annoncée de 10 s au plus). Ne sont pas concernés : un navigateur qui a déjà déverrouillé (cookie `nm_device`, signé avec une clé dérivée du fichier de clés, `backend/security/device.py`, oublié à tout changement de mot de passe) et, hors mode serveur, l'ordinateur qui fait tourner NovaCompte. Compromis assumé : pendant une attaque, un appareil jamais utilisé peut devoir réessayer plusieurs fois ; les appareils habituels entrent normalement. Le cookie n'ouvre rien : le mot de passe reste demandé, avec son délai par adresse.

Un changement de mot de passe met fin à toutes les autres sessions. Pendant un déplacement de dossier, une restauration ou une reprise Money, le déverrouillage et la récupération répondent 409 : rouvrir la base ferait perdre des écritures.

### Garde des routes

`SecurityMiddleware` (`backend/security/guard.py`) juge chaque requête avant les routeurs :

- passent sans session : `/`, `/static/`, `/health` (version seulement : l'état de verrouillage est donné par `GET /security/status`) ; les routes `/security/status`, `setup`, `unlock`, `recover`, `import-existing`, `restore-export`, `lock`, `data-dir`, `data-dir/reset`, `folders` et `folders/open` (le choix du dossier précède toute session ; `folders` et `folders/open` ne lisent ni n'effacent aucune donnée de comptes, et ne sont servies qu'au poste local) ; et `/app/heartbeat` et `/app/closing` (signaux de présence, réservés à une adresse de bouclage ; sans effet en mode serveur, où ils répondent 204) ;
- toute autre route exige un état déverrouillé et un cookie valide : 423 si le serveur est verrouillé, 401 sinon ;
- ce qui arrive sans session est borné avant lecture : les deux routes qui reçoivent un fichier (`import-existing`, `restore-export`) sont refusées par la garde hors de l'état `setup` (409) et, en mode serveur, sans jeton d'installation (403) ; les autres routes libres acceptent 64 Ko au plus (413). Un fichier reçu au premier lancement doit annoncer sa taille (411), ne pas dépasser 2 Go (413) et tenir sur le disque temporaire et sur celui du dossier (507) ;
- le délai d'inactivité est contrôlé à chaque requête, pas seulement par la surveillance périodique ;
- chaque réponse porte `X-Frame-Options: DENY`, `Content-Security-Policy` (`frame-ancestors`, `object-src`, `base-uri`, et `script-src 'self'` : aucun script en ligne, aucun `eval`, aucun CDN, sauf la page `/docs` du poste local), `X-Content-Type-Options: nosniff` et `Referrer-Policy: same-origin` ; en mode serveur, `Strict-Transport-Security` (un an, sans `includeSubDomains`) quand le proxy de confiance annonce HTTPS (`backend/security/headers.py`) ;
- hors de `/mcp` (dont le SDK vérifie lui-même l'en-tête `Host`), l'en-tête `Host` doit désigner ce serveur : `localhost`, une adresse IP littérale (`127.0.0.1`, `[::1]`, l'adresse du PC sur le réseau), le nom de l'ordinateur (`socket.gethostname()`) ou, en [mode serveur](#mode-serveur) seulement, un nom déclaré dans `NEWMONEY_ALLOWED_HOSTS`, sans tenir compte de la casse ni du port. Sinon la réponse est 400 "Adresse non autorisée", quelle que soit la route : une page d'un autre site dont le nom de domaine pointe vers ce serveur (DNS rebinding) ne l'atteint pas. Une requête sans `Host` passe (un navigateur en envoie toujours un) ;
- une requête qui modifie (POST, PUT, PATCH, DELETE) et porte un en-tête `Origin` différent de l'hôte du serveur est refusée (403) : un autre site ne peut pas piloter l'application depuis le navigateur ;
- la garde ne prolonge jamais le délai d'inactivité : seuls `POST /security/activity` (signal envoyé par le frontend, au plus une fois par minute, sur une vraie action de l'utilisateur : clavier, clic, molette, saisie ; y compris sur les étapes de l'assistant qui suivent la création du mot de passe) et un appel MCP accepté le font. Les requêtes automatiques du frontend ne comptent pas ;
- `/mcp` est jugé par un jeton (voir [Serveur MCP](#serveur-mcp)), pas par le cookie.

`/settings/security.*` est refusé (403) par la route générique des réglages : le délai d'inactivité et le hachage du jeton ont leurs propres routes.

Le premier lancement se fait sur le PC lui-même : `POST /security/setup` et `POST /security/import-existing` exigent une adresse client de bouclage (`127.0.0.0/8`, `::1`, y compris `::ffff:127.x.x.x`), sinon 403 "La création du mot de passe se fait depuis l'ordinateur qui fait tourner NovaCompte". En mode réseau (`start.bat 0.0.0.0`), un appareil du réseau local ne peut donc pas créer le mot de passe à la place du propriétaire. En mode serveur, ce contrôle de bouclage n'a plus de sens (aucun client n'est le serveur lui-même) : il est remplacé par le jeton d'installation, voir [Mode serveur](#mode-serveur). Les tests n'élargissent ces deux contrôles (client `testclient`, hôte `testserver` de `TestClient`) que dans `tests/conftest.py`.

### Routes `/security/*`

| Route | Rôle |
| --- | --- |
| `GET /security/status` | État (`choose_folder`, `data_dir_missing`, `setup`, `convert`, `locked`, `unlocked`, `keyfile_missing`, `database_missing`) ; le délai d'inactivité seulement pour une session valide ; les chemins du dossier de données seulement pour un client de bouclage. Le poste local hors mode serveur reçoit aussi `folder_count` et, quand le dossier en cours est dans la liste, `folder_id` et `folder_name`. |
| `POST /security/setup` | Crée le mot de passe, puis crée la base ou convertit la base en clair ; renvoie la clé de secours une seule fois (`recovery_key`), la liste des copies en clair (`plaintext_backups`) et `previous_keyfile`, le nom de l'ancien fichier de clés mis de côté par la conversion (`null` sinon) ; ouvre une session. Refusé (403) depuis un autre appareil que le PC et (409) hors des états `setup` et `convert`. Si la base a été chiffrée mais ne s'ouvre pas ensuite, la réponse est 500 avec `detail`, `recovery_key` et `previous_keyfile`, sans session : la clé de secours, seule copie, n'est pas perdue et le mot de passe déverrouille au rechargement. |
| `POST /security/unlock` | Mot de passe, ouvre une session (401 si faux, 429 pendant le délai, 409 si la base vient d'une version plus récente). |
| `POST /security/recover` | Clé de secours et nouveau mot de passe ; réécrit le fichier de clés ; ouvre une session. Une clé mal formée est refusée (400) avant tout essai. |
| `POST /security/import-existing` | État `setup` seulement, depuis le PC lui-même (403 sinon) : adopte une base chiffrée téléversée, sa clé de secours et un nouveau mot de passe. |
| `POST /security/lock` | Verrouille le serveur. Sans session, seul le poste local hors mode serveur le peut (401 sinon) ; déjà verrouillé, 204. |
| `POST /security/data-dir` | État `choose_folder` seulement, client de bouclage : `{path, migrate_legacy, confirm_network}`. Chemin complet hors du dossier du code (422) ; partage réseau refusé (409, `network: true`) tant que `confirm_network` manque ; un dossier qui contient déjà une base est adopté tel quel, sans écriture (avec `migrate_legacy`, `notice` dit que la base du dossier du code y reste) ; sinon crée `data`, `backups`, `imports`, `logs` et, si demandé, déplace les données du dossier du code : copie vérifiée, enregistrement du réglage, puis seulement suppression des originaux. Rien n'est supprimé si la copie ou l'enregistrement échoue, ni tant qu'un autre programme (un NovaCompte d'avant 2.1 par exemple) tient la base ouverte : 500 "Fermez l'ancien NovaCompte avant de déplacer vos données." ; 409 pour un `newmoney.db` vide en travers. `notice` liste les originaux restés en place et les fichiers en clair arrivés dans le nouveau dossier (extraction Money, relevés importés, sauvegardes en clair), jamais supprimés d'office. Puis redémarrage (lanceur) ou arrêt (`start.bat`, message "Dossier enregistré : relancez NovaCompte"). |
| `POST /security/data-dir/reset` | État `data_dir_missing` seulement, client de bouclage : efface le réglage, puis redémarrage ou arrêt. |
| `POST /security/pick-folder` | Libre (l'écran du premier lancement n'a pas de session), client de bouclage seulement (403 sinon) : `{initial}`. Ouvre sur le PC la fenêtre Windows "Rechercher un dossier" (`backend/services/folder_picker.py`, `SHBrowseForFolderW` par ctypes, au premier plan) et renvoie `{path}` (`null` si annulée). N'enregistre rien : le bouton "Parcourir..." remplit seulement le champ, les routes du dossier vérifient le choix. 409 si une fenêtre est déjà ouverte, 501 hors Windows, 500 si elle ne peut pas s'ouvrir. |
| `GET /security/data-dir/info` | Session valide : dossier actuel et ancien dossier encore présent (seulement s'il existe encore sur le disque). |
| `POST /security/data-dir/move` | Session valide, client de bouclage : `{path, confirm_network}`. Refusé avant toute action : chemin incomplet ou dans le dossier du code (422), dossiers l'un dans l'autre (409), dossier qui contient déjà une base (409), partage réseau (409, `network: true`) tant que `confirm_network` manque, import Money ou restauration en cours (409 "Une opération est en cours : réessayez dans un instant"). Sinon verrouille la base, attend les requêtes qui l'utilisent encore (409, même message, au-delà de 10 secondes), copie et vérifie `data`, `backups` et `imports` (500, copies retirées et base verrouillée, si la copie échoue ou si un autre programme tient la base ouverte), enregistre le réglage et l'ancien dossier, puis redémarre. Les originaux sont gardés ; la réponse donne `old_root` et, s'il y en a, `notice` avec les fichiers en clair du nouveau dossier. |
| `POST /security/data-dir/delete-old` | Session valide, client de bouclage : supprime l'ancien dossier, seulement s'il ne contient que des fichiers copiés à l'identique dans le nouveau (sinon 409 qui les liste). |
| `GET /security/folders` | Libre (poste local seulement). La liste des dossiers de comptes, le plus récemment ouvert d'abord (jamais ouverts à la fin) : `{folders: [{id, name, path, last_opened, exists, has_database, current}], new_folder_base}`, `current` désignant le dossier sur lequel tourne le processus. Liste vide pour un autre appareil du réseau. |
| `POST /security/folders` | Libre, poste local (403 sinon). `{mode, path, name, confirm_network}`. `mode: "new"` : le nom est contrôlé d'abord (422), puis le dossier doit être vide ou absent, sans base (409 qui renvoie à "Ouvrir un dossier existant"), sans recoupement avec un dossier de la liste ; il est préparé (`prepare_folder`), ajouté à la liste, devient `data_dir`, et NovaCompte redémarre sur l'assistant. `mode: "existing"` : le dossier doit contenir une base (409) et ne pas être le dossier ouvert ; déjà listé, il est simplement ouvert (le nom envoyé est ignoré) ; sinon le nom facultatif, ou celui que propose `suggest_folder_name`, le nomme. Partage réseau : 409 `network: true` tant que `confirm_network` manque. Verrouille, écrit `data_dir`, puis redémarre (ou arrête sous `start.bat`, message "Dossier enregistré : relancez NovaCompte"). |
| `POST /security/folders/open` | Libre, poste local. `{id}` (l'identifiant est dans le corps, parce que la garde ne connaît que des chemins exacts). 404 pour un identifiant inconnu, 409 pour le dossier ouvert ou un dossier dont le disque est absent. Un dossier listé sans base s'ouvre : l'assistant en crée une. Même effet que ci-dessus. |
| `PATCH /security/folders/{id}` | Session valide, poste local. `{name?, path?}`. Renomme (422 : vide, plus de 60 caractères, déjà pris sans tenir compte de la casse), et/ou change le chemin d'un dossier **introuvable** vers un dossier qui contient une base et qui n'est pas déjà listé (409 sinon). Tout est vérifié avant la première écriture. Le disque n'est jamais touché. |
| `DELETE /security/folders/{id}` | Session valide, poste local. Retire de la liste, sans rien effacer ; 409 pour le dossier ouvert. 204. |
| `GET /security/folders/{id}/contents` | Session valide, poste local. Ce qu'effacerait la suppression définitive, pour la fenêtre de confirmation : `{name, path, database, keyfile, backups, imports, logs, foreign, network, others, confirmation, refusal?}` (`foreign` : ce qui n'est pas à NovaCompte ; `others` : noms des autres dossiers ; `confirmation` : `open`, `password`, `name` ou `impossible`, ce que la suppression demandera ; `refusal` : la raison, pour `impossible`). 409 pour un dossier non ouvert absent du disque. |
| `POST /security/folders/{id}/delete-forever` | Session valide, poste local. `{name, password}` (mot de passe du dossier supprimé, vide pour un dossier jamais initialisé). Supprime un dossier de la liste, ouvert ou non, voir [Dossiers de comptes](#dossiers-de-comptes). |
| `POST /security/restore-export` | État `setup` seulement, depuis le PC lui-même : fichier (export complet) et `password` (celui de l'export). L'archive est dépaquetée et vérifiée dans un dossier de travail (400 avec la raison, rien installé) ; puis la base, le fichier de clés et les imports sont posés dans le dossier, et une session est ouverte. Libre (pas de session avant). |
| `POST /security/password` | Session valide, mot de passe actuel et nouveau ; réécrit le fichier de clés et met fin aux autres sessions. |
| `PUT /security/settings` | Délai d'inactivité (5 à 120 minutes, 15 par défaut), enregistré dans `settings` sous `security.idle_minutes`. |
| `POST /security/activity` | Signal d'activité du frontend. |
| `POST /security/mcp-token` | Crée ou remplace le jeton MCP d'un client ; il n'est renvoyé que par cette route. Hors mode serveur, l'empreinte est écrite d'abord dans le fichier de réglages du poste (régime `created`) puis dans la base du dossier ouvert : l'ancien jeton de ce client cesse de marcher dans tous les dossiers (voir [Serveur MCP](#serveur-mcp)). |
| `DELETE /security/mcp-token/{client}` | Supprime le jeton MCP d'un client (`claude_code`, `claude_desktop` ou `other_assistant`) : refusé aussitôt, dans tous les dossiers. 204, même sans jeton. |
| `GET /security/plaintext-backups` | Liste les copies en clair : `newmoney_*.db` du dossier des sauvegardes, puis `imports/...` pour les copies de relevés faites avant leur chiffrement. |
| `POST /security/purge-plaintext-backups` | Supprime celles qu'on désigne ; un nom forgé, un chemin ou un fichier déjà chiffré refuse toute la demande (400). |

### Dossiers de comptes

Un **dossier de comptes** est un dossier de données complet (base, fichier de clés, sauvegardes, imports, journal). L'ordinateur en connaît une liste nommée et en ouvre un seul à la fois : le processus lit son dossier une fois, à l'import de `backend/database.py`, donc un autre dossier demande un autre processus. Changer de dossier suit toujours la même suite, déjà utilisée par le déplacement : `security_state.lock()`, écriture de `data_dir`, puis `runtime.request_restart` (lanceur) ou `request_stop` (`start.bat`). Ouvrir deux dossiers à la fois est hors champ (I-244 : verrou d'instance, ports et adresse MCP par dossier).

**Fichier de réglages, version 2** (`backend/app_settings.py`, `SETTINGS_VERSION = 2`) :

```json
{
  "version": 2,
  "data_dir": "<chemin du dossier ouvert au prochain démarrage>",
  "folders": [
    {"id": "<identifiant stable>", "name": "Comptes perso", "path": "<chemin>", "last_opened": "2026-12-13T09:12:00", "from_v1": true}
  ],
  "previous_data_dir": "<ancien dossier, après un déplacement>",
  "mcp_tokens": {"claude_desktop": {"hash": "<sha256>", "source": "copied"}, "claude_code": {"hash": null, "source": "created"}, "other_assistant": {"hash": "<sha256>", "source": "created"}}
}
```

- `data_dir` reste la clé lue au démarrage par `database.py` et par le lanceur. Il change à l'ouverture d'un dossier (`open_folder`), pas avant : le dossier "ouvert" d'un point de vue de l'état est `database.DATA_ROOT`, jamais ce réglage, qui annonce déjà le suivant pendant le redémarrage.
- `folders` : pas de limite de nombre ; deux entrées ne désignent jamais le même dossier (`data_folder.same_folder`, sans la casse) ; le nom fait 1 à 60 caractères, unique sans tenir compte de la casse, et ne sert qu'à l'affichage (renommer ne touche pas au disque) ; `last_opened` est mis à jour à chaque déverrouillage réussi (`touch_folder_opened`).
- **Migration** : un fichier en version 1 (`data_dir` et la liste `recent_data_dirs`) est converti à sa première lecture, puis réécrit en version 2. `data_dir` puis chaque dossier récent deviennent des entrées nommées d'après le dernier élément de leur chemin (suffixe " (2)" en cas de doublon) ; `recent_data_dirs` disparaît ; `previous_data_dir` est gardé tel quel et n'entre pas dans la liste. Les entrées créées par la migration portent `"from_v1": true` (absent partout ailleurs, gardé par chaque écriture) : ce sont les dossiers connus avant la mise à jour, les seuls dont la base peut passer ses empreintes de jetons à l'ordinateur (voir [Serveur MCP](#serveur-mcp)). Une liste `folders` déjà présente dans un fichier en version 1 (la 3.0.0 garde les clés inconnues mais réécrit la version 1 quand elle efface un réglage) est conservée telle quelle, identifiants, noms et marques compris ; seuls les chemins absents s'y ajoutent. Une erreur d'écriture à ce moment est journalisée et ignorée (la migration se refait à la lecture suivante). La marque appartient aux données, pas au chemin : elle les suit lors d'un déplacement depuis Options, et elle est retirée dès que l'entrée peut désigner une autre base ("Retrouver", import d'une base existante, restauration d'un export).
- Les écritures lisent le fichier en mode strict (`_load(strict=True)`) : un fichier verrouillé par un autre programme ou abîmé n'est jamais reconstruit à partir de rien, ce qui ferait perdre la liste. L'écriture est atomique (fichier temporaire du même dossier, `fsync`, puis `os.replace`). Une clé inconnue est conservée. Chaque lecture-modification-écriture du module se fait sous un même verrou réentrant du processus (`_settings_update`), pour qu'un déverrouillage dans un onglet et la création d'un jeton dans un autre ne réécrivent pas l'un par-dessus l'autre.
- `clear_data_dir` (écran `data_dir_missing`, "Choisir un autre dossier") efface `data_dir` et garde la liste : l'écran de choix propose alors aussi les dossiers connus. Un dossier choisi au premier lancement (`/security/data-dir`) ou déplacé depuis Options (`/security/data-dir/move`) met la liste à jour : le premier y entre, le second change de chemin en gardant son nom (`write_data_dir`).
- `GET /security/status` donne aussi, pour le poste local et hors mode serveur, `language` (`app_settings.read_language`) quand une langue a été choisie : un navigateur qui n'en retient aucune la prend.
- `GET /security/status` ajoute, pour le poste local et hors mode serveur, `folder_count`, et `folder_id` / `folder_name` dès que le dossier en cours est dans la liste. L'interface s'en sert pour nommer le dossier (écran du mot de passe, menu, titre de l'onglet si `folder_count >= 2`) et pour détecter la fin d'un redémarrage : le `folder_id` change, alors que l'état est souvent `locked` avant comme après.

**Routes.** Le routeur `backend/routers/folders.py` (préfixe `/security/folders`) a pour dépendance de routeur `refuse_in_server_mode` : en mode serveur, la liste n'existe pas et chaque route répond 409. Les trois routes sans session, `GET /folders`, `POST /folders` et `POST /folders/open`, sont dans `FREE_PATHS` (`backend/security/guard.py`, qui ne connaît que des chemins exacts : d'où l'identifiant dans le corps pour l'ouverture), parce qu'on doit pouvoir quitter un dossier dont le mot de passe est perdu. Elles ne lisent ni n'effacent aucune donnée de comptes, et n'ont que la règle du poste local (`_require_local_client`, et liste vide pour un autre appareil) : elles restent donc servies à qui est sur le poste, même quand l'application est déverrouillée dans un autre navigateur du même poste. C'est assumé : le changement verrouille tout, et le dossier d'arrivée demande son mot de passe. Ces trois routes ne répondent qu'à ce poste (contrôles Origin, Host et boucle locale) : un autre compte Windows du même PC pourrait donc lire les noms et chemins des dossiers, forcer un verrouillage et un redémarrage, et créer l'arborescence vide d'un nouveau dossier ; risque accepté. Le tableau des routes figure plus haut ; les identifiants de dossier sont dans l'URL des routes qui effacent ou modifient (jamais un chemin arbitraire).

**Suppression définitive** (`POST /security/folders/{id}/delete-forever`). N'importe quel dossier de la liste, session valide, poste local, en deux branches selon que c'est le dossier ouvert (`_delete_open_folder`) ou un autre (`_delete_other_folder`), toutes deux sous `_setup_lock`. Contrôles dans cet ordre, rien n'étant effacé tant que l'un échoue :

```mermaid
flowchart TD
    A["Dossier connu ? (404)"] --> O{"Dossier ouvert ?"}
    O -->|oui| B["Nom retapé identique ? (422)"]
    B --> C["Mot de passe du dossier ouvert (401, 429, 409)"]
    C --> D["Contenu étranger ? (409, dix premiers nommés)"]
    D --> E["Recoupe un autre dossier listé ? (409)"]
    E --> E2["Dossier encore sur le disque ? (409, gardé dans la liste)"]
    E2 --> E3["exclusive_database_operation (409 si import Money ou restauration)"]
    E3 --> F["Verrouillage, attente des requêtes en cours (409 au bout de 10 s, application verrouillée)"]
    F --> F2["Fermeture du journal du dossier"]
    F2 --> G["delete_folder_forever : liens refusés, la base d'abord, puis fichiers et dossiers"]
    G -->|"base tenue ouverte"| G2["409 : rien d'effacé, application verrouillée"]
    G -->|"fichier tenu ouvert"| H["500 : ce qui reste, dossier gardé dans la liste, application verrouillée"]
    G --> I["Retrait de la liste"]
    I --> J["data_dir : dossier présent le plus récent, ou effacé"]
    J --> K["Redémarrage"]
    O -->|non| NB["Nom retapé identique ? (422)"]
    NB --> NP["Dossier sur le disque ? (409, gardé dans la liste)"]
    NP --> NC{"_confirmation"}
    NC -->|"impossible : fichier de clés illisible, ou absent à côté de données, ou état illisible"| NX["409 : rien d'effacé, Retirer de la liste puis effacer à la main"]
    NC -->|"password : fichier de clés lisible"| NW["Mot de passe de CE dossier, contre son propre fichier de clés (401, 429, 409)"]
    NC -->|"name : ni fichier de clés ni aucune donnée"| ND
    NW --> ND["Contenu étranger ? (409)"]
    ND --> NE["Recoupe un autre dossier listé présent, ou le dossier ouvert même non listé ? (409)"]
    NE --> NG["Fermeture de ses journaux, delete_folder_forever"]
    NG -->|"fichier tenu ouvert"| NH["500 : ce qui reste, dossier gardé dans la liste, rien de verrouillé"]
    NG --> NI["Retrait de la liste, réponse restart false, sans verrouillage ni redémarrage"]
```

- Le mot de passe est contrôlé comme pour un changement de mot de passe (`_check_password` : délai entre essais du client, échec compté, 409 si le fichier de clés ne prouve pas la clé de la base ouverte).
- **Sécurité, dossier non ouvert** : le mot de passe vérifié est celui du dossier supprimé, jamais celui du dossier ouvert. `_check_password` le passe à `keys.read_db_key` sur le fichier de clés de ce dossier (`<dossier>/data/newmoney.keys.json`) : dérivation Argon2id puis déballage AES-GCM, dont l'étiquette échoue pour un mauvais mot de passe (`WrongPasswordError`, 401). Sa base n'est pas ouverte, et ni la session, ni le moteur, ni l'état de verrouillage du dossier ouvert ne sont touchés. Le délai entre essais est celui du déverrouillage, partagé par client : un mauvais essai sur un autre dossier compte dans le même délai. `keys.keyfile_is_readable` (même lecture que `read_db_key`, sans dérivation) décide avant toute saisie si le mot de passe pourra être vérifié. Un dossier sans fichier de clés ne se supprime sur son seul nom que s'il ne contient aucune donnée (`_holds_no_data`) : aucun fichier dans `backups/` ni dans `imports/`, rien dans `data/` sinon une `newmoney.db` vide ; seuls les fichiers de `logs/` sont admis. Tout le reste (sauvegardes chiffrées, lisibles avec la clé de secours, `newmoney.db.restore`, `.enc`, `.tmp`, journal SQLite, `mny_extract`, `import_cache`, fichiers importés) rend la suppression impossible (409 `PASSWORD_UNCHECKABLE_MESSAGE`), comme une base sans fichier de clés utilisable ; l'utilisateur retire le dossier de la liste et l'efface à la main. Si l'existence du fichier de clés ou le contenu de `data/`, `backups/` ou `imports/` ne peut pas être établi (erreur autre que "introuvable"), la réponse est aussi "impossible", jamais "name". Le mot de passe d'un dossier non ouvert prouve son fichier de clés, pas la base à côté : un fichier de clés déposé à côté de la base d'un autre laisserait passer son propre mot de passe. Accepté : seul qui peut écrire sur ce disque peut le déposer, et il peut de toute façon effacer le dossier. Une base tenue ouverte par un autre processus NovaCompte n'est pas détectée à l'avance : Windows refuse de l'effacer, et `delete_folder_forever`, qui l'efface en premier, répond alors 409 sans rien supprimer.
- Le dossier ouvert est toujours protégé lors de la suppression d'un autre : `_guarded_folders` ajoute `database.DATA_ROOT` aux dossiers à ne pas recouper même quand il n'est pas dans la liste.
- `data_folder.foreign_entries` liste ce qui n'est pas à NovaCompte : tout élément de la racine autre que les dossiers de `FOLDER_LAYOUT` (`data`, `backups`, `imports`, `logs`) et le dossier de travail d'un déplacement (`.newmoney-move`) ; un fichier qui porte l'un de ces noms compte comme étranger ; tout lien ou jonction à n'importe quel niveau (jamais suivis), suffixé " (lien ou jonction)". Le contrôle de recoupement ignore les autres dossiers listés dont le disque est absent (`_other_present_folders`) : `folders_overlap` répond "oui" pour un chemin illisible, ce qui bloquerait sinon toute suppression à cause d'un disque débranché ; un lien orphelin compte, lui, comme recoupement.
- `release_log_files` ferme le gestionnaire de journal dont le fichier est dans le dossier (le lanceur tient `logs/newmoney.log` ouvert, et Windows refuse d'effacer un fichier ouvert) ; le journal continue dans `logs/newmoney.log` à côté du fichier de réglages jusqu'au redémarrage.
- Comme le déplacement depuis Options, la suppression prend `exclusive_database_operation` puis, une fois l'application verrouillée, attend que les requêtes qui utilisent encore la base se terminent (`database.wait_for_idle_sessions(SESSION_WAIT_SECONDS)`) : une requête ou un appel MCP en cours garde la base ouverte, et Windows refuserait de l'effacer après le fichier de clés et les sauvegardes. Au-delà du délai, 409 `BUSY_MESSAGE`, rien n'est effacé et l'application reste verrouillée. Un dossier qui a disparu du disque depuis les contrôles (disque débranché) est refusé avant le verrouillage (409) et reste dans la liste, au lieu d'être compté comme supprimé.
- `data_folder.delete_folder_forever` refait les contrôles (recoupement, étranger, lien, élément apparu depuis) juste avant d'effacer, liste l'arbre d'abord, efface la base en premier (si elle est tenue ouverte, `FolderNotDeletable` et rien n'est effacé), puis les autres fichiers puis les dossiers de l'intérieur vers l'extérieur, et ne déclare jamais un succès tant que la racine existe. `delete_old_folder` (suppression de l'ancien dossier après un déplacement) n'est volontairement pas réutilisée : elle a ses propres règles (ce qui a été copié) et reste telle quelle. Une suppression partielle lève `FolderDeleteError`, 500 avec la liste de ce qui reste ; le message dit que le dossier reste dans la liste, sans inviter à réessayer (la base est déjà effacée ; le fichier de clés peut l'être aussi, ou faire partie de ce qui reste).
- Ensuite `app_settings.most_recent_present_folder(exclude_id)` désigne le dossier suivant (le plus récemment ouvert dont le dossier existe) ; sans lui, `clear_data_dir` ramène à l'écran du premier lancement. Si la liste ne peut pas être mise à jour après un effacement réussi, la réponse est 500 `DELETED_BUT_LIST_NOT_UPDATED_MESSAGE` (`OTHER_DELETED_BUT_LIST_NOT_UPDATED_MESSAGE` pour un dossier non ouvert, sans relance à faire).

**Ce qui suit le dossier, ce qui suit l'ordinateur.**

| Suit le dossier | Suit l'ordinateur |
| --- | --- |
| Base, fichier de clés, mot de passe, clé de secours | Liste des dossiers et leurs noms |
| Réglages, règles, catégories, connexion bancaire | Empreintes des jetons de Claude |
| Activation de Claude (`mcp_enabled`) | Journal de secours (quand aucun dossier n'est joignable) |
| Sauvegardes, fichiers importés, journal | Verrou d'instance, port |

**Interface.** Les écrans du mot de passe (`frontend/js/lock.js`) montrent le nom du dossier et "Changer de dossier" (panneau, "Nouveau dossier", "Ouvrir un dossier existant") ; l'écran verrouillé liste en plus les autres dossiers sous le mot de passe dès qu'il y en a deux ; l'écran de choix du dossier et `data_dir_missing` listent les dossiers connus. La carte "Dossiers de comptes" (`security-folders-card`) et la fenêtre `security-folder-delete-dialog` sont dans `frontend/js/security.js`. Le redémarrage est annoncé puis attendu par `waitForFolder` (`window.newMoneyFolders`), qui interroge `/security/status` en appel de fond jusqu'au changement de `folder_id`, puis recharge la page ; sous `start.bat` (réponse avec `message`), il affiche seulement que NovaCompte s'est arrêté. L'infobulle de l'icône (`launcher/tray.py`, `tooltip`) donne `NovaCompte - <nom> (adresse)`, le nom étant raccourci par "..." pour tenir dans les 127 caractères que Windows accepte ; le lanceur lit le nom une fois, au démarrage.

### Conversion de la base en clair

Déclenchée par `POST /security/setup` dans l'état `convert` : copie de sécurité en clair dans `backups/`, export chiffré dans `newmoney.db.enc` (`sqlcipher_export`), vérification (ouverture avec la clé, `PRAGMA integrity_check`, même nombre de lignes table par table), écriture du fichier de clés, puis remplacement atomique de `newmoney.db`. À la moindre erreur, la base en clair reste en place et le nouveau fichier de clés est retiré.

Un fichier de clés trouvé à côté d'une base en clair (par exemple quand l'utilisateur a remis dans `data/` la copie en clair faite avant une première conversion) n'est jamais écrasé : juste avant d'écrire le nouveau, il est renommé `newmoney.keys.<AAAAMMJJ_HHMMSS>.json.old` dans le même dossier (il ne contient aucun secret en clair). C'est peut-être la seule copie, protégée par l'ancien mot de passe, de la clé des sauvegardes chiffrées faites avant. Son nom est renvoyé dans `previous_keyfile` et l'assistant le signale. Si la conversion échoue ensuite, le `.old` reste en place et rien d'autre n'est recréé (état `convert`). Les copies en clair ne sont jamais supprimées automatiquement : l'utilisateur les coche dans l'assistant ou dans Options.

### Sauvegardes et restauration

`create_backup` copie le fichier chiffré : sauvegardes et export sont chiffrés avec la clé de la base. Si la sauvegarde prise à la première ouverture ne peut pas être écrite (disque plein), l'ouverture réussit quand même : `GET /security/status` donne `backup_warning` à une session, la page l'affiche, et l'ouverture suivante réessaie. Pendant la copie, une transaction de lecture interdit à tout écrivain de toucher le fichier : sinon une grosse écriture en cours donnerait une sauvegarde qui mélange anciennes et nouvelles lignes. La copie est datée de la sauvegarde (et non de la dernière écriture de la base) et passe par un fichier `.part` : un disque plein ne laisse pas de sauvegarde tronquée. Une restauration retire le moteur et attend la fin des requêtes (409 au-delà de 10 s) avant de remplacer le fichier. `validate_backup_schema` ouvre le fichier avec la clé courante et refuse un fichier d'une autre clé ("sauvegarde chiffrée avec une autre clé : utilisez la clé de secours de cette base"), ou écrit par une version plus récente (voir [Numéro de schéma](#numero-de-schema)), avant même la sauvegarde de sécurité. Une sauvegarde faite sous une ancienne clé (avant une nouvelle conversion) reste ainsi refusée ; elle s'ouvre avec l'ancienne clé de secours, ou avec l'ancien fichier de clés (`.old`, renommé `newmoney.keys.json`) et l'ancien mot de passe, dans un dossier `data` où elle tient lieu de `newmoney.db`. Une ancienne sauvegarde en clair est acceptée : elle est chiffrée avec la clé courante, avec la même vérification que la conversion, avant de remplacer la base. Le fichier de clés n'est pas dans les sauvegardes.

`prune_automatic_backups` (`POST /backups/prune`, bouton "Nettoyer" d'Options) supprime les sauvegardes automatiques (`newmoney_<horodatage>.db`, sans nom) au-delà des `keep` plus récentes (au moins 1) ; `dry_run` compte sans supprimer, pour la fenêtre de confirmation. Une sauvegarde nommée (`newmoney_<horodatage>__<nom>.db`) n'est jamais supprimée : la nommer est la façon de la garder.

Une restauration réussie (`POST /backups/{filename}/restore`, `POST /backups/restore-upload`) redémarre NovaCompte une fois la réponse envoyée : sous le lanceur `runtime.request_restart` (réponse `restart: true`, la page attend le nouveau serveur sur `/health` puis se recharge sur l'écran de verrouillage), sous `start.bat` `runtime.request_stop` (réponse avec `message` "Restauration effectuée : NovaCompte s'est arrêté, relancez-le"). Une restauration refusée ne redémarre rien. `restart_required` reste dans la réponse pour les anciens clients.

### Export complet

`backend/services/full_export.py` construit un zip unique : `manifest.json` (`format: newmoney-export`, `version`, `app_version`, `created_at`, `imports`), `data/newmoney.db` (copie chiffrée prise par `create_backup`, nommée "export complet", supprimée de `backups` dès que le zip est construit), `data/newmoney.keys.json` et les N fichiers d'import les plus récents choisis par l'utilisateur. Les sauvegardes n'y sont pas. Le fichier de clés voyage avec la base : l'export se rouvre avec le mot de passe en cours au moment de l'export, sans clé de secours, sur n'importe quelle installation. Il ne contient que la clé de la base enveloppée par ce mot de passe : le chiffrement n'est pas affaibli.

| Route | Rôle |
|---|---|
| `GET /export/imports` | `{count}` : nombre de fichiers d'import (sous-dossiers compris). |
| `GET /export/full?imports=N` | Télécharge `NovaCompte-export-<horodatage>.zip` ; le zip temporaire est supprimé une fois envoyé. |
| `POST /export/restore` | Fichier et `password`. Archive vérifiée dans un dossier de travail (400 avec la raison : pas un export, format ou base d'une version plus récente, mot de passe faux, base abîmée ; rien n'est touché). Puis, sous `exclusive_database_operation` : verrouillage, attente des requêtes en cours (409 au-delà de 10 s), sauvegarde de sécurité de la base ("avant restauration export") et copie du fichier de clés (`backups/newmoney.keys_<horodatage>.json`), remplacement de la base et du fichier de clés (si le fichier de clés ne peut pas être remplacé, l'ancienne base est remise en place), ajout des imports absents (ceux déjà présents sont gardés), redémarrage comme une restauration. Après : mot de passe de l'export. |

La lecture refuse un zip sans manifeste, sans base ou sans fichier de clés, avec un nom de membre qui sortirait du dossier (chemin absolu, `..`, lecteur), ou qui dépasserait 4 Go une fois dépaqueté.

## Mode serveur

Depuis la 3.0.0, le même code se livre aussi en **image Docker** (`Dockerfile` à la racine, publiée sur `ghcr.io/novacompte/novacompte` à chaque version, `packaging/docker/compose.yaml` et `.env.example` pour l'installer), pour un service permanent derrière un reverse proxy (Nginx Proxy Manager sur le homelab), consulté depuis plusieurs appareils. L'exe n'est pas touché : tout ce qui suit est inactif sans `NEWMONEY_MODE=server`.

```mermaid
flowchart LR
    B["Navigateur (portable, tablette)"] -->|HTTPS| P["Reverse proxy (X-Forwarded-For, X-Forwarded-Proto)"]
    C["Claude Desktop, Claude Code"] -->|"HTTPS /mcp + jeton"| P
    P -->|HTTP, pair de confiance| M["TrustedProxyMiddleware"]
    M --> G["SecurityMiddleware (hôtes, session, jeton MCP)"]
    G --> A["Application FastAPI (un seul processus uvicorn)"]
    A --> V[("Volume /data")]
    D["Contrôle de santé Docker"] -->|"GET /health depuis le bouclage"| M
```

### Configuration

`backend/server_mode.py` lit l'environnement à chaque appel (aucun cache) :

| Variable | Rôle |
| --- | --- |
| `NEWMONEY_MODE=server` | Active le mode serveur. |
| `NEWMONEY_DATA_DIR` | Dossier de données fixe (le volume, `/data` dans l'image). Obligatoire. Remplace `settings.json`, qui n'est plus lu. |
| `NEWMONEY_ALLOWED_HOSTS` | Noms d'hôte acceptés, séparés par des virgules, en plus des noms locaux. |
| `NEWMONEY_TRUSTED_PROXIES` | Adresses ou réseaux CIDR des reverse proxies crus, séparés par des virgules (en pratique la seule adresse du proxy). Lus en mode strict : `192.168.1.10/24` (bits d'hôte posés) est refusé au démarrage au lieu de faire confiance à tout le /24. Une liste qui recouvre le bouclage est refusée au démarrage. Vide : aucun proxy cru et accès direct autorisé. |

Au démarrage, `backend/serve.py` configure le journal (`logging.basicConfig`, niveau INFO, avec l'heure et le niveau, pour `docker logs`), puis appelle `server_mode.check_configuration()` : sur une configuration fautive (variable `NEWMONEY_DATA_DIR` absente, dossier de données où le processus ne peut pas écrire, valeur illisible, bouclage dans les proxies) il écrit un message en français sur la sortie d'erreur et sort avec le code 2. Un dossier monté par Docker sans `chown 1000:1000` appartient à root : le message donne la commande. `server_mode.log_warnings()` écrit ensuite un WARNING pour chaque réglage accepté mais risqué : `NEWMONEY_TRUSTED_PROXIES` vide (accès direct en HTTP), `NEWMONEY_ALLOWED_HOSTS` vide, dossier de données qui n'est pas un point de montage (`os.path.ismount`, les données partiraient avec le conteneur). uvicorn reçoit `timeout_graceful_shutdown=10`, pour qu'un flux MCP ouvert ne bloque pas le redémarrage. `backend/serve.py` lance uvicorn avec `proxy_headers=False` (l'adresse du pair TCP reste l'adresse cliente jusqu'au middleware) et sans verrou nommé ni prise de port (Docker n'en lance qu'un). `backend/app_settings.py` rend `NEWMONEY_DATA_DIR` à la place du réglage du dossier ; les modules propres à Windows (`ctypes.wintypes`, `launcher.instance`) ne sont importés qu'hors du mode serveur.

### Seul le proxy parle au serveur

`TrustedProxyMiddleware` (`backend/security/proxy.py`) est ajouté en dernier dans `backend/main.py`, donc le plus extérieur : la garde des routes voit l'adresse et le schéma déjà réécrits.

- Un pair qui n'est pas un proxy de confiance reçoit 403 « Accès direct refusé : passez par l'adresse du serveur », sauf `GET /health` depuis le bouclage (contrôle de santé Docker, sans `curl` dans l'image). Sans proxy déclaré, ou hors du mode serveur, le middleware ne fait rien.
- Le client est l'entrée de `X-Forwarded-For` la plus à droite qui n'est pas elle-même un proxy de confiance : les entrées de gauche sont celles que le client prétend avoir. Une entrée de bouclage ou illisible donne 403 : un appareil ne peut jamais passer pour le serveur. Le freinage des mauvais mots de passe reste donc par appareil.
- Le schéma vient de `X-Forwarded-Proto` (dernière entrée) : le cookie `nm_session` reçoit `Secure` en HTTPS, `HttpOnly` et `SameSite=Strict` inchangés, le middleware d'en-têtes ajoute HSTS, et la comparaison de l'en-tête `Origin` porte sur l'hôte et le port seulement, sans le schéma (`guard._is_foreign_origin`).
- Une liste de proxies illisible refuse tout (échec fermé).

### Jeton d'installation

Au démarrage dans l'état `setup` seulement, `backend/security/setup_token.py` tire un jeton (`secrets.token_urlsafe`), le garde **en mémoire** et l'écrit une fois dans le journal au niveau WARNING (« Jeton d'installation NovaCompte : ... », lisible par `docker compose logs`). Il n'est écrit nulle part ailleurs. Il se présente dans l'en-tête `X-Setup-Token` sur `POST /security/setup`, `import-existing` et `restore-export`, seules routes qu'il ouvre (comparaison en temps constant, 403 sinon) ; il est effacé dès que l'une réussit. `GET /security/status` ajoute `server_mode` dans tous les états et `setup_token_required` en état `setup`, et l'assistant du premier lancement (`frontend/js/lock.js`) demande le jeton ; les trois sorties de l'écran d'accueil (« Commencer », « Restaurer un export complet », « J'ai déjà une base ») le relèvent avant de partir. Une base en clair (état `convert`) ne peut pas être convertie en mode serveur : `POST /security/setup` répond 409 avec le chemin à suivre (conversion dans l'application Windows, puis export complet), et l'écran de verrouillage l'affiche sans lancer l'assistant. En état `data_dir_missing`, l'écran demande de corriger le volume ou `NEWMONEY_DATA_DIR` au lieu de proposer un autre dossier.

### Routes propres au PC, redémarrage, interface

- `POST /security/data-dir`, `data-dir/reset`, `data-dir/move`, `data-dir/delete-old`, `pick-folder` et toutes les routes `/security/folders*` (`refuse_in_server_mode`) répondent 409 (dossier fixé par `NEWMONEY_DATA_DIR`). `POST /app/heartbeat` et `/app/closing` répondent 204 sans effet.
- Les redémarrages demandés par l'application (`runtime.restarts_by_itself()`) arrêtent le processus proprement ; la politique `restart: unless-stopped` de Docker le relance, et la page attend comme sous le lanceur. Un redémarrage reverrouille la base.
- `GET /health` renvoie `source_url`, l'adresse du code source (nulle tant que `PUBLIC_REPO` n'est pas renseigné) : Options > À propos en fait un lien, demandé par l'article 13 de l'AGPL.
- `GET /health` renvoie aussi `update_check` (vrai quand `services/update_check.PUBLIC_REPO` est renseigné : l'interface n'affiche alors le bouton « Vérifier les mises à jour » de Options > A propos). `GET /updates/check` (`routers/updates.py`, application déverrouillée) interroge l'API GitHub (`/repos/<dépôt>/releases/latest`, `User-Agent: NovaCompte`, rien d'autre) et rend `{current, latest, newer, url}` ; GitHub injoignable ou refusant donne 503, jamais 401 ni 423. `GET /updates/notice` (`services/update_notice.py`) sert l'annonce en bas du menu, sans réseau : `{choice, latest, newer, url, due}`. Quand `due` est vrai, la page appelle `POST /updates/notice/search`, qui interroge GitHub sans garder de session de base ouverte (une restauration ou un verrouillage n'attend donc pas GitHub) et rend la même réponse. L'accord est le réglage `update_notice` de la base (`on`, `off`, absent tant que la question n'a pas de réponse) ; sans `on`, GitHub n'est jamais contacté. Avec `on`, un essai par 24 heures au plus, noté dans `update_last_check` avant l'appel ; un échec est silencieux et la dernière version connue reste annoncée. La version est comparée à chaque lecture : l'annonce cesse dès la mise à jour. Aucun autre appel à GitHub.
- `GET /health` renvoie aussi `server_mode`. L'interface (`frontend/js/api.js`) pose alors la classe `server-mode` sur `body`, et la feuille de style masque les éléments marqués `exe-only`, qui n'ont de sens que sur le PC : dossier de données, bouton « Ouvrir le dossier de l'extension » et son étape, connexion automatique de Claude Code. Options > Assistants IA affiche à la place la commande `claude mcp add` à copier.

### Image

`Dockerfile` : `python:3.13.17-slim-bookworm` (la version du Python embarqué de l'exe, `$PythonVersion` de `packaging/build.ps1`), dépendances de `requirements.txt` aux versions de `constraints.txt` sauf `pytest`, `playwright`, `pystray` et `pillow` (la roue `sqlcipher3` pour Linux est livrée prête, sans étape de compilation), liste blanche de fichiers du programme (sans `launcher/`), utilisateur non root (uid 1000), volume `/data`, `HEALTHCHECK` sur `GET /health`, un seul processus uvicorn sur `0.0.0.0:8000`. Une première étape `money` (`eclipse-temurin:21.0.13_9-jdk-noble`) prépare le Java de la reprise Money comme `Add-MoneyRuntime` de l'exe : elle télécharge Jackcess, Jackcess-Encrypt et Bouncy Castle sur Maven Central (empreintes SHA-256 contrôlées par `sha256sum -c` avant tout usage), compile `tools/mny/MnyExtract.java`, réduit le JDK par `jlink` ; l'image finale en reprend `/app/money/jre`, `/app/money/lib`, `/app/money/MnyExtract.jar` et `/app/licenses/`, la disposition que lit `mny_extract.find_runtime`. L'image n'a pas encore été construite ni essayée.

Chaque repère `vX.Y.Z` publie l'image pour `linux/amd64` et `linux/arm64` (`.github/workflows/image.yml`) ; voir [Publier l'image](developpeur.md#publier-l-image).

Le **paquet web** (`packaging/build_web.py`, `NovaCompte-Web-<version>.zip`) livre ce même `Dockerfile` et ses fichiers à quelqu'un qui n'a pas le dépôt, avec un `compose.yaml` qui construit l'image sur place (modèles dans `packaging/web/`) et la procédure `docs/installation-web.md` ; voir la [documentation développeur](developpeur.md#paquet-web-a-donner).

## Flux principaux

Les index de recherche des opérations (par compte et date, date, catégorie, lien de virement, import, et ventilations par opération) sont créés par `ensure_transaction_indexes`, appelée après `create_all` : `CREATE INDEX IF NOT EXISTS`, donc sans effet quand ils existent déjà.

### Import d'un fichier

L'import se fait en deux temps : l'analyse ne modifie pas la base, la validation écrit.

```mermaid
sequenceDiagram
    participant U as Interface ou Claude
    participant D as import_dispatch
    participant I as bank_import / qif_money_import
    participant DB as Base
    U->>D: analyze_import(compte, fichier)
    D->>I: OFX, QIF banque ou QIF Money ?
    I->>I: lecture, normalisation des tiers, doublons, catégorisation
    I-->>U: aperçu + jeton (fichier mis en cache dans data/import_cache)
    U->>D: commit_import(jeton)
    D->>DB: sauvegarde de la base
    D->>I: importeur choisi d'après le cache
    I->>DB: transactions, ventilations, lot d'import
    I->>DB: appariement des virements nommés
    I-->>U: résumé (nouvelles, doublons, sans catégorie)
```

Après validation, une copie chiffrée du fichier est écrite dans `imports/` (`<date>_<heure>_<nom>.enc`, voir [documentation développeur](developpeur.md#import-de-releves)) et le fichier en cache est supprimé. Aucun relevé ne reste en clair dans le dossier de données : le cache est vidé à la validation, à l'annulation, au verrouillage et au démarrage du serveur.

Chaque transaction importée garde l'identifiant de son lot (`transactions.import_batch_id`). Un import peut ainsi être annulé (`services/imports_service.py`, `DELETE /imports/{id}`) : sauvegarde de la base, puis suppression des transactions du lot, de leurs ventilations et propositions, et du lot. L'autre côté d'un virement situé hors du lot est délié. Détails dans la [documentation développeur](developpeur.md#annulation-d-un-import).

### Import d'un fichier Money (.mny)

La reprise d'un historique Microsoft Money se fait dans l'onglet Import : la page envoie le fichier `.mny` et son mot de passe à `POST /imports/money`. Le serveur prend le verrou exclusif, refuse si la base contient déjà un compte ou une opération (409, avant de lancer Java), lit le fichier en mémoire (`services/mny_extract.py` : une copie dans le dossier temporaire du système, supprimée aussitôt, lue par le lecteur Java `tools/mny`, mot de passe sur son entrée standard), sauvegarde, puis remplace toute la base par celle que reconstruit `rebuild` (le même code que `scripts/import_mny.py`, `services/mny_rebuild.py`). Les titres suivent `services/mny_portfolio.py` (décide du sort de chaque ligne, sans base), et `services/mny_control.py` recalcule à part, depuis les tables de Money, les espèces, les parts et la valeur de chaque compte pour les comparer. L'application reste déverrouillée avec la même clé.

```mermaid
sequenceDiagram
    participant P as Page (onglet Import)
    participant R as POST /imports/money
    participant S as mny_rebuild.import_money_file
    participant E as mny_extract
    participant J as Java (MnyExtract --stream)
    P->>R: fichier .mny + mot de passe Money
    R->>S: flux du fichier, mot de passe
    S->>S: verrou exclusif, base vide ?
    S->>E: extract_tables
    E->>J: copie du fichier, mot de passe sur stdin
    J-->>E: tables sur stdout (en mémoire)
    E-->>S: tables, copie supprimée
    S->>S: construction de la base, échange, réouverture
    S-->>P: compteurs, soldes, rapport titres
```

`GET /imports/money/available` dit si la carte de l'onglet Import doit proposer l'import (base vide), si Java est présent (`java`) et si une reprise est en cours (`running`, rendu sans lire la base, même pendant l'échange de base, à un navigateur qui tient une session) ; `GET /imports/money/last-result` rend une fois le résumé de la dernière reprise, puis 204. Détails dans la [documentation développeur](developpeur.md#import-money-mny).

### Pointage et rapprochement

`transactions.cleared_status` vaut `NULL` (non pointée), `cleared` (pointée) ou `reconciled` (rapprochée). Les marques brutes des fichiers QIF (`*`, `c`, `X`, `R`) sont normalisées à l'import par `reconciliation.normalize_cleared`, et la migration `migrate_cleared_status_values` normalise les bases existantes.

```mermaid
sequenceDiagram
    participant U as Interface (reconcile.js)
    participant R as reconciliation.py
    participant DB as Base
    U->>R: reconcile_state(compte, date du relevé)
    R->>DB: solde d'ouverture + opérations rapprochées, opérations non rapprochées jusqu'à la date
    R-->>U: solde rapproché, dernier rapprochement, opérations
    U->>R: finish_reconciliation(compte, date, solde, ids cochés)
    R->>R: écart = solde du relevé - (solde rapproché + cochées), refus si > 0,005
    R->>DB: cleared_status = reconciled, ligne reconciliations
```

### Catégorisation

À l'import d'un relevé de banque, chaque opération passe par une chaîne : la première règle active qui correspond, sinon la mémoire des tiers, sinon le classifieur local, qui applique ou propose selon deux seuils. L'origine de chaque catégorie est gardée dans `transactions.category_source`. Les propositions du classifieur et de Claude passent par une file d'attente (`category_suggestions`) que l'utilisateur valide dans l'onglet Transactions ; les règles proposées par Claude attendent son activation dans l'onglet Règles.

```mermaid
flowchart LR
    L[Ligne importée] --> R{Règle active ?}
    R -- oui --> A[Catégorie appliquée]
    R -- non --> M{Mémoire du tiers ?}
    M -- oui --> A
    M -- non --> C{Classifieur}
    C -- confiance >= seuil auto --> A
    C -- confiance >= seuil proposition --> P[Proposition à valider]
    C -- sinon --> N[Sans catégorie]
```

Détails dans la [documentation développeur](developpeur.md#categorisation).

### États

Les rapports de l'onglet États passent par le moteur de tableau croisé (`services/pivot.py`). Tous les rapports additionnent la même unité, la ligne de rapport (`services/report_lines.py`) : une opération, ou une partie d'opération ventilée.

```mermaid
flowchart LR
    P[Paramètres PivotParams] --> R[resolve_period]
    R --> F[filtered_lines]
    F --> D[Sections Revenus / Dépenses]
    D --> A[Accumulation lignes x colonnes]
    A --> C{Comparaison ?}
    C -- oui --> S[shift_range + même calcul]
    C -- non --> M[Repli Petite somme]
    S --> M
    M --> O[Résultat JSON : sections + solde]
    O --> T[Tableau, graphique, CSV, détail d'une cellule]
```

### Bilan

La vue Bilan de l'onglet États (`GET /reports/review`, `services/review.py`) ne porte presque aucune règle de calcul : elle réunit, pour une période et un choix de comptes, les chiffres des services des autres onglets. Un chiffre du bilan est donc toujours celui de son onglet. Quatre calculs lui sont propres : la variation du patrimoine, expliquée par ce qui reste des revenus, l'effet des titres et le reste (`_explained`) ; la destination de l'argent gardé (`_kept`) ; le matelas et les charges fixes (`_cushion`) ; la performance de chaque titre face à une référence (`portfolio_performance.performances`). La page reçoit tout en une fois ; cocher une zone ne redemande rien au serveur, changer la référence (`reference_id`) relit le bilan. L'impression et le PDF sont ceux du navigateur.

```mermaid
flowchart LR
    N[net_worth_daily] --> B[review.build_review]
    P[pivot] --> B
    G[portfolio_gains, portfolio_service] --> B
    G --> T[portfolio_performance] --> B
    A[subscriptions_service] --> B
    L[loans_service] --> B
    B --> F[Feuille : review.js]
    B --> M[Outil MCP get_review]
    F --> I[Impression, PDF]
```

### Abonnements

L'onglet Abonnements ne stocke que des décisions (`subscriptions` : suivi, écarté ou résilié, avec les mots et le montant qui reconnaissent les paiements). Tout le reste est recalculé à chaque lecture depuis les opérations : un import, une correction ou une suppression est donc toujours pris en compte. `services/recurring.py` trouve les séries régulières (fonctions pures, sans base) ; `services/subscriptions_service.py` les rapproche des décisions, puis calcule coûts, dates et alertes. Rien n'écrit dans les opérations.

Ce que l'utilisateur dit d'une opération passe avant la détection : `subscription_links` (rattachée à une décision, ou détachée d'elle) et `subscription_names` (les noms appris en rattachant). Avant la détection, un paiement rattaché ou porteur d'un nom appris prend la clé de sa décision ; un paiement détaché en est retiré.

```mermaid
flowchart LR
    T[(transactions)] --> N[_rename : noms appris, liens]
    L[(subscription_links, subscription_names)] --> N
    N --> R[recurring.find_streams]
    R --> S[subscriptions_service.overview]
    D[(subscriptions : décisions)] --> S
    S --> P[Paiements proposés]
    S --> F[Suivis : coût, prochain, évolution]
    S --> A[Alertes]
    A --> B[Tableau de bord, bloc À faire]
    P -- Suivre / Écarter --> D
```

### Bourse

L'onglet Bourse est une liste de surveillance : des valeurs suivies (`watchlist_items`), sans quantité ni lien avec les comptes. C'est le seul endroit de l'application qui va sur internet. Tout l'accès à Yahoo Finance tient dans `services/market_data.py` : recherche (`v1/finance/search`) et cours (`v8/finance/chart`), interfaces non officielles, donc isolées pour pouvoir changer de source en ne touchant qu'à ce fichier. Seuls les symboles suivis et le texte recherché sortent de la machine. Les cours ne sont pas stockés : un cache mémoire les garde 120 s (période 1J) ou 900 s (les autres), avec l'heure réelle de lecture (`fetched_at`) ; un échec (panne, délai dépassé) est gardé 60 s pour ne pas réattendre Yahoo à chaque clic. `services/watchlist_service.py` gère la liste et lit les cotations en parallèle ; une valeur que Yahoo ne donne pas porte son erreur et sa sorte (`error_kind` : `unknown` pour un symbole inconnu ou radié, `unavailable` pour une panne) sans faire échouer les autres. Yahoo injoignable donne une erreur 503. `GET /market/watchlist?period=1A` choisit la période des petites courbes de la liste et de leur variation (1J par défaut : variation du jour ; sinon depuis le premier point de la période) ; `GET /market/watchlist?quotes=false` rend la liste seule, sans aller sur internet. L'outil MCP `list_watchlist` lit la liste et ses cours (lecture seule).

```mermaid
flowchart LR
    T[Onglet Bourse] --> R["/market/*"]
    R --> W[watchlist_service]
    R --> M[market_data]
    W --> DB[(watchlist_items)]
    W --> M
    M --> C{Cache valide ?}
    C -- oui --> O[Réponse]
    C -- non --> Y[Yahoo Finance] --> O
```

### Portefeuille de titres

Un compte dont `has_portfolio` est vrai garde des titres en plus de ses espèces. Le journal (`portfolio_operations` : achat, vente, relevé) est la seule source : parts, coût moyen et espèces s'en déduisent en le rejouant (`services/portfolio_engine.py`, sans accès à la base). Un achat ou une vente ne crée aucune opération bancaire, donc ni les états ni le Sankey ne le comptent ; un revenu (dividende, intérêt) est une opération ordinaire, reliée au titre par `transactions.instrument_id`. Les cours (`instrument_prices`) sont datés, un par titre et par jour. Parts, cours et frais sont des décimaux exacts, enregistrés en texte. Euros seulement.

```mermaid
flowchart LR
    R["/portfolio/*"] --> S[portfolio_service]
    S --> J[(portfolio_operations)]
    S --> P[(instrument_prices)]
    S --> E[portfolio_engine]
    B[balances] --> E
    B --> N[Comptes, Summary, patrimoine, épargne]
```

`balances.portfolio_values` ajoute au solde d'un compte l'effet des achats et des ventes sur les espèces et la valeur des titres, à une ou plusieurs dates, en lisant chaque table une fois.

`services/portfolio_returns.py` calcule, sans base, le rendement total et le rendement annuel (taux de rendement interne) des flux datés d'un titre ; `account_portfolio` y ajoute l'évolution du cours sur six périodes, les totaux du compte et, dans `groups`, les mêmes totaux par nature de titre (option « Grouper par type » de l'onglet ; les titres vendus en entier n'entrent dans aucune nature). `services/portfolio_quotes.py` lit les cours en ligne par `market_data` (Yahoo) sans rien enregistrer : l'utilisateur choisit ce qu'il garde, enregistré par `PUT /portfolio/prices/dated`.

### Crédits

Un crédit (`loans`) possède un compte de type `credit` (disponibilité `debt`) et un tableau d'amortissement (`loan_installments`), calculé (`services/loan_schedule.py`, sans base) ou repris du tableau de la banque (`schedule_source`). `services/loans_service.py` génère sur le compte Crédit, pour chaque échéance échue, une opération d'intérêts et une d'assurance (`transactions.loan_part` : `interest`, `insurance`, `adjustment`, `outside`, `unfound`, avec `loan_installment_id`) ; la part de capital n'est pas générée, c'est le prélèvement de l'utilisateur. Le rattachement d'un prélèvement bancaire est un virement vers le compte Crédit, avec sa contrepartie créée par `transfer_matcher.assign_transfer` ; la déliaison le défait. `assign_transfer` crée toujours la contrepartie quand la cible est un compte de type `credit` (règle de virement, aperçu d'import, onglet Transactions) : ce compte n'est jamais importé, un virement en attente vers lui ne serait jamais relié. Les catégories des opérations générées sont retenues par leur identifiant (réglages `loans_interest_category_id` et `loans_insurance_category_id`, `_loan_category`) : renommées ou déplacées, elles restent les mêmes ; sans identifiant retenu, la catégorie qui porte déjà les opérations est reprise, puis une catégorie du nom attendu, sinon une nouvelle sous "Crédits" (C-233). Une catégorie qui porte des opérations générées ne se fusionne ni ne se supprime (`categories_service._used_by_loans`). Une opération générée (`loan_part` renseigné) n'est jamais la contrepartie d'un virement ni proposée comme virement probable. La génération (`sync_loan`) est idempotente : elle suit chaque écriture et, une fois par jour (réglage `loans_synced_on`, `sync_once_a_day`), toute lecture de solde : `GET /loans`, `GET /loans/{id}`, le Summary, le patrimoine des États, `GET /accounts/balances`, `GET /accounts/{id}/balance` et l'outil MCP `list_accounts`. Le recalage d'un tableau calculé recalcule les échéances suivantes et se mémorise (`loans.recalibrated_on`, `loans.recalibrated_capital`) : toute reconstruction du tableau (modification des conditions) le réapplique, et `term_months` reste la durée du contrat ; reprendre le tableau de la banque l'efface. Recherche des prélèvements (I-254, `services/loan_payments.py`) : `review_payments` dresse le bilan des échéances échues, avant et depuis la date de départ, avec les débits candidats de tous les comptes non Crédit (trouvé : montant au centime, 7 jours et libellé connu du crédit ; douteux : 10 %, 20 jours ou libellé inconnu au montant exact ; libellés appris par `_loan_labels` sur les prélèvements rattachés et sur ceux qui paient au moins trois échéances), les décalages réguliers et l'indice de report ; `search_payment` sert à désigner une opération à la main ; `apply_review` vérifie tout, fait une sauvegarde, recule la date de départ (`move_start` : nouveau solde d'ouverture tiré du tableau, raccord par un recalage à l'ancienne date, tableau inchangé), rattache et déclare. Un rattachement peut nommer son échéance : la contrepartie porte alors `loan_installment_id`, l'appariement (`_match_payments`, `loan_capital._pair`) la prend d'abord, sans contrôle de date ; `_store_schedule` reporte ce lien sur l'échéance de même numéro quand le tableau est reconstruit. Deux valeurs de `transactions.loan_part` tiennent une échéance sans opération bancaire (`models.HELD_LOAN_PARTS`) : `outside` (payée depuis un compte absent de NovaCompte) et `unfound` (relevé manquant, prélèvement à retrouver : `review_payments` continue de le chercher, et le rattacher par `apply_review` supprime l'opération qui le remplaçait ; `loan_status` donne leurs numéros dans `elsewhere` et `unfound`, I-259). C'est une opération positive sur le compte Crédit, comptée comme paiement, écartée des états (`report_lines.load_lines`) et des opérations à catégoriser. `transactions.category_before_link` garde la catégorie d'un débit rattaché ; la déliaison la rend. La quotité (`loans.share`) ne pèse que sur les chiffres de patrimoine (`share_by_account`), jamais sur le solde du compte. Routes : `/loans` (`routers/loans.py`) ; le compte d'un crédit ne se supprime que par `DELETE /loans/{id}` (409 sur `/accounts`), et son type et sa disponibilité ne changent pas (422 sur `PUT /accounts/{id}`, `accounts_service.update_account`). Essais : `tests/test_loans_*.py`.

### Connexion bancaire

La connexion bancaire lit les opérations d'un compte chez sa banque par l'API PSD2 d'Enable Banking (`services/bank_api.py` pour les appels signés, `services/bank_sync.py` pour l'état, `routers/bank_sync.py` pour les routes `/bank-sync/*`). Elle ne crée aucune opération elle-même : la réponse de la banque est écrite en OFX en mémoire (`services/bank_statement.py`) puis passe par l'aperçu d'import habituel, avec ses doublons, ses catégories, sa validation et son annulation.

Retour de la banque (I-222) : `GET /retour-banque` sert `frontend/retour-banque.html`, sans données, hors de la garde (`FREE_PATHS`), car la redirection venue du site de la banque n'emporte pas le cookie de session (`SameSite=Strict`). Son script (`retour-banque.js`) range son adresse dans le `sessionStorage` de l'onglet et ouvre `/` ; cette navigation part du site, le cookie la suit, et `bank-sync.js` termine la connexion (`POST /bank-sync/sessions/complete`) une fois l'application déverrouillée. Verrouillée, l'adresse attend le rechargement qui suit le déverrouillage ; tout autre échec la met dans le champ à coller. Le code de la banque ne sert qu'une fois et ne vaut rien sans le jeton signé par la clé de l'utilisateur. Le copier-coller reste le chemin de l'exe et de tout serveur sans `https`, qu'Enable Banking refuse comme adresse de retour.

```mermaid
flowchart TD
    A[Onglet Banques : application Enable Banking] --> B[Choix de la banque]
    B --> C[Autorisation chez la banque, hors de NovaCompte]
    C --> D[Adresse de retour collée dans NovaCompte]
    D --> E[Lien d'un compte de la banque vers un compte NovaCompte]
    E --> F[Lecture : OFX construit en mémoire]
    F --> G[Aperçu d'import existant]
    G --> H[Validation par l'utilisateur : POST /imports/commit]
```

Règle : aucun appel à Enable Banking sans clic. `GET /bank-sync/status` ne lit que la base ; seuls les boutons qui nomment une action (vérifier l'application, lister les banques, connecter, lire) déclenchent un appel.

Interface : l'onglet Banques (`#tab-banques`, `frontend/js/bank-sync.js`) montre l'application déclarée, puis une tuile par banque connectée (son logo, ou son nom quand il n'y en a pas) ; un clic sur une tuile affiche dessous ses comptes, leurs rattachements et « Récupérer ». Le bloc « Depuis la banque » de l'onglet Import garde la récupération de tous les comptes rattachés.

Logos (I-229) : la liste des banques d'Enable Banking (`GET /aspsps`) donne pour chacune l'adresse de son logo (`logo`, sur `enablebanking.com`). `start_connection` la garde dans `bank_logos` ; `complete_connection`, une fois la connexion validée en base, télécharge l'image si elle n'y est pas encore (`bank_api.fetch_logo`), hors de toute transaction : l'écriture de SQLite reste libre pendant l'appel. Garde-fous du téléchargement : `https` seulement, hôte `enablebanking.com` ou un de ses sous-domaines, port par défaut, pas de redirection suivie, 5 s en tout (résolution du nom comprise : le téléchargement tourne dans un thread que l'appelant n'attend pas plus longtemps) et 256 Ko au plus, et des octets qui commencent comme un PNG, un JPEG ou un WebP (jamais un SVG, qui peut porter du script et serait servi depuis l'origine de NovaCompte). Tout échec est ignoré sans message, y compris une erreur de base avant ou après l'appel (la connexion est déjà validée) : la tuile montre le nom, la connexion suivante réessaie. Une image téléchargée reste à la déconnexion et à la reconnexion ; « Tout effacer » efface les logos. `GET /bank-sync/status` donne pour chaque connexion `logo_url` (`/bank-sync/logos/<id>?v=<empreinte>`, ou `null`) ; l'empreinte, les 12 premiers chiffres du SHA-256 de l'image, change avec l'image : SQLite redonne les numéros d'une table vidée (« Tout effacer ») et un autre dossier de données a son propre logo n° 1, et le navigateur garde un logo un jour. La route ignore ce paramètre et `GET /bank-sync/logos/{logo_id}` sert l'image depuis la base, avec `X-Content-Type-Options: nosniff` et `Cache-Control: private, max-age=86400`, derrière la garde comme toutes les routes `/bank-sync/`.

Quatre tables :

- `bank_sync_config` : l'application déclarée (identifiant et clé privée), une seule ligne. La clé ne sort jamais du service : aucune réponse, erreur ni trace ne la contient. Une erreur de la base à l'enregistrement (base occupée, disque plein) est remplacée par un message en français (503), sans l'erreur d'origine, dont le texte reprendrait le début et la fin de la clé ; le modèle exclut la clé de son `repr`.
- `bank_sessions` : une connexion à une banque (en attente d'autorisation, puis autorisée, avec la date de fin du consentement).
- `bank_account_links` : un compte de la banque et le compte NovaCompte qu'il alimente (au plus un compte de la banque par compte NovaCompte).
- `bank_logos` : le logo d'une banque (nom et pays uniques ensemble), son adresse d'origine, puis l'image et son type une fois téléchargée. Table à part plutôt que colonnes de `bank_sessions`, que les bases de la beta ont déjà : `create_all` ajoute les tables neuves au démarrage, pas les colonnes.

Erreurs : Enable Banking qui refuse (clé, application, limite d'appels) répond 502 ; Enable Banking injoignable répond 503. Jamais 401 ni 423 : `frontend/js/api.js` y verrait une session verrouillée et afficherait l'écran de verrouillage alors que NovaCompte n'y est pour rien.

Délais : chaque appel à Enable Banking attend 20 s au plus. La lecture d'un compte (soldes puis toutes les pages d'opérations, `BankApi.read_account`) a 45 s en tout, comptées avant l'appel des soldes ; chaque appel de la lecture attend au plus le temps qui reste, puis la lecture s'arrête avec un 503 en français. La réponse arrive ainsi avant les 60 s qu'un reverse proxy (nginx par défaut, Nginx Proxy Manager sur le serveur) attend avant de rendre sa propre page 504.

## Modèle de données

| Table | Rôle |
| --- | --- |
| `persons` | Propriétaires des comptes (nom, couleur). |
| `accounts` | Comptes : type, propriétaire, disponibilité, solde et date d'ouverture, clos ou non, avec ou sans titres (`has_portfolio`). |
| `categories` | Arbre à deux niveaux (`parent_id`), type dépense, revenu ou transfert, groupe de rapport, archivage. |
| `transactions` | Opérations. `raw_payee` est le libellé d'origine, `payee` le libellé affiché (modifiable, renommé par la section Bénéficiaires), `normalized_payee` sa forme nettoyée, qui sert à reconnaître le tiers pour la catégorisation. `dedup_hash` (QIF) et `external_id` (FITID OFX) servent au dédoublonnage. `linked_transaction_id` relie les deux côtés d'un virement ; `transfer_target_account_id` désigne le compte qu'attend un virement encore sans contrepartie (voir le guide développeur, section des virements). `cleared_status` est normalisé : `NULL`, `cleared` ou `reconciled`. `import_batch_id` désigne le lot d'import d'origine. |
| `transaction_splits` | Parties d'une opération ventilée (`is_split` sur la transaction). |
| `rules` | Règles de catégorisation : conditions, sens, montants, compte, priorité, statut (`active`, `disabled`, `proposed`) et source (`user` ou `claude`). Une règle vise soit une catégorie (`category_id`), soit un compte de virement (`transfer_account_id`). |
| `payee_memory` | Mémoire tiers vers catégorie, avec nombre d'utilisations. |
| `category_suggestions` | Propositions de catégorie en attente de validation (`pending`, `accepted`, `rejected`). |
| `import_batches` | Un enregistrement par import validé, avec ses compteurs. Supprimé quand l'import est annulé. |
| `reconciliations` | Un enregistrement par rapprochement terminé : compte, date et solde du relevé. |
| `instruments` | Titres (nom, ISIN, nature, symbole), communs à tous les comptes. `transactions.instrument_id` relie un revenu à son titre. |
| `portfolio_operations` | Journal des titres d'un compte : achat, vente, relevé. |
| `instrument_prices` | Cours d'un titre, un par jour. |
| `loans` | Conditions d'un crédit (capital, taux, durée du contrat, mensualité, assurance, quotité) et son dernier recalage (date, capital restant dû), un par compte de type `credit` (disponibilité `debt`). Montants et taux en décimaux exacts. |
| `loan_installments` | Tableau d'amortissement d'un crédit : une ligne par échéance (paiement, capital, intérêts, assurance, capital restant dû). `transactions.loan_part` et `transactions.loan_installment_id` marquent les opérations générées pour une échéance. |
| `saved_reports` | Favoris de l'onglet États (`engine` : `pivot` ou ancien format `simple`). Un favori garde ses paramètres, jamais ses chiffres. |
| `dashboard_blocks` | Blocs du tableau de bord (onglet Summary), dans l'ordre de lecture (`position`). `kind` vaut `builtin` (bloc intégré, `builtin_key`) ou `report` (`saved_report_id`, `display`, `options_json`). `width` : `third`, `half` ou `full`. `dashboard_id` vaut toujours 1 : il est là pour que plusieurs tableaux de bord ne demandent pas de migration. Les six blocs intégrés sont posés au premier démarrage, une seule fois (clé `dashboard_seeded` de `settings`). |
| `settings` | Réglages clé/valeur (thème, interrupteur MCP, seuils du classifieur). Les clés `security.*` (délai d'inactivité, hachage du jeton MCP) ne passent pas par `/settings` : elles ont leurs routes `/security/*`. |

Schéma généré depuis `backend/models.py` :

<!-- AUTO:db-schema -->
```mermaid
erDiagram
    accounts {
        INTEGER id PK
        VARCHAR name
        INTEGER person_id FK
        VARCHAR type
        VARCHAR institution
        VARCHAR currency
        FLOAT opening_balance
        DATE opening_date
        BOOLEAN is_closed
        VARCHAR notes
        INTEGER sort_order
        VARCHAR availability
        BOOLEAN exclude_from_uncategorized
        BOOLEAN tracked_separately
        BOOLEAN is_favorite
        BOOLEAN has_portfolio
    }
    bank_account_links {
        INTEGER id PK
        INTEGER bank_session_id FK
        VARCHAR identification_hash
        VARCHAR uid
        VARCHAR name
        VARCHAR account_type
        VARCHAR iban_masked
        INTEGER account_id
    }
    bank_logos {
        INTEGER id PK
        VARCHAR bank_name
        VARCHAR country
        VARCHAR source_url
        BLOB data
        VARCHAR media_type
        DATETIME fetched_at
    }
    bank_sessions {
        INTEGER id PK
        VARCHAR bank_name
        VARCHAR country
        VARCHAR status
        VARCHAR state
        VARCHAR redirect_url
        VARCHAR session_id
        DATETIME valid_until
        DATETIME created_at
    }
    bank_sync_config {
        INTEGER id PK
        VARCHAR application_id
        VARCHAR private_key_pem
        DATETIME created_at
    }
    categories {
        INTEGER id PK
        INTEGER parent_id FK
        VARCHAR name
        VARCHAR kind
        VARCHAR report_group
        VARCHAR color
        VARCHAR icon
        BOOLEAN is_archived
    }
    category_suggestions {
        INTEGER id PK
        INTEGER transaction_id FK
        INTEGER category_id FK
        VARCHAR reason
        VARCHAR source
        VARCHAR status
        DATETIME created_at
        DATETIME decided_at
    }
    dashboard_blocks {
        INTEGER id PK
        INTEGER dashboard_id
        INTEGER position
        VARCHAR width
        VARCHAR kind
        VARCHAR builtin_key
        INTEGER saved_report_id FK
        VARCHAR display
        VARCHAR title
        VARCHAR options_json
    }
    import_batches {
        INTEGER id PK
        INTEGER account_id FK
        VARCHAR filename
        VARCHAR format
        VARCHAR detected_locale
        VARCHAR detected_encoding
        DATETIME imported_at
        INTEGER count_total
        INTEGER count_new
        INTEGER count_duplicates
        INTEGER count_uncategorized
    }
    instrument_prices {
        INTEGER id PK
        INTEGER instrument_id FK
        DATE date
        VARCHAR price
        VARCHAR source
    }
    instruments {
        INTEGER id PK
        VARCHAR name
        VARCHAR isin
        VARCHAR kind
        VARCHAR symbol
        BOOLEAN quoted_in_percent
    }
    loan_installments {
        INTEGER id PK
        INTEGER loan_id FK
        INTEGER number
        DATE due_date
        VARCHAR payment
        VARCHAR principal
        VARCHAR interest
        VARCHAR insurance
        VARCHAR remaining
    }
    loans {
        INTEGER id PK
        INTEGER account_id FK
        INTEGER paying_account_id FK
        VARCHAR kind
        VARCHAR principal
        VARCHAR nominal_rate
        VARCHAR apr
        DATE first_due_date
        INTEGER term_months
        VARCHAR installment
        VARCHAR insurance_monthly
        VARCHAR share
        DATE start_date
        VARCHAR start_balance
        VARCHAR schedule_source
        VARCHAR notes
        DATETIME created_at
        DATE recalibrated_on
        VARCHAR recalibrated_capital
    }
    payee_memory {
        INTEGER id PK
        VARCHAR normalized_payee
        INTEGER category_id FK
        INTEGER hit_count
        DATETIME last_used
    }
    persons {
        INTEGER id PK
        VARCHAR name
        VARCHAR color
        INTEGER sort_order
    }
    portfolio_operations {
        INTEGER id PK
        INTEGER account_id FK
        INTEGER instrument_id FK
        DATE date
        VARCHAR kind
        VARCHAR quantity
        VARCHAR unit_price
        VARCHAR fees
        VARCHAR cost
        VARCHAR note
    }
    reconciliations {
        INTEGER id PK
        INTEGER account_id FK
        DATE statement_date
        FLOAT statement_balance
        DATETIME created_at
    }
    rules {
        INTEGER id PK
        VARCHAR field
        VARCHAR match_type
        VARCHAR pattern
        INTEGER category_id FK
        INTEGER transfer_account_id FK
        INTEGER priority
        INTEGER scope_account_id FK
        BOOLEAN enabled
        VARCHAR name
        VARCHAR note
        VARCHAR extra_conditions
        VARCHAR direction
        FLOAT amount_min
        FLOAT amount_max
        VARCHAR status
        VARCHAR source
        DATETIME created_at
    }
    saved_reports {
        INTEGER id PK
        VARCHAR name
        VARCHAR config_json
        BOOLEAN is_favorite
        INTEGER sort_order
        VARCHAR engine
    }
    settings {
        VARCHAR key PK
        VARCHAR value
    }
    subscription_links {
        INTEGER id PK
        INTEGER subscription_id FK
        INTEGER transaction_id FK
        BOOLEAN attached
    }
    subscription_names {
        INTEGER id PK
        INTEGER subscription_id FK
        VARCHAR payee_key
    }
    subscriptions {
        INTEGER id PK
        VARCHAR name
        VARCHAR payee_key
        FLOAT amount
        VARCHAR kind
        VARCHAR rhythm
        VARCHAR status
        DATE ended_on
        DATE seen_until
        VARCHAR note
        DATETIME created_at
        DATETIME updated_at
    }
    transaction_splits {
        INTEGER id PK
        INTEGER transaction_id FK
        INTEGER category_id FK
        FLOAT amount
        VARCHAR memo
    }
    transactions {
        INTEGER id PK
        INTEGER account_id FK
        DATE date
        FLOAT amount
        VARCHAR raw_payee
        VARCHAR payee
        VARCHAR normalized_payee
        VARCHAR memo
        INTEGER category_id FK
        VARCHAR category_source
        BOOLEAN is_split
        BOOLEAN is_transfer
        INTEGER linked_transaction_id FK
        VARCHAR transfer_target_name
        INTEGER transfer_target_account_id FK
        VARCHAR cleared_status
        BOOLEAN flagged
        VARCHAR flag_note
        INTEGER import_batch_id FK
        VARCHAR external_id
        VARCHAR dedup_hash
        INTEGER instrument_id FK
        VARCHAR loan_part
        INTEGER loan_installment_id FK
        INTEGER category_before_link FK
        DATETIME created_at
        DATETIME updated_at
    }
    transfer_dismissals {
        INTEGER id PK
        INTEGER first_id FK
        INTEGER second_id FK
        DATETIME created_at
    }
    watchlist_items {
        INTEGER id PK
        VARCHAR symbol
        VARCHAR name
        VARCHAR quote_type
        VARCHAR exchange
        VARCHAR currency
        INTEGER sort_order
        DATETIME added_at
    }
    persons ||--o{ accounts : "person_id"
    bank_sessions ||--o{ bank_account_links : "bank_session_id"
    categories ||--o{ categories : "parent_id"
    transactions ||--o{ category_suggestions : "transaction_id"
    categories ||--o{ category_suggestions : "category_id"
    saved_reports ||--o{ dashboard_blocks : "saved_report_id"
    accounts ||--o{ import_batches : "account_id"
    instruments ||--o{ instrument_prices : "instrument_id"
    loans ||--o{ loan_installments : "loan_id"
    accounts ||--o{ loans : "account_id"
    accounts ||--o{ loans : "paying_account_id"
    categories ||--o{ payee_memory : "category_id"
    accounts ||--o{ portfolio_operations : "account_id"
    instruments ||--o{ portfolio_operations : "instrument_id"
    accounts ||--o{ reconciliations : "account_id"
    categories ||--o{ rules : "category_id"
    accounts ||--o{ rules : "transfer_account_id"
    accounts ||--o{ rules : "scope_account_id"
    subscriptions ||--o{ subscription_links : "subscription_id"
    transactions ||--o{ subscription_links : "transaction_id"
    subscriptions ||--o{ subscription_names : "subscription_id"
    transactions ||--o{ transaction_splits : "transaction_id"
    categories ||--o{ transaction_splits : "category_id"
    accounts ||--o{ transactions : "account_id"
    categories ||--o{ transactions : "category_id"
    transactions ||--o{ transactions : "linked_transaction_id"
    accounts ||--o{ transactions : "transfer_target_account_id"
    import_batches ||--o{ transactions : "import_batch_id"
    instruments ||--o{ transactions : "instrument_id"
    loan_installments ||--o{ transactions : "loan_installment_id"
    categories ||--o{ transactions : "category_before_link"
    transactions ||--o{ transfer_dismissals : "first_id"
    transactions ||--o{ transfer_dismissals : "second_id"
```
<!-- /AUTO:db-schema -->

## API REST

L'API n'a pas de préfixe commun : chaque routeur déclare le sien (`/accounts`, `/reports`...). La documentation interactive de FastAPI est disponible sur http://127.0.0.1:8000/docs quand le serveur tourne et qu'une session est déverrouillée dans ce navigateur. Les docstrings des routes y apparaissent. Cette page charge Swagger UI depuis un CDN : elle n'existe pas en mode serveur (404), et ReDoc n'est pas servi.

Routes générées depuis `backend.main.app` :

<!-- AUTO:api-routes -->
| Méthode | Chemin | Groupe |
| --- | --- | --- |
| GET | `/` | - |
| GET | `/accounts` | accounts |
| POST | `/accounts` | accounts |
| GET | `/accounts/balances` | accounts |
| GET | `/accounts/freshness` | accounts |
| GET | `/accounts/uncategorized-counts` | accounts |
| DELETE | `/accounts/{account_id}` | accounts |
| PUT | `/accounts/{account_id}` | accounts |
| GET | `/accounts/{account_id}/balance` | accounts |
| GET | `/accounts/{account_id}/reconcile` | accounts |
| POST | `/accounts/{account_id}/reconcile` | accounts |
| GET | `/accounts/{account_id}/transactions` | accounts |
| POST | `/app/closing` | app |
| POST | `/app/heartbeat` | app |
| POST | `/backup` | system |
| GET | `/backup/location` | system |
| GET | `/backups` | system |
| POST | `/backups/prune` | system |
| POST | `/backups/restore-upload` | system |
| GET | `/backups/{filename}/download` | system |
| PUT | `/backups/{filename}/label` | system |
| POST | `/backups/{filename}/restore` | system |
| GET | `/bank-sync/banks` | bank-sync |
| DELETE | `/bank-sync/config` | bank-sync |
| PUT | `/bank-sync/config` | bank-sync |
| PUT | `/bank-sync/links/{link_id}` | bank-sync |
| POST | `/bank-sync/links/{link_id}/fetch` | bank-sync |
| GET | `/bank-sync/logos/{logo_id}` | bank-sync |
| POST | `/bank-sync/sessions` | bank-sync |
| POST | `/bank-sync/sessions/complete` | bank-sync |
| DELETE | `/bank-sync/sessions/{connection_id}` | bank-sync |
| GET | `/bank-sync/status` | bank-sync |
| GET | `/categories` | categories |
| POST | `/categories` | categories |
| GET | `/categories/export` | categories |
| POST | `/categories/import/analyze` | categories |
| POST | `/categories/import/apply` | categories |
| POST | `/categories/seed` | categories |
| DELETE | `/categories/{category_id}` | categories |
| PUT | `/categories/{category_id}` | categories |
| PATCH | `/categories/{category_id}/archive` | categories |
| POST | `/categories/{category_id}/merge` | categories |
| GET | `/categories/{category_id}/rules` | categories |
| GET | `/categories/{category_id}/usage` | categories |
| GET | `/classifier/evaluate` | classifier |
| GET | `/dashboard/blocks` | dashboard |
| POST | `/dashboard/blocks` | dashboard |
| PUT | `/dashboard/blocks/order` | dashboard |
| DELETE | `/dashboard/blocks/{block_id}` | dashboard |
| PATCH | `/dashboard/blocks/{block_id}` | dashboard |
| GET | `/export/full` | system |
| GET | `/export/imports` | system |
| POST | `/export/restore` | system |
| GET | `/health` | - |
| GET | `/help/docs` | help |
| GET | `/help/docs/{doc_id}` | help |
| GET | `/help/search` | help |
| GET | `/imports` | imports |
| DELETE | `/imports/analysis/{token}` | imports |
| POST | `/imports/analysis/{token}/columns` | imports |
| POST | `/imports/analyze` | imports |
| POST | `/imports/commit` | imports |
| POST | `/imports/decrypt` | imports |
| POST | `/imports/money` | imports |
| GET | `/imports/money/available` | imports |
| GET | `/imports/money/last-result` | imports |
| DELETE | `/imports/{batch_id}` | imports |
| GET | `/imports/{batch_id}/undo-preview` | imports |
| GET | `/loans` | loans |
| POST | `/loans` | loans |
| GET | `/loans/installment` | loans |
| DELETE | `/loans/{loan_id}` | loans |
| GET | `/loans/{loan_id}` | loans |
| PUT | `/loans/{loan_id}` | loans |
| GET | `/loans/{loan_id}/payment-candidates` | loans |
| GET | `/loans/{loan_id}/payment-review` | loans |
| GET | `/loans/{loan_id}/payment-search` | loans |
| POST | `/loans/{loan_id}/payments` | loans |
| DELETE | `/loans/{loan_id}/payments/{transaction_id}` | loans |
| POST | `/loans/{loan_id}/recalibrate` | loans |
| PUT | `/loans/{loan_id}/schedule` | loans |
| GET | `/market/chart` | market |
| GET | `/market/eur-rate` | market |
| GET | `/market/isin` | market |
| GET | `/market/search` | market |
| GET | `/market/watchlist` | market |
| POST | `/market/watchlist` | market |
| PUT | `/market/watchlist/order` | market |
| DELETE | `/market/watchlist/{item_id}` | market |
| POST | `/mcp/claude-code/connect` | mcp |
| POST | `/mcp/claude-code/disconnect` | mcp |
| GET | `/mcp/extension.mcpb` | mcp |
| POST | `/mcp/extension/show` | mcp |
| GET | `/mcp/info` | mcp |
| GET | `/payees` | payees |
| POST | `/payees/rename` | payees |
| POST | `/payees/rename-preview` | payees |
| GET | `/persons` | persons |
| POST | `/persons` | persons |
| DELETE | `/persons/{person_id}` | persons |
| PUT | `/persons/{person_id}` | persons |
| GET | `/portfolio/accounts` | portfolio |
| GET | `/portfolio/accounts/{account_id}` | portfolio |
| GET | `/portfolio/accounts/{account_id}/operations` | portfolio |
| POST | `/portfolio/accounts/{account_id}/operations` | portfolio |
| PUT | `/portfolio/accounts/{account_id}/statement` | portfolio |
| GET | `/portfolio/gains` | portfolio |
| GET | `/portfolio/instruments` | portfolio |
| POST | `/portfolio/instruments` | portfolio |
| GET | `/portfolio/instruments/overview` | portfolio |
| DELETE | `/portfolio/instruments/{instrument_id}` | portfolio |
| PUT | `/portfolio/instruments/{instrument_id}` | portfolio |
| GET | `/portfolio/instruments/{instrument_id}/prices` | portfolio |
| DELETE | `/portfolio/instruments/{instrument_id}/prices/{on}` | portfolio |
| POST | `/portfolio/online-quotes` | portfolio |
| DELETE | `/portfolio/operations/{operation_id}` | portfolio |
| PUT | `/portfolio/operations/{operation_id}` | portfolio |
| PUT | `/portfolio/prices` | portfolio |
| PUT | `/portfolio/prices/dated` | portfolio |
| GET | `/portfolio/quotes` | portfolio |
| GET | `/portfolio/returns` | portfolio |
| GET | `/reports/net-worth` | reports |
| GET | `/reports/net-worth/export` | reports |
| GET | `/reports/net-worth/operations` | reports |
| POST | `/reports/pivot` | reports |
| POST | `/reports/pivot/cell` | reports |
| POST | `/reports/pivot/export` | reports |
| GET | `/reports/pivot/saved` | reports |
| POST | `/reports/pivot/saved` | reports |
| PUT | `/reports/pivot/saved/{saved_report_id}` | reports |
| GET | `/reports/review` | reports |
| POST | `/reports/run` | reports |
| POST | `/reports/sankey` | reports |
| GET | `/reports/saved` | reports |
| POST | `/reports/saved` | reports |
| DELETE | `/reports/saved/{saved_report_id}` | reports |
| PUT | `/reports/saved/{saved_report_id}` | reports |
| GET | `/retour-banque` | - |
| GET | `/rules` | rules |
| POST | `/rules` | rules |
| POST | `/rules/apply` | rules |
| GET | `/rules/conflicts` | rules |
| GET | `/rules/draft-from-transaction/{transaction_id}` | rules |
| POST | `/rules/preview` | rules |
| GET | `/rules/unrecognized-payees` | rules |
| DELETE | `/rules/{rule_id}` | rules |
| PUT | `/rules/{rule_id}` | rules |
| POST | `/rules/{rule_id}/activate` | rules |
| POST | `/rules/{rule_id}/apply` | rules |
| POST | `/rules/{rule_id}/disable` | rules |
| POST | `/security/activity` | security |
| POST | `/security/data-dir` | security |
| POST | `/security/data-dir/delete-old` | security |
| GET | `/security/data-dir/info` | security |
| POST | `/security/data-dir/move` | security |
| POST | `/security/data-dir/reset` | security |
| GET | `/security/folders` | folders |
| POST | `/security/folders` | folders |
| POST | `/security/folders/open` | folders |
| DELETE | `/security/folders/{folder_id}` | folders |
| PATCH | `/security/folders/{folder_id}` | folders |
| GET | `/security/folders/{folder_id}/contents` | folders |
| POST | `/security/folders/{folder_id}/delete-forever` | folders |
| POST | `/security/import-existing` | security |
| POST | `/security/lock` | security |
| POST | `/security/mcp-token` | security |
| DELETE | `/security/mcp-token/{client}` | security |
| POST | `/security/password` | security |
| POST | `/security/pick-folder` | security |
| GET | `/security/plaintext-backups` | security |
| POST | `/security/purge-plaintext-backups` | security |
| POST | `/security/recover` | security |
| POST | `/security/restore-export` | security |
| PUT | `/security/settings` | security |
| POST | `/security/setup` | security |
| GET | `/security/status` | security |
| POST | `/security/unlock` | security |
| GET | `/settings/{key}` | settings |
| PUT | `/settings/{key}` | settings |
| GET | `/subscriptions` | subscriptions |
| POST | `/subscriptions` | subscriptions |
| GET | `/subscriptions/alerts` | subscriptions |
| DELETE | `/subscriptions/{subscription_id}` | subscriptions |
| PATCH | `/subscriptions/{subscription_id}` | subscriptions |
| GET | `/subscriptions/{subscription_id}/links` | subscriptions |
| POST | `/subscriptions/{subscription_id}/links` | subscriptions |
| DELETE | `/subscriptions/{subscription_id}/names/{name_id}` | subscriptions |
| GET | `/suggestions` | suggestions |
| POST | `/suggestions/accept-all` | suggestions |
| POST | `/suggestions/{suggestion_id}/accept` | suggestions |
| POST | `/suggestions/{suggestion_id}/reject` | suggestions |
| GET | `/summary` | summary |
| POST | `/transactions` | transactions |
| GET | `/transactions/search` | transactions |
| DELETE | `/transactions/{transaction_id}` | transactions |
| PUT | `/transactions/{transaction_id}` | transactions |
| PUT | `/transactions/{transaction_id}/cleared` | transactions |
| PUT | `/transactions/{transaction_id}/flag` | transactions |
| GET | `/transactions/{transaction_id}/splits` | transactions |
| PUT | `/transactions/{transaction_id}/splits` | transactions |
| POST | `/transfers/assign` | transfers |
| POST | `/transfers/dismiss` | transfers |
| POST | `/transfers/link` | transfers |
| POST | `/transfers/relink-brackets` | transfers |
| GET | `/transfers/suggestions` | transfers |
| POST | `/transfers/unlink` | transfers |
| GET | `/updates/check` | updates |
| GET | `/updates/notice` | updates |
| POST | `/updates/notice/search` | updates |
<!-- /AUTO:api-routes -->

## Serveur MCP

Le serveur web expose un serveur MCP sur `http://127.0.0.1:8000/mcp` (transport HTTP). Il est désactivé par défaut. L'interrupteur est le réglage `mcp_enabled`, lu à chaque requête : l'activer ou le désactiver dans l'onglet Options prend effet sans redémarrage. Désactivé, `/mcp` répond 503 avec un message en français.

Depuis la version 2.0.0, `/mcp` n'utilise pas le cookie de session (un client MCP n'en tient pas) mais un **jeton d'accès**, exigé même quand le serveur n'écoute que sur `127.0.0.1`. Chaque client a son jeton (depuis 3.0.0, C-183) ; les assistants autres que Claude en partagent un troisième, `other_assistant` (I-242) : `claude_desktop` et `claude_code`. Un jeton est créé par `POST /security/mcp-token` (`{"client": ...}`, `claude_desktop` par défaut ; boutons de l'onglet Options), renvoyé une seule fois, et seul son SHA-256 est gardé dans `settings` (`security.mcp_tokens`, objet JSON par client) ; le régénérer invalide le précédent de ce client seulement. L'ancien réglage unique `security.mcp_token_hash` est lu comme jeton `claude_desktop`, puis supprimé à la première écriture. `POST /mcp/claude-code/connect` (depuis cet ordinateur seulement) crée le jeton `claude_code` et inscrit NovaCompte dans Claude Code par son CLI (`claude mcp add --scope user`, `backend/security/claude_cli.py`), sans jamais éditer `~/.claude.json` ; `POST /mcp/claude-code/disconnect` le retire et supprime le jeton. Le client l'envoie dans `Authorization: Bearer <jeton>`, comparé en temps constant à chaque empreinte enregistrée. Ordre des vérifications de la garde : verrouillé (423, "NovaCompte est verrouillé : déverrouillez l'application", avant même de lire `mcp_enabled`, qui est dans la base), aucun jeton créé (401, "Aucun jeton : créez-en un dans NovaCompte > Options > Assistants IA"), jeton absent ou faux (401, "Jeton MCP invalide"), puis l'interrupteur `mcp_enabled`. Un appel accepté compte comme activité (il repousse le verrouillage). La garde note aussi en mémoire (`backend/security/mcp_usage.py`, jamais dans la base, pour ne pas écrire à chaque appel) le dernier appel accepté et le dernier refus faute de jeton valable, avec l'heure et le `User-Agent` du client ; `GET /mcp/info` les renvoie dans `last_use` et `last_refusal` (`{at, client, detail}`), avec le dernier accès de chaque client dans `clients` ; régénérer le jeton d'un client efface le dernier refus et le dernier accès de ce client. L'onglet Options s'en sert pour signaler un client resté sur un ancien jeton. `GET /mcp/extension.mcpb` construit à la volée l'extension Claude Desktop (`backend/mcp/desktop_extension`) : un zip avec `manifest.json` (format MCP Bundles, `manifest_version` 0.3) et `server/bridge.js`, un pont Node sans dépendance qui relaie stdio vers `/mcp` avec le jeton. Le jeton n'est pas dans le fichier : c'est un champ `user_config` sensible que Claude Desktop demande à l'installation ; l'adresse par défaut est celle de la page. Le pont lit les réponses JSON ou SSE, garde l'identifiant de session, rejoue la poignée de main quand le serveur répond 404 (session perdue après un redémarrage) et transforme les refus (401, 423, 503, serveur arrêté) en erreurs JSON-RPC en français. L'installateur livre aussi un fichier prêt à installer, `Claude Desktop/newmoney.mcpb` à la racine de l'application, écrit au build par `python -m backend.mcp.desktop_extension` avec l'adresse `http://127.0.0.1:8000/mcp`. `POST /mcp/extension/show` (depuis cet ordinateur seulement, 403 sinon) ouvre l'explorateur Windows sur ce fichier ; si son adresse n'est pas celle de la page (autre port, code source), la route écrit un fichier à la bonne adresse dans `<dossier de données>/Claude Desktop/` et ouvre celui-là, sans jamais écrire dans le dossier d'installation.

**Les jetons suivent l'ordinateur, pas le dossier** (I-243, `backend/security/mcp_token.py`). Un seul Claude doit marcher sur tous les dossiers de comptes, sans devoir ouvrir toutes leurs bases pour y remplacer un jeton. Les empreintes SHA-256 sont donc aussi écrites dans le fichier de réglages de l'ordinateur (`mcp_tokens`, voir [Dossiers de comptes](#dossiers-de-comptes)), jamais les jetons. Chaque client (`claude_desktop`, `claude_code`) est sous l'un de deux régimes, selon le champ `source` de son entrée :

| Régime | Entrée de l'ordinateur | Empreintes acceptées par la garde (`accepted_hashes`) |
| --- | --- | --- |
| Héritage | `copied`, ou aucune entrée | Celle de l'ordinateur **et** celle de la base du dossier ouvert : rien de ce qui marchait avant la mise à jour ne casse. |
| Créé depuis Options | `created` | Celle de l'ordinateur seule, dans tous les dossiers ; les empreintes de ce client restées dans les bases sont ignorées. Un jeton supprimé s'écrit `{"hash": null, "source": "created"}` : plus aucun jeton de ce client n'est accepté nulle part. |

- **Passage à l'ordinateur** : au déverrouillage (`_attach_session`), `adopt_database_tokens` recopie l'empreinte de la base, `source: copied`, pour chaque client qui n'a aucune entrée sur l'ordinateur, **seulement si le dossier du processus (`database.DATA_ROOT`) est une entrée de la migration de la version 1** (`from_v1`) : la recopie sert la continuité de la mise à jour. Un dossier ajouté depuis (ouvert d'ailleurs, base importée, export restauré) peut contenir le jeton de quelqu'un d'autre, qui deviendrait sinon valable dans tous les dossiers de l'ordinateur : sa base ne nourrit jamais l'entrée de l'ordinateur, et son ancienne empreinte reste acceptée dans ce dossier seulement (régime d'héritage). Une entrée présente n'est jamais écrasée (le contrôle et l'écriture sont un seul chargement et une seule sauvegarde dans `app_settings.adopt_mcp_tokens`, qui laisse intact un fichier de réglages abîmé). Les erreurs sont journalisées et ignorées : le déverrouillage a réussi.
- **Création et suppression** (`create_token`, `delete_token`) : l'ordinateur d'abord (`write_mcp_token`, source `created`), puis la base du dossier ouvert pour n'y laisser aucune empreinte morte ; un fichier de réglages impossible à écrire lève `OSError` avant que la base change. L'ancien jeton du client cesse de marcher dans tous les dossiers ; l'autre client n'est pas touché.
- Les conditions de la garde restent : dossier déverrouillé, `mcp_enabled` vrai dans la base du dossier ouvert. Un dossier neuf démarre sans `mcp_enabled` : Claude y est refusé tant que l'utilisateur ne l'a pas activé. La carte Options affiche "jeton configuré" d'après ce que la garde accepte (`tokens_configured`), pour qu'un dossier neuf n'affiche pas "aucun jeton" alors que Claude y marche avec l'empreinte de l'ordinateur.
- **Mode serveur** : le fichier de réglages n'est ni lu ni écrit pour les jetons, tout reste dans la base du conteneur.
- **Note de sécurité** : le fichier de réglages de l'ordinateur n'est pas chiffré et contient désormais des empreintes de jetons. Qui peut écrire dans le profil Windows de l'utilisateur pourrait y ajouter une empreinte de son choix ; il lui faudrait encore un dossier déverrouillé et Claude activé dans ce dossier, et ce niveau d'accès permet déjà bien pire. Risque accepté.

**Claude sait quel dossier est ouvert** (`backend/mcp/folder_note.py`). Un seul Claude sert tous les dossiers et l'utilisateur peut en changer, donc le nom du dossier ouvert est donné à trois endroits : les instructions du serveur MCP (`server_instructions`, lues par Claude à la connexion, calculées une fois à la construction du serveur : un renommage n'y paraît qu'au redémarrage suivant), une dernière note texte `Dossier de comptes ouvert : "<nom>".` ajoutée par le middleware `FolderNoteMiddleware` à la fin de chaque réponse d'outil (`content` seul : le contenu structuré et l'indicateur d'erreur ne changent pas, un outil en échec reste en échec ; le nom est relu à chaque appel, donc un renommage y est immédiat), et les messages de refus (`with_folder`, utilisé par la garde pour "verrouillé", "aucun jeton", "jeton invalide" et par la passerelle pour "désactivé"). Le nom est celui du dossier listé qui correspond à `database.DATA_ROOT`, le dossier du processus, et non au réglage `data_dir`, qui annonce déjà le dossier suivant entre un changement et le redémarrage. Rien n'est ajouté en mode serveur ni quand le dossier n'est pas dans la liste.

En [mode serveur](#mode-serveur), le serveur MCP est créé avec la protection DNS du SDK élargie aux noms de `NEWMONEY_ALLOWED_HOSTS` (hôtes avec ou sans port, origines `https://<nom>`), en plus de `127.0.0.1`, `localhost` et `[::1]` ; tout autre hôte reste refusé. Le jeton par client reste la seule autorisation, sur HTTPS. `POST /mcp/extension/show` et `POST /mcp/claude-code/connect` et `disconnect` répondent 409 (ni explorateur, ni CLI Claude sur un serveur), `GET /mcp/info` annonce `claude_cli: false`, et l'outil `import_analyze` refuse tout chemin de fichier avec un message qui renvoie à l'onglet Import : le serveur ne lit pas les fichiers du PC de l'utilisateur. L'extension `.mcpb` téléchargée prend l'adresse de la page, donc `https://<nom>/mcp`.

Principe : Claude lit et propose. Il peut créer et modifier comptes, personnes et catégories, et importer après accord explicite dans la conversation. Il ne supprime pas de compte, et de lui-même il ne catégorise pas : ses propositions (`propose_categories`, `propose_rule`) attendent la validation de l'utilisateur. Depuis la 3.0.0 (11/12/2026), il corrige une règle existante avec l'accord de l'utilisateur, surtout pendant un rangement des catégories : `update_rule` (seuls les champs donnés changent, statut gardé, validation complète de l'éditeur, `rules_service.patch_rule`), `disable_rule` et `delete_rule` (sauvegarde avant). La raison, obligatoire, s'ajoute datée à la note de la règle (`append_note`). Activer une règle et l'appliquer aux opérations restent à l'utilisateur. Deux exceptions. Les états sauvegardés et les blocs du tableau de bord, qui ne contiennent que des réglages : Claude les crée, les modifie et les retire directement (`delete_saved_report` refuse un état qu'un bloc affiche). Et, depuis la version 2.1.0, la correction d'opérations à la demande explicite de l'utilisateur : `update_transaction` change la catégorie ou le mémo d'une opération (jamais la date, le montant ni le libellé) en passant par `transactions_service.set_category_and_memo`, qui se comporte comme une saisie de l'onglet Transactions  ; `get_transaction_splits` lit les parts d'une ventilation et `update_transaction_splits` (11/12/2026) les remplace par `transactions_service.correct_splits` : liste complète des parts (deux au moins), accord explicite demandé par la description, raison obligatoire, tout vérifié avant la sauvegarde (virement, part nulle, catégorie inconnue ou archivée, somme différente du montant), puis écriture par `set_splits` comme la fenêtre de ventilation ; le montant de l'opération ne change pas et retirer une ventilation reste à l'application. Le besoin : `update_transaction` refuse la catégorie d'une opération ventilée, et deux parts d'achats de panneaux solaires rangées en Électricité ne pouvaient pas passer en Travaux depuis Claude ; `update_transaction_amounts` corrige le montant de jusqu'à 100 opérations, avec les mêmes garde-fous qu'une suppression (accord explicite demandé par la description, raison obligatoire, sauvegarde de la base avant l'écriture) par `transactions_service.correct_amounts` : tout ou rien, chaque ligne est vérifiée avant la sauvegarde (id inconnu ou en double, montant nul ou inchangé, opération ventilée, les deux côtés d'un même virement), les refus sont listés ensemble, puis une seule sauvegarde et un seul commit pour le lot ; l'autre côté d'un virement relié prend le montant opposé. Le lot remplace l'outil unitaire `update_transaction_amount` (21/11/2026) : 36 corrections en un appel chacune avaient laissé 36 copies complètes de la base en une minute ; `delete_transactions` supprime jusqu'à 100 opérations, tout ou rien, après une sauvegarde de la base (`transactions_service.delete_transactions`). Le besoin est venu des doublons laissés par un import, qu'il fallait sinon supprimer un par un dans l'interface. `flag_transaction` pose ou retire le marqueur "!" d'une opération (pense-bête de l'utilisateur, sans effet sur les comptes). `create_backup` (21/11/2026) prend une sauvegarde nommée de la base (`backup.create_backup` avec un label, nom obligatoire avec au moins une lettre ou un chiffre) : Claude la fait avant une action critique ou une série de modifications, pour un point de retour unique que le nettoyage des sauvegardes automatiques ne supprime pas ; la restauration reste dans l'application, aucun outil MCP ne restaure. Depuis la 3.0.0 (29/11/2026), les titres de l'onglet Placements ont leurs outils, dans `backend/mcp/portfolio_tools.py` (module à part, appelé par `register_tools` avec `_run`) : lecture des comptes de titres, du portefeuille d'un compte (`portfolio_service.account_portfolio`, sans les périodes de rendement), des titres, du journal et des cours ; en écriture, création d'un titre, ajout et remplacement d'un mouvement (`add_operation`, `update_operation` : le journal entier est rejoué, tout ou rien), relevé complet (`save_statement`), cours datés (`set_dated_prices`, source `manual`) et `delete_portfolio_operations` (jusqu'à 100 mouvements, raison obligatoire, sauvegarde avant, tout ou rien par `portfolio_service.delete_operations`). Les nombres arrivent en nombre ou en texte et passent en `Decimal` par leur texte. `create_transaction` saisit une opération ordinaire (`transactions_service.create_transaction`, refusée sur un compte clos). Le besoin : un PEA saisi en relevés par-dessus ses espèces, à reprendre en achats, que Claude ne pouvait ni voir ni corriger. Chaque outil est rangé en `lecture` ou `écriture` dans `TOOL_KINDS` (`backend/mcp/tools.py`). La liste des outils figure dans le guide utilisateur (section « Ce que Claude peut faire », bloc généré `mcp-tools-guide`) ; l'onglet Options n'en affiche plus que le lien.

Outils générés depuis le serveur MCP :

<!-- AUTO:mcp-tools -->
| Outil | Type | Rôle |
| --- | --- | --- |
| `add_dashboard_block` | écriture | Ajoute un bloc au tableau de bord : un état sauvegardé (saved_report_id, à créer d'abord avec save_report) ou un bloc intégré absent (builtin_key). display : table, bars, line et area (exigent des colonnes temporelles month, quarter ou year), donut, kpi (chiffre clé) ou sankey (exige rows = category_tree). width : third, half ou full (un tiers, la moitié ou toute la largeur). section : la partie de l'état dessinée par un graphique, expense (défaut) ou income, balance pour kpi seulement, et both pour bars et line seulement (bars : revenus au-dessus de zéro, dépenses en dessous, solde en courbe ; line : courbes des revenus, des dépenses et du solde, rempli en vert au-dessus de zéro et en rouge en dessous). |
| `add_portfolio_operation` | écriture | Ajoute un mouvement au journal des titres d'un compte suivi dans Placements (account_id, instrument_id, date AAAA-MM-JJ). kind : buy (achat : le nombre de parts augmente, les espèces du compte baissent de quantity x unit_price + fees), sell (vente : les parts baissent, les espèces montent de quantity x unit_price - fees) ou statement (relevé : fixe le nombre de parts détenu à cette date sans toucher aux espèces, avec cost = coût total facultatif, pour des frais pris en parts, des parts gratuites, un abondement ou une position de départ). |
| `archive_category` | écriture | Archive une catégorie (is_archived=True, par défaut) ou la désarchive (is_archived=False). |
| `assign_transfer` | écriture | Fait d'une opération un virement vers un autre compte (transaction_id, target_account_id). |
| `available_savings` | lecture | Soldes des comptes ouverts regroupés par disponibilité : immediate (épargne disponible tout de suite, avec son total), locked (bloquée), invested (investie), daily (comptes courants, à part), et la liste des comptes dont la disponibilité n'est pas renseignée (unspecified_accounts), à signaler à l'utilisateur. |
| `category_usage` | lecture | Compte ce qui utilise une catégorie (category_id) : transactions, parts de ventilation (splits), règles, mémoires de libellés (memories), propositions en attente (suggestions), sous-catégories (children) et opérations écrites par le module Crédits (loan_operations, qui interdisent fusion et suppression). |
| `check_data` | lecture | Contrôle la qualité des données : transactions non catégorisées par compte (hors comptes marqués exclude_from_uncategorized et comptes clos), propositions de catégorie en attente, virements probables non confirmés, comptes sans disponibilité (hors comptes suivis à part), transactions ventilées dont la somme des parts diffère du montant, parts de ventilation sans catégorie (split_parts_without_category), références vers une ligne disparue (orphan_references), comptes Carte au solde positif après leur règlement (positive_cards : achat manquant ou règlement en trop), et date du dernier import par compte. |
| `create_account` | écriture | Crée un compte. name, type et opening_date (AAAA-MM-JJ) sont obligatoires. type : courant, carte, especes (daily), epargne = livret (immediate), epargne_bloquee = PEL, CEL, CAT (locked), assurance_vie (invested), pea (invested), per (locked), pee = épargne salariale (locked), titres = compte titres (invested) ; un compte crédit se crée avec son prêt (create_loan). |
| `create_backup` | écriture | Crée tout de suite une sauvegarde complète de la base, avec un nom (name, obligatoire, 60 caractères au plus) qui dit à quoi elle sert, par exemple "avant suppression doublons Boursorama". |
| `create_category` | écriture | Crée une catégorie. name et kind (depense, revenu ou transfert) sont obligatoires ; parent_id en fait une sous-catégorie (2 niveaux maximum, même kind que le parent, nom unique parmi ses voisines) ; report_group et color (au format #rrggbb, ex. #3366ff) sont facultatifs. |
| `create_loan` | écriture | Crée un crédit à partir d'un contrat ou d'une capture que Claude a lu : name, kind (immobilier, consommation, vehicule, autre), principal (capital emprunté), nominal_rate, first_due_date, term_months (durée en mois). nominal_rate est le taux nominal annuel du contrat en % (4,6 pour 4,6 %), pas le TAEG (apr, facultatif, est le TAEG à titre d'information). installment est la mensualité hors assurance ; absente, elle est calculée avec le capital, le taux et la durée. insurance_monthly est l'assurance mensuelle, en plus de la mensualité. share est la quotité (1 = tout le crédit est à l'utilisateur, 0,5 = la moitié). first_due_date est la date de la première échéance. |
| `create_person` | écriture | Crée une personne (propriétaire possible de comptes) : name obligatoire, color facultative (ex. #3366ff). |
| `create_security` | écriture | Ajoute un titre à la liste des titres (avant un premier achat) : name, kind (action, etf, fonds, obligation, fonds_euros, autre ; autre par défaut), isin facultatif (refusé s'il est déjà celui d'un autre titre), symbol facultatif (symbole Yahoo de la place de cotation, par exemple CW8.PA), quoted_in_percent pour une obligation cotée en % du nominal. |
| `create_transaction` | écriture | Crée une opération saisie à la main sur un compte ouvert (account_id, date AAAA-MM-JJ, amount signé : négatif pour une dépense, payee = libellé), avec category_id et memo facultatifs, et instrument_id pour rattacher un dividende ou des frais à un titre. |
| `delete_category` | écriture | Supprime définitivement une catégorie (category_id) que plus rien n'utilise : aucune transaction, part de ventilation, règle ni sous-catégorie, par exemple un parent vidé par des fusions. |
| `delete_portfolio_operations` | écriture | Supprime définitivement des mouvements du journal des titres (operation_ids, 100 au plus). |
| `delete_rule` | écriture | Supprime définitivement une règle (rule_id). |
| `delete_saved_report` | écriture | Supprime un état sauvegardé. |
| `delete_transactions` | écriture | Supprime définitivement des opérations (transaction_ids, 100 au plus par appel), par exemple des doublons créés par un import. |
| `disable_rule` | écriture | Désactive une règle (rule_id) : elle ne catégorise plus les imports, et les opérations qu'elle a déjà catégorisées gardent leur catégorie. reason (obligatoire) est le commentaire ajouté, daté, à la note de la règle, pour que l'utilisateur sache plus tard pourquoi. |
| `flag_transaction` | écriture | Pose ou retire le marqueur "!" d'une opération (transaction_id) : un pense-bête pour la garder de côté quand l'utilisateur a un doute (achat inconnu, erreur possible, quelqu'un à qui demander). flagged=True (par défaut) la marque, avec une note courte facultative (note, 200 caractères au plus) ; flagged=False retire le marqueur et sa note. |
| `get_dashboard` | lecture | Lit le tableau de bord (onglet Summary) : ses blocs dans l'ordre de lecture. |
| `get_loan` | lecture | Un crédit (loan_id, voir list_loans) : ses conditions (loan), son état (status, comme list_loans) et son tableau d'amortissement (installments : number, due_date, payment hors assurance, principal, interest, insurance, remaining). |
| `get_portfolio` | lecture | Titres détenus dans un compte (account_id), aujourd'hui ou à une date passée (as_of, AAAA-MM-JJ) : pour chaque ligne le titre (id, nom, ISIN, nature, symbole), quantity, price et price_date (dernier cours connu), value, cost (montant investi, null si inconnu), gain, income (dividendes), plus_value, rt_total, rt_annual ; puis cash (espèces du compte), total, les totaux et groups (sous-totaux par nature de titre, titres vendus exclus). |
| `get_review` | lecture | Bilan d'une période (vue Bilan de l'onglet États) : à utiliser pour « fais le bilan de mon année » ou « pourquoi mon patrimoine a-t-il changé ». date_from et date_to : JJ inclus, au format AAAA-MM-JJ (une fin future est ramenée à aujourd'hui). tracked : without (défaut, le patrimoine de l'utilisateur), with (avec les comptes suivis à part) ou only ; person_ids : les comptes de ces personnes. |
| `get_transaction_splits` | lecture | Lit la ventilation d'une opération (transaction_id) : ses parts, chacune avec sa catégorie (category_id, category_path), son montant signé et son mémo. search_transactions signale une opération ventilée par is_split. |
| `import_analyze` | lecture | Analyse un fichier de relevé (.qif, .ofx ou .csv, 10 Mo maximum) situé sur ce PC (file_path : chemin absolu) pour le compte account_id, sans rien importer. |
| `import_commit` | écriture | Importe définitivement un fichier analysé par import_analyze (token renvoyé par l'analyse). |
| `link_loan_payments` | écriture | Rattache à un crédit (loan_id) des prélèvements bancaires, après accord de l'utilisateur sur la liste exacte. |
| `link_subscription_transactions` | écriture | Rattache des opérations à un paiement suivi, ou les en détache (attached false), à la demande de l'utilisateur. |
| `list_accounts` | lecture | Liste tous les comptes : id, nom, type, établissement, devise, propriétaire (owner_name, null si aucun), disponibilité (daily, immediate, locked, invested, debt ou null si non renseignée), compte fermé ou non (is_closed), compte suivi à part ou non (tracked_separately : compte commun ou d'un enfant, hors patrimoine de l'utilisateur) et solde courant (balance, arrondi à 2 décimales). |
| `list_categories` | lecture | Renvoie l'arbre des catégories : chaque catégorie a id, name, kind (depense, revenu ou transfert), report_group, color (#rrggbb ou null), is_archived et children (ses sous-catégories). |
| `list_loans` | lecture | Liste les crédits suivis dans l'onglet Crédits avec leur état : loan_id, account_id (le compte Crédit), name, kind, remaining (capital restant dû), remaining_share (part de l'utilisateur), principal, paid_ratio, interest_paid, interest_remaining, insurance_paid, total_cost, end_date, next_installment (number, due_date, amount mensualité + assurance), installment_gap et checks (écarts entre le tableau et les prélèvements rattachés : missing, amount, date). |
| `list_pending_suggestions` | lecture | Liste les propositions de catégorie en attente, avec la transaction concernée, la catégorie proposée et la raison. |
| `list_persons` | lecture | Liste les personnes (propriétaires de comptes) : id, nom, couleur. |
| `list_portfolio_accounts` | lecture | Liste les comptes dont les titres sont suivis dans l'onglet Placements : account_id, account_name, is_closed, cash (espèces), total (espèces + valeur des titres), instrument_count, plus_value, rt_total et rt_annual (fractions, 0,15 = 15 %) et last_date (dernier relevé ou cours). |
| `list_portfolio_gains` | lecture | Ce qui a fait monter ou baisser la valeur des titres, du plus récent au plus ancien : c'est la vue Variations de l'onglet Placements, et le détail des lignes « Plus-values des titres » et « Moins-values des titres » des états. |
| `list_portfolio_operations` | lecture | Journal des titres d'un compte (account_id), du plus récent au plus ancien : id, date, kind (buy, sell, statement), instrument_id et instrument_name, quantity, unit_price, fees, cost, note. |
| `list_rules` | lecture | Liste les règles de catégorisation automatique (actives, désactivées ou proposées) : id, name, conditions_text (conditions en clair, par exemple "Libelle contient TESLA et Memo contient ABONNEMENT"), category_path (chemin de la catégorie), status (active, disabled ou proposed), source (user ou claude), match_count (nombre d'opérations existantes que la règle reconnaît, seule), note, direction, amount_min, amount_max, scope_account_id et priority ; problem, présent seulement pour une règle jamais appliquée (motif regex trop coûteux). |
| `list_saved_reports` | lecture | Liste les états sauvegardés (favoris de l'onglet États) : id, name, config (paramètres du tableau croisé), on_dashboard (true si un bloc du tableau de bord l'affiche). |
| `list_securities` | lecture | Liste tous les titres enregistrés : id, name, isin, kind (action, etf, fonds, obligation, fonds_euros, autre), symbol (place de cotation Yahoo), quoted_in_percent, accounts (comptes qui l'utilisent), operation_count, income_count, price_count et deletable. |
| `list_security_prices` | lecture | Cours enregistrés d'un titre (instrument_id), du plus récent au plus ancien : date, price, source (manual = saisi, yahoo = lu en ligne, money = repris de Money). |
| `list_subscriptions` | lecture | Paiements réguliers de l'onglet Abonnements (abonnements, factures, assurances), calculés depuis les opérations. items : ceux que l'utilisateur suit ; proposals : ceux que NovaCompte a trouvés et qui attendent son choix (id null) ; ended : résiliés ; dismissed : écartés. |
| `list_unrecognized_payees` | lecture | Liste les libellés (normalisés) des opérations non catégorisées, regroupés : normalized_payee, count, total, last_date et sample_transaction_id, du plus fréquent au moins fréquent. limit (50 par défaut) borne le nombre de groupes. |
| `list_watchlist` | lecture | Liste de surveillance de l'onglet Bourse (lecture seule) : les valeurs suivies dans l'ordre de l'utilisateur, chacune avec symbol, name, exchange, currency et son cours du jour lu sur Yahoo (quote : price, change_pct en %, fetched_at en secondes epoch), ou error et error_kind (unknown = symbole inconnu ou radié, unavailable = pas de connexion). |
| `merge_category` | écriture | Fusionne une catégorie (source_id) dans une autre (target_id) : les transactions, parts de ventilation, règles, mémoires de libellés (compteurs additionnés) et propositions passent sur la cible, sans marquer les opérations « catégorie manuelle », puis la source est supprimée. |
| `month_status` | lecture | Bilan d'un mois (month au format AAAA-MM, mois en cours par défaut), virements liés exclus : revenus, dépenses, mis de côté (revenus moins dépenses), taux d'épargne, virements du mois vers les comptes d'épargne, top des catégories de dépense et comparaison avec le mois précédent. |
| `preview_rule` | lecture | Simule une règle sans rien enregistrer. |
| `propose_categories` | écriture | Propose une catégorie pour des transactions (suggestions : liste de {transaction_id, category_id, reason}, 500 lignes maximum par appel ; reason, facultative, explique le choix). |
| `propose_loan_payments` | lecture | Bilan des prélèvements d'un crédit (loan_id), avant et depuis le début de son suivi, sur tous les comptes (le compte de prélèvement a pu changer). |
| `propose_rule` | écriture | Propose une règle de catégorisation. |
| `read_help` | lecture | Lit un document de l'aide de NovaCompte en Markdown : doc_id parmi demarrage, guide-utilisateur, architecture, developpeur. |
| `recalibrate_loan` | écriture | Aligne un crédit (loan_id) sur le capital restant dû donné par la banque à une date (date AAAA-MM-JJ, ni dans le futur ni avant l'ouverture du compte Crédit ; remaining = capital restant dû ce jour-là). |
| `remove_dashboard_block` | écriture | Retire un bloc du tableau de bord (block_id). |
| `rule_conflicts` | lecture | Liste les opérations reconnues par plusieurs règles actives de catégories différentes : transaction_id, date, libellé, montant, les règles en conflit (id et category_path) et winner_rule_id, la règle qui l'emporte. |
| `run_pivot` | lecture | Lance un état du tableau croisé, soit sauvegardé (saved_report_id), soit décrit par params. params (paramètres d'un état du tableau croisé, tous facultatifs) : period (current_month, previous_month, current_quarter, previous_quarter, year = année en cours, previous_year, last_12_months, all, custom avec date_from et date_to au format AAAA-MM-JJ) ; rows = les lignes (category_tree = catégories et sous-catégories, category, subcategory, report_group, account, person, account_type = type du compte, availability = disponibilité du compte, payee) ; columns (none, month, quarter, year, account, person, account_type, availability) ; compare (none, previous_period, previous_year) ; direction (all, expense, income) ; filtres account_ids, person_ids, category_ids, exclude_category_ids (listes d'ids, une catégorie parente couvre ses sous-catégories), account_types (liste de types de compte tels que list_accounts les donne : courant, epargne, carte, especes, titres...) et availabilities (liste parmi daily, immediate, locked, invested, debt, et none pour les comptes sans disponibilité) : ces filtres de comptes se croisent entre eux ; text (tiers ou mémo), amount_min, amount_max ; exclude_transfers (true par défaut : écarte les virements entre comptes et les montants rangés dans une catégorie de type transfert) ; include_closed_accounts (true par défaut) ; small_threshold_pct (1 par défaut : les lignes pesant moins que ce pourcentage du total de leur section sont regroupées dans la ligne Petite somme, la plus petite d'abord, tant que cette ligne reste elle-même sous ce pourcentage ; 0 pour ne rien regrouper) ; include_securities_gains (false par défaut : ajoute les lignes Plus-values des titres et Moins-values des titres, calculées depuis les cours des titres, sans tenir compte des filtres de catégorie ; ce ne sont pas des opérations) ; include_loan_principal (false par défaut : ajoute aux dépenses la ligne Capital remboursé sous la catégorie des crédits, pour les mensualités payées depuis un compte de l'état ; intérêts et assurance suivent alors le compte qui paie et ne sont comptés qu'une fois ; sans effet si exclude_transfers vaut false). |
| `run_report` | lecture | Lance l'état (rapport) de l'application pour les questions que les autres outils ne couvrent pas. period : current_month, previous_month, year ou custom (custom exige date_from et date_to au format AAAA-MM-JJ). group_by : category, subcategory, report_group, month, account ou person. scope : all, account ou person (account et person exigent scope_id). exclude_transfers vaut true par défaut : il écarte les virements entre comptes et les montants rangés dans une catégorie de type transfert. |
| `run_sankey` | lecture | Calcule le diagramme de Sankey (flux d'argent) d'un état sauvegardé (saved_report_id) ou de params (mêmes paramètres que run_pivot ; rows, columns et compare sont ignorés, les virements sont toujours exclus des catégories). direction : expense (Dépenses vers catégories vers sous-catégories), income (sous-catégories vers catégories vers Revenus) ou flow (catégories de revenus vers Total vers catégories de dépenses, Epargne et reste ; exige direction = all dans l'état). depth : 1 (catégories) ou 2 (avec sous-catégories). |
| `save_portfolio_statement` | écriture | Enregistre un relevé de compte en une fois (account_id, date AAAA-MM-JJ, lines = liste de {instrument_id, quantity, price, cost}) : pour chaque titre, le nombre de parts détenu ce jour-là, son cours et le coût total, chacun facultatif (absent = inchangé). |
| `save_report` | écriture | Enregistre un état du tableau croisé : le crée (name et params), ou remplace le nom et les paramètres de l'état saved_report_id s'il est donné. params (paramètres d'un état du tableau croisé, tous facultatifs) : period (current_month, previous_month, current_quarter, previous_quarter, year = année en cours, previous_year, last_12_months, all, custom avec date_from et date_to au format AAAA-MM-JJ) ; rows = les lignes (category_tree = catégories et sous-catégories, category, subcategory, report_group, account, person, account_type = type du compte, availability = disponibilité du compte, payee) ; columns (none, month, quarter, year, account, person, account_type, availability) ; compare (none, previous_period, previous_year) ; direction (all, expense, income) ; filtres account_ids, person_ids, category_ids, exclude_category_ids (listes d'ids, une catégorie parente couvre ses sous-catégories), account_types (liste de types de compte tels que list_accounts les donne : courant, epargne, carte, especes, titres...) et availabilities (liste parmi daily, immediate, locked, invested, debt, et none pour les comptes sans disponibilité) : ces filtres de comptes se croisent entre eux ; text (tiers ou mémo), amount_min, amount_max ; exclude_transfers (true par défaut : écarte les virements entre comptes et les montants rangés dans une catégorie de type transfert) ; include_closed_accounts (true par défaut) ; small_threshold_pct (1 par défaut : les lignes pesant moins que ce pourcentage du total de leur section sont regroupées dans la ligne Petite somme, la plus petite d'abord, tant que cette ligne reste elle-même sous ce pourcentage ; 0 pour ne rien regrouper) ; include_securities_gains (false par défaut : ajoute les lignes Plus-values des titres et Moins-values des titres, calculées depuis les cours des titres, sans tenir compte des filtres de catégorie ; ce ne sont pas des opérations) ; include_loan_principal (false par défaut : ajoute aux dépenses la ligne Capital remboursé sous la catégorie des crédits, pour les mensualités payées depuis un compte de l'état ; intérêts et assurance suivent alors le compte qui paie et ne sont comptés qu'une fois ; sans effet si exclude_transfers vaut false). |
| `search_help` | lecture | Cherche dans la documentation de NovaCompte (démarrage, guide utilisateur, architecture, documentation développeur). |
| `search_loan_payment` | lecture | Cherche à la main le prélèvement d'une échéance (loan_id, installment_number) que propose_loan_payments n'a pas trouvé : les débits de tout montant, sur tous les comptes non Crédit, à days jours (45 par défaut) de l'échéance, du plus proche au plus loin (transaction_id, account_id, date, amount, payee, category_path, reasons). |
| `search_transactions` | lecture | Cherche des transactions sur tous les comptes. |
| `set_loan_schedule` | écriture | Remplace le tableau d'amortissement d'un crédit (loan_id) par celui de la banque, lu sur un PDF ou une capture : rows = liste de lignes. |
| `set_security_prices` | écriture | Enregistre le cours de plusieurs titres à une date (date AAAA-MM-JJ, jamais dans le futur ; prices = liste de {instrument_id, price}), comme "Actualiser tous les cours". |
| `track_subscription` | écriture | Suit (status active) ou écarte (status dismissed) un paiement régulier, à la demande de l'utilisateur. |
| `unlink_loan_payment` | écriture | Détache un prélèvement d'un crédit (loan_id) : transaction_id est le débit bancaire ou sa contrepartie sur le compte Crédit, ou une échéance déclarée payée ailleurs ou sans relevé (supprimée). |
| `update_account` | écriture | Modifie un compte (account_id). |
| `update_category` | écriture | Modifie ou déplace une catégorie (category_id). |
| `update_dashboard_block` | écriture | Modifie un bloc du tableau de bord (block_id, voir get_dashboard) : seuls les paramètres donnés changent. display : table, bars, line et area (exigent des colonnes temporelles month, quarter ou year), donut, kpi (chiffre clé) ou sankey (exige rows = category_tree). width : third, half ou full (un tiers, la moitié ou toute la largeur). section : la partie de l'état dessinée par un graphique, expense (défaut) ou income, balance pour kpi seulement, et both pour bars et line seulement (bars : revenus au-dessus de zéro, dépenses en dessous, solde en courbe ; line : courbes des revenus, des dépenses et du solde, rempli en vert au-dessus de zéro et en rouge en dessous). |
| `update_loan` | écriture | Modifie un crédit (loan_id) : seuls les champs donnés changent (mêmes champs que create_loan, tous facultatifs). nominal_rate est le taux nominal annuel du contrat en % (4,6 pour 4,6 %), pas le TAEG (apr, facultatif, est le TAEG à titre d'information). installment est la mensualité hors assurance ; absente, elle est calculée avec le capital, le taux et la durée. insurance_monthly est l'assurance mensuelle, en plus de la mensualité. share est la quotité (1 = tout le crédit est à l'utilisateur, 0,5 = la moitié). first_due_date est la date de la première échéance. |
| `update_person` | écriture | Modifie une personne (person_id). |
| `update_portfolio_operation` | écriture | Remplace un mouvement du journal des titres (operation_id, voir list_portfolio_operations) : tous ses champs sont réécrits, le mouvement reste dans son compte. kind : buy (achat : le nombre de parts augmente, les espèces du compte baissent de quantity x unit_price + fees), sell (vente : les parts baissent, les espèces montent de quantity x unit_price - fees) ou statement (relevé : fixe le nombre de parts détenu à cette date sans toucher aux espèces, avec cost = coût total facultatif, pour des frais pris en parts, des parts gratuites, un abondement ou une position de départ). |
| `update_rule` | écriture | Modifie une règle existante (rule_id), par exemple pour la faire viser une autre catégorie pendant un rangement des catégories. |
| `update_security` | écriture | Modifie un titre existant (instrument_id, voir list_securities) : seuls les champs donnés changent (name, kind, isin, symbol, quoted_in_percent). |
| `update_subscription` | écriture | Modifie un paiement suivi (subscription_id, voir list_subscriptions), à la demande de l'utilisateur ; un paramètre omis ne change pas : name, kind (un de kinds, ou un nouveau nom de type), rhythm, note (texte vide = effacer), status (active, ended = résilié, dismissed = écarté), ended_on (date de résiliation, AAAA-MM-JJ, aujourd'hui par défaut ; un paiement pris après cette date donne une alerte), seen (true = alertes vues, elles disparaissent). |
| `update_transaction` | écriture | Corrige directement la catégorie et/ou le mémo d'une opération (transaction_id), à n'utiliser que sur demande explicite de l'utilisateur : pour une simple suggestion, préférer propose_categories. category_id : nouvelle catégorie (non archivée) ; clear_category=True retire la catégorie (jamais avec category_id). memo : nouveau mémo, une chaîne vide l'efface ; absent, le mémo ne change pas. |
| `update_transaction_amounts` | écriture | Corrige le montant d'une ou plusieurs opérations (corrections : liste de {transaction_id, amount}, 100 au plus par appel), par exemple des centimes perdus ou un montant mal saisi. |
| `update_transaction_splits` | écriture | Remplace la ventilation d'une opération (transaction_id) : splits est la liste COMPLÈTE des nouvelles parts ({category_id, amount, memo facultatif}), deux au moins. |
<!-- /AUTO:mcp-tools -->

## Aide intégrée

L'onglet Aide affiche les documents déclarés dans `backend/services/help_docs.py` (`DOCS`). Le serveur fournit le Markdown brut et la liste des titres avec leurs ancres ; le navigateur rend le Markdown (marked), le nettoie (DOMPurify), dessine les diagrammes (Mermaid) et applique les ancres du serveur aux titres, dans l'ordre. La recherche est faite côté serveur, pour que l'onglet Aide et les outils MCP `search_help` et `read_help` donnent les mêmes résultats.

Le paramètre `lang` (`fr` par défaut, `en`) des trois routes `/help` choisit les documents : en anglais, le démarrage et le guide viennent de `docs/en/` et prennent les ancres des titres français, les deux documents techniques restent en français et passent en dernier dans la recherche. Les outils MCP lisent toujours le français.

## Tenir ce document à jour

Les blocs entre marqueurs `<!-- AUTO:... -->` sont générés : ne les modifiez pas à la main. Après un changement de modèle, de route ou d'outil MCP :

```bash
python scripts/gen_docs.py
```

`tests/test_docs_sync.py` échoue tant que ces blocs ne correspondent pas au code.
