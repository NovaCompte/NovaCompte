# Documentation développeur

Ce document s'adresse à un développeur qui reprend NovaCompte. Il explique pourquoi le code est construit ainsi, comment fonctionnent ses algorithmes, et comment le faire évoluer sans rien casser. Pour la vue d'ensemble (couches, modèle de données, liste des routes et des outils MCP), lire d'abord l'[architecture](architecture.md).

Chaque module, classe et fonction a une docstring (Python) ou un commentaire JSDoc (JS). Ce document ne les répète pas : il donne le fil conducteur et renvoie au code.

## Pourquoi ces choix

Le projet remplace Microsoft Money pour une famille, avec plus de dix ans d'historique.

| Choix | Raison |
| --- | --- |
| SQLite chiffré (SQLCipher), un seul fichier | Sauvegarde par simple copie, aucun serveur de base à installer, et un fichier copié (sur un NAS par exemple) reste illisible sans le mot de passe. |
| FastAPI + HTML/JS sans build | Lancement par double-clic, pas de chaîne Node.js, code lisible directement. |
| API REST entre interface et serveur | L'interface est remplaçable sans toucher au métier. |
| Services partagés REST et MCP | Une règle métier n'existe qu'une fois ; Claude et l'interface ne peuvent pas diverger. |
| Un mot de passe, pas de comptes utilisateur | Mono-utilisateur : un seul mot de passe protège la clé de la base, demandé à chaque démarrage, sans identifiant ni droits. Serveur sur `127.0.0.1` par défaut (écoute réseau possible sur demande : `start.bat 0.0.0.0` ou `start.ps1 -ListenHost 0.0.0.0`, en HTTP). Les personnes sont des étiquettes de propriété. |
| Données hors du dossier du programme | Une mise à jour ou une réinstallation remplace le programme sans jamais toucher la base ni le fichier de clés. Le dossier est choisi au premier lancement et noté dans `%APPDATA%\New Money\settings.json`, avec la liste nommée des dossiers de comptes de l'ordinateur (un seul est ouvert à la fois). |
| Python embarqué, lanceur sans console, fenêtre Edge `--app` | L'ami qui reçoit NovaCompte n'installe rien : un installateur, un raccourci, une fenêtre. Fermer la fenêtre arrête le serveur. |
| Bibliothèques JS copiées localement | L'application fonctionne hors ligne. |
| Montants en `float` arrondis à l'affichage | Simplicité ; les comparaisons de montants utilisent une tolérance (voir plus bas). |

## Organisation du code

- **`backend/routers/`** : une route lit les paramètres, ouvre une session (`Depends(get_db_session)`), appelle un service et renvoie le résultat. Pas de logique métier dans les routes, sauf quelques routes historiques simples (`transfers.py`, `settings.py`, `system.py`).
- **`backend/services/`** : toute la logique. Les fonctions prennent une `Session` en premier argument et lèvent des `ServiceError`.
- **`backend/mcp/tools.py`** : chaque outil est une fonction courte qui ouvre une session avec `_run()` et appelle un service. `_run()` transforme une `ServiceError` en `ToolError` avec le `message_fr`.
- **`launcher/`** : le lanceur Windows (voir [Distribution Windows](#distribution-windows)) : `newmoney_launcher.py` (point d'entrée, lancé par `pythonw.exe`), `instance.py` (verrou d'instance unique, choix du port), `edge.py` (fenêtre `--app`), `tray.py` (icône près de l'horloge), `assets/newmoney.ico`.
- **`packaging/`** : `build.ps1`, `newmoney.iss` (Inno Setup), `check_clean.py` (contrôle d'un dossier "vierge"), `make_icon.py`, `NovaCompte.bat` (zip), `licenses/`.
- **`frontend/js/`** : un fichier par onglet, qui s'initialise sur `DOMContentLoaded` (écouteurs seulement) et charge ses données quand sa page s'affiche, via `window.onTabShown(tabId, ({first}) => ...)` de `tabs.js` : au démarrage, seule la page visible interroge le serveur. Un échec de chargement s'affiche avec `window.ui.loadError` (message et bouton Réessayer). Tous les appels réseau passent par `window.api` (`api.js`), tous les comportements d'interface communs par `window.ui` (`ui.js`, voir [Interface et design system](#interface-et-design-system)). Les onglets communiquent par quelques fonctions globales (`window.selectTransactionsAccount`, `window.transactionsUi`, `window.renderPivot`, `window.openHelp`, `window.activateTab`, `window.openRuleEditor`).

### Erreurs

| Classe | Code HTTP | Usage |
| --- | --- | --- |
| `ServiceError` | 400 | Base. |
| `NotFoundError` | 404 | Objet inexistant. |
| `ConflictError` | 409 | Action impossible dans l'état actuel (catégorie avec sous-catégories...). |
| `ValidationError` | 422 | Entrée invalide pour une règle métier (pas pour un type : Pydantic s'en charge). |

Chaque erreur porte `message` (anglais, renvoyé par REST) et `message_fr` (montré à Claude). Côté navigateur, `request()` lève une `Error` avec le `detail` du serveur, affiché par `window.showToast(message, true)`.

## Import

Point d'entrée unique : `services/import_dispatch.py`.

### Choix de l'importeur

1. Le fichier est un OFX (`ofx_parser.is_ofx` : `OFXHEADER`, ou XML OFX 2, avec ou sans BOM) : traité par `bank_import`.
2. Sinon c'est du QIF. S'il commence par un enregistrement "Solde initial" : export Microsoft Money, traité par `qif_money_import`.
3. Sinon : QIF de banque, traité par `bank_import`.

Le CSV est testé après l'OFX et avant le QIF (`csv_statement.is_csv` : un tableau dont une ligne au moins porte une date et un nombre, sans marque de QIF). Il est traité par `bank_import`, avec les mêmes lignes d'aperçu qu'un QIF.

L'analyse met le fichier et un fichier `<jeton>.json` dans `data/import_cache/`, et renvoie un jeton de 32 caractères hexadécimaux. La validation retrouve l'importeur grâce à la clé `kind`, que seul `bank_import` écrit dans le `.json`. Les deux importeurs partagent le même dossier et la même extension `.qif` : chercher le fichier ne suffirait pas à savoir lequel appeler. Le jeton est vérifié (format) avant de construire un chemin avec, puis la base est sauvegardée avant toute écriture. Une analyse qui ne sera pas validée est oubliée par `DELETE /imports/analysis/{jeton}` (`import_dispatch.discard_analysis`, appelé par le bouton Annuler de l'aperçu et quand une nouvelle analyse remplace celle à l'écran) : ses fichiers `<jeton>.*` sont supprimés. Un fichier en cache est un relevé en clair : `purge_stale_analyses` les supprime tous au verrouillage et au démarrage du serveur, et ceux de plus de 24 heures à chaque déverrouillage. Après la validation, `bank_import.archive_import_file` écrit la copie chiffrée dans `imports/` puis supprime le fichier en cache, même si la copie échoue.

- **Copie chiffrée** (`services/import_archive.py`) : en-tête `NovaCompte-import-v1`, nonce de 12 octets, puis AES-256-GCM sous une clé dérivée (HKDF-SHA256) de la clé de la base. L'export complet les recopie telles quelles. Pour retrouver un fichier, `POST /imports/decrypt` reçoit la copie en multipart (`file`) et la rend déchiffrée avec la clé de la base ouverte, en téléchargement, sans rien écrire (422 pour un fichier qui n'est pas une copie de cette base, 413 au-delà de la taille d'import) : c'est le bouton "Ouvrir une copie chiffrée" de l'historique des imports. Si la base ne s'ouvre plus : `python scripts/decrypt_import.py <copie.enc> <sortie>`, avec la clé de secours (dépôt seulement, pas livré avec l'exe ni l'image Docker). Les copies en clair d'avant restent en place ; Options les liste pour suppression.
- **Taille** : `POST /imports/analyze` refuse (413) un fichier de plus de 10 Mo (`import_dispatch.MAX_IMPORT_BYTES`, la même limite que l'outil MCP).

### Lecture des fichiers

- **Encodage** (`locale_detect.detect_encoding`) : UTF-8 si le décodage réussit, sinon cp1252 (Windows Europe de l'Ouest, celui de Money).
- **Dates QIF** (`locale_detect.detect_qif_date_order` puis `parse_qif_date`) : l'ordre jour / mois se décide sur tout le fichier, pas date par date. Un premier nombre au-dessus de 12 prouve le jour en premier (`JJ/MM/AAAA`, `JJ/MM/AA`, `JJ/MM'AA`), un second au-dessus de 12 prouve le mois en premier (`MM/JJ/AAAA`) ; les deux preuves dans un même fichier le font refuser (422 "Fichier illisible"). Sans preuve, la lecture est jour en premier et l'analyse renvoie `date_notice` (aussi relayé par l'outil MCP `import_analyze`) pour faire vérifier les dates. Jour et mois acceptent un ou deux chiffres et des espaces (Quicken) ; une année sur deux chiffres devient `20AA`, sauf si cela tombe plus de 10 ans après l'année en cours : elle devient alors `19AA` (« 99 » donne 1999). Après une apostrophe (`JJ/MM'AA`, notation Quicken des années 2000), c'est toujours `20AA`.
- **QIF** (`qif_parser.parse_qif_money`) : un enregistrement par bloc terminé par `^`. `L[Compte]` est un virement vers ce compte, `S`/`$` les parties d'une ventilation. Les montants perdent leurs séparateurs de milliers (`,`). Les blocs `!Account` et les listes (`!Type:Cat`, `!Type:Class`...) ne sont pas des opérations ; un dernier enregistrement sans `^` compte. Refusés (422) : plusieurs comptes, `!Type:Invst`, une opération sans date ou sans montant, un texte sans opération ni en-tête QIF.
- **OFX** (`ofx_parser`) : lecture par expressions régulières, sans analyseur SGML, car les OFX bancaires omettent souvent les balises fermantes. Le solde `LEDGERBAL` est renvoyé pour comparaison dans l'aperçu. Encodage : UTF-8 si les octets le sont, sinon cp1252 (le `CHARSET` annoncé n'est pas cru). Virgule décimale admise, entités décodées, `FITID` vide traité comme absent, `NAME` absent remplacé par `MEMO`, solde illisible ignoré ; un fichier de plusieurs comptes est refusé.

- **CSV** (`csv_statement`) : aucune banque n'écrit le même. Un export réel nomme « Solde » à la fois le montant et le solde : les titres ne suffisent donc pas.
  - `read_table` choisit le séparateur qui montre le plus d'opérations, trouve la ligne de titres et laisse de côté ce que la banque écrit au-dessus. La décimale (virgule ou point) se décide par colonne (`decimal_mark`).
  - `guess_mapping` essaie chaque façon de lire le montant avec chaque colonne qui peut être le solde. Le couple que `check_balance` prouve l'emporte sur les titres. `check_balance` connaît deux habitudes : un solde après chaque opération, ou le solde de fin de journée répété sur chaque ligne du jour, dans un sens ou dans l'autre.
  - La réponse porte une clé `csv` : colonnes et exemples, `mapping`, `origin` (`remembered`, `guessed`, `doubtful`, `chosen`, `missing`), `balance_check`, lignes non lues, comptes présents. Sans colonnes connues, ou avec plusieurs comptes sans choix, `lines` est vide et la validation est refusée.
  - `POST /imports/analysis/{jeton}/columns` relit le même fichier avec d'autres colonnes (`CsvMapping`) et garde le jeton. Côté page : `frontend/js/csv-import.js`.
  - À la validation, les colonnes sont retenues dans le réglage `import.csv_formats`, par forme de fichier (`signature` : séparateur et titres), 50 formes au plus. Le compte et l'ordre des dates n'en font pas partie : ils dépendent du fichier.

### Normalisation des tiers

`payee_normalize.normalize_payee` met en majuscules, retire un préfixe `CARTE`, `PRLV SEPA`, `VIR SEPA`, `PRLV` ou `VIR`, les dates (`JJ/MM`, `JJ/MM/AA[AA]`), les références de carte (`CB*1234`) et les espaces en trop. Le résultat va dans `transactions.normalized_payee` et sert de clé à la catégorisation. `payee` garde le libellé affiché.

### Doublons

Deux mécanismes indépendants (`services/dedup.py`) :

- **OFX** : l'identifiant `FITID` de la banque, stocké dans `external_id`. Fiable. Une ligne sans `FITID` prend l'empreinte du QIF ci-dessous.
- **QIF et CSV** : une empreinte SHA-256 de `compte|date ISO|montant à 2 décimales|libellé d'origine sans espaces de bord, en minuscules`, stockée dans `dedup_hash`. Le mémo est volontairement exclu : une banque qui réécrit ses mémos ne crée pas de doublons. Les empreintes sont comptées (`find_existing_hash_counts`, `take_duplicate`) : chaque opération de la base ne rend doublon qu'une ligne du fichier, donc deux opérations identiques le même jour restent deux.

Un doublon apparaît dans l'aperçu et n'est pas écrit à la validation.

Les **doublons probables** (`dedup.find_probable_duplicates`, QIF et OFX de banque) complètent ces deux mécanismes. Le besoin : une même opération revenue par un autre export avec un libellé différent (coupé à 32 caractères, "CB*12" contre "CB*1234", ou reformulé), donc avec une autre empreinte. Une ligne non doublon est un doublon probable d'une opération existante du même compte si le montant est identique, l'écart de dates d'au plus `PROBABLE_DUPLICATE_MAX_DAYS` (3 jours) et `payee_similarity` d'au moins `PROBABLE_DUPLICATE_MIN_SCORE` (0,75). `payee_similarity` est la part des mots significatifs du libellé le plus court retrouvés dans l'autre ; deux mots correspondent s'ils sont égaux ou si l'un commence par l'autre (libellé tronqué). Sont exclus de la comparaison les mots bancaires génériques (`VIR`, `SEPA`, `PRLV`, `CARTE`, `CB`...), les mots d'une lettre et les nombres seuls (la date d'une carte est commune à tous les paiements du jour). L'appariement est un pour un, meilleur couple d'abord (date la plus proche, puis libellé le plus proche), et ignore les opérations déjà reconnues comme doublons exacts par une ligne du fichier.

La ligne porte `is_probable_duplicate` et `duplicate_of` (`{id, date, payee, amount}`), le résumé `probable_duplicates`, et `new` les exclut. À la validation, `POST /imports/commit` accepte `include_lines` : les positions dans l'aperçu des doublons probables à importer quand même (même paramètre pour l'outil MCP `import_commit`). Il accepte aussi `edits`, les corrections tapées dans l'aperçu : `[{position, category_id?, transfer_account_id?, memo?}]`. Seules les clés envoyées sont appliquées (`exclude_unset` côté route) : `category_id: null` retire la catégorie, une clé absente garde le résultat de l'analyse. Une catégorie choisie remplace la règle de virement et la proposition du classifieur de la ligne, passe en source `manual` et alimente la mémoire des libellés (`feed_payee_memory`), comme un choix dans l'onglet Transactions. Un `transfer_account_id` fait de la ligne un virement vers ce compte, traité après l'écriture du lot comme une règle de virement (`assign_transfer` : relié à l'opération d'en face ou mis en attente) ; il l'emporte sur `category_id`. Contrairement à une règle, une cible inconnue, close ou égale au compte importé est refusée. Une position hors du fichier, une catégorie inconnue ou une cible de virement refusée donne une 422 avant toute écriture (`bank_import._apply_line_edits`). Un import Money ignore `edits`. Les lignes sont recalculées depuis le fichier en cache, les positions restent donc celles de l'aperçu. Le lot compte doublons exacts et probables ignorés dans `count_duplicates`.

Les **miroirs de virement** (`dedup.find_mirrors_to_adopt`, I-034) passent avant les doublons probables. Un miroir est l'opération opposée créée par "Creer l'operation en face" (`assign_transfer` avec `create_mirror`) : virement relié, sans lot d'import, sans `dedup_hash` ni `external_id`, hors opérations générées par les crédits (`loan_part`). Quand son compte reçoit ensuite son relevé, la ligne de la banque a le même montant mais un autre libellé ("VIR M DUPONT" contre "Virement : Boursorama") : ni l'empreinte ni `payee_similarity` ne la reconnaissent, et le virement serait compté deux fois. Une ligne non doublon correspond donc à un miroir du compte de même montant, à `PROBABLE_DUPLICATE_MAX_DAYS` jours au plus (`CARD_SETTLEMENT_WINDOW_DAYS`, 15, quand le compte importé est une carte), quel que soit son libellé ; l'appariement est un pour un, date la plus proche d'abord. La ligne porte `mirror_of` (`{id, date, payee, amount}` ou `null`), le résumé `mirrors`, et `new` l'exclut ; `find_probable_duplicates` ignore ces lignes et ces miroirs. À la validation, `bank_import._adopt_mirror` donne au miroir la date, le libellé, le statut de pointage, l'empreinte et le FITID de la ligne (le mémo seulement s'il y en a un) : il garde son id, son lien et son état de virement, et le prochain import du même relevé le voit comme un doublon exact. Il ne reçoit pas le lot d'import : annuler l'import supprimerait sinon un côté d'un virement antérieur. Une ligne dont la position figure dans `include_lines` ("Importer a part") est importée comme une opération nouvelle et le miroir reste tel quel. Le résumé de `POST /imports/commit` donne `mirrors`, le nombre de miroirs complétés.

### Import Money

`qif_money_import` reprend les catégories écrites dans le fichier (`Parent:Enfant`) via `category_resolver.resolve_category_path` : comparaison sans casse faite en Python (`casefold`), car `lower()` de SQLite ignore les majuscules accentuées ; rien n'est créé, une catégorie inconnue donne une opération sans catégorie. Les ventilations deviennent des `transaction_splits`. L'enregistrement "Solde initial" est ignoré. Chaque opération catégorisée (non ventilée) alimente la mémoire des tiers.

### Reprise d'un fichier Money (.mny)

Reconstruction complète de la base à partir du fichier Money lui-même. Deux chemins mènent au même code (`services/mny_rebuild.rebuild`, qui prend les tables en mémoire) : le script `scripts/import_mny.py` (développement, hors de l'interface, sur un dossier de fichiers JSON Lines écrit par `tools/mny/extract.ps1`) et l'onglet Import, qui reçoit le `.mny` et son mot de passe (voir [Import Money (.mny)](#import-money-mny)). Le `.mny` (MSISAM chiffré) est lu en Java par `tools/mny/MnyExtract.java` (Jackcess et Jackcess-Encrypt, lecture seule, sur une copie). `scripts/import_mny.py --reset` sauvegarde la base, la supprime, recrée le schéma, puis appelle `services/mny_import.import_money_extract`. Mode d'emploi : `tools/mny/README.md`.

```mermaid
flowchart LR
    A[money.mny] -->|copie| B[MnyExtract.java]
    B --> C[".jsonl par table"]
    C --> D[scripts/import_mny.py]
    D --> E[(newmoney.db)]
```

Correspondances retenues (vérifiées sur un vrai fichier) :

- **Comptes** (`ACCT`) : le type est déduit du nom (Livret, LEP, épargne : `epargne` ; PEA, PEE, PER, assurance vie : `titres`) et du type Money 1 (`carte`). L'établissement est la partie avant " - ". Sans date d'ouverture, la première opération du compte sert de date.
- **Catégories** (`CAT`) : niveau 0 = racines REVENUS / DÉPENSES, qui donnent le `kind` ; niveaux 1 et 2 = catégorie et sous-catégorie. Une opération classée directement sur une racine reste sans catégorie.
- **Opérations** (`TRN`) : `frq != -1` est un modèle d'échéancier, ignoré. `external_id` vaut `mny:<htrn>`. `cs` 1 donne `cleared`, 2 `reconciled`.
- **Ventilations** : le parent (`grftt` bit 32) porte le total ; les enfants (bit 64, listés dans `TRN_SPLIT`) deviennent des `transaction_splits` et ne sont pas des opérations.
- **Virements** : `TRN_XFER` donne les deux côtés ; ils sont reliés directement par `linked_transaction_id`, sans rapprochement par nom.
- Les soldes de `XACCT.amtBalance` ne sont pas fiables : le contrôle se fait sur les soldes recalculés, affichés en fin de script.

### Connexion bancaire

Lecture des opérations chez la banque par Enable Banking (beta). Vue d'ensemble, tables et codes d'erreur : `docs/architecture.md`, section Connexion bancaire. Trois fichiers du backend, chacun avec un seul rôle :

- `services/bank_api.py` : le seul fichier qui connaît Enable Banking (adresses, jeton JWT signé avec la clé de l'utilisateur, corps des requêtes, pagination). Il rend des `dict` et deux erreurs, `BankApiRefused` (502) et `BankApiUnavailable` (503), jamais une réponse HTTP brute. Aucune route de paiement n'y figure. Délais : `TIMEOUT_SECONDS` (20 s) par appel ; `read_account` lit soldes et opérations sous une seule échéance, `FETCH_DEADLINE_SECONDS` (45 s), comptée avant les soldes, chaque appel attendant au plus `min(TIMEOUT_SECONDS, temps restant)` : la réponse doit arriver avant les 60 s d'un reverse proxy. Les tests remplacent l'horloge `_clock` par une horloge avancée à la main. `fetch_logo(adresse)` télécharge le logo d'une banque (I-229) et rend `(octets, type)` ou `None`, sans jamais lever d'erreur : `https` sur `enablebanking.com` ou un sous-domaine, sans redirection, 5 s en tout (un thread attendu `LOGO_TIMEOUT_SECONDS` au plus, car les délais d'httpx valent par étape et ne couvrent pas la résolution du nom) et 256 Ko au plus, type lu dans les premiers octets (PNG, JPEG ou WebP seulement).
- `services/bank_statement.py` : fonctions pures, sans base ni réseau. Elles transforment les opérations et les soldes rendus par la banque en un fichier OFX en mémoire (lignes en attente, autre devise, sans date ou au montant illisible écartées et comptées pour `date_notice`). Libellé (`NAME`) : la première ligne de `remittance_information`, seule ligne donnée par la banque pour l'historique, donc stable d'une lecture à l'autre ; les lignes suivantes vont dans `MEMO`, sans les références (RUM, ICS, Réf), les codes d'un seul mot avec chiffre et les lignes qui ne font que répéter les noms de la première (255 caractères au plus). `ofx_parser` lit `MEMO`, que `bank_import` reprend dans le mémo de la ligne, pour tout fichier OFX. FITID : la référence de la banque, sinon un identifiant calculé (`nm-...`). Une référence que la banque redonne à une autre opération (`replace_reused_references` : la même opération a le même montant et un libellé voisin à 15 jours près, pour qu'une date déplacée par l'utilisateur ne la fasse pas réimporter, ou, le jour même, l'un des deux seulement) est remplacée par un identifiant calculé, pour que la nouvelle opération ne passe pas pour un doublon.
- `services/bank_sync.py` : les quatre tables (`bank_sync_config`, `bank_sessions`, `bank_account_links`, `bank_logos`) et le parcours : déclarer l'application, connecter une banque, rattacher un compte, lire. À la fin d'une connexion, chaque compte d'une ancienne connexion à la même banque que la nouvelle redonne (`identification_hash`) passe à la nouvelle avec son rattachement. Une ancienne connexion vidée ainsi (ou sans compte) est effacée et fermée ; sinon elle garde ses autres comptes et son accès. L'adresse du logo est gardée au début d'une connexion, l'image téléchargée après la validation en base de sa fin (`_download_logo_quietly`, aucun verrou d'écriture tenu pendant l'appel, toute erreur de base ignorée), puis servie par `GET /bank-sync/logos/{id}` ; `status()` donne l'adresse suivie de `?v=` et d'une empreinte des octets, pour qu'un numéro réutilisé ne montre jamais le logo d'une autre banque gardé par le navigateur. La lecture confie l'OFX à `import_dispatch.analyze_import` : l'aperçu, la validation, l'historique et l'annulation sont ceux d'un fichier.

Côté interface, `frontend/js/bank-sync.js` dessine l'onglet Banques (`#tab-banques`, `BANKS_TAB`, I-229) et le bloc « Depuis la banque » de l'onglet Import. L'onglet montre l'application (formulaire ou identifiant), puis une grille de tuiles (`#bank-sync-tiles`) : une par connexion (`renderTile`, un `<button>` avec `aria-expanded` et `aria-controls="bank-sync-detail"`, logo `<img alt="">` et nom en texte, ou nom en grand sans logo, ou si l'image ne se charge pas), puis la tuile « + Connecter une banque » (`#bank-sync-connect`, qui ouvre `#bank-sync-connect-panel`). Le détail de la banque choisie (`#bank-sync-detail`, `renderDetail`) s'affiche sous la grille : comptes, rattachements, « Dernière récupération », « Depuis le » et « Récupérer », « Renouveler » et « Déconnecter ». Le choix (`state.selectedId`) survit à `reloadStatus` ; une banque disparue le vide, une seule banque est ouverte d'office, une banque qui vient d'être connectée s'ouvre (`state.selectNewest`). « Récupérer » appelle `fetchLink`, la même fonction que le bloc de l'onglet Import : lecture, `window.importsUi.showAnalysis`, puis passage à l'onglet Import quand il n'est pas affiché. Afficher un de ces onglets n'appelle jamais Enable Banking : il lit `GET /bank-sync/status` et, quand une banque est connectée, `GET /accounts` (les listes de rattachement), deux routes locales, et les logos viennent de `GET /bank-sync/logos/{id}`, servis par la base ; Enable Banking n'est appelé que sur un clic. L'aperçu est celui de `imports.js`, appelé par `window.importsUi.showAnalysis(analyse, compte)`. La clé privée part une fois vers le serveur et quitte aussitôt la page : jamais dans `localStorage`, la console, une adresse ou un toast.

## Gestion des comptes

### Suppression d'opérations

`transactions_service.delete_transaction_rows(session, transactions)` est le seul chemin de suppression (une opération ou un lot d'import). Sans commit, il supprime les ventilations (`transaction_splits`) et les propositions (`category_suggestions`) des opérations, délie l'autre côté de chaque virement resté hors de la liste (`is_transfer = False`, `linked_transaction_id = None`), puis supprime les opérations. Rien ne pointe donc vers un identifiant supprimé : SQLite n'applique pas les clés étrangères.

### Annulation d'un import

`services/imports_service.py` :

- `list_batches` : lots du plus récent au plus ancien, avec `remaining`, le nombre d'opérations encore en base pour ce lot ;
- `undo_preview` : compteurs affichés avant confirmation. N'est comptée comme modifiée qu'une opération dont la catégorie vient de l'utilisateur (`category_source` `manual` ou `suggestion`) : ventilations et virements sont créés par l'import lui-même ;
- `undo_import` : `NotFoundError` avant toute sauvegarde si le lot n'existe pas, sinon sauvegarde, `delete_transaction_rows`, suppression du lot, un seul commit.

Routes : `GET /imports`, `GET /imports/{id}/undo-preview`, `DELETE /imports/{id}`.

### Pointage et rapprochement

`services/reconciliation.py` :

- `normalize_cleared` traduit les marques QIF (`*` et `c` : pointée, `x` et `r` : rapprochée), appelé par les deux importeurs QIF ;
- `set_cleared` (`PUT /transactions/{id}/cleared`) : pointer une opération rapprochée la laisse rapprochée ; la dépointer lève `ConflictError` (409) sans `confirm_reconciled` ;
- `reconcile_state` (`GET /accounts/{id}/reconcile?statement_date=`) : solde rapproché = solde d'ouverture + opérations rapprochées, et opérations non rapprochées datées au plus tard du relevé ;
- `finish_reconciliation` (`POST /accounts/{id}/reconcile`) : chaque id doit être du compte, non rapproché, daté au plus tard du relevé ; l'écart doit être inférieur ou égal à `RECONCILIATION_TOLERANCE` (0,005), comparaison écrite en négation pour rejeter aussi NaN et l'infini. Sinon `ValidationError` et rien n'est modifié.

Côté interface, `reconcile.js` suit le compte affiché par `transactions.js` (événements `transactions:rendered` et `transactions:changed`) et ferme le panneau quand le compte change. La pastille de pointage est construite par `createClearedPill` dans `transactions.js`.

### Opérations non catégorisées

`services/uncategorized.py` définit une seule fois ce qu'est une opération à classer : `category_id` vide, ni ventilée (`is_split`), ni virement (`is_transfer`), conditions données par `uncategorized_conditions()`.

- Ventilations : `set_splits` refuse une part dont la catégorie n'existe pas (422) ; `migrate_split_category_zero` remet à `NULL` les parts à `category_id = 0` d'avant ce contrôle ; `check_data.split_parts_without_category` liste les parts sans catégorie ou à catégorie inconnue, invisibles autrement (une opération ventilée n'est jamais comptée non catégorisée).
- `accounts.type` (I-097) : `services/account_types.ACCOUNT_TYPES` donne pour chaque type précis son libellé et la disponibilité qu'il implique (courant, carte, especes : daily ; epargne : immediate ; epargne_bloquee, per, pee : locked ; assurance_vie, pea, titres : invested ; credit : debt). Même liste, même ordre que `ACCOUNT_TYPES` de `frontend/js/accounts.js`, qui remplit la liste Type du formulaire et pose la disponibilité au changement de type (`tests/test_account_types.py` vérifie la synchro). `accounts_service.create_account` range un type connu sous sa clé ("PEA" devient "pea") et, sans disponibilité, met celle du type ; `patch_account` (MCP `update_account`) fait de même quand un nouveau type arrive sans disponibilité. Le texte libre reste accepté et affiché tel quel. La migration unique `migrate_accounts_precise_types`, après `create_all`, précise les anciens types "titres" et "epargne" d'après le nom (`guess_type_from_name`), ne remplace jamais une disponibilité renseignée, ajoute aux états enregistrés filtrés sur un ancien type les nouveaux types de ses comptes, puis écrit la clé `migration_account_types_precise` dans `settings` pour ne plus repasser. `mny_import.account_kind` donne les mêmes types précis.
- `accounts.exclude_from_uncategorized` (booléen, migration `migrate_accounts_exclude_from_uncategorized`) retire un compte des totaux à faire : `summary.uncategorized_count` (via `counted_total`), `check_data.uncategorized_by_account` et l'avertissement de `month_status`. Les montants, soldes et états ne changent pas.
- `GET /accounts/uncategorized-counts` (`account_counts`) renvoie pour chaque compte, exclu ou non, `{account_id, count, excluded}`. `accounts.js` en tire la pastille "N a classer" de chaque ligne (grisée si `excluded`), qui appelle `window.selectTransactionsAccount(id, { uncategorizedOnly: true })`.
- `GET /accounts/freshness` (`accounts_service.list_freshness`) renvoie pour chaque compte, clos compris, `{account_id, last_operation_date, last_import_at}` : date de la dernière opération datée au plus tard d'aujourd'hui (une opération programmée ne rajeunit pas le compte) et date du dernier `ImportBatch`, `null` sinon. `window.ui.freshness` en tire l'âge et le niveau (vert jusqu'à 7 jours, orange jusqu'à 30, rouge au-delà) et `window.ui.freshnessPill` la pastille, colorée seulement pour un compte ouvert déjà importé. Elle sert à la colonne "Dernière opération" de Comptes et à la carte "Fraîcheur des comptes" d'Import (`imports.js`, `renderFreshnessCard`, rechargée à chaque affichage de l'onglet, après un import et après une annulation).
- Marqueur "!" : colonnes `transactions.flagged` (booléen, 0 par défaut) et `transactions.flag_note` (200 caractères au plus), ajoutées au démarrage par `database.migrate_transactions_flag`. `transactions_service.set_flag` est le seul chemin d'écriture (`PUT /transactions/{id}/flag`, outil MCP `flag_transaction`) : note nettoyée, note vide stockée à `NULL`, note effacée quand le marqueur est retiré. `flagged_only` filtre `GET /accounts/{id}/transactions`, `GET /transactions/search` et l'outil MCP `search_transactions` ; les résultats de recherche portent `flagged` et `flag_note`. Dans `transactions.js`, `buildFlagButton` gère le bouton de chaque ligne et `window.ui.promptText` (champ texte du dialogue partagé) demande la note.
- `pending_only` (virements en attente : `uncategorized.pending_transfer_conditions`, même définition que le compteur du Summary) filtre `GET /accounts/{id}/transactions` et `GET /transactions/search`. `skip_excluded_accounts` (recherche seulement) écarte les comptes `exclude_from_uncategorized` : avec `uncategorized_only`, le total vaut `uncategorized.counted_total`. Dans `transactions.js`, l'entrée `PENDING_FILTER` du filtre de catégorie envoie `pending_only`, et le mode "Tous les comptes" envoie `skip_excluded_accounts` avec "(non categorisees)". Les alertes du Summary appellent `window.selectTransactionsAccount("all", {uncategorizedOnly | pendingOnly})`.
- `GET /accounts/{id}/transactions?import_batch_id=` limite la liste aux lignes d'un import (`Transaction.import_batch_id`) : c'est le bouton "Voir les operations importees" de l'onglet Import (`window.selectTransactionsImport`, filtre `transactionsImportFilter` de `transactions.js`, affiché en pastille hors des champs de la barre).
- `GET /accounts/{id}/transactions?uncategorized_only=true` filtre la liste d'un compte avec les mêmes conditions ; `GET /transactions/search` avait déjà `uncategorized_only`. Dans `transactions.js`, l'entrée "(non categorisees)" du filtre de catégorie (valeur `UNCATEGORIZED_FILTER`) envoie ce paramètre dans les deux modes. En mode "Tous les comptes", le filtre suit l'exclusion (paramètre `skip_excluded_accounts`).
- Outils MCP : `create_account` et `update_account` acceptent `exclude_from_uncategorized`, et le compte renvoyé le contient.
- `accounts.tracked_separately` (booléen, migration `migrate_accounts_tracked_separately`) marque un compte suivi à part : compte commun, compte d'un enfant, qui ne sont pas l'argent de l'utilisateur. Il est écarté des deux côtés de `transfer_matcher.suggest_heuristic_transfers` (comptes clos compris ; `find_counterpart` et les virements explicites ne changent pas), de `summary.build_summary` (comptes, patrimoine, historique, personnes), du patrimoine (`net_worth.networth_accounts`, sauf demande, voir Patrimoine), de `savings.available_savings`, des comptes sans disponibilité de `checks.check_data`, des montants de `month_status` (revenus, dépenses, mis de côté, virements vers l'épargne ; ses non catégorisées comptent toujours) et des top catégories du Summary et de `month_status` via la portée `"own"` de `ReportParams.scope` (tous les comptes non suivis à part, clos compris). Les états (`run_pivot`, `run_report` en portée all/account/person, Sankey) et les compteurs de non catégorisées ne changent pas. REST (`AccountCreate`, `AccountUpdate`, `AccountRead`), outils MCP `create_account` / `update_account` / `list_accounts` et case "Compte suivi a part" de la fiche compte (`accounts.js`, mention "Suivi a part").

### Bénéficiaires

`services/payees.py` regroupe les opérations par `payee` exact (`GET /payees`, filtre `q` sans casse ni accents). `rename_payees` (`POST /payees/rename`, aperçu par `POST /payees/rename-preview`) ne change que `payee`, jamais `raw_payee` ni `normalized_payee` : la mémoire des tiers et les règles ne sont pas touchées. Interface : `frontend/js/payees.js`, section de l'onglet Règles, chargée après `rules.js` (utilise `window.openRuleEditor`).

### Recherche tous comptes

`GET /transactions/search` appelle `search.search_transactions` avec `offset` et `include_edit_fields=True`, qui ajoute `category_id`, `category_source` et `cleared_status` à chaque ligne pour l'édition directe. Le mode "Tous les comptes" de `transactions.js` l'utilise avec `tolerance: 0` (montant exact) ; `-` ou `+` devant le montant fixe `direction`.

### Erreurs de validation

`main.py` remplace le gestionnaire 422 de FastAPI (`handle_validation_error`) : même corps, sauf qu'un `input` non fini (NaN, infini) est retiré, car le renvoyer ferait échouer l'encodage JSON de la réponse (500). Seules les entrées de premier niveau sont nettoyées.

### Sécurité de l'affichage

Les libellés, noms de fichiers et mémos viennent des relevés : `imports.js`, `payees.js`, `reconcile.js`, `rules.js` et les lignes de `transactions.js` les insèrent par `textContent` ou `createElement`, pas sous forme de HTML. Il en va de même des noms de comptes, de personnes et de catégories dans `accounts.js`, `categories.js` et `summary.js`.

## Catégorisation

La chaîne est dans `services/categorizer.py` (`categorize_with_source`). Pour chaque ligne d'un relevé de banque (OFX et QIF banque), dans l'ordre :

1. **Règle** : la première règle active qui correspond donne la catégorie (`category_source = "rule"`).
2. **Mémoire des tiers** (`suggest_from_memory`) : la catégorie la plus souvent associée à ce tiers normalisé, puis la plus récente (`"memory"`).
3. **Classifieur** (`services/classifier.py`) : une prédiction avec sa confiance. Au-dessus du seuil d'application automatique, la catégorie est appliquée (`"classifier"`) ; au-dessus du seuil de proposition, elle devient une proposition à valider (`category_suggestions`, source `classifier`) ; sinon rien. Il ne dit rien non plus pour un tiers qui, sur le compte de l'opération, est plus souvent un virement qu'une opération catégorisée (`usually_a_transfer`) : le classifieur n'apprend pas des virements et classerait un virement habituel en dépense. Les catégories posées par le classifieur lui-même ne comptent pas dans cette comparaison.

`categorize_transaction` (règles et mémoire, sans classifieur) n'a plus d'appelant dans le code actuel. L'import Money garde les catégories du fichier (`"import"`). Un choix manuel donne `"manual"`, une proposition acceptée `"suggestion"`. L'interface affiche cette origine sous forme de lettre à côté de la catégorie.

### Catégories par défaut

`services/seed_categories.py` charge `data/categories_seed.csv`. Une catégorie de la base est reconnue par `match_key` : nom replié (casse, accents), chaque mot au singulier (s ou x final retiré des mots de plus de 3 lettres), puis la table `SYNONYMS` (courte exprès : une paire fausse rangerait des sous-catégories sous une catégorie sans rapport). Un parent se cherche par type + clé, un enfant par parent + clé ; entre deux variantes présentes, la non archivée puis la plus ancienne. La réponse `matched` liste les noms fournis trouvés sous un autre nom. `data/categories_seed_en.csv` donne l'anglais de chaque nom : l'arbre est créé dans la langue de l'interface (réglage `language`), et une catégorie déjà présente dans l'autre langue est reconnue aussi, pour que changer de langue ne double jamais l'arbre.

### Règles

Une règle (`rules`) a une condition principale (`field`, `match_type`, `pattern`) et des conditions supplémentaires (`extra_conditions`, JSON), toutes requises. Champs : `payee` (tiers normalisé), `memo`, `raw_payee` (libellé brut). Une condition `payee` (hors `regex`) dont le motif commence par un préfixe que `normalize_payee` retire, suivi d'un vrai mot ("CARTE DIFFEREE", `payee_normalize.names_prefix`), est aussi comparée au libellé nettoyé avec son préfixe ; un motif fait seulement de mots de paiement ("CARTE", "PRLV SEPA") ne l'est pas. Types : `contient` (valeur par défaut), `exact`, `commence`, `regex` (insensible à la casse). S'y ajoutent `direction`, `amount_min` / `amount_max` (en valeur absolue) et `scope_account_id`.

- **Ordre d'évaluation** (`load_active_rules`) : règles limitées à un compte d'abord, puis `priority` décroissante, puis plus de conditions, puis `id` croissant. Seules les règles `status = "active"` et `enabled` comptent.
- **Expressions régulières** : l'évaluation est toujours bornée en temps (`backend/services/safe_regex.py`, C-008). Un motif qui ne peut presque pas faire de retour arrière (peu d'alternatives, une seule répétition de longueur variable, ou deux sur un texte de 200 caractères au plus, aucune répétition imbriquée) est donné à `re`. Les autres sont exécutés par une simulation d'automate, qui suit tous les chemins à la fois et répond exactement comme `re` (chaque test de caractère et d'ancre reste fait par `re`). Refusés à l'enregistrement : plus de `MAX_REGEX_LENGTH` (200) caractères, un groupe quantifié répété (`regex_complexity_error`), et un motif qu'on ne peut pas simuler (références arrière, groupes atomiques ou possessifs, automate trop grand) s'il peut faire beaucoup de retour arrière. Une règle déjà stockée dans un de ces cas ne correspond à rien, et `rule_read` / `rules_overview` le disent (`problem`), l'onglet Règles l'affiche ; une expression invalide ne correspond à rien non plus.
- **Services** (`services/rules_service.py`) : création, modification, aperçu sans écriture (`preview_rule`), application aux opérations existantes (`apply_rule`, seulement aux non catégorisées sauf demande contraire), conflits entre règles et libellés non reconnus.
- **Catégorie visée qui change** (`categories_service.rules_using_category`, route `GET /categories/{id}/rules`) : une règle pointe sur l'id de sa catégorie, donc un renommage, un déplacement ou un changement de type s'applique aussitôt à elle. L'onglet Catégories liste les règles de la catégorie et de ses sous-catégories et demande confirmation avant d'enregistrer un tel changement ; l'outil MCP `update_category` refuse sans `confirm_rules=True` (`rules_affected_by_change`), et `category_usage` renvoie `rules_list`.
- **Propositions de Claude** (`propose_rule`) : une règle `status = "proposed"`, `source = "claude"`, avec une raison obligatoire. Une règle identique (mêmes conditions, sens, montants, compte et catégorie) est refusée. L'utilisateur l'active ou la rejette dans l'onglet Règles.

### Classifieur

Un classifieur bayésien naïf local (`NaiveBayes`), sans dépendance ni réseau :

- **Mots** (`tokenize`) : mots du tiers normalisé (2 lettres au moins, sans chiffres), paires de mots consécutifs, et mots du mémo préfixés `m:`.
- **Apprentissage** : opérations catégorisées, non ventilées, hors virements, dans une catégorie non archivée, et jamais celles que le classifieur a lui-même classées. Pas de modèle sous `MIN_TRAINING` (20) exemples.
- **Cache** : le modèle est réentraîné seulement quand l'empreinte des données d'apprentissage change (nombre de lignes et sommes des identifiants).
- **Seuils** : réglages `classifier_auto_threshold` (défaut 0,95) et `classifier_suggest_threshold` (défaut 0,60). Un seuil automatique de 1 désactive l'application automatique.
- **Évaluation** (`evaluate`) : apprentissage sur les 90 % les plus anciens, test sur le reste ; pour chaque seuil, couverture et précision.

### Mémoire et propositions

La mémoire (`feed_payee_memory`) est alimentée quand l'utilisateur choisit une catégorie, quand il accepte une proposition, et à l'import Money. Claude n'écrit jamais `transactions.category_id` : `propose_categories` crée des propositions, que l'utilisateur accepte ou refuse dans l'onglet Transactions (`suggestions.js`, `services/suggestions_service.py`).

### Import et export des catégories

`services/categories_transfer.py` exporte l'arbre et le remplace par celui d'un fichier.

- `GET /categories/export?format=csv|json` : le CSV (`;`, UTF-8 avec BOM pour Excel) a les colonnes `Type;Catégorie;Sous-catégorie;Groupe de catégories;Couleur;Archivée;Nb opérations`, une ligne par catégorie, la ligne d'une catégorie principale avant ses sous-catégories. Le JSON (`format: "newmoney-categories"`, `version: 1`) est une liste à plat avec `id` et `parent_id`, `icon` compris.
- `parse_file` choisit le format par l'extension ou le premier caractère. Les colonnes CSV sont trouvées par leur nom, sans casse ni accents : le CSV par défaut (4 colonnes) et l'export à 6 colonnes du 2026-11-17 sont lus. Une sous-catégorie sans ligne de parent crée le parent. Un fichier non UTF-8 est lu en cp1252 (Excel).
- Clé de correspondance (`entry_key`) : type, nom du parent, nom, passés par `fold` (casse et accents ignorés).
- `POST /categories/import/analyze` (multipart) n'écrit rien et renvoie `entries` (le fichier normalisé), `created`, `updated` (champs changés), `unchanged`, `lost` (catégories de la base absentes du fichier, avec leurs nombres d'opérations, ventilations, règles, mémoires et propositions) et `targets` (les catégories du fichier).
- `POST /categories/import/apply` reçoit `entries` et `replacements` (`{id perdu: clé cible ou null}`), sans état gardé entre les deux appels : le serveur revalide les entrées et recalcule tout. Après une sauvegarde de la base, il crée ou met à jour les catégories du fichier (le nom prend l'orthographe du fichier ; l'icône n'est touchée que par un JSON), puis, pour chaque catégorie perdue, déplace vers la cible ses opérations, ventilations, règles, mémoires (fusionnées avec une mémoire identique déjà présente) et propositions. Les filtres des états enregistrés suivent aussi la cible (`saved_reports_service.forget_category`), y compris pour la fusion de catégories. Sans cible : opérations et ventilations sans catégorie, règles, mémoires et propositions supprimées. Les catégories perdues sont ensuite supprimées, sous-catégories d'abord.

## Virements entre comptes

`services/transfer_matcher.py`. Un virement est deux transactions reliées par `linked_transaction_id`, toutes deux `is_transfer`. Les états les excluent par défaut pour ne pas compter deux fois le même argent.

- **Virements nommés ou en attente** (`link_bracket_transfers`), lancé après chaque import : une opération `[Compte]` du QIF (`transfer_target_name`) ou choisie dans l'interface (`transfer_target_account_id`) cherche dans le compte cible une opération non reliée et non ventilée, de montant opposé (tolérance `AMOUNT_TOLERANCE`, 0,005), à 3 jours au plus (`BRACKET_MATCH_WINDOW_DAYS`), ou 15 (`account_types.CARD_SETTLEMENT_WINDOW_DAYS`) quand l'un des deux comptes est une carte. La plus proche en date gagne, à égalité le plus petit identifiant (`find_counterpart`).
- **Affectation depuis l'interface** (`assign_transfer(session, transaction_id, target_account_id, create_mirror=False)`) : chemin unique appelé par `POST /transfers/assign`, l'outil MCP `assign_transfer`, les règles et l'import. Il libère l'ancien état, efface la catégorie, puis relie la contrepartie trouvée, ou crée l'opération miroir (`create_mirror`, sans `dedup_hash`), ou laisse l'opération en attente. Un débit vers un compte `credit` ou `carte`, à partir de sa date d'ouverture, crée toujours le miroir (`_pays_off_debt`) : la mensualité d'un prêt, et le règlement mensuel d'une carte à débit différé, que beaucoup de relevés de carte ne montrent pas. Refus : opération ventilée, compte cible clos, compte cible égal au compte de l'opération. À l'inverse, `transactions_service.set_splits` refuse de ventiler un virement (en attente ou relié). `clear_transfer` défait un virement (les deux côtés redeviennent ordinaires, sans suppression).
- **Trois états**, lus par `transfer_fields` (`transfer_state`, `transfer_account_id` dans les lignes d'opérations) :

```mermaid
stateDiagram-v2
    [*] --> normal
    normal --> attente : assign_transfer (rien en face)
    normal --> lie : assign_transfer (contrepartie trouvée)
    attente --> lie : import du compte cible
    attente --> lie : assign_transfer (create_mirror)
    lie --> normal : clear_transfer
    attente --> normal : clear_transfer
```

- **Règles et virements** : une règle porte soit `category_id`, soit `transfer_account_id` (exactement un des deux). L'application d'une règle « virement » (`apply_rule`, `POST /rules/apply`, import) appelle `assign_transfer` sans demander de miroir (un compte Crédit ou Carte le reçoit quand même). Une règle dont la cible est le compte de l'opération ou un compte devenu clos est écartée avant le choix de la règle gagnante (`applicable_rules`) : elle ne bloque donc ni les règles moins prioritaires, ni la mémoire, ni le classifieur, et l'aperçu d'import et l'import réel concordent. À la création ou la modification, une règle « virement » limitée au compte qu'elle vise (`scope_account_id` égal à `transfer_account_id`) est refusée : elle ne pourrait jamais s'appliquer.
- **Garde-fous de la carte à débit différé** (`services/card_checks.py`) : `positive_cards` donne les comptes `carte` ouverts, ayant reçu un virement, au solde positif aujourd'hui (`GET /summary`, bloc "À faire" ; `check_data`). Les cartes déclarées normales sont dans le réglage `ui.positive_cards_accepted` (identifiants séparés par des virgules). `sign_notice`, dans la réponse d'une analyse d'import, avertit quand un relevé de carte contient surtout des recettes. `dedup.is_refund` écarte des règlements possibles (`find_counterpart`, `find_mirrors_to_adopt`) le remboursement d'un achat : même montant, libellé voisin, `REFUND_MAX_DAYS` (120) jours au plus après lui.
- **Compteurs** : les virements (liés ou en attente) ne sont jamais « non catégorisés » (Résumé, recherche, application des règles). Le Résumé expose `pending_transfers_count`.
- **Virements probables** (`suggest_heuristic_transfers`) : une opération non virement dont le tiers contient le mot `VIR`, et une opération d'un autre compte, de montant opposé, à 3 jours au plus (`HEURISTIC_MATCH_WINDOW_DAYS`). Ce sont des suggestions, montrées dans la vue "Virements probables" de Transactions (`frontend/js/probable-transfers.js`) : "Relier" appelle `POST /transfers/link` (422 pour une opération ventilée, deux opérations du même compte ou des montants non opposés ; les opérations ventilées ne sont pas proposées), "Pas un virement" appelle `POST /transfers/dismiss`, qui range la paire (plus petit id d'abord) dans `transfer_dismissals` ; une paire écartée n'est plus jamais proposée, et ses lignes partent avec l'opération supprimée (`delete_transaction_rows`). Chaque côté porte `account_name` pour l'affichage. Les candidats sont indexés par montant au centime, ce qui évite le balayage quadratique d'avant.

Les deux fenêtres de 3 jours (`BRACKET_MATCH_WINDOW_DAYS`, `HEURISTIC_MATCH_WINDOW_DAYS`) sont deux constantes distinctes exprès : précision de l'appariement d'un côté, de la suggestion de l'autre.

> L'écran de confirmation des virements probables est à venir. Le compteur est affiché dans Summary.


Modifier le montant d'un côté d'un virement relié (`transactions_service.update_transaction`) donne à l'autre côté le montant opposé : les deux opérations ne divergent jamais. Les autres champs (date, mémo, libellé) restent propres à chaque côté.

## États

### Lignes de rapport

`services/report_lines.load_lines` produit l'unité commune à tous les rapports : une `ReportLine` par transaction, ou une par partie pour une transaction ventilée (catégorie, montant et mémo de la partie, mémo de la transaction à défaut). Avec `exclude_transfers` (vrai par défaut), elle écarte les virements (`is_transfer`) et tout montant rangé dans une catégorie de type `transfert` (prêt reçu, capital remboursé) : une partie ventilée de ce type part seule, et sans `explode_splits` le montant de l'opération perd ces parties. Comme états, tableau de bord, bilan du mois et Sankey lisent tous `load_lines`, la règle vaut partout. `line_direction` classe une ligne en dépense ou revenu selon le type de sa catégorie, sinon selon le signe du montant (cas d'une catégorie `transfert` quand les transferts sont gardés).

### Périodes

`services/periods.py`, fonctions pures :

- `resolve_period` : les périodes "en cours" finissent aujourd'hui, les "précédentes" sont complètes, `last_12_months` couvre les 12 mois complets avant le mois courant, `all` part de la première opération.
- `shift_range` pour la comparaison : `previous_year` décale d'un an (29 février ramené au 28 ; une plage qui finit en fin de mois finit en fin de mois, donc février 2025 se compare jusqu'au 29 février 2024) ; `previous_period` décale d'un nombre entier de mois quand la plage commence le 1er (un mois se compare au mois précédent, quelles que soient leurs longueurs), sinon du nombre de jours de la plage.

### Tableau croisé

`services/pivot.run_pivot` :

1. résout la plage (`resolve_period`) ;
2. filtre les lignes (`filtered_lines`) : comptes, personnes, types de compte (`account_types`, texte libre de `accounts.type` comparé sans casse) et disponibilités (`availabilities`, `none` pour un compte sans disponibilité) se croisent dans `_resolve_account_ids`, puis `report_scope` n'en garde qu'une devise ; le Sankey reprend cette règle ; les filtres de catégorie incluent les sous-catégories et s'appliquent ligne par ligne (une partie de ventilation hors filtre disparaît, ses soeurs restent) ; l'identifiant 0 désigne "sans catégorie" ; le texte est cherché sans accents ni casse dans le tiers et le mémo ; les bornes de montant portent sur la valeur absolue ;
3. répartit les lignes en deux sections, `income` puis `expense`, par `line_direction` (type de la catégorie, sinon signe) ;
4. dans chaque section, accumule chaque ligne dans sa ou ses lignes de tableau (en arbre : la sous-catégorie et la racine ; une opération posée directement sur une racine qui a des enfants va dans une ligne "(directement sur ...)") et dans sa colonne. Les regroupements lus sur le compte de la ligne (`ACCOUNT_GROUPINGS` : `account`, `person`, `account_type`, `availability`) servent en lignes comme en colonnes ; leurs clés sont `acct:<id>`, `person:<id>`, `type:<type en minuscules>` et `avail:<disponibilité>` (`avail:none` sans disponibilité). Les colonnes par disponibilité suivent `AVAILABILITY_ORDER`, les autres l'ordre alphabétique ;
5. en lignes par tiers, garde les 200 plus gros de la section (`PAYEE_ROW_LIMIT`) et replie le reste dans "Autres" ;
6. si une comparaison est demandée, refait le calcul sur la plage décalée, ajoute l'écart et l'écart en pourcentage (absent si la base vaut 0) ;
7. replie dans la ligne `small` ("Petite somme") les lignes de niveau 0 dont `abs(total)` est sous `small_threshold_pct` % du total de la section (1 par défaut, 0 désactive). Le groupe lui-même reste sous ce seuil : les candidates sont prises de la plus petite à la plus grande et le repli s'arrête à la première qui ferait atteindre la limite au total de `small`. Le choix se fait sur la période principale ; il faut au moins deux candidates ; les lignes de repli ne sont jamais repliées. Une ligne repliée réapparaît en enfant (niveau 1, `parent_key = "small"`) ; ses propres enfants disparaissent. Une ligne qui n'existe que dans la période comparée est repliée aussi dès que `small` existe.

Format de la réponse : `sections` est une liste de `{key, label, sign, rows, column_totals, total, count, monthly_average, compare_total, delta, delta_pct}`. Les montants d'une section sont dans le signe d'affichage (`sign = -1` pour les dépenses, montrées en positif). À la racine, `column_totals`, `grand_total`, `grand_count` et `compare.grand_total` gardent le signe des données et forment la ligne "Solde". Une section sans aucune ligne, ni principale ni comparée, est absente. Les clés de ligne ne sont uniques qu'à l'intérieur d'une section.

Les colonnes de temps couvrent toute la plage, mois vides compris. La moyenne mensuelle divise par le nombre de mois touchés. En fin de section viennent, dans cet ordre, "Petite somme", "sans catégorie", "catégorie inconnue" et "Autres".

`pivot_cell` renvoie les lignes derrière une cellule. Le champ `section` de `PivotCellRequest` limite le détail à une section ; `row_key = "small"` donne les lignes repliées, recalculées comme dans `run_pivot` ; `section` sans `row_key` donne le total d'une section, et sans les deux le solde. Les montants restent dans le signe des données. `pivot_to_csv` reprend la disposition de l'écran : pour chaque section une ligne titre, ses lignes et "Total <section>", puis "Solde". Il produit un CSV pour Excel en français : séparateur `;`, virgule décimale, BOM UTF-8, fins de ligne CRLF, et une apostrophe devant une cellule qui commence par `=`, `+`, `-`, `@`, tabulation ou retour chariot, pour empêcher l'injection de formules.

Plus et moins-values des titres : avec `include_securities_gains` (faux par défaut), `filtered_lines` ajoute une ligne de rapport par événement de `portfolio_gains.load_gain_events` sur la plage. Ces lignes portent le champ `gain` (l'événement), `transaction_id = 0`, aucune catégorie, et le nom du titre comme tiers. Leur section dépend de leur signe. En lignes par catégorie, sous-catégorie ou groupe, elles vont dans deux lignes fixes, `gains:plus` (« Plus-values des titres ») et `gains:minus` (« Moins-values des titres ») ; en arbre, avec un enfant par titre (`gains:plus:<id titre>`). Par compte, personne ou tiers, elles rejoignent les lignes ordinaires. Les filtres de comptes, de sens, de texte (nom du titre) et de montant s'appliquent ; les filtres de catégorie non. Ces deux lignes ne sont jamais repliées dans "Petite somme". Dans `pivot_cell`, une telle ligne a `transaction_id: null` et un objet `gain` (titre, cause, ancien et nouveau cours avec leurs dates) ; la réponse porte alors `gains_journal`, la portée de la case (comptes des lignes de variation de la case, donc ligne et colonne compte ou personne comprises ; plage croisée avec la colonne de temps, `periods.column_range`), pour ouvrir le journal des variations ; une case sans variation de titres n'a pas de `gains_journal`. L'objet `gain` porte aussi `price_source` (`trade` : cours d'un achat ou d'une vente, que la fiche du titre ne liste pas). `run_pivot` lit le journal et les cours une fois (`portfolio_gains.load_gain_data`) pour la période et la période comparée. Avec la case, la période `all` commence au premier mouvement de titres s'il est plus ancien que la première opération.

Capital remboursé des crédits (I-252) : avec `include_loan_principal` (faux par défaut, sans effet si `exclude_transfers` est faux), `filtered_lines` appelle `loan_capital.load_loan_flows`. Ce module lit les mensualités côté banque : contreparties des virements positifs d'un compte Crédit, et débits en attente vers ce compte (même règle que `loans_service._waits_for_loan`, réécrite pour ne pas toucher au service des crédits). Il les apparie aux échéances par la règle de `_match_payments` (l'échéance libre la plus proche à 20 jours au plus), sur tous les paiements du crédit quels que soient le périmètre et la plage, échéances futures comprises. Pour chaque paiement daté dans la plage et fait depuis un compte de l'état, il rend trois lignes datées du jour du paiement et posées sur le compte Crédit : le capital (montant payé moins intérêts et assurance de l'échéance, tout le montant sans échéance), puis les intérêts et l'assurance de l'échéance (valeurs du tableau, `transaction_id` de l'opération générée ou 0). `filtered_lines` retire alors toutes les opérations générées d'intérêts et d'assurance de la plage (`generated_ids`) : elles suivent le compte payeur et non plus le compte Crédit, et ne sont jamais comptées deux fois. La ligne de capital porte `loan_capital` (`LoanCapitalInfo` : crédit, numéro d'échéance, opération bancaire, `unmatched`) et aucune catégorie ; les filtres de catégorie la traitent comme la catégorie parente de celle des intérêts (« Crédits »). En arbre elle est l'enfant `cat:<racine>:capital` (« Capital remboursé ») de cette racine ; en catégorie, la racine ; en sous-catégorie, `cat:<racine>:capital` ; en groupe, le groupe de la racine ; sans catégorie parente, la ligne `loan:capital`. Dans `pivot_cell`, l'item porte l'opération bancaire et un objet `loan_capital`. La quotité et les recalages ne sont pas touchés ; `month_status` et le Summary n'utilisent pas l'option.

`services/reporting.run_report` est l'ancien moteur, plus simple, encore utilisé par l'outil MCP `run_report` et la route `/reports/run`. Le classement des plus grosses dépenses (Summary et `month_status`) passe par `reporting.top_expense_categories`, qui ne compte que les lignes classées en dépense, comme les états. Les anciens favoris (`engine = "simple"`) sont convertis à la volée par `pivot_params_from_simple`.

Les favoris passent par `services/saved_reports_service` (routes et outils MCP). `delete_saved_report` refuse (409) de supprimer un favori qu'un bloc du tableau de bord affiche, sauf `force=True`, qui retire aussi ses blocs ; l'interface n'envoie `?force=true` qu'après confirmation, les outils MCP jamais.

### Tableau de bord

`services/dashboard` gère la table `dashboard_blocks` pour les routes `/dashboard` et les outils MCP.

- `position` est un rang dans l'ordre de lecture, renuméroté de 0 à n-1 à chaque ajout, déplacement ou retrait. `PUT /dashboard/blocks/order` exige la liste complète des identifiants, sinon 422 et rien ne change.
- `compatible_displays(params)` est la règle unique des affichages possibles : `line` et `area` exigent des colonnes temporelles, `sankey` exige `rows = category_tree`. `charts.js` en a une copie pour préremplir les listes ; le serveur reste l'autorité et refuse le reste (422).
- Un bloc dont l'affichage enregistré ne convient plus (favori modifié depuis) n'est pas corrigé en base : il est listé avec son `display` et des `compatible_displays` qui ne le contiennent plus, et l'interface retombe sur le tableau en le disant.
- `options_json` : `section` (`expense`, `income`, et `balance` pour `kpi`), plus `direction` et `depth` pour un Sankey, et `show_period_total` (booléen, enregistré seulement quand il vaut `true`) : la tête du bloc affiche alors le solde de la période (`grand_total` du tableau croisé) sous les dates, pour les affichages `bars`, `line`, `area` et `donut`. `normalize_options` ne garde que ces clés. Quand seul l'affichage change, une option devenue impossible revient à sa valeur par défaut au lieu de faire échouer la requête.
- L'ajout à la volée (`report` dans `POST /dashboard/blocks`) crée le favori et le bloc dans la même transaction : un affichage refusé ne laisse pas de favori orphelin.
- `seed_default_blocks` pose les six blocs intégrés une seule fois ; la clé `dashboard_seeded` de `settings` empêche leur retour si l'utilisateur les retire tous.

Côté interface, `dashboard.js` dessine la grille et le mode édition, `summary.js` fournit les blocs intégrés (`window.summaryBuiltins`, un rendu par `builtin_key`, tous alimentés par un seul appel à `GET /summary`) et `charts.js` les affichages des blocs alimentés par un favori. Chaque bloc a son propre chargement et son propre compteur de requêtes : une réponse en retard ou en erreur ne touche que lui. Le bloc `by_account` se trie dans le navigateur (`summarySortAccounts`, en-têtes Compte, Type, Solde) à partir de `account_type` renvoyé par `GET /summary` ; le tri est retenu dans le navigateur et dans le réglage `ui.summary_accounts_sort`, comme celui de l'onglet Comptes (`ui.accounts_sort`).

### Sankey

`services/sankey.run_sankey(session, params, direction, depth)` réutilise `filtered_lines`, le découpage en sections et la règle "Petite somme" du tableau croisé. `rows`, `columns` et `compare` sont ignorés et les virements toujours exclus des catégories.

- Les montants sont additionnés en centimes entiers : ce qui entre dans un noeud est exactement ce qui en sort (les tests le vérifient pour chaque noeud).
- Un Sankey ne dessine pas de montant nul ou négatif. Une catégorie ou sous-catégorie dont le net est de signe contraire va dans `omitted` ; avec `depth = 2`, une catégorie vaut alors la somme de ses sous-catégories dessinées.
- Avec `include_securities_gains`, les plus-values des titres sont dessinées comme un revenu et les moins-values comme une dépense, par titre en profondeur 2 (mêmes lignes que le tableau croisé).
- Au-delà de `MAX_CHILDREN` (6) sous-catégories, les plus petites sont regroupées dans "Autres". Des opérations posées seulement sur la catégorie parente ne créent pas de sous-catégorie artificielle.
- Forme `flow` : l'épargne est le net des virements entre un compte d'épargne (`availability` parmi `immediate`, `locked`, `invested`) et un compte non-épargne du périmètre de l'état, virements reliés et virements en attente à cible connue. Sans compte d'épargne, ou si l'état filtre par catégorie, texte ou montant, `savings_mode` vaut `remainder` et seul le solde est montré. Le reste (`rest` ou `from_accounts`) équilibre toujours le noeud central.

### Patrimoine, mois, épargne

- `net_worth.net_worth_series` : solde à chaque fin de mois de la plage (plus la date de fin si ce n'est pas une fin de mois). Un compte ne compte qu'à partir de sa date d'ouverture ; un compte clos compte jusqu'au mois de sa dernière opération, puis plus du tout (un compte clos dans Money peut garder un reste de solde), et jamais dans le mois en cours. Les comptes suivis à part sont écartés, sauf demande (`AccountChoice`, ci-dessous). Le point du mois en cours est arrêté à aujourd'hui (opérations et cours), comme le Summary et `available_savings` (`balances.compute_all_balances(as_of=aujourd'hui)`) ; le solde d'un compte (page Comptes, `list_accounts`) garde toutes ses opérations. Les totaux de patrimoine n'additionnent que les comptes d'une devise, nommée dans `currency` (voir Devises ci-dessous) : la série les nomme dans `other_currencies`, le Summary donne `other_currency_totals`, `available_savings` `other_totals` par groupe. Aucune conversion : aucun taux n'est stocké. C'est la seule règle de la courbe : `summary.build_summary` en tire `balance_history`, donc le Summary et la vue Patrimoine donnent les mêmes points. Ailleurs, la règle est "exclu du présent, gardé dans l'historique" : `summary` (hors `balance_history`), `savings` et `checks` ignorent les comptes clos, les états les incluent par défaut, et l'interface les masque des listes de saisie et d'import. Favori : `accounts.is_favorite` (migration `migrate_accounts_favorite`, défaut SQL 0). Dans `AccountUpdate`, le champ vaut `None` par défaut et `update_account` le laisse alors inchangé : `PUT /accounts/{id}` est une mise à jour complète, un client qui ignore le champ ne doit pas effacer l'étoile. Côté interface, `window.ui.accountsMenuOrder` donne l'ordre de toutes les listes de comptes (favoris d'abord, puis nom). `accounts_service.delete_account` refuse (`ConflictError`, 409) un compte encore utilisé (opérations, lots d'import, règles qui le visent ou s'y limitent, crédits prélevés sur lui, virements en attente vers lui ; `release_account_references` efface alors ses rapprochements et détache ses comptes bancaires) : les clés étrangères SQLite ne sont pas appliquées, une suppression laisserait des lignes orphelines qu'un nouveau compte au même id hériterait. Côté serveur, `transactions_service.create_transaction` (`POST /transactions`, saisie à la main) refuse un compte clos (`ValidationError`, 422) et un compte inconnu (`NotFoundError`, 404) ; l'import et la modification d'une opération existante restent permis, pour compléter ou corriger l'historique.
- Bilan (`services/review.py`, `frontend/js/review.js`) : une nouvelle zone s'ajoute dans `build_review`, dans `ZONES`, `zoneLabel` et `DRAW`, puis dans le guide. Les comptes viennent de `networth_accounts`, et toutes les parties reçoivent la même liste. `explained.other` est un reste calculé par différence : s'il grossit sans raison, une partie n'a pas les mêmes comptes ou les mêmes dates que les autres. Les lignes de `kept` font toujours `key.left`, et dans chaque compte de `placements` début + versé + gain + dividendes = fin. Un modèle de bilan est la liste des zones qu'il cache (`MODELS`) : une nouvelle zone doit y être rangée. La performance d'un titre (`services/portfolio_performance.py`) s'enchaîne jour par jour à partir des `GainEvent` : l'effet du cours sur les unités de la veille, puis celui des opérations du jour, chacun sur la valeur en jeu ; une division du titre ou un achat ne la fausse donc pas. La référence se mesure sur les jours où le titre était détenu. Un chiffre écrit dans une phrase passe par `figure()`, pour le mode discret. Les graphiques sont en SVG et la feuille est blanche dans les deux thèmes. À l'impression, `@media print` ne garde que la feuille, et `page: review` se pose sur `body` : posé plus bas, il laisse une première page blanche. Essais : `tests/test_review.py`, `tests/test_portfolio_performance.py`, `tests/e2e/test_e2e_bilan.py`.
- Patrimoine par jour (`services/net_worth_daily.py`, `step=day`) : `build_ledger` dresse une seule liste de lignes datées (ouverture du compte, opérations, variation de valeur des titres, clôture), chacune avec ce qu'elle pèse (la quotité d'un crédit est appliquée). La courbe (`daily_series`) est la somme courante de ces lignes, la liste (`operations_page`) et le CSV (`export_csv`) les montrent avec cette somme : le dernier solde d'un jour est toujours la valeur de la courbe, et les fins de mois sont celles de `net_worth_series`. Les montants y sont additionnés en `Decimal`. La valeur des titres n'est lue (`balances.portfolio_values`) que les jours qui ont un cours ou une opération de titres. Un compte clos sort le lendemain de sa dernière opération, et jamais plus tard qu'aujourd'hui. Seuls les jours où le total change sont envoyés, plus les deux bouts : `frontend/js/networth-daily.js` remplit les autres avec la valeur du jour précédent, sans interpoler. `net_worth.networth_accounts` choisit les comptes et la devise des deux pas, de la liste et du CSV, à partir d'un `AccountChoice` : les quatre listes du tableau croisé (`account_ids`, `person_ids`, `account_types`, `availabilities`), qui se croisent, et `tracked` (`without`, `with`, `only`) pour les comptes suivis à part. Une personne ou un compte nommé passe avant `tracked`. Des comptes choisis se lisent en euros si l'un d'eux y est, sinon dans leur devise. Le tri par type et disponibilité est celui du tableau croisé (`services/account_filter.py`). La réponse nomme dans `accounts` les comptes qui comptent au moins un jour.
- Variation d'une période : ne jamais la calculer du premier point, déjà une fin de mois (ou la fin du premier jour). `net_worth_daily.period_series`, qui répond à `GET /reports/net-worth` pour les deux pas, donne `start` (le solde de la veille, lu dans `build_ledger`) et `change` ; `operations_page` donne le même `change`, et le Bilan part aussi de la veille.
- Zoom de la courbe : chartjs-plugin-zoom (`frontend/assets/chartjs-plugin-zoom.min.js`), qui s'enregistre seul auprès de Chart.js et ne fait rien sur un graphique qui ne l'active pas. L'axe des jours est un axe numérique en millisecondes UTC, donc sans bibliothèque de dates.
- Écriture des CSV pour Excel (point-virgule, virgule décimale, BOM, texte neutralisé contre les formules) : `services/csv_format.py`, commun au tableau croisé et au patrimoine.
- Devises (`services/currencies.py`) : aucun taux de change n'est stocké, donc un total ne porte jamais sur deux devises. `leading_currency` donne la devise d'un total : l'euro dès qu'un compte l'utilise, sinon celle de la plupart des comptes ; `user_currency` l'applique aux comptes ouverts de l'utilisateur. `currency_scope` réduit les comptes d'un état à une devise (celle de l'utilisateur si un compte du périmètre l'a, sinon la plus fréquente : un état sur un seul compte en dollars est en dollars). `run_pivot`, `run_sankey`, `run_report`, `month_status` et `net_worth_series` renvoient `currency` et `other_currencies` (devises écartées qui ont des opérations dans la période ; pour la courbe, celles des comptes ouverts), que l'interface affiche par `window.ui.currencyNote`. Un nouvel état doit passer par `currency_scope`. Un virement vers une épargne dans une autre devise compte pour ce qui a quitté le compte courant.
- `month_status.month_status` (outil MCP) : revenus, dépenses et "mis de côté" (revenus moins dépenses) hors virements, taux d'épargne, virements entrants vers les comptes d'épargne, top 5 des dépenses, comparaison au mois précédent, et des avertissements quand des opérations sans catégorie ou des virements non reliés faussent le chiffre.
- `savings.available_savings` : soldes des comptes ouverts par disponibilité ; les comptes sans disponibilité sont listés à part pour que l'utilisateur la renseigne.

### Crédits

Routes `/loans` (`routers/loans.py`), services `loans_service.py` (écritures, génération, rattachements, statut) et `loan_schedule.py` (calcul pur du tableau, lecture du texte collé). Les montants et taux sortent en texte : les modèles de réponse (`LoanDetailRead`, `LoanStatusRead`...) sont typés, car un `dict` brut passerait les `Decimal` en nombres. `update_loan` traite un champ renvoyé à sa valeur stockée comme non envoyé : le formulaire peut renvoyer tout son contenu sans refuser un crédit au tableau de la banque ni reconstruire un tableau calculé. `recalibrate` retire les « Recalage » datés après la date saisie (le dernier chiffre fait foi), et `loan_checks` tolère sur un tableau de la banque l'écart accepté (`_accepted_gap`, un euro au plus). `recalibrate` refuse une date future ou antérieure à l'ouverture du compte Crédit, synchronise d'abord les opérations générées (sinon l'écart compterait deux fois les intérêts des échéances pas encore générées), et mémorise le recalage d'un tableau calculé (`recalibrated_on`, `recalibrated_capital`) sans toucher à `term_months`, la durée du contrat : `update_loan` le réapplique après toute reconstruction du tableau (`_surviving_recalibration`, `_recalibrated_tail`), sauf s'il tombe avant le nouveau point de départ ; `set_bank_schedule` l'efface. `payment_candidates` et `link_payments` synchronisent aussi avant de lire. Un `ScheduleError` devient une `ValidationError` (422) dont le message nomme la « ligne N » du tableau collé. Essais : `tests/test_loans_api.py`, `test_loans_update.py`, `test_loans_service.py`, `test_loans_payments.py`.

Où est le code : `backend/services/loan_schedule.py` (calcul), `backend/services/loans_service.py` (écritures), `backend/services/loan_payments.py` (recherche des prélèvements passés compris, I-254), `backend/routers/loans.py` (routes), `backend/mcp/loan_tools.py` (outils MCP), `frontend/js/loans.js` (onglet). Règle de synchronisation : `sync_loan` est idempotente (elle ne crée que les opérations manquantes) et suit chaque écriture ; à la lecture, `sync_once_a_day` ne la lance qu'une fois par jour, repérée par le réglage `loans_synced_on` (rien n'est écrit sans crédit) : `GET /loans`, `GET /loans/{id}`, mais aussi `summary.build_summary`, `net_worth.net_worth_series` et `accounts_service.get_account_balance` / `list_balances`, pour qu'une échéance échue depuis la dernière visite pèse sur les soldes sans ouvrir l'onglet Crédits.

### Abonnements

`services/recurring.py` (détection, sans base) et `services/subscriptions_service.py` (décisions, coûts, alertes), routes `/subscriptions`, outils `backend/mcp/subscription_tools.py`, onglet `frontend/js/subscriptions.js`, courbes du panneau `frontend/js/subscription-curves.js` (calculées dans le navigateur, depuis les paiements déjà reçus ; choix retenus dans le réglage `ui.subscriptions_curves`).

- Un libellé de banque n'est pas stable : `recurring_key` en garde les mots utiles (sans accents, références, dates, ni mots de banque). Deux clés sont parentes (`related`) si l'une commence par tous les mots de l'autre.
- La détection se fait en deux passes par marchand : d'abord les paiements de même montant à rythme régulier (l'abonnement caché chez un marchand fréquent), prolongés à travers un changement de prix ; ensuite, si tout le reste est régulier, une facture à montant variable.
- Des paiements de même prix qui n'ont pas de rythme ensemble sont séparés par compte (`_runs`), puis par jour du mois (`_by_date`). « Ensemble » passe d'abord : un abonnement peut changer de compte ou alterner. Chaque essai de plus donne une chance au hasard : la preuve demandée est alors plus forte (trois paiements, presque tous expliqués). Avant de l'assouplir, mesurer les fausses propositions sur des achats tirés au hasard.
- `RHYTHMS` porte la tolérance en jours et le nombre de paiements exigés pour chaque rythme. Une facture d'un rythme de 6 mois ou plus doit avoir des montants proches (à 25 % de la médiane) : sinon les cadeaux de décembre deviennent une facture annuelle.
- La table ne garde aucun chiffre calculé. Une nouvelle information à afficher se calcule dans `overview`, elle ne se stocke pas.
- « En retard » compare la date attendue à la dernière opération du compte, pas à la date du jour.
- Chaque écriture renvoie toute la vue : la page se redessine sans seconde lecture.
- Un type (`kind`) est un code connu (`KINDS`) ou un nom donné par l'utilisateur, gardé tel quel dans la même colonne : pas de table des types. `_kind` ramène les variantes (« prêt », « Loan », « dons ») à une seule écriture ; `overview` renvoie `kinds`, la liste à proposer.
- `_assign` donne à chaque décision ses paiements : clés réécrites (`_rename`, le nom le plus précis gagne), détection, puis liens de l'utilisateur. Un lien vise l'id d'une opération : `delete_transaction_rows` le supprime avec elle, car SQLite peut redonner cet id.
- `_near` compte, pour un paiement qui manque, les dépenses du même prix (à 2 %) aux dates attendues. Elles sont proposées, jamais rattachées d'office : un prix seul ne prouve rien.
- `_load` lit tous les comptes : le filtre (`AccountChoice`, comme le patrimoine) s'applique à la fin, sur le compte du dernier paiement. Filtrer avant ferait passer un paiement suivi pour absent. Les comptes suivis à part sont détectés à part des autres.
- `begins` accepte un dernier mot coupé (« VIE MUT » pour « VIE MUTUELLE ») après deux mots entiers. Dans `_match`, à égalité, le flux le plus récent gagne : sinon la proposition en cours ne part jamais.
- Même nom, même prix, même jour sur deux comptes (frais de banque) : ce sont deux décisions. `decide` reconnaît la proposition par une de ses opérations (`transaction_id`) et crée une décision à part si celle du même nom a déjà ses paiements. `_anchor` attache à chacune sa dernière opération : c'est ce qui les distingue ensuite dans `_match`. Un flux qui commence après la fin du flux ancré reste la suite du même paiement.
- L'écran montre une liste à la fois et un panneau. `draw` refait tout depuis `state.data` ; `drawPanel` ne refait que le panneau (paiement choisi, total ou comparaison), pour que la liste garde sa place. `state.wanted` est la liste demandée, `state.list` celle à l'écran : la première n'a parfois plus de paiement. `leaving` met le paiement suivant dans le panneau quand celui qu'on vient de trier quitte la liste. La mise en page suit la largeur de l'onglet (requêtes `@container`), pas celle de la fenêtre.
- Les quatre listes de l'onglet passent par `paymentsTable` : `columnSet` décrit chaque colonne (titre, case, valeur de tri), `CHOICES` celles que l'utilisateur peut montrer. Colonnes, tri et lignes serrées sont gardés dans le réglage `ui.subscriptions_list` (`ui.subscriptions_view` est celui de l'ancien écran, ignoré) ; `readView` ignore ce qu'il ne connaît pas.
- Essais : `tests/test_recurring.py`, `tests/test_subscriptions.py`, `tests/test_frontend_subscriptions.py`, `tests/e2e/test_e2e_abonnements.py`.

### Portefeuille de titres

`portfolio_engine.py` (calcul pur) et `portfolio_service.py` (écritures et lecture). Nommé `instrument` et `portfolio` dans le code : `security` y désigne le chiffrement.

- Ordre du rejeu : date, puis achat, vente, relevé, puis id. Un relevé donne les parts comptées en fin de journée ; il garde le coût, sauf s'il en porte un.
- Coût moyen pondéré, frais d'achat compris ; une vente retire le coût au prorata des parts.
- Chaque écriture rejoue tout le journal du compte avant le `commit` : une vente de plus de parts que détenues, même rendue impossible par une suppression ou une date changée, est refusée (422) et rien n'est enregistré. `save_statement` et `set_prices` sont tout ou rien.
- Un relevé qui part de zéro part est une position de départ : elle entre dans le patrimoine, sans plus-value (`portfolio_gains`) ni mouvement d'espèces. L'écran demande confirmation (`confirmStartingPosition`) ; les outils MCP renvoient `warnings` ou `warning` (`save_statement` rend les titres concernés, `opens_position` juge un mouvement seul).
- Cours d'un titre à une date : le dernier connu, saisi ou pris sur un mouvement ; le cours saisi l'emporte le même jour. Un fonds en euros vaut toujours 1,00 la part. Sans cours, le titre compte à son coût (`priced` faux). Un premier relevé sans coût donne un coût inconnu (`cost_known` faux) : `cost` et `gain` valent `null` jusqu'à un relevé avec coût. Le prix d'un mouvement à 0 (part gratuite) n'est pas un cours. Un cours daté dans le futur est refusé ; un cours faux se retire par `DELETE /portfolio/instruments/{id}/prices/{date}`. Un titre qui a des mouvements ne peut ni devenir un fonds en euros ni cesser de l'être (409).
- Un compte avec portefeuille doit être en euros. Retirer `has_portfolio` (bouton « Ne plus suivre » de l'onglet ou case de l'onglet Comptes), supprimer le compte ou le titre est refusé (409) tant que des mouvements en dépendent. `GET /portfolio/instruments/overview` (`instruments_overview`) liste tous les titres avec les comptes qui les nomment (mouvements ou revenus), leurs nombres de mouvements, revenus et cours, et `deletable` (ni mouvement ni revenu) : c'est l'écran « Titres » de l'onglet. Pour un titre `quoted_in_percent`, `_put_price` divise par 100 un cours de 10 ou plus (`PERCENT_THRESHOLD`) : c'est le pourcentage lu sur un relevé. Le rapprochement y est refusé (422) : les achats n'ont pas d'opération à pointer.
- Le solde courant des opérations (`running_balances`) est celui des espèces : il compte les achats et ventes du jour, pas la valeur des titres. Le solde du compte et le patrimoine comptent les deux.
- Dans l'API, les nombres sont du texte JSON (`"12.3456"`), pour ne jamais passer par un flottant.
- Cours en ligne (`portfolio_quotes.py`) : `POST /portfolio/online-quotes` lit, par `services/market_data.py` seulement, le cours des titres détenus qui ont un `symbol` (pas les fonds en euros). Rien n'est enregistré : chaque ligne a un état `ok`, `check` (cours de plus de `STALE_DAYS` jours, plus ancien que le dernier cours enregistré, ou écart de plus de `LARGE_CHANGE`), `same` (déjà enregistré à cette date), `error` (symbole inconnu, monnaie autre que l'euro) ou `noplace` (titre détenu sans `symbol`, en fin de liste, rien n'est lu). La date est celle de `market_time` (`regularMarketTime` de Yahoo), à défaut le dernier point de la courbe. Les cours sont demandés en parallèle (`MAX_PARALLEL`). Si aucune ligne n'est joignable, 503. `held_quotes` et `list_portfolio_accounts` lisent journal, cours et titres une fois pour tous les comptes (`_context`). Le front renvoie les lignes gardées à `PUT /portfolio/prices/dated` (chaque cours à sa date, tout ou rien). `quoted_in_percent` divise le cours lu par 100. Essais : `tests/test_portfolio_quotes.py`, Yahoo remplacé par un `httpx.MockTransport`.
- Titres cotés dans une autre devise : `market_data.eur_rate(currency)` (`GET /market/eur-rate?currency=USD`) lit la paire Yahoo `<CUR>EUR=X` (euros pour une unité ; `GBp`, `ZAc`, `ILA` en centièmes divisés par 100 ; `EUR` vaut 1 sans appel). `online_quotes` convertit chaque cours non EUR au taux de sa devise (un appel par devise), arrondi à 4 décimales, et rend `original_price`, `original_currency`, `rate` ; la remarque « Converti : ... » vient en tête, sans rendre la ligne « à vérifier ». Sans taux, la ligne reste en erreur. Côté écran, `euroPrice` (placements.js) fait la même conversion dans la fiche du titre et la recherche d'un nouveau titre. Le portefeuille reste entièrement en euros : seul le cours enregistré est converti. Essais : `tests/test_portfolio_quotes.py`, `tests/test_market_data.py`.
- ISIN d'un symbole (`market_data.isin_of`, `GET /market/isin`) : Yahoo ne donne jamais d'ISIN ; pour une place Euronext (suffixes `.PA`, `.AS`, `.BR`, `.LS`, `.OL`), la recherche d'instruments du site Euronext (non officielle, comme Yahoo) est interrogée avec le symbole seul, et la ligne gardée est celle du même marché (MIC) et du même symbole. Jamais d'erreur : `null` si rien, hors ligne ou format changé ; réponse gardée un jour. Essais : `tests/test_market_isin.py`.
- Plus et moins-values (`portfolio_gains.py`) : par compte et par titre, chaque jour où la valeur peut changer (jours d'opération du titre dans le compte, et tous les jours de sa série `PriceBook`, y compris le prix d'un achat fait dans un autre compte) donne `effet = V(jour) - V(jour compté précédent) - apport`. L'apport vaut le prix et les frais d'un achat, moins le net d'une vente, la valeur créée par un relevé qui part de zéro, la variation de coût déclarée par un autre relevé (seulement s'il change le nombre de parts d'une position au coût connu : un coût saisi ou corrigé seul ne change aucune valeur), et la valeur que donne son premier cours à des parts sans cours (comptées à leur coût, 0 s'il est inconnu), sauf si ce premier cours est le prix d'une vente de ces parts le même jour (la vente garde prix moins coût, I-170). Rien n'est enregistré. `load_gain_events` lit tout en une passe ; un compte clos s'arrête à la fin du mois de sa dernière activité ; un journal impossible à rejouer écarte son compte (avertissement dans le journal). Propriété vérifiée par les tests : la somme des effets égale la variation de `portfolio_values` moins les apports des relevés et des premières évaluations.
- Journal des variations : `GET /portfolio/gains` (`account_id` répétable, `date_from`, `date_to`, tous facultatifs ; sans comptes, tous ceux qui ont des titres ; sans fin, aujourd'hui) rend les événements du plus récent au plus ancien, avec le titre, la cause (`price`, `buy`, `sell`, `statement`), l'opération du jour (`operation_id`), l'ancien et le nouveau cours avec leurs dates et la source du cours (`manual`, `yahoo`, `money`, `trade`), `entered_price` (vrai pour un achat ou une vente dont le jour porte aussi un cours saisi ou lu en ligne : l'écran affiche « Achat + cours », I-191), les parts détenues, l'effet et ses trois parts qui s'additionnent (`held_effect`, parts déjà détenues de l'ancien au nouveau cours ; `trade_effect`, le reste, soit l'écart entre le cours du jour et le prix des parts achetées ou vendues, ou les parts qu'un relevé ajoute ou retire sans argent ; `fees_effect`, les frais en négatif), la variation du cours (`change_pct`, fraction) et `unusual` au-delà de `LARGE_CHANGE` (20 %) ; sans cours précédent, `unusual` compare le cours au coût d'une part (`GainEvent.unit_cost`). Les totaux sont ceux des lignes du tableau croisé pour les mêmes comptes et la même période. Essais : `tests/test_portfolio_gains_api.py`.
- Rendements (`portfolio_returns.py`, sans base) : les mouvements d'un titre deviennent des flux datés (achat négatif frais compris, vente nette de frais, coût d'un relevé, revenus). `total_return` = (valeur + flux) / argent mis, l'argent mis ne comptant que les flux d'achat et de coût (`Flow.put_in`) : les frais payés en espèces liés au titre réduisent le résultat sans s'ajouter à la mise (C-158) ; `annual_return` = taux de rendement interne par dichotomie, `None` sous 365 jours. Les deux formules redonnent les chiffres de Money, vérifiés hors du dépôt. Un coût inconnu donne `None` ; des parts au coût inconnu vendues en entier, ou dont un relevé donne le coût, font repartir les flux de ce jour. Les titres vendus en entier restent dans les totaux (`sold_income`, `sold_gain`, `sold_plus_value`, flux sans valeur). Sans date, la fin des flux est le plus tard d'aujourd'hui et des opérations, comme la valeur. Les périodes (`PERIODS` dans `portfolio_service.py`) partent du dernier cours connu à leur début, aussi vieux soit-il (C-173, comme Money), `None` seulement sans aucun cours avant. Les totaux du compte (`totals`) ne comptent que les lignes au coût connu et sont alors `partial` ; revenu et gain sur cours sont sommés sur les mêmes lignes que la plus-value, titres vendus compris, si bien que revenu + gain = plus-value (C-161). Taux en fraction arrondie à 0,0001.

## Interface et design system

L'interface est une page unique (`frontend/index.html`) : un menu latéral, puis une zone principale qui affiche un panneau `section.tab-panel` à la fois. Tout le style est dans `frontend/css/style.css`, tous les comportements communs dans `frontend/js/ui.js` (`window.ui`). Un écran nouveau doit se construire avec les composants ci-dessous, sans couleur, rayon ni taille écrits en dur.

### Principes

- Sobriété : des bordures fines plutôt que des ombres, une seule couleur d'accent (indigo) réservée à l'action principale, à la sélection en cours, au focus et au fond de la colonne Total d'un tableau (voir [Lisibilité des tableaux](#lisibilité-des-tableaux)).
- Densité : contrôles de 32 px, lignes de tableau compactes, texte de 14 px. Les grands chiffres sont réservés au patrimoine.
- Une police : Inter Variable, servie localement (`frontend/assets/fonts/`, licence OFL jointe). Les montants utilisent les chiffres tabulaires (`font-variant-numeric: tabular-nums`), pas une police à chasse fixe.
- Les montants négatifs sont rouges (`--neg`), les positifs restent neutres : pas de vert pour un montant positif. Le vert ne sert qu'à marquer la zone Revenus d'un tableau d'état (barre et titre), jamais un montant.
- Rien ne vient d'internet : polices, icônes et bibliothèques sont dans `frontend/assets/`.

### Jetons

Tous les jetons sont des propriétés CSS déclarées sur `:root` (thème clair) et redéfinies sous `:root[data-theme="dark"]`. Le thème sombre a ses propres valeurs : ce n'est pas une inversion du clair.

| Famille | Jetons | Usage |
| --- | --- | --- |
| Surfaces | `--frame`, `--bg`, `--panel`, `--panel2`, `--panel3` | cadre de la fenêtre et menu, fond de la page, cartes, fonds discrets (en-têtes de tableau), fonds appuyés |
| Survol | `--hover`, `--pressed` | voile posé sur n'importe quelle surface |
| Lignes | `--border`, `--border-strong` | séparateurs, contour des champs et boutons |
| Texte | `--fg`, `--fg2`, `--muted`, `--faint` | texte, texte secondaire, texte discret (4,5:1 au moins), icônes inactives seulement |
| Accent | `--accent`, `--accent2`, `--accent-solid`, `--accent-solid-hover`, `--accent-fg`, `--accent-soft`, `--accent-line` | texte et icônes d'accent, fond du bouton principal, fond teinté d'une sélection |
| États | `--ok`, `--warn`, `--err`, `--info` et leurs fonds `-soft` | pastilles, notices, messages |
| Montants | `--neg` | montant négatif |
| Zones | `--zone-inc`, `--zone-inc-soft`, `--zone-exp`, `--zone-exp-soft`, `--accent-soft-solid` | barre, titre et teinte une ligne sur deux des zones Revenus et Dépenses ; fond opaque de la colonne Total |
| Graphiques | `--series-1` à `--series-8`, `--series-other`, `--chart-grid` | séries, série "Autres", grille |
| Formes | `--radius` (8), `--radius-sm` (6), `--radius-xs` (4), `--radius-lg` (10) | cartes, contrôles, champs dans un tableau, cadre principal |
| Relief | `--shadow-xs`, `--shadow-pop`, `--ring` | boutons, couches flottantes (dialogue, menu, toast), anneau de focus |
| Tailles | `--control-h`, `--control-h-sm`, `--sidebar-w`, `--rail-w`, `--page-pad` | hauteur des contrôles, largeur du menu, marge des pages |
| Densité | `--gap`, `--card-pad`, `--cell-py`, `--cell-px`, `--report-cell-py`, `--report-cell-px`, `--cell-control-h`, `--row-min-h`, `--nav-item-h` | espaces entre blocs, intérieur des cartes, cellules de tableau et lignes de liste |
| Mouvement | `--dur-fast` (120 ms), `--dur` (180 ms), `--ease-out` | transitions |

La **densité** règle ces tailles d'un coup : compacte par défaut (`--control-h` 28, `--page-pad` 16, `--gap` 10, cellules 4 × 8), confortable sous `:root[data-density="comfortable"]` (l'espacement de la 1.0 : 32, 24, 16, cellules 8 × 12). Le choix est fait dans Options > Affichage (réglage `density`, recopié dans `localStorage` et appliqué avant le premier affichage par le script en tête d'`index.html`, comme le thème). Sur un écran tactile (`pointer: coarse`), les contrôles et les lignes gardent une taille utilisable au doigt. Une nouvelle règle CSS d'espacement utilise ces jetons plutôt qu'une valeur en dur.

Les autres espacements suivent une échelle de 4 px (4, 8, 12, 16, 20, 24). La typographie a quatre niveaux : titre de page 18 px / 600, titre de carte 14 px / 600, texte 14 px, texte discret 12,5 px.

### Structure d'une page

```html
<section id="tab-exemple" class="tab-panel">
    <header class="page-head">
        <div class="page-title"><h1>Exemple</h1><!-- bouton d'aide .help-link --></div>
        <div class="page-actions"><!-- actions de la page, la principale en .primary --></div>
    </header>
    <div class="page-body">
        <div class="card">...</div>
    </div>
</section>
```

L'en-tête reste collé en haut pendant le défilement. Le défilement se fait dans `#app-main`, pas dans la fenêtre : utilisez `scrollIntoView` ou `#app-main.scrollTop`, jamais `window.scrollTo`.

### Composants CSS

| Composant | Classes | Notes |
| --- | --- | --- |
| Bouton | `button`, `.primary`, `.danger`, `.ghost`, `.small`, `.icon-btn` | un seul `.primary` par vue ; `.primary.danger` pour confirmer une destruction ; `aria-busy="true"` affiche un indicateur |
| Champ | `.field` (label au-dessus), `.form-grid`, `.form-actions`, `.search-field`, `input.switch` | chaque champ a un `<label for>` ou un `aria-label` |
| Carte | `.card`, `.card.flush`, `.card-head`, `.card-foot`, `.card.toolbar` | `.flush` pour une carte dont le contenu est un tableau ou une liste ; pas de carte dans une carte |
| Tableau | `table` dans `.table-scroll`, cellules `.amount` ou `.num`, `.negative`, `td.actions`, `table.full-width` | en-tête collant ; `.row-actions` regroupe les icônes d'une ligne ; règles de [Lisibilité des tableaux](#lisibilité-des-tableaux) |
| Liste groupée | `.person-group.card.flush`, `.list-group-head`, `.account-list`, `.account-item` | comptes et catégories |
| Pastille | `.pill` (`.ok`, `.warn`, `.err`), `.badge` | état d'une ligne, compteur |
| Message | `.notice` (`.warn`, `.err`, `.ok`), `.hint`, `.empty`, `.stat-row` | une notice a une icône et un texte ; un état vide dit quoi faire |
| Choix de vue | `.view-switch` | vues d'une page ; avec `data-subnav` et `data-subview`, bascule des blocs `.subview` |
| Panneau de saisie | `details.card.form-panel` | fermé il ne prend pas de place ; un bouton `data-open-panel="<id>"` l'ouvre |
| Liste à cocher flottante | `details.pivot-multi` + `.pivot-checks` | une seule ouverte à la fois, fermée par Échap ou un clic ailleurs |
| Favori | `.chip-list`, `.chip` | |
| Dialogue | `dialog.dialog` (`#app-dialog`) | uniquement par `ui.confirm` et `ui.alert` |
| Toast | `.toast` (`#app-toast`) | uniquement par `window.showToast(message, isError)` |
| Indicateur d'activité | `.activity-bar` (`#activity-bar`), `.activity-label` (`#activity-label`) | uniquement par `js/activity.js` (voir [Indicateur d'activité](#indicateur-dactivité)) |
| Zone en chargement | `aria-busy="true"` sur un conteneur | estompée après 0,3 s, curseur d'attente ; ajouter `inert` pour bloquer les clics |

### Fonctions de `window.ui`

| Fonction | Rôle |
| --- | --- |
| `icon(nom)`, `iconButton(nom, libellé, classes)` | icône du sprite ; bouton-icône avec `aria-label` et infobulle |
| `amount(n)`, `money(n, devise)`, `compact(n)`, `date(iso)` | `1 234,50`, `1 234,50 €`, `125 k`, `14/11/2026` |
| `parseAmount(texte)` | lit `1 234,50`, `-12.3`, `+5` ; `null` si ce n'est pas un nombre |
| `confirm({title, message, confirmLabel, danger})` | promesse de booléen ; avec `danger`, le focus est sur "Annuler" |
| `alert({title, message})` | information à acquitter |
| `busy(bouton, action)` | indicateur d'attente pendant une action asynchrone, second clic ignoré |
| `openPanel(id)`, `closePanel(id)` | panneaux de saisie |
| `showSubview(id)` | affiche une sous-vue et met à jour le sélecteur |
| `chartTheme()`, `chartOptions(theme, {legend, horizontal, stacked})` | couleurs et options Chart.js du thème courant |
| `fold(texte)` | texte en minuscules et sans accents, pour les recherches |
| `orderCategories(catégories)` | ordre d'affichage : chaque parente puis ses sous-catégories, par nom, avec la profondeur (0 ou 1) |
| `filterList(conteneur, texte, éléments, groupes)` | filtre une liste groupée sur `data-search` ; garde la parente d'un enfant trouvé (`data-parent`, `data-key`) et masque les groupes vides |
| `loadError(conteneur, message, erreur, réessayer)` | message d'échec de chargement avec un bouton Réessayer |

### Indicateur d'activité

Norme : **toute opération qui peut dépasser une seconde se voit**. Sans signe, une attente (Yahoo, sauvegarde, import Money) passe pour un plantage.

`frontend/js/activity.js`, chargé avant tout autre script, remplace `window.fetch` : chaque appel au serveur est compté. Après 400 ms d'attente, une barre fine défile en haut du panneau principal ; elle disparaît 150 ms après le dernier appel (pas de clignotement entre deux appels qui se suivent). Rien à faire pour en profiter.

- **Opération longue connue** : l'envelopper dans `window.activity.track(promesse, "Libellé...")`. Le libellé (français, finit par `...`) s'affiche en bas à droite, avec `(+N)` si d'autres opérations nommées tournent et le temps écoulé après 8 s. `track` accepte aussi une fonction qui lance l'opération, et renvoie son résultat ou son erreur.
- **Appel de fond** (signal de présence, contrôle périodique du verrouillage, activité) : passer `background: true` dans les options de `fetch` (ou de `call()` dans `lock.js`) pour qu'il ne déclenche pas la barre.
- **Zone rechargée** : mettre `aria-busy="true"` sur le conteneur (et `inert` s'il ne doit plus être cliquable) ; le CSS l'estompe.
- **Bouton** : `window.ui.busy(bouton, action)` reste le signe sur le bouton cliqué ; il ne remplace pas la barre.
- Un téléchargement par lien (`<a href>`, export complet) n'est pas un `fetch` : il n'est pas compté.

Tests : `tests/test_frontend_activity.py` (comportement sous Node avec une horloge simulée, plus les libellés attendus).

### Traduction de l'interface

Le français est la langue de référence et **la phrase française est sa propre clé**, comme avec gettext. `frontend/js/i18n/en.js` donne l'anglais de chaque phrase ; une phrase absente s'affiche en français. `frontend/js/i18n.js` est chargé avant tous les autres modules, qui construisent leurs formats avec `window.i18n.locale` (`fr-FR` ou `en-GB`).

```mermaid
flowchart LR
    html["Textes de index.html"] -->|au chargement| page["Page traduite"]
    js["t(phrase, valeurs) et tn(nombre, singulier, pluriel)"] --> page
    en["i18n/en.js"] --> html
    en --> js
    rep["Réponse du serveur, en français"] -->|"fromServer() dans api.js"| page
    srv["i18n/en-server.js"] --> rep
```

- **Dans `index.html`** : rien à marquer. Au chargement, les textes et les attributs `title`, `aria-label`, `placeholder`, `alt` et `data-empty` sont remplacés s'ils ont leur anglais.
- **Dans un module** : `t("Compte {name} créé", { name })`. Jamais de phrase construite par morceaux : l'ordre des mots change d'une langue à l'autre. Un nombre passe par `tn(n, "{count} opération", "{count} opérations")` : zéro est au singulier en français, au pluriel en anglais.
- **Une phrase qui contient un élément** (montant masqué par le mode discret, bouton) : `append(...window.i18n.nodes(window.t("payé {amount}"), { amount: element }))`.
- **Un nombre écrit à la main** (`toFixed`) prend sa marque décimale dans `window.i18n.decimalMark`.
- **Les messages du serveur** restent écrits en français dans `backend/`, car Claude lit les mêmes. `window.i18n.fromServer(réponse)` les traduit à l'arrivée, d'après `i18n/en-server.js` : les champs de message (`detail`, `reason`, `notice`...) par `I18N_SERVER`, où une valeur de la phrase s'écrit `{1}`, `{2}` ; les noms des lignes calculées (`label`) par `I18N_SERVER_LABELS`. Une `ServiceError` à deux textes envoie aussi `detail_fr`, montré aux lecteurs français. Un nouveau message sans anglais fait échouer `test_every_message_of_the_server_has_its_english` ; `python scripts/check_i18n.py --detail server` en donne la liste. Un message montré seulement dans la console ou écrit dans la base se déclare dans `scripts/server_texts.py`.
- **Les données de l'utilisateur** (comptes, catégories, libellés) ne passent jamais par `t()`.
- **Nouvel écran** : écrit dans les deux langues dès le départ. `tests/test_frontend_i18n.py` exige zéro texte oublié, et `tests/e2e/test_e2e_langue.py` parcourt les onglets en anglais.
- **Ce qui manque** : `python scripts/check_i18n.py`, et `--detail loans.js` ou `--detail tab-etats` pour la liste. Le compteur repère les accents et les mots français courants : un mot seul sans accent (« Date ») écrit hors de `t()` lui échappe.

**Choix de la langue.** Le français est la langue de départ partout ; l'anglais se choisit, il n'est jamais déduit de Windows ni du navigateur.

| Où | Ce qui le retient |
|---|---|
| Options > Affichage | la base (réglage `language`) et le navigateur ; la base l'emporte sur le navigateur |
| Écran de démarrage ou de verrouillage | le navigateur (`language_pending`), puis la base à son ouverture (`initLanguage`) |
| Installateur Windows | `language.txt` à la racine du programme, lu tant qu'aucun autre choix n'est fait |

`PUT /settings/language` recopie le choix dans `settings.json` (`app_settings.write_language`) : le lanceur, qui parle avant l'ouverture d'une base, le lit par `app_settings.read_language`. Ses textes sont traduits par `tr()` de `launcher/texts.py`, sur le même principe. En mode serveur, il n'y a pas de langue de l'ordinateur : chaque navigateur garde la sienne.

**Documents en anglais.** `docs/en/` contient `demarrage.md`, `guide-utilisateur.md` et `installation-web.md` ; l'architecture et ce document restent en français. Les deux versions ont les mêmes titres, dans le même ordre : l'onglet Aide donne aux titres anglais les ancres françaises, donc un bouton « ? » vaut pour les deux langues. `docs/en/source.json` garde l'empreinte de chaque section française au moment de sa traduction : `tests/test_docs_english.py` échoue quand une section française a changé sans son anglais. Traduisez-la, puis lancez `python scripts/check_docs_en.py --accept`. La page vitrine suit la même règle : `site/en/index.html` a les mêmes blocs que `site/index.html`.

Restent en français : les en-têtes des exports CSV, les libellés écrits dans la base, les réponses et l'aide données à Claude, `start.bat` et le journal.

### Listes filtrables et tableaux triables

- **`frontend/js/combo.js`** : tout `<select data-combo>` reçoit un champ de saisie qui filtre ses options sur n'importe quelle partie du libellé (`window.ui.fold`). Le `<select>`, masqué, reste la source de vérité : le code qui remplit les options, lit `.value` ou écoute `change` ne change pas, et une affectation `select.value = ...` met le champ à jour. Les options portent `data-depth` (1 = sous-catégorie, en retrait) et `data-name` (nom court) ; un `<optgroup>` devient un titre de groupe. Les selects ajoutés plus tard (lignes de tableau) sont équipés automatiquement par un `MutationObserver`.
- **`frontend/js/sortable.js`** : un `<table data-sortable>` rendu entièrement dans le navigateur devient triable par clic sur les en-têtes. `data-sort-type` sur un `<th>` choisit `text` (défaut), `number` ou `date` ; `data-nosort` l'exclut ; `data-sort-value` sur une cellule fournit la valeur. Le tri est réappliqué quand le module redessine le corps du tableau.
- **Transactions** est paginé : le serveur trie avant de paginer (`sort` = `date`, `payee`, `amount` ou `category`, `order` = `asc` ou `desc`, sur `GET /accounts/{id}/transactions` et `GET /transactions/search`). Chaque ligne d'un compte porte `running_balance`, le solde du compte après l'opération : fonction de fenêtre SQL `SUM(amount) OVER (ORDER BY date, id)` sur tout le compte, ajoutée au solde d'ouverture (`transactions_service.running_balances`).

N'utilisez pas `window.confirm` ni `window.alert` : un test le vérifie.

### Lisibilité des tableaux

Norme : **tout tableau se lit d'un coup d'œil** : colonnes séparées, zones repérables, ligne et colonne des totaux trouvées sans les chercher. Les règles viennent de la maquette E validée par l'utilisateur le 09/12/2026.

Pour tous les tableaux (styles de base `table`, `th`, `td`) :

1. Dans un tableau d'état (tableau croisé, patrimoine), un montant nul ne s'affiche pas : la case reste vide (« - » pour une valeur sans objet). La case vide du tableau croisé garde la classe `pivot-zero` et reste cliquable : un zéro peut être une dépense et son remboursement. Une liste garde « 0,00 » quand le zéro est une information (solde, espèces d'un compte).
2. Les montants sont dans la couleur du texte (`--fg`) ; seuls les négatifs changent (`--neg`) ; les colonnes annexes (moyenne, nombre) sont en `--muted`.
3. Un tableau prend la largeur de ses colonnes (`width: auto`), pas celle de la carte. Une liste qui doit remplir sa carte porte `table.full-width`.
4. Texte de 12,5 px ; marges latérales `--report-cell-px`. Les tableaux d'état ont des lignes de 22 px (`--report-cell-py`) ; les listes gardent `--cell-py`, leurs lignes portant des champs.
5. En-tête sur `--panel`, texte `--fg2` en 600, souligné de 2 px `--fg2`.
6. Une ligne sur deux est teintée (`--panel2`), par une règle `:where(tbody tr:nth-child(even)) > td` de spécificité nulle : un composant qui peint ses lignes (groupes, totaux) garde la main.
7. Survol : la ligne entière passe sur `--panel3`.

En plus pour les tableaux d'état (`table.pivot-table`, posée par `drawPivot` : un bloc du Summary crée sa propre table sans l'identifiant `#pivot-table`, donc aucun style ne doit dépendre de l'identifiant) :

8. Chaque zone a un titre en texte coloré (13 px, 700), sans bandeau.
9. Chaque zone a sa couleur (`--zone-inc` vert, `--zone-exp` orange) : barre de 4 px dans la marge de chaque libellé, teinte `--zone-*-soft` une ligne sur deux. La couleur passe par les propriétés `--zone-color` et `--zone-soft`, posées sur `tbody.pivot-section-income` et `tbody.pivot-section-expense`.
10. La colonne Total est bleutée sur toute sa hauteur (`--accent-soft-solid`), après un trait de 2 px `--border-strong` ; son en-tête est à 22 % d'accent ; sur une ligne teintée elle prend 8 % de la couleur de la zone.
11. Une ligne de total de zone est en 700 sur `--panel3`, sous un trait fin `--fg2` ; sa case Total est à 22 % d'accent.
12. Le Solde est séparé par 18 px vides, dessinés comme bordure haute de ses cellules (elle reste collée avec la ligne et masque ce qui défile dessous) ; 800, 13,5 px, `--panel3`, case Total à 28 %.
13. Pas de bleu sur le texte d'un total.

Toutes les teintes sont **opaques** (`color-mix(..., var(--panel))`, jamais `rgba`) : l'en-tête et la colonne des libellés sont collés, une teinte transparente laisserait voir les montants qui défilent dessous. Le tableau du patrimoine suit les règles 1 à 7 et 10 ; les lignes `.placements-total` suivent la règle 11.

Tests : `tests/test_frontend_lisibilite.py` (styles servis) et `tests/e2e/test_e2e_lisibilite.py` (styles calculés et contraste de 4,5:1 dans les deux thèmes, dans un vrai navigateur).

### Icônes

Les icônes viennent de Lucide (`lucide-static` 1.73.0, licence ISC), regroupées dans `frontend/assets/icons.svg` : un `<symbol>` par icône. En HTML : `<svg class="icon" aria-hidden="true"><use href="/static/assets/icons.svg#nom"/></svg>` ; en JavaScript : `ui.icon("nom")`. Pour en ajouter une, copiez le contenu du fichier SVG de Lucide dans un nouveau `<symbol id="nom" viewBox="0 0 24 24">`. Un test vérifie que chaque icône utilisée existe dans le sprite. Une icône seule dans un bouton exige un `aria-label`.

### Graphiques

Un canevas ne suit pas le CSS : chaque graphique lit `ui.chartTheme()` au moment du dessin et se redessine sur l'évènement `theme:changed` (émis par `theme.js`).

- Une seule série : couleur d'accent, pas de légende (le titre de la carte la nomme).
- Plusieurs séries : `theme.series` dans l'ordre, jamais mélangé ; la série repliée "Autres" prend `theme.other`. L'ordre des huit couleurs a été validé pour le daltonisme sur les deux fonds : ne le changez pas sans revalider.
- `ui.chartOptions` fournit la grille horizontale seule, les axes discrets, l'infobulle commune à toute la colonne et les montants au format français.
- `window.charts` (`charts.js`) dessine les affichages d'un résultat de tableau croisé : `render(canvas, display, result, {columns, section})` pour `bars`, `line`, `area` et `donut`, `renderKpi(container, result, {section})` pour le chiffre clé (du HTML, pas un canevas) et `renderSankey(canvas, result)`. Il ne garde aucune instance : l'appelant détruit le graphique rendu avant de redessiner (`charts.destroy`), ce qui permet plusieurs graphiques par page.
- Un écart favorable n'est pas coloré : seule la mauvaise direction est en rouge, comme pour les montants (pas de vert dans l'interface).
- Le Sankey vient de chartjs-chart-sankey (`frontend/assets/chartjs-chart-sankey.min.js`), qui s'enregistre seul auprès de Chart.js au chargement. Son tracé progressif colonne par colonne est l'animation par défaut de l'extension.

### Thème, menu et navigation

- `theme.js` applique le thème (`data-theme` sur `<html>`), le mémorise dans `localStorage` et dans le réglage serveur `theme`. Sans choix enregistré, la préférence du système décide. Un script en tête de `index.html` l'applique avant le premier affichage.
- Le menu réduit (`data-sidebar="collapsed"`) est mémorisé dans `localStorage`. Sous 860 px le menu devient un tiroir (`data-drawer="open"`).
- `tabs.js` reflète la page dans l'adresse (`#transactions`) et retient la position de défilement de chaque page. Au chargement, il clique sur le bouton de la page nommée par l'adresse, pour que les modules qui chargent leurs données au clic le fassent.

### Adaptation aux écrans

| Largeur | Comportement |
| --- | --- |
| plus de 1180 px | menu complet |
| 861 à 1180 px | menu réduit par défaut ; sous 1100 px les blocs à deux colonnes s'empilent |
| 641 à 860 px | menu en tiroir, barre supérieure avec le bouton de menu |
| 640 px et moins | contrôles de 38 px, formulaires sur une colonne ; le tableau des transactions devient une suite de blocs (une opération par bloc) ; les autres tableaux défilent horizontalement dans leur carte |

### Accessibilité

Viser WCAG 2.2 AA : contraste de texte d'au moins 4,5:1 (les jetons de texte le respectent sur les surfaces prévues), focus toujours visible (`:focus-visible`), tout bouton-icône nommé, champs étiquetés, dialogue natif `<dialog>` (focus piégé, Échap), lien d'évitement vers le contenu. Les animations sont déclarées sous `prefers-reduced-motion: no-preference`.

## Aide intégrée

`services/help_docs.py` est la seule source de vérité de l'onglet Aide et des outils `search_help` / `read_help` :

- `DOCS` liste les documents exposés. Un identifiant n'est jamais transformé en chemin : un identifiant inconnu donne une 404.
- `_sections` découpe un document sur les titres `#` hors blocs de code ; les blocs Mermaid sont exclus de la recherche ; les ancres en double reçoivent `-2`, `-3`.
- `read_doc` renvoie les titres avec leurs ancres ; `help.js` les applique aux titres rendus dans l'ordre, ce qui garantit les mêmes ancres des deux côtés. Conséquence : n'utilisez que des titres `#` (pas de titres soulignés `===`).
- `search` : tous les mots doivent être présents ; 10 points par mot dans le titre de section, 1 par occurrence dans le texte.

## Sécurité et chiffrement

Vue d'ensemble (états, clés, routes, garde) dans l'[architecture](architecture.md#securite). Ici, ce qu'il faut savoir pour modifier ce code.

### Pilote SQLCipher

- Le pilote est `sqlcipher3` (0.6.5, version figée dans `requirements.txt`), une interface DB-API 2.0 de SQLCipher. Avec le Python 3.13 du `.venv`, c'est la roue `cp313-win_amd64` qui s'installe ; il embarque SQLCipher 4.20.0 (édition community) sur SQLite 3.54.1 (`sqlcipher3.sqlite_version` et `PRAGMA cipher_version`). Le repli prévu, `sqlcipher3-wheels`, n'a pas été nécessaire.
- `backend/security/sqlcipher.py` ouvre une base avec `connect(path, key)` : `PRAGMA key = "x'<hex>'"` est la première instruction, puis une lecture de `sqlite_master` valide la clé (`WrongKeyError` sinon). `create_db_engine(db_path, key)` (`backend/database.py`) passe cette fonction à SQLAlchemy par `creator=`, avec `check_same_thread=False` car FastAPI exécute les routes synchrones dans un pool de threads.
- Toute ouverture de la base passe par ce module. Ne jamais appeler `sqlite3.connect` sur `newmoney.db` ni sur une sauvegarde chiffrée : le fichier est illisible pour la bibliothèque standard (c'est vérifié par un test). La seule exception autorisée est la lecture d'une base ou sauvegarde **en clair** pour la chiffrer (`backend/security/convert.py`, `backup.py`).
- `backend.database.engine` n'est plus créé à l'import : il vaut `None` tant que l'application est verrouillée. Lisez-le une seule fois dans une variable locale avant de l'utiliser (le verrouillage peut survenir entre deux lectures) et levez `DatabaseLocked` s'il est `None`.

### Un seul processus

Tout l'état de sécurité (clé, sessions, minuteur d'inactivité, délais entre essais) est en mémoire du processus. `start.bat` lance un seul processus (`python -m backend.serve`, qui encapsule `uvicorn`) et le lanceur un seul aussi, et un verrou nommé interdit d'en avoir deux (voir [Instance unique](#instance-unique-et-verrou-partage-avec-start-bat)) ; plusieurs workers (`--workers`) ne sont pas pris en charge : chacun aurait sa propre clé et ses propres sessions. En développement, `uvicorn --reload` relance le processus à chaque modification de fichier, ce qui **reverrouille** l'application : il faut ressaisir le mot de passe après chaque rechargement. C'est accepté ; lancer sans `--reload` pour un essai suivi.

### Tests

- `tests/conftest.py` fournit deux fixtures automatiques. `isolated_runtime_paths` copie, pour chaque test, une base modèle (construite une fois par session de tests, migrée et chiffrée avec `TEST_KEY` de `tests/security_helpers.py`, une clé brute donc sans dérivation coûteuse), l'ouvre par `unlock_with_key(TEST_KEY)` et la reverrouille à la fin. `bypass_route_guard` remplace `guard.authorize` pour que les clients de test passent sans cookie de session.
- Un test qui doit exercer le vrai comportement de la garde (401, 423, sessions, jeton MCP) porte le marqueur `@pytest.mark.real_security` (ou `pytestmark = pytest.mark.real_security` pour tout un fichier) ; `tests/test_security_api.py` et une partie de `tests/test_mcp_gateway.py` le font.
- Les tests qui écrivent un fichier de clés abaissent les coûts Argon2id (`kdf_params` de `write_keyfile`, ou `monkeypatch` de `keys.DEFAULT_KDF_PARAMS`) : les coûts de production (environ 0,5 à 1 s par dérivation) rendraient la suite très lente.
- L'horloge du verrouillage et des délais est injectable (`SecurityState(clock=...)`) : on simule le passage du temps sans attendre.

### Reprise d'un fichier Money et autres scripts

`scripts/make_demo.py` construit la base de démonstration (tout est inventé, graine fixe : deux exécutions le même jour donnent les mêmes opérations) dans un dossier temporaire et l'écrit en export complet, `dist/NovaCompte-demo.zip` par défaut, mot de passe `demo` (`--out`, `--password`). La base va du 01/11/2024 au jour de fin `--today` (aujourd'hui par défaut, une date fixe pour une vidéo ou un test). Le contenu suit `DemoBuilder.month` : salaires, parts versées au compte joint, mensualités des crédits, factures, courses, carte à débit différé réglée par virement, épargne programmée, intérêts de fin d'année ; `to_do_items` ajoute des lignes à classer, un marqueur "!" et deux paires de virements probables. Deux crédits (`LOANS`, `setup_loans`) sont créés par `loans_service.create_loan` comme depuis l'onglet Crédits : un prêt immobilier suivi en cours de route depuis le 31/10/2024 (capital restant tiré de son propre tableau calculé), payé par le compte joint, et un crédit auto pris en mars 2025, payé par le compte de Julien ; chaque prélèvement (mensualité plus assurance du tableau) est rattaché au crédit par `transfer_matcher.assign_transfer` (`link_loans`), puis les intérêts et l'assurance sont générés jusqu'au jour de fin. Le PEA, le PER et l'assurance vie sont des comptes à titres (`portfolio_month`) : relevé d'ouverture au 31/10/2024, titres inventés sans symbole (`SECURITIES`) avec un cours chaque vendredi tiré d'une marche aléatoire calée sur le premier et le dernier cours, achats trimestriels de l'ETF sur le PEA, vente partielle, titre vendu en entier, dividendes rattachés au titre ; versements mensuels investis moitié fonds euros, moitié fonds actions sur l'assurance vie, un arbitrage et la participation aux bénéfices au 31 décembre ; un versement mensuel investi dans un fonds retraite sur le PER. La liste de l'onglet Bourse reçoit quatre vrais symboles publics (`WATCHLIST`), écrits directement pour que la construction reste hors ligne. Les cours ont leur propre générateur : les opérations du foyer n'en dépendent pas. `tests/test_make_demo.py` vérifie qu'il se restaure avec son mot de passe, que les trois portefeuilles sont complets et que chaque échéance due des deux crédits a son prélèvement rattaché.

`scripts/import_mny.py` reconstruit la base chiffrée. Il refuse de tourner sans fichier de clés à côté de la base ("Lancez d'abord NovaCompte pour créer votre mot de passe"), demande le mot de passe par `getpass` (jamais en argument de ligne de commande), obtient la clé par `keys.read_db_key` et construit la nouvelle base avec `create_db_engine(new_path, key)`. Tout nouveau script qui ouvre la base doit suivre le même schéma.

### Jeton MCP

`backend/security/mcp_token.py` gère un jeton par client (C-183) : `claude_code`, `claude_desktop`, et `other_assistant`, partagé par tous les assistants autres que Claude (I-242 ; la carte des Options écrit leur configuration avec `otherAssistantConfig`, dans `frontend/js/options.js`). Chaque jeton est généré par `secrets.token_urlsafe(32)` et seul son SHA-256 est gardé, dans le réglage `security.mcp_tokens` (objet JSON `{"claude_code": "<sha256>", "claude_desktop": "<sha256>"}`, clés facultatives). Une base d'avant 3.0.0 n'a qu'un réglage `security.mcp_token_hash` : `read_token_hashes` le lit comme jeton `claude_desktop` (celui de l'extension, qui marche après la mise à jour), et la première écriture du nouveau réglage le supprime. `create_token(session, client)` et `delete_token(session, client)` ne touchent que le client nommé. `POST /security/mcp-token` prend `{"client": ...}`, `claude_desktop` par défaut ; `DELETE /security/mcp-token/{client}` supprime celui d'un client. La garde (`_authorize_mcp`) compare le jeton présenté à chaque empreinte, en temps constant et sans s'arrêter à la première. Un outil MCP ne doit jamais lire ni exposer ces réglages ; la route générique `/settings/security.*` est refusée (403).

**Les jetons suivent l'ordinateur** (I-243). Hors mode serveur, les empreintes sont aussi dans `app_settings` (`mcp_tokens`, `{client: {"hash": <sha256 ou null>, "source": "copied" | "created"}}`) et `accepted_hashes()` donne à la garde les paires (client, empreinte) valables : `created` (jeton créé ou supprimé depuis Options après la mise à jour) = l'empreinte de l'ordinateur seule, dans tous les dossiers, une empreinte nulle valant "aucun jeton" ; `copied` ou pas d'entrée (héritage) = celle de l'ordinateur et celle de la base du dossier ouvert. `adopt_database_tokens()` recopie au déverrouillage l'empreinte d'une base dans `copied` pour un client sans entrée, sans jamais écraser, et seulement quand le dossier du processus (`database.DATA_ROOT`) vient de la migration de la version 1 (entrée marquée `"from_v1": true`) : un dossier ajouté depuis peut porter le jeton de quelqu'un d'autre, qui reste alors valable dans ce dossier seul (héritage) sans jamais nourrir l'entrée de l'ordinateur. `create_token` et `delete_token` écrivent l'ordinateur (`created`) avant la base. `tokens_configured()` (carte Options) reflète `accepted_hashes()`. En mode serveur, rien de tout cela : tout reste dans la base. Raisons et note de sécurité : `docs/architecture.md`, Serveur MCP.

`backend/mcp/folder_note.py` donne à Claude le nom du dossier ouvert : `server_instructions()` (au constructeur de `MCPServer`, donc calculé une fois à l'import), `FolderNoteMiddleware` (une dernière note texte `Dossier de comptes ouvert : "<nom>".` dans `content` de chaque `tools/call`, sans toucher au contenu structuré ni à l'indicateur d'erreur) et `with_folder(message)` pour les refus (garde, passerelle). Tout renvoie `None` ou le message tel quel en mode serveur ou sans nom. Un test d'outil qui compare `content` entier doit tenir compte de cette note.

`backend/security/claude_cli.py` inscrit NovaCompte dans Claude Code avec son propre CLI (`claude mcp remove`, puis `claude mcp add --scope user --transport http newmoney <url> --header "Authorization: Bearer <jeton>"`), sans shell, 30 s au plus. Le CLI est cherché sur le `PATH`, puis dans `~/.local/bin/claude.exe` et `%APPDATA%\npm\claude.cmd`. `~/.claude.json` n'est jamais édité directement : le fichier est réécrit sans cesse par Claude Code et peut contenir des clés en double qu'un aller-retour JSON perdrait. Les routes `POST /mcp/claude-code/connect` et `POST /mcp/claude-code/disconnect` ne répondent que depuis l'ordinateur de NovaCompte (403 sinon) ; sans CLI, 409 et aucun jeton créé ; si le CLI échoue, `connect` rend quand même le jeton pour que la page affiche la commande. `GET /mcp/info` donne `tokens` (par client), `claude_cli` et `clients` (dernier accès de chaque client).

`backend/security/mcp_usage.py` garde en mémoire le dernier appel MCP accepté et le dernier refusé (heure, `User-Agent`, message), exposés par `GET /mcp/info` (`last_use`, `last_refusal`), ainsi que le dernier accès de chaque client (`clients`). `create_token` et `delete_token` effacent le dernier refus et le dernier accès du client concerné (`reset_client`). Le script d'installation Claude Desktop est produit côté navigateur (`desktopInstallScript` dans `frontend/js/options.js`) : il ne doit ni écrire de BOM, ni arrêter le processus `claude` (partagé avec Claude Code). La variable d'environnement `NEWMONEY_CLAUDE_CONFIG` lui impose un fichier, pour le tester sur une copie.

L'extension Claude Desktop vit dans `backend/mcp/desktop_extension/` (dans `backend` pour être embarquée par l'installeur) : `build_manifest` et `build_extension` en Python, `bridge.js` en Node (18 ou plus, aucune dépendance). `tests/test_desktop_extension.py` lance la vraie application avec uvicorn sur un port libre et dialogue avec le pont par stdio, comme Claude Desktop ; ces tests sont sautés si Node.js est absent. Le pont doit envoyer `initialize` puis `notifications/initialized` avant toute autre requête : le SDK refuse une requête reçue avant la notification. Chaque `initialize` ouvre une session neuve (l'ancienne est fermée) : Claude Desktop réinitialise parfois le même processus pour ses sessions Cowork et Code, et un `initialize` envoyé avec l'ancien identifiant reçoit un 404. Le fichier livré par l'installateur est écrit par `packaging/build.ps1` avec le Python embarqué (`python -B -m backend.mcp.desktop_extension <dossier>`, `-B` pour ne laisser aucun `__pycache__` dans `backend`, que `check_clean.py` refuse). `show_in_file_explorer` (`backend/routers/mcp_info.py`) lance `explorer /select,"<chemin>"` en une seule chaîne : avec la forme liste de `subprocess`, le chemin ne serait pas guillemeté après la virgule comme l'attend l'explorateur ; son code de sortie ne veut rien dire, il n'est pas attendu. Les tests remplacent cette fonction.

## Distribution Windows

Depuis la version 2.1.0, NovaCompte se livre sous forme d'un installateur, d'un zip et d'un outil de reprise Money. Ce chapitre décrit comment c'est fait et comment le reconstruire.

```mermaid
flowchart LR
    S[Raccourci] --> L["pythonw.exe launcher/newmoney_launcher.py"]
    L -->|verrou| I[instance.py]
    L -->|thread| U["uvicorn 127.0.0.1:8000-8010"]
    L --> E["Edge --app"]
    L --> T[Icône près de l'horloge]
    E -->|"signal de présence toutes les 20 s"| U
    U -->|"plus aucune page"| R[runtime.request_stop]
    R --> L
```

### Dossiers et réglages

- `backend/app_settings.py` lit et écrit `%APPDATA%\New Money\settings.json` (version 2) : `data_dir` (le dossier ouvert au prochain démarrage), `folders` (la liste des dossiers de comptes : `id`, `name`, `path`, `last_opened`), `previous_data_dir` (quelques instants après un déplacement depuis Options) et `mcp_tokens` (empreintes des jetons de Claude). Aucun secret, jamais un jeton ; les empreintes sont les seules données sensibles du fichier, qui n'est pas chiffré (voir `docs/architecture.md`, Dossiers de comptes). Un fichier en version 1 (`data_dir` et `recent_data_dirs`) est converti à sa première lecture, puis réécrit ; les fonctions de lecture sont tolérantes, celles qui écrivent lisent en mode strict pour ne jamais reconstruire un fichier verrouillé ou abîmé à partir de rien (`Folder`, `read_folders`, `find_folder`, `current_folder`, `add_folder`, `rename_folder`, `relocate_folder`, `remove_folder`, `open_folder`, `touch_folder_opened`, `most_recent_present_folder`, `clean_folder_name`, `read_mcp_tokens`, `write_mcp_token`, `adopt_mcp_tokens`). Écriture atomique (fichier temporaire du même dossier puis `os.replace`). Toute lecture-modification-écriture du module passe sous un verrou réentrant unique (`_settings_update`) : deux écritures concurrentes (un déverrouillage, une création de jeton) ne s'écrasent plus. La migration marque `"from_v1": true` les entrées qu'elle crée et garde une liste `folders` déjà présente dans un fichier en version 1. La variable d'environnement **`NEWMONEY_SETTINGS`** désigne un autre chemin de ce fichier : c'est ce que font les tests et les essais manuels, pour ne jamais toucher au vrai.
- `backend/database.py` lit ce réglage **une seule fois**, à l'import : `DATA_ROOT`, `DATA_DIR`, `BACKUPS_DIR`, `IMPORTS_DIR`, `LOGS_DIR` et `DB_PATH` valent `None` tant qu'aucun dossier n'est choisi. Changer ou oublier le dossier ne prend donc effet que dans un nouveau processus : c'est le rôle de `backend/runtime.py` (`request_restart` sous le lanceur, `request_stop` sous `start.bat`), appelé après l'envoi de la réponse. Tout code qui lit ces chemins doit gérer `None` (état `choose_folder`) et dossier absent (`data_dir_missing`) ; les routes passent par `Depends(database.require_data_folder)`, qui répond 423.
- `backend/services/data_folder.py` : `prepare_folder` (crée `data`, `backups`, `imports`, `logs`, vérifie qu'on peut écrire), `migrate_legacy` (premier lancement : déplace le `data/`, `backups/`, `imports/` du dossier du code), `move_root` (Options > Déplacer mes données, mêmes copies mais originaux gardés), `delete_old_folder`, et pour les dossiers de comptes `folder_contents`, `foreign_entries`, `release_log_files` et `delete_folder_forever` (voir plus bas). La copie est **à l'épreuve d'un plantage** : tout est copié dans un dossier `.newmoney-move` du dossier cible, vérifié (taille et SHA-256), puis renommé en place, `newmoney.db` en dernier. Un fichier de base n'apparaît donc jamais à moitié copié, et une copie interrompue n'est jamais prise pour une base valide. Les originaux ne sont supprimés qu'après l'enregistrement du réglage. Le dossier cible ne peut pas être dans le dossier du code (réinstaller l'effacerait). Avant de copier, `_check_not_in_use` ouvre `newmoney.db` en lecture sans aucun partage (`CreateFileW` avec un mode de partage nul) : Windows refuse cette ouverture tant qu'un autre programme tient le fichier ouvert, ce qui révèle un NovaCompte d'avant 2.1 encore lancé (il ne prend pas le verrou nommé) ; la copie est alors refusée ("Fermez l'ancien NovaCompte avant de déplacer vos données."). Le fichier n'est jamais renommé : une coupure pendant ce contrôle ne peut pas l'égarer. Après un déplacement, `plaintext_notice` compte les fichiers en clair du nouveau dossier (extraction Money de `data/mny_extract` et `imports/money-*`, relevés de `data/import_cache` et `imports`, sauvegardes en clair) et la réponse les signale dans `notice`, sans rien supprimer. Le déplacement depuis Options prend `exclusive_database_operation` (le verrou de l'import Money et des restaurations) pendant le verrouillage, l'attente et la copie.
- Un dossier configuré mais absent n'est **jamais recréé** : `create_db_engine` et `ensure_runtime_dirs` vérifient son existence avant de créer quoi que ce soit (tests : `tests/test_data_folder.py`).
- `data_folder.warn_if_legacy_data_ignored` consigne dans le journal une base restée dans le dossier du code alors qu'un autre dossier est utilisé.

#### Dossiers de comptes (I-243)

L'architecture (fichier de réglages, routes, suppression, jetons, sécurité) dans `docs/architecture.md`, Dossiers de comptes. Ce que le développeur doit savoir en pratique :

| Route | Session | Rôle |
| --- | --- | --- |
| `GET /security/folders` | non | La liste (vide pour un autre appareil), `new_folder_base` pour proposer un emplacement. |
| `POST /security/folders` | non | `mode: "new"` ou `"existing"`, puis redémarrage. |
| `POST /security/folders/open` | non | `{id}` dans le corps, puis redémarrage. |
| `PATCH /security/folders/{id}` | oui | Renommer, ou donner son nouvel emplacement à un dossier introuvable. |
| `DELETE /security/folders/{id}` | oui | Retirer de la liste (409 pour le dossier ouvert). |
| `GET /security/folders/{id}/contents` | oui | Ce qu'effacerait la suppression définitive. |
| `POST /security/folders/{id}/delete-forever` | oui | Suppression définitive du dossier ouvert. |

- Les anciennes routes `/security/data-dir/switch` et `/security/data-dir/recent` sont retirées, avec leur liste `recent_data_dirs`. Les routes de `backend/routers/folders.py` portent toutes `Depends(refuse_in_server_mode)` (dépendance du routeur) : en mode serveur, 409.
- **`FREE_PATHS`** (`backend/security/guard.py`) ne contient que des chemins exacts : `/security/folders` et `/security/folders/open` y sont ; les routes à identifiant dans l'URL (`/security/folders/{id}`...) exigent une session. C'est la raison de l'identifiant dans le corps de `/folders/open`. Une route libre ne doit ni lire ni effacer de données de comptes ; elle a la règle du poste local (`_require_local_client`). Les trois routes libres (`GET` et `POST /security/folders`, `POST /security/folders/open`) ne répondent qu'à ce poste (contrôles Origin, Host et boucle locale) : un autre compte Windows du même PC pourrait lire les noms et chemins des dossiers, forcer un verrouillage et un redémarrage, et créer l'arborescence vide d'un dossier ; risque accepté.
- Le dossier "ouvert" est `database.DATA_ROOT` (`_is_open`), pas le réglage `data_dir`. `_switch_to` verrouille d'abord (`security_state.lock()`), écrit `data_dir` (`open_folder`), puis `_restart_after` : si l'écriture échoue (500), l'application reste verrouillée plutôt que à moitié changée.
- **Suppression définitive** : les contrôles et leur ordre sont dans `delete_folder_forever` de `backend/routers/folders.py` (docstring) ; la route prend `exclusive_database_operation` et attend les requêtes en cours après le verrouillage, comme le déplacement (409 `BUSY_MESSAGE`, rien d'effacé) ; la fonction `data_folder.delete_folder_forever` est volontairement distincte de `delete_old_folder`, refait elle-même les contrôles avant d'effacer (liens, étrangers, recoupement) et efface la base en premier, pour qu'une base tenue ouverte refuse tout avant que le fichier de clés et les sauvegardes partent. Ne jamais lui faire suivre un lien.
- **Interface** : `frontend/js/lock.js` (écrans du mot de passe, `window.newMoneyFolders` pour Options : `waitForFolder`, `showFolderName`, `formatDay`, `safeFolderName`) et `frontend/js/security.js` (carte `security-folders-card`, fenêtres de saisie et de suppression). Les fonctions de l'assistant de création de base de `lock.js` (`renderWizardIntro` à `renderRestoreExport`) ne sont pas touchées. Le nom d'un dossier est un texte saisi : toujours `textContent`, jamais `innerHTML`.
- **Tests** : `tests/test_app_settings.py` (liste, migration, noms), `tests/test_data_folder.py` (suppression), `tests/test_folders_api.py` (routes), `tests/test_mcp_token.py`, `tests/test_mcp_gateway.py` et `tests/test_mcp_folder_note.py` (jetons, note), `tests/test_launcher.py` (infobulle), `tests/test_frontend_folders.py`. Tout essai passe par `NEWMONEY_SETTINGS` et des dossiers sous `tmp_path` : jamais le vrai fichier de réglages ni un vrai dossier de données.

### Lanceur

`launcher/newmoney_launcher.py` est lancé par le raccourci (`python\pythonw.exe launcher\newmoney_launcher.py`, donc sans console). Sa fonction `main()` fixe **`NEWMONEY_LAUNCHER=1`**, redirige `stdout` et `stderr` vers le journal (ils valent `None` sous `pythonw`) puis exécute :

1. prise du verrou d'instance (si pris : ouvre une fenêtre sur l'instance qui tourne et sort) ;
2. choix du port (8000, sinon le premier libre jusqu'à 8010) ;
3. serveur `uvicorn` sur `127.0.0.1` dans un thread, puis **tout de suite** (sauf après un redémarrage) la fenêtre Edge `--app` sur la page d'attente `launcher/assets/splash.html?port=<port>` : un démarrage à froid dure une dizaine de secondes (Windows lit et analyse le Python embarqué) et rien ne s'afficherait sinon. La page interroge `/health` (requête `no-cors`, dont la réponse n'est pas lisible depuis un fichier mais qui n'aboutit que si le serveur répond) et ouvre l'application dans la même fenêtre dès qu'il répond ; au bout de 75 s elle affiche un message d'échec (le lanceur a déjà montré son message d'erreur à 60 s) ; le lanceur attend `/health` ;
4. icône (`pystray`, dont l'infobulle nomme le dossier de comptes ouvert : `launcher/tray.py`, `tooltip`, lue une fois au démarrage, raccourcie à 127 caractères) et, si la page d'attente n'a pas pu s'ouvrir, fenêtre Edge `--app` sur l'application (repli sur le navigateur par défaut si Edge manque) ;
5. attente des demandes de `backend.runtime` : `stop_requested()` (menu Quitter, ou plus aucune page ouverte) arrête proprement le serveur ; `restart_requested()` (dossier choisi ou déplacé) relance un nouveau processus du lanceur sur le même port.

`NEWMONEY_LAUNCHER=1` a deux effets : `runtime.request_*` ne fait que lever des drapeaux que le lanceur lit (sous `start.bat`, `request_stop` arrête le serveur enregistré par `backend.serve`), et la tâche `_watch_app_lifecycle` de `main.py` démarre. Ne jamais l'exporter à la main sous `start.bat` : personne ne lirait les drapeaux. Pour essayer le lanceur à la main : `.venv\Scripts\pythonw.exe launcher\newmoney_launcher.py`, avec `NEWMONEY_SETTINGS` vers un fichier d'essai si l'on ne veut pas toucher au vrai.

Le journal est `<dossier de données>\logs\newmoney.log` (rotation 1 Mo, 3 fichiers), ou `%APPDATA%\New Money\logs` tant qu'aucun dossier n'est atteignable. Seuls les enregistreurs de NovaCompte et `uvicorn.error` écrivent au niveau INFO ; le journal d'accès est coupé et aucun mot de passe n'y passe.

### Instance unique et verrou partagé avec start.bat

`launcher/instance.py` : un **verrou nommé** Windows (`Local\NewMoneySingleInstance`, `CreateMutexW`) dit si un autre NovaCompte tourne dans la même session Windows. Le lanceur le prend avant tout. `start.bat` et `start.ps1` exécutent `python -m launcher.instance` (code de sortie 1 et message français si pris), et `backend/serve.py` prend le même verrou pour toute la durée du serveur : sans cela, un lanceur démarré pendant que `start.bat` tourne ouvrirait une seconde fois la même base. Un second lancement retrouve le premier avec `find_running` : `GET /health` sur 8000 à 8010 doit répondre `{"app": "new-money"}` (le champ `app` sert à ne pas confondre NovaCompte avec un autre logiciel sur le port). `free_port` ne retient un port que si la liaison réussit sur `127.0.0.1` **et** sur `0.0.0.0` (un serveur lancé à la main sur `0.0.0.0:8000` serait sinon masqué). `backend/serve.py` fait le même contrôle sur son port après avoir pris le verrou : un NovaCompte d'avant 2.1 ne prend pas le verrou, et Windows laisserait lier `127.0.0.1:8000` pendant qu'il écoute sur `0.0.0.0:8000`. Il refuse alors de démarrer (code 5, "Le port 8000 est déjà utilisé, probablement par un ancien NovaCompte : arrêtez-le (stop.bat) puis relancez.") et `start.bat` garde la fenêtre ouverte. `stop.bat` et `stop.ps1` n'arrêtent que le programme qui écoute sur le port et dont la ligne de commande contient `backend.main:app` (avant 2.1), `backend.serve` (`start.bat`) ou `newmoney_launcher` (le lanceur).

### Fermeture de la fenêtre : quitter ou réduire

`backend/app_lifecycle.py` décide, avec une horloge injectable. Chaque page (`frontend/js/presence.js`, un identifiant aléatoire par chargement) envoie `POST /app/heartbeat` toutes les 20 s et `POST /app/closing` à la fermeture (`pagehide`, `sendBeacon`). Le serveur s'arrête quand plus aucune page n'est connue depuis 10 s après la dernière fermeture, ou quand aucun signal n'est venu depuis 3 minutes, **jamais** pendant une requête en cours (`RequestCounterMiddleware` : un import ou une conversion finit d'abord) et jamais dans les 5 minutes qui suivent un appel MCP accepté. Ces routes sont réservées à une adresse de bouclage, ne prolongent pas le verrouillage automatique (`touch`) et ne comptent pas comme requêtes en cours. Hors lanceur, `should_stop()` vaut toujours faux.

La croix d'une fenêtre Edge `--app` ne peut pas être interceptée par la page (`beforeunload` n'affiche que la question générique du navigateur, sans choix "réduire"). La question vient donc du lanceur, après coup. Une fois l'icône de la zone de notification affichée, il appelle `app_lifecycle.enable_close_prompt()` : la fermeture de la dernière page n'arrête plus le serveur au bout de 10 s ; 3 s après (`CLOSE_PROMPT_SECONDS`, le temps qu'un rechargement envoie son signal), `take_close_prompt()` répond vrai une fois et la boucle du lanceur (`wait_for_request`, paramètre `on_window_closed`) lance `ask_on_close` sur un fil à part : `MessageBoxW` Oui/Non/Annuler au premier plan. Oui (ou une boîte qui ne s'affiche pas) : `request_stop`. Non : `close_prompt_answered(keep_running=True)`, le serveur reste sans page, sans la règle des 3 minutes, jusqu'au prochain signal d'une page ("Ouvrir NovaCompte" dans le menu de l'icône) ; le verrouillage automatique continue de s'appliquer. Annuler : idem, puis une fenêtre se rouvre. Rien ne s'arrête tant que la question est affichée. Sans icône (pystray en échec), la question n'est pas activée : il n'y aurait aucun moyen de revenir à un NovaCompte en arrière-plan. `reset()` (démarrage du serveur) la désactive ; le lanceur la réactive après `/health`.

### Construire

Prérequis : Windows, le `.venv` du projet en **Python 3.13.17** (celui du Python embarqué ci-dessous), et Inno Setup pour le `Setup.exe` (`winget install JRSoftware.InnoSetup` ; `build.ps1` cherche `ISCC.exe` dans `Program Files`, `Program Files (x86)` et `%LOCALAPPDATA%\Programs` (dossier `Inno Setup 7`, puis `Inno Setup 6`), puis dans le `PATH` ; sans lui, seul le zip est construit).

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build.ps1
```

Sorties dans `%LOCALAPPDATA%\NewMoney-build\dist` (une version beta, par exemple `3.0.0-beta.1`, y est construite puis déplacée dans `dist\beta` du dépôt, ignoré par git, chaque fichier contrôlé par son empreinte après la copie) : `NovaCompte-<version>.zip` et `NovaCompte-Setup-<version>.exe`, chacun avec son empreinte `<fichier>.sha256`, `<version>` étant `-Version` s'il est donné, sinon le contenu de `VERSION` dans le commit construit. Le dossier de travail est `%LOCALAPPDATA%\NewMoney-build\build`. Ces deux dossiers sont hors du dépôt exprès : le dépôt est dans un dossier Synology Drive, et des zip et installateurs écrits dans son `dist\` sortaient tronqués ou troués de zéros. Ne pas les remettre dans un dossier synchronisé (Synology Drive, OneDrive). Paramètres : `-Ref <commit>` (le commit, la branche ou le repère à construire, par défaut `HEAD`), `-Version <numéro>` (par exemple `2.2.0-dev.test1` pour une version de test, sans modifier `VERSION` du dépôt ; refusé s'il n'a pas la forme `X.Y.Z` ou `X.Y.Z-suffixe`), `-OutDir <dossier>` (racine de `build\` et `dist\`, par défaut `%LOCALAPPDATA%\NewMoney-build`), `-MoneyRuntime <dossier>` (dossier avec `jdk\` et `lib\*.jar`, nécessaire à toute construction ; par défaut `tools\mny\.runtime` de ce dépôt), `-Python <python.exe du venv>` (par défaut `.venv\Scripts\python.exe` de ce dépôt ; utile depuis un `git worktree` sans `.venv`).

Étapes de `build.ps1` :

1. **Python embarqué** : télécharge `python-3.13.17-embed-amd64.zip` (python.org) dans `build\cache` (sous `-OutDir`), **vérifie son SHA-256** à chaque construction (fichier supprimé et arrêt en cas d'écart), le décompresse et règle `python313._pth` (`Lib\site-packages`, la racine de l'application, `import site` pour que `pywin32.pth` s'exécute).
2. **Bibliothèques** : `requirements.txt` sans les outils de test (`pytest*`), installé par `pip --target python\Lib\site-packages --only-binary=:all:` avec, comme contraintes, les versions exactes du `pip freeze` du venv, puis compilation des `.pyc` (`compileall`, en mode `checked-hash`, sans chemin de construction).
3. **Copie en liste blanche, depuis le commit** : `git archive` exporte de `-Ref` les fichiers de `backend`, `frontend`, `launcher`, `VERSION`, `README.md`, les quatre documents de l'onglet Aide, les deux de `docs/en/`, `NovaCompte.bat`, `tools/mny/MnyExtract.java` et `packaging/licenses` dans `build\source`, et toute la suite copie depuis là. L'arbre de travail n'est jamais lu pour l'application : un fichier en cours de modification (à la main ou par une autre session) ou non commité n'est jamais livré. Le 21/11/2026, une construction qui copiait l'arbre de travail avait embarqué un outil MCP à moitié écrit. Les fichiers de la liste blanche qui diffèrent du commit sont listés en avertissement jaune : commitez-les avant de construire s'ils doivent partir. Le `VERSION` livré reçoit la version de la construction. Seuls les outils de construction (`check_clean.py`, `newmoney.iss`) sont lus dans le dépôt.
4. **Java de la reprise Money** : `Add-MoneyRuntime` ajoute au dossier préparé `money\` et `licenses\` (voir plus bas). Sans JDK complet, la construction échoue dès le départ.
5. **`packaging\check_clean.py`** sur le dossier préparé, une seule passe, Java compris : la construction échoue s'il contient une base ou une clé (`*.db`, `*.keys.json`), des données (`*.jsonl`, `*.qif`, `*.ofx`, `*.mny`, `*.nmx`), un dossier `data`, `backups`, `imports` ou `logs` à la racine, `Exemple file`, les documents de suivi et de conception, ou des `.pyc` dans le code de l'application.
6. Zip, puis `ISCC` sur `packaging\newmoney.iss`.
7. **Contrôle des archives** : chaque zip est relu entrée par entrée (`zipfile.testzip`, qui compare les CRC) ; une archive abîmée arrête la construction. L'empreinte SHA-256 de chaque livrable est écrite à côté (`<fichier>.sha256`, format `sha256sum`) pour vérifier une copie plus tard (`Get-FileHash`).

**Origine du SHA-256 du Python embarqué.** La page de version de la 3.13.17 n'affiche aucune empreinte, seulement le paquet de signature. La valeur figée dans `build.ps1` (`9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38`) est le `messageDigest` du paquet **sigstore** officiel du fichier, `python-3.13.17-embed-amd64.zip.sigstore`, signé par `thomas@python.org` ; il a été vérifié avec `sigstore verify identity --cert-identity thomas@python.org --cert-oidc-issuer https://accounts.google.com` (le 27/12/2026, réponse `OK`). Pour changer de version de Python : modifier `$PythonVersion` et `$PythonZipSha256` dans `build.ps1`, avec le nouveau paquet `.sigstore` vérifié de la même façon, et reconstruire le venv avec la même version.

**Installateur** (`newmoney.iss`) : identifiant `AppId` fixe (une version plus récente remplace l'ancienne), sans droits administrateur (`PrivilegesRequired=lowest`), dossier proposé `%LOCALAPPDATA%\Programs\NovaCompte`, modifiable à la première installation seulement (`DisableDirPage=auto` ; une mise à jour reprend le dossier précédent, `UsePreviousAppDir` ; un dossier parcouru reçoit `\NovaCompte`, `AppendDefaultDirName`). `NextButtonClick` refuse sur la page du dossier un dossier existant qui n'est ni vide ni un NovaCompte (`launcher\newmoney_launcher.py`), et un dossier où l'utilisateur ne peut pas écrire sans droits administrateur (essai d'écriture, dossier créé pour l'essai retiré) ; raccourcis `pythonw.exe "launcher\newmoney_launcher.py"`. Avant une mise à jour, `[InstallDelete]` supprime les dossiers de **code** (`python`, `backend`, `frontend`, `launcher`, `docs`, `money`, `licenses`) pour qu'aucun ancien module ne reste ; à la désinstallation, `[UninstallDelete]` retire les `.pyc` écrits depuis. Ces suppressions ne s'appliquent qu'à un dossier de NovaCompte (fonction `IsOwnCodeFolder`) et jamais au dossier de données ni à `%APPDATA%\New Money`. L'installateur n'est pas signé (SmartScreen).

**Java de la reprise Money** (`Add-MoneyRuntime`, dans toute construction, plus d'outil à part) : compile `tools\mny\MnyExtract.java` du commit en `money\MnyExtract.jar`, réduit un Java 21 par `jlink` (`money\jre`, environ 37 Mo au lieu de 330), copie Jackcess, Jackcess-Encrypt et Bouncy Castle dans `money\lib`, et les textes de licence (`packaging/licenses` plus `Temurin-NOTICE.txt`) dans `licenses\`, à la racine de l'application : la disposition que lit `mny_extract.find_runtime`. Rien n'est téléchargé : le JDK et les trois `.jar` viennent de `tools\mny\.runtime` (`tools/mny/README.md`). `Assert-MoneyRuntime` vérifie le JDK au tout début : sans lui, aucune construction. L'installateur remplace et retire `money` et `licenses` comme les autres dossiers de code. Le Java réduit a été essayé le 13/12/2026 sur un vrai fichier `.mny` chiffré, en mode flux : 13 tables lues, `OK`.

### Import Money (.mny)

`POST /imports/money` reçoit le fichier `.mny` (multipart `file`) et son mot de passe (`password`, vide s'il n'y en a pas) ; il n'y a plus de format intermédiaire. `services/mny_rebuild.import_money_file` prend le verrou exclusif (`exclusive_database_operation`, partagé avec les restaurations), vérifie que la base ouverte est vide (409 avant que Java soit lancé), appelle `services/mny_extract.extract_tables` (les tables arrivent en mémoire, rien d'extrait n'est écrit sur le disque), puis `_swap_database` : sauvegarde, remplacement à chaud de la base par celle que construit `rebuild` (le même code que `scripts/import_mny.py`), réouverture avec la même clé, sans déconnecter l'utilisateur. La route est une fonction ordinaire (`def`) : elle tourne dans le pool de threads pendant que Java lit le fichier. Une erreur de contenu pendant `rebuild` donne 422 (`NOT_MONEY_MESSAGE`), une erreur sur l'ordinateur 500. Le mot de passe ne passe qu'en entrée standard de Java : jamais dans un journal, un message, une ligne de commande ou une variable d'environnement.

```mermaid
sequenceDiagram
    participant P as Page (onglet Import)
    participant R as POST /imports/money
    participant S as mny_rebuild.import_money_file
    participant E as mny_extract
    participant J as Java (MnyExtract --stream)
    P->>R: fichier .mny + mot de passe Money (multipart)
    R->>S: flux du fichier, mot de passe
    S->>S: verrou exclusif, base vide ?
    S->>E: extract_tables
    E->>E: copie du .mny dans le dossier temporaire du système
    E->>J: lancement sans fenêtre, mot de passe sur stdin
    J-->>E: tables sur stdout (lues en mémoire)
    E->>E: suppression de la copie
    E-->>S: tables en mémoire
    S->>S: construction de la base, échange, réouverture
    S-->>P: compteurs, soldes, rapport titres
```

Routes : `GET /imports/money/available` rend `{available, java, running}` (base vide, Java présent dans cette installation : `mny_extract.find_runtime`, et reprise en cours : `mny_rebuild.import_running`, un drapeau levé pendant toute la reprise). Pendant une reprise, la route répond sans lire la base (`available` faux, `running` vrai) : l'échange retire le moteur pendant toute la reconstruction, et la garde (`guard.open_during_money_import`) laisse passer cette seule route, pour un navigateur qui tient une session valide ; `/security/status` lui dit aussi `unlocked`, pour que l'écran de verrouillage ne couvre pas l'attente. La clé et les sessions restent pendant l'échange ; un verrouillage efface les sessions, et la route répond alors 423 comme les autres. Si la réponse de `POST /imports/money` se perd (réseau, 502, 503 ou 504 d'un proxy, le plus souvent pendant la reconstruction), l'onglet Import (`waitForMoneyImport`) et l'assistant interrogent cette route en arrière-plan (`background: true`) toutes les 3 secondes, 10 minutes au plus, sous le libellé "Reprise du fichier Money..." ; ensuite base non vide : la reprise a abouti ; base vide et rien en cours : elle n'a pas eu lieu, la page propose de réessayer ; toujours en cours ou serveur muet : la page dit qu'on ne sait pas encore, sans parler d'échec. Les échecs de la reconstruction sont journalisés par leur type et leurs lignes de code seulement (`_log_failure`), jamais par leur texte : celui d'une `StatementError` de SQLAlchemy liste la ligne en cours d'écriture, c'est-à-dire des données ; le moteur de la reconstruction est en plus créé avec `hide_parameters=True` (`database.create_db_engine`). `GET /imports/money/last-result` rend une seule fois le résumé de la dernière reprise réussie (`take_last_result`, utile quand la page a été rechargée entre-temps), puis `204` sans corps ; ce résumé est aussi oublié au verrouillage (`security_state.lock` appelle `clear_last_result`, par un import local comme le balayage du déverrouillage). Cette route est déclarée avant les routes `/{batch_id}`. Au déverrouillage, `sweep_leftover_work_folders` supprime les copies `newmoney-mny-*` laissées dans le dossier temporaire du système (`mny_extract.sweep_leftover_copies`) et les anciens dossiers `money-*` du dossier d'imports (restes des versions qui dépaquetaient un `.nmx`).

**Titres.** Les tables `SP`, `TRN_INV`, `LOT` et `SEC_SPLIT` sont facultatives. Sans `TRN_INV`, `portfolio.status` vaut `absent` et les comptes sont repris comme avant. `mny_portfolio.plan_portfolio` ne touche pas à la base et ne lève pas d'erreur sur une donnée abîmée : l'argent est gardé (mouvement neutre `is_transfer` si son sens est inconnu), le nombre de parts est tenu par un relevé, et le cas va dans `issues` ou dans les raisons. `_native` n'écrit un achat ou une vente que si son effet sur les espèces est exactement celui de Money, au centime. `_RowLedger.summary` lève `ValueError` (422, rien n'est remplacé) si une ligne `TRN` n'est ni reprise, ni fusionnée, ni écartée. `mny_control` ne doit rien importer de `mny_portfolio`. Activités `TRN.act` lues : 1 achat, 2 vente, 3 dividende, 4 intérêts, 6 autre revenu, 7 frais, 8 remboursement de capital, 9 et 10 réinvestissement des dividendes et des intérêts (montant négatif, pas de ligne d'espèces, parts au coût du montant), 12 ajout et 13 suppression d'actions ; toute autre valeur est « Activité Money inconnue ». Une division est une ligne de `SEC_SPLIT` (`hss`, `cshrPre`, `cshrPost`, `dtRecord`) reliée à son titre par une ligne de `SP` sans cours dont `hss` la nomme : Money ne change ni le nombre de parts ni les lots, la reprise non plus, et `_report_splits` la signale dans `issues` pour chaque compte qui détient le titre (la ligne de `SP` va dans `prices_aside`, « Division de titre »). Codes 10 et division lus le 28/11/2026 sur le fichier d'essai. Essais : `tests/test_mny_portfolio.py`, dont le fichier inventé du 25/11/2026 (5 227,00).

### Pièges

- Un module ou un fichier non suivi par git manque dans le livrable (message "installation incomplète" au lancement) : commiter avant de construire.
- Lire les chemins de données à l'import (`database.DATA_ROOT`) fige le dossier pour la vie du processus ; ne copiez pas ces constantes ailleurs avant le choix du dossier.
- Un test qui ouvre le lanceur ou la route de choix du dossier doit passer par les fixtures de `tests/conftest.py` (réglages et dossier du code isolés).
- Le Python embarqué ne contient pas la bibliothèque `MSVCP140.dll` : `greenlet` (optionnel pour SQLAlchemy, non utilisé) peut ne pas s'importer sur un PC sans le runtime Visual C++ ; SQLAlchemy intercepte l'erreur et l'application n'utilise pas SQLAlchemy asynchrone ; cela n'a pas été essayé sur un tel PC.

## Distribution Mac

NovaCompte pour Mac est une application `.app` dans une image disque, pour Apple silicon et macOS 14 ou plus récent. Le fonctionnement du lanceur est dans [Architecture](architecture.md#lanceur-mac).

| Fichier | Rôle |
| --- | --- |
| `launcher/mac_launcher.py` | Verrou, port, serveur, redémarrage, arrêt. |
| `launcher/mac_window.py` | Fenêtre, page, téléchargements, impression, questions, Dock. |
| `launcher/mac_menus.py` | Barre de menus. Sans le menu Édition, Cmd+C et Cmd+V ne font rien. |
| `launcher/mac_navigation.py` | Adresses permises dans la fenêtre ; sans dépendance au Mac, testé partout. |
| `packaging/mac/starter.c` | Démarreur : Python tourne dans son processus, et le Mac affiche « NovaCompte ». |
| `packaging/mac/build_mac.sh` | Construction, depuis un commit, mêmes règles que `build.ps1`. |
| `packaging/mac/check_app.py` | Utilise l'application construite comme une personne : ouverture, base, arrêt. |

### Construire sur un Mac

Il faut un Mac, `JAVA_HOME` sur un Temurin 21 et un Python avec les bibliothèques de `requirements.txt` :

```bash
packaging/mac/build_mac.sh HEAD /chemin/d/un/dossier/vide
```

Sans Mac : GitHub, Actions, « Mac », Run workflow (`.github/workflows/mac.yml`), avec le numéro de version pour une bêta (vide : celui de `VERSION`). L'image disque est dans les fichiers du passage, 7 jours. Rien n'est publié. GitHub abandonne une tâche qui attend un Mac depuis 15 minutes : relancez celle-là seule.

### Pièges du Mac

- **Tout ce qui touche la fenêtre se fait sur le thread principal** : `mac_window.run_on_main`. Un appel depuis un autre thread plante le processus.
- Une exception qui sort d'un appel de macOS arrête l'application : chaque méthode appelée par macOS passe par `_protected`.
- Une réponse attendue par macOS (`decisionHandler`) se donne une fois et une seule : `_Once`.
- Ne jamais ouvrir puis fermer le fichier de la base dans le processus qui l'utilise : sur Mac, cela lâche les verrous de SQLite.
- `time.monotonic` s'arrête pendant la veille : pour un délai de sécurité, prendre `backend/security/clock.py`.
- Rien ne s'écrit dans `NovaCompte.app` après la construction : sa signature deviendrait fausse et macOS refuserait de l'ouvrir.
- Un test de système utilise `platforms.is_mac()`, pas `os.name` : le serveur Docker est sous Linux.
- Un nom de fichier accentué a deux écritures possibles : comparer après `unicodedata.normalize`.

## Publication du code source

### Licences

Le logiciel est sous AGPL-3.0 (`LICENSE`, texte officiel inchangé). Les composants d'autres auteurs sont dans `packaging/licences_tierces.json` (saisis à la main, licence lue) et `packaging/licences_embarquees.json` (bibliothèques contenues dans un composant, relevées par le script).

1. Après un changement de bibliothèque Python (voir « Mettre à jour les bibliothèques ») : `python packaging/third_party.py --collect`, puis `--write`.
2. Après un changement de Mermaid : dans un dossier vide, `npm install mermaid@<version> --package-lock-only`, puis `third_party.py --collect --npm-lock <dossier>/package-lock.json`, puis `--write`.
3. `python packaging/third_party.py --check` compare l'inventaire aux paquets installés (versions comprises). `build.ps1` le lance sur les bibliothèques qu'il vient d'installer (`--site-packages`) et s'arrête au premier écart.

Une licence absente de `ALLOWED_SPDX` bloque le contrôle : remplacer le composant, ou justifier l'ajout dans le code.

### Mettre à jour les bibliothèques

`requirements.txt` liste ce que le code importe ; `constraints.txt` fige la version de **chaque** bibliothèque installée, y compris celles tirées par les premières. Sans lui, l'image Docker et un `.venv` neuf prenaient la dernière version du jour, jamais testée.

1. Dans un environnement à part, installer la nouvelle version : `pip install -r requirements.txt -c constraints.txt` après avoir modifié les deux fichiers (retirer de `constraints.txt` les lignes que `pip` doit recalculer, puis y reporter le résultat de `pip freeze`).
2. `pip-audit -r constraints.txt --no-deps --disable-pip` signale les failles publiées (outil à installer à part, non livré).
3. Lancer la suite complète, tests du navigateur compris, avec ces versions, puis relire les licences des bibliothèques changées (ci-dessus).

`tests/test_constraints.py` échoue si une bibliothèque livrée n'est pas figée, ou si une version diffère entre `constraints.txt`, `requirements.txt` et l'inventaire des licences.

### Page vitrine (`site/`)

La page de présentation publique tient dans `site/` : `index.html`, `style.css`, la police Inter avec sa licence et le logo (`assets/`), les captures (`captures/`). GitHub Pages sert ce dossier tel quel à l'adresse <https://novacompte.github.io/NovaCompte/> : `.github/workflows/pages.yml` le publie à chaque envoi de `main` qui touche `site/`. Aperçu local : `python -m http.server 8790 --bind 127.0.0.1` dans `site/`.

- La page ne charge rien depuis un autre site (ni script, ni police, ni image) : elle promet l'absence de mesure d'audience. Seuls les liens `<a>` mènent au dépôt GitHub. `tests/test_site.py` le vérifie, avec la présence des fichiers cités, les ancres, les textes alternatifs et le poids des images (400 Ko au plus).
- Les captures sont l'application réelle sur la base de démonstration inventée : `python -m pytest tests/e2e/test_e2e_vitrine_captures.py -m captures` les refait toutes (fenêtre de 1440 × 900, mode discret coupé). À relancer après un changement visible, pour que la page ne montre jamais une ancienne version. L'aperçu d'import est une copie de l'image du guide (`frontend/assets/aide/connexion-bancaire/import-apercu.png`).
- La vidéo de présentation (`site/video/` : MP4, sous-titres `.vtt`, image d'attente) est servie par la page elle-même, jamais par un site de vidéos, et ne se charge qu'au clic (`preload="none"`). Ses sources sont hors de ce dépôt ; après un nouveau montage, recopier le MP4 sans sous-titres incrustés et convertir le `.srt` en `.vtt`.
- Moteurs de recherche : l'en-tête de la page donne son adresse officielle (`canonical`) et la carte affichée quand on partage le lien (`og:`). `sitemap.xml` se déclare à la main dans Google Search Console, propriété « Préfixe de l'URL » `https://novacompte.github.io/NovaCompte/`. Le fichier `google79275e27f74eb671.html` prouve à Google que le site est à nous : ne pas le supprimer, même après la validation. Le `robots.txt` n'est lu qu'à la racine du domaine, que ce dépôt ne sert pas : il est dans le dépôt public [novacompte.github.io](https://github.com/NovaCompte/novacompte.github.io), avec un renvoi de la racine vers la page. Si l'adresse change, la changer dans l'en-tête, le plan du site et `tests/test_site.py`.
- Chaque promesse de la page doit se retrouver dans le guide utilisateur. Les liens vers le dépôt visent `github.com/novacompte/novacompte`.

### Notes de version publiques

La page Releases de GitHub reçoit un texte écrit pour un inconnu, une page par version dans `docs/notes-de-version/` (`modele.md` à copier, règles dans `README.md`). `docs/changelog.md` reste le journal complet, écrit pour l'équipe, jamais collé tel quel.

- `python packaging/notes_version.py X.Y.Z` contrôle la page : titre, sections et leur ordre, introduction, numéros du suivi, empreintes de commit, mots de développeur, anciens noms, noms techniques à tirets bas, emoji, tiret cadratin, puces de plus de 60 mots, textes de remplacement des images, liens absolus qui visent le repère `vX.Y.Z` et un fichier présent du dépôt.
- Avec `--dist <dossier>`, il remplace la marque `<!-- empreintes -->` par le tableau des fichiers `.sha256` de cette version, écrits par `build.ps1` et `build_web.py`, et écrit `notes-X.Y.Z.md` dans ce dossier. La construction sur GitHub Actions passera ce fichier à `gh release create --notes-file`.
- `tests/test_notes_version.py` passe chaque page au contrôle, vérifie chaque règle sur un exemple, et exige la page de la version en cours dès que `VERSION` n'a plus de suffixe `-dev`.

## Mode serveur (image Docker)

Le même code tourne en service permanent sous Docker quand `NEWMONEY_MODE=server`. Vue d'ensemble, variables, middleware de proxy et jeton d'installation : [architecture](architecture.md#mode-serveur). Ici, comment construire et essayer l'image.

### Variables d'environnement

`NEWMONEY_MODE=server`, `NEWMONEY_DATA_DIR` (obligatoire ; `/data` par défaut dans l'image), `NEWMONEY_ALLOWED_HOSTS` et `NEWMONEY_TRUSTED_PROXIES` (adresses IP ou CIDR, séparés par des virgules, lus en mode strict : mettre l'adresse exacte du proxy, `192.168.1.10/24` est refusé ; une liste qui recouvre le bouclage est refusée au démarrage, vide veut dire aucun proxy cru et accès direct permis). Elles sont lues à chaque appel par `backend/server_mode.py`, jamais mises en cache : un test les pose avec `monkeypatch.setenv`. Sur une configuration fautive (dont un dossier de données où le processus ne peut pas écrire), `backend.serve` sort avec le code 2 et un message en français ; les réglages acceptés mais risqués (proxies ou hôtes vides, dossier qui n'est pas un point de montage) donnent un WARNING dans `docker logs`.

### Construire et essayer l'image

L'image se construit depuis une exportation propre du commit, pour que `data/`, `backups/`, `dist/` et le reste n'y entrent jamais (`.dockerignore` double la protection) :

```powershell
git archive HEAD | docker build -t newmoney:$(Get-Content VERSION) -
```

La construction télécharge l'image `eclipse-temurin:21.0.13_9-jdk-noble` et trois `.jar` sur Maven Central (étape `money` du `Dockerfile`, qui reprend les étapes et la liste de modules de `Add-MoneyRuntime`). Chaque `.jar` est contrôlé par `sha256sum -c` avant usage : une empreinte différente arrête la construction. Le résultat est copié en `/app/money` et `/app/licenses` (root, lisibles et exécutables par l'utilisateur 1000). `jlink` n'utilise pas `--strip-debug`, qui demande `objcopy` sous Linux.

Essai local, comme derrière le proxy (le pair de confiance est l'adresse du pont Docker ou de l'hôte) :

```powershell
docker run -d --name nm-essai --restart unless-stopped -p 8000:8000 -v nm-essai-data:/data `
  -e NEWMONEY_ALLOWED_HOSTS=localhost -e NEWMONEY_TRUSTED_PROXIES=<adresse du pair> newmoney:<version>
docker logs nm-essai   # cherche « Jeton d'installation NovaCompte »
```

`--restart unless-stopped` est indispensable : après une restauration ou un changement qui demande un redémarrage, le processus s'arrête et Docker le relance. Un volume nommé (comme `nm-essai-data`) appartient déjà à l'utilisateur 1000 de l'image ; un dossier monté de l'hôte (`./data:/data`) doit exister avant le premier démarrage et lui appartenir : `mkdir -p data && chown 1000:1000 data`, sinon Docker le crée au nom de root et `backend.serve` refuse de démarrer (code 2, message avec la commande).

Contrôles faits à la livraison : jeton dans `docker logs`, création du mot de passe avec `X-Setup-Token` (200), base verrouillée après `docker restart` avec les données présentes, 403 pour un pair qui n'est pas le proxy alors que le conteneur reste `healthy`. `python packaging/docker/check_image.py <image>` refait seul les contrôles sans proxy, dans un conteneur et un volume jetables.

### Publier l'image

`.github/workflows/image.yml` publie `ghcr.io/novacompte/novacompte` à chaque repère `v*` poussé. Rien à lancer à la main pour une version.

```mermaid
flowchart LR
    T["Repère vX.Y.Z"] --> A["Machine Intel : construire, essayer"]
    T --> B["Machine ARM : construire, essayer"]
    A --> P["Un seul nom pour les deux processeurs : X.Y.Z, latest"]
    B --> P
    P --> V["Vérifier le téléchargement sans compte"]
```

- `packaging/build_image.py` construit depuis le commit, avec la liste de fichiers et le contrôle de données personnelles du paquet web. Un repère stable doit viser un commit dont `VERSION` porte le même numéro ; un repère `-beta.N` écrit son numéro dans l'image.
- `packaging/docker/check_image.py` se sert de l'image : jeton, mot de passe, catégorie, Java, puis nouveau conteneur sur le même volume, comme une mise à jour. Un échec sur un processeur bloque la publication pour les deux.
- `latest` suit la plus récente version stable : jamais une beta, ni une ancienne version corrigée après coup.
- Le registre garde aussi `X.Y.Z-amd64` et `X.Y.Z-arm64`, les deux moitiés de l'image : ne pas les supprimer.
- À la main (Actions, Image Docker, Run workflow) : sans repère, la tâche construit et essaie sans rien publier ; avec un repère existant, elle publie cette version.
- **Première publication seulement** : GitHub crée le paquet privé. Le rendre public dans la page du paquet, Package settings, Change visibility. Tant que ce n'est pas fait, la dernière étape échoue et le dit.
- La tâche n'utilise que des actions écrites par GitHub, car elle tient un jeton qui peut publier. `tests/test_packaging_image.py` le vérifie.

Le `compose.yaml` publié (`packaging/docker/`) garde le nom de projet, de service et de volume de celui du paquet web : ne pas les changer, sinon les utilisateurs ne retrouvent plus leurs données.

### Paquet web à donner

Pour qui veut construire la version web chez lui sans le dépôt : `python packaging/build_web.py` construit `NovaCompte-Web-<version>.zip` et son `.sha256`. Le zip contient un seul dossier, `NovaCompte-Web-<version>` : `INSTALLATION.md` (copie de `docs/installation-web.md`), `compose.yaml` et `.env.example` (modèles de `packaging/web/`), et `app/` (le `Dockerfile`, `.dockerignore`, `requirements.txt` et les fichiers que le `Dockerfile` copie, dont `tools/mny/MnyExtract.java` et `packaging/licenses` pour l'étape Java). Le destinataire a donc besoin d'internet à la construction. L'image n'est pas dans le zip : elle est construite chez le destinataire par `docker compose up -d --build`, ce qui garde le zip petit (quelques Mo) et valable pour tout processeur.

```powershell
python packaging/build_web.py                         # HEAD, version du fichier VERSION
python packaging/build_web.py --version 3.0.0-beta.16 # numéro du paquet, de l'image et de l'application
python packaging/build_web.py --ref <commit>          # un autre commit, branche ou tag
```

- Comme `packaging/build.ps1`, tout vient du commit (`git archive`, sans conversion des fins de ligne), jamais du dossier de travail : la commande liste les fichiers modifiés ou non suivis qui ne partent pas. Le dossier préparé passe par `packaging/check_clean.py` avant d'être zippé.
- Sortie : `%LOCALAPPDATA%\NewMoney-build\dist`, ou `dist\beta` du dépôt pour une version beta, ou `<dossier>\dist` avec `--out-dir <dossier>`.
- Le `compose.yaml` du paquet diffère de `packaging/docker/compose.yaml` sur un point : il construit l'image (`build: ./app`) au lieu de la télécharger. Les deux fixent le nom du projet (`name: newmoney`) et rangent les données dans un volume nommé `newmoney-data` au lieu d'un dossier monté. Le volume appartient déjà à l'utilisateur 1000 (pas de `chown`), évite une base SQLite sur un dossier Windows partagé avec Docker Desktop, et garde son nom quand une nouvelle version est dézippée dans un autre dossier. Les deux variables sont lues dans `.env` par interpolation, avec une valeur vide par défaut : sans `.env`, le service répond en HTTP direct, par l'adresse IP.
- La commande pose le repère local `deploye/web` sur le commit empaqueté (voir la fin de [Mettre à jour le serveur](#mettre-a-jour-le-serveur)).
- `tests/test_packaging_web.py` construit le paquet depuis un dépôt d'essai (contenu, version, fins de ligne, refus d'une base) et vérifie que `APP_FILES` couvre chaque `COPY` du `Dockerfile` : un fichier ajouté à l'image doit l'être aussi au paquet. Aucun test ne demande Docker ; la construction de l'image depuis le zip s'essaie à la main.

### Mettre à jour le serveur

Une version de test ne s'arrête pas à l'installateur Windows : l'instance du serveur se met à jour dans la foulée. L'image est construite sur le serveur lui-même, depuis le commit voulu, sans registre :

```powershell
ssh root@<serveur> "docker tag newmoney:<version> newmoney:<version>-<ancien commit>"
git archive <commit> | ssh root@<serveur> "docker build -t newmoney:<version> -"
```

`<version>` est le contenu de `VERSION` dans ce commit, et la valeur de `NEWMONEY_VERSION` dans le `.env` de la pile. Le `docker tag` garde l'image en service sous un second nom : sans lui, reconstruire le même tag la laisse sans nom, et le retour arrière devient pénible. Construire ne coupe rien, l'ancien conteneur tourne encore.

Puis, sur le serveur, dans le dossier de la pile :

```bash
docker compose stop
mkdir -p sauvegardes-maj/<date>-avant-<version> && cp -a data/data/newmoney.db data/data/newmoney.keys.json sauvegardes-maj/<date>-avant-<version>/
docker compose up -d
docker compose ps          # attendre "healthy"
```

La copie se fait conteneur arrêté, pour que le fichier de la base soit complet ; les deux fichiers sont chiffrés. Elle sert quand la base est verrouillée : l'outil MCP `create_backup` répond alors 423 et personne ne peut lancer une sauvegarde depuis l'application. Base déverrouillée, une sauvegarde nommée depuis Options > Sauvegardes (ou `create_backup`) reste préférable, en plus. Une migration de base faite par la nouvelle version ne se défait pas : le retour arrière est l'ancien tag dans `.env`, `docker compose up -d`, et au besoin la copie.

Contrôles après la mise à jour : `GET /health` en 200 avec `server_mode: true`, `GET /security/status` (`locked` tant que personne n'a ressaisi le mot de passe), la page d'accueil contient bien la nouveauté attendue, l'accès direct au port répond 403. L'adresse du serveur, le dossier de la pile et le journal des interventions sont dans le dépôt HOMELAB (`02-SERVICES/docker/newmoney/README.md`).

Enfin, poser le repère local du serveur : `git tag -f -a deploye/serveur -m "<version>, mis à jour le <date>" <commit>`. Ce tag est déplacé à chaque mise à jour et n'est jamais poussé : `git log --oneline deploye/serveur..main` dit alors quels commits manquent au serveur. Le repère du dernier exe (`deploye/exe`) est posé tout seul par `packaging/build.ps1`, celui du paquet web (`deploye/web`) par `packaging/build_web.py`.

### Pièges

- Le conteneur est sans `curl` : le contrôle de santé est une requête Python depuis le bouclage, seule exception du middleware de proxy.
- Ne jamais mettre `127.0.0.1` dans `NEWMONEY_TRUSTED_PROXIES` : un proxy de bouclage garderait l'adresse du serveur lui-même pour client.
- Le jeton d'installation n'existe qu'en état `setup`. Une base en clair déposée dans le volume (état `convert`) n'est pas convertible : migrer par export complet.

### Tests du mode serveur

`tests/test_server_mode.py` (configuration), `test_proxy_middleware.py` (proxy de confiance, `X-Forwarded-For`, `/health`), `test_server_mode_guard.py` (hôtes, cookie `Secure`), `test_setup_token.py` (jeton), `test_server_mode_routes.py` (routes refusées, redémarrage), `test_mcp_server_mode.py` (hôtes du SDK, `import_analyze`), `test_frontend_server_mode.py` (interface) et `test_docker_files.py` (fichiers Docker, sans Docker) et `test_server_mode_e2e.py` (requête complète à travers le proxy : cookie `Secure`, `X-Forwarded-For` forgé refusé). Ils posent les variables avec `monkeypatch` et passent par `TestClient` ; aucun ne demande Docker. L'essai de l'image se fait à la main, comme ci-dessus.

## Tests

- `python -m pytest` lance tout ; `python -m pytest tests/test_pivot.py -q` un seul fichier ; `-k nom` un seul test.
- `tests/conftest.py` redirige, pour chaque test, la base et les dossiers `data/`, `backups/`, `imports/` vers un dossier temporaire, et déverrouille l'application avec une clé de test (voir [Sécurité et chiffrement](#securite-et-chiffrement)). Aucun test ne touche les vraies données : `NEWMONEY_SETTINGS` est redirigée vers un dossier temporaire (jamais le vrai `%APPDATA%\New Money\settings.json`) et `data_folder.legacy_root` vers un dossier vide (le vrai dossier du code n'est jamais migré). Les tests du lanceur n'ouvrent ni fenêtre Edge ni icône réelle.
- `tests/fast_database.py` évite d'attendre l'écriture physique sur le disque à chaque enregistrement d'une base de test : sans lui, une suite lancée en parallèle passe son temps à attendre. Le code de l'application n'est pas concerné.
- Les routes se testent avec `TestClient(app)`, les outils MCP avec `mcp.Client(mcp_server)` (voir `tests/test_mcp_tools_read.py`).
- `tests/test_docs_sync.py` vérifie que la documentation suit le code (voir [Documentation](#documentation)).

### Tests de bout en bout (Playwright)

`tests/e2e/` pilote un vrai navigateur sur un vrai serveur. Une fois par lancement, `conftest.py` :

1. construit la base de démonstration (`scripts/make_demo.py` : foyer inventé, deux ans d'opérations, règles, états) et la restaure dans un dossier temporaire par la route du premier lancement ;
2. y ajoute des titres inventés par l'API (`tests/e2e/seed.py` : PEA et compte-titres, actions, ETF, fonds au coût inconnu, obligation cotée en %, fonds en euros, dividendes, vente partielle, titre vendu en entier) ;
3. lance `tests/e2e/serve_offline.py`, le serveur coupé d'internet : `market_data` y répond avec les réponses enregistrées de `tests/fixtures/market` (Yahoo, Euronext), donc les mêmes résultats à chaque passage, et `bank_api` avec un Enable Banking simulé (`fake_enable_banking` : application, banques, comptes et opérations inventés) ;
4. ouvre Edge s'il est installé (rien à télécharger), sinon le Chromium de Playwright (`python -m playwright install chromium`). `NEWMONEY_E2E_BROWSER=webkit` prend à la place le moteur de Safari, celui de la fenêtre du Mac (`python -m playwright install webkit`).

Chaque test a son propre contexte de navigateur, déjà déverrouillé. Il échoue sur toute erreur JavaScript, toute erreur écrite dans la console et toute réponse 500 ou plus du serveur ; un test qui attend une erreur du serveur la déclare avec la fixture `allow_console_errors`. Les tests qui saisissent des données travaillent sur un compte neuf (`fresh_account`) et sur des titres qu'aucun autre test ne crée : l'ordre des tests ne change rien. Un test qui verrouille NovaCompte repasse la nouvelle session aux suivants.

Sans Playwright ni navigateur, tout le dossier est sauté. `python -m pytest tests/e2e` les lance seuls (environ 2 minutes), `python -m pytest -m "not e2e"` lance tout le reste sans eux. Playwright est dans `requirements.txt` pour le développement, mais pas dans l'application installée (filtre de `packaging/build.ps1`). Pour regarder un test se dérouler : `PWDEBUG=1 python -m pytest tests/e2e/test_e2e_placements.py -k achat`.

**Couverture du JavaScript.** `pytest-cov` ne voit que le Python, et beaucoup de tests de l'interface cherchent seulement un texte dans la source. `tests/e2e/js_coverage.py` mesure ce que les tests du navigateur exécutent vraiment : donner un dossier vide dans la variable `NOVACOMPTE_JS_COVERAGE`, lancer `python -m pytest tests/e2e`, puis `python -m tests.e2e.js_coverage <dossier>`. Le tableau donne, par fichier, la part des lignes exécutées et les plus longues fonctions jamais appelées.

Les captures d'écran du guide (`frontend/assets/aide/`, citées dans `docs/guide-utilisateur.md` en `/static/assets/aide/...`) sont produites par des tests marqués `captures`, sautés sauf si on les demande : `python -m pytest tests/e2e/test_e2e_bank_sync_captures.py -m captures` refait celles de la connexion bancaire, sur la base de démonstration et l'Enable Banking simulé, fenêtre de 1200 px de large, mode discret coupé. `tests/test_help_images.py` vérifie que chaque image citée existe, est servie, a un texte alternatif, et ne dépasse ni 1200 px de large ni 400 Ko. Les captures du site d'Enable Banking se prennent à la main ; leur place est marquée dans le guide par un commentaire `<!-- capture Enable Banking : <nom>.png -->`.

## Recettes

### Ajouter une route

1. La logique dans un service (`backend/services/`), avec docstring et `ServiceError` pour les erreurs métier.
2. La route dans le routeur du domaine (elle est protégée d'office par la garde de `backend/security/guard.py` : session valide exigée, sauf pour les chemins de `FREE_PATHS`, qui ne connaît que des chemins exacts et n'est à compléter que pour une route qui doit répondre verrouillée ; une route propre au PC porte aussi `Depends(refuse_in_server_mode)`), ou un nouveau `APIRouter(prefix=..., tags=[...])` inclus dans `backend/main.py`.
3. Les schémas Pydantic dans `backend/schemas.py` si besoin.
4. Un test d'API.
5. `python scripts/gen_docs.py` pour mettre à jour la liste des routes.

### Ajouter un outil MCP

1. La logique dans un service, réutilisée telle quelle.
2. Dans `register_tools` (`backend/mcp/tools.py`), un `@server.tool(name=..., description=...)`. La description, en français, est ce que Claude lit pour décider d'appeler l'outil : dites quand l'utiliser et ce qu'il renvoie.
3. Ajouter le nom dans `TOOL_KINDS` (`lecture` ou `écriture`). Respecter le principe : Claude ne catégorise pas de lui-même, ne supprime jamais un compte et ne détruit rien sans demande explicite de l'utilisateur. Les outils qui suppriment sont comptés : `delete_transactions`, `delete_portfolio_operations` et `delete_rule` (accord dans la conversation, sauvegarde de la base avant), `delete_category` (seulement une catégorie que plus rien n'utilise), et les états sauvegardés et blocs du tableau de bord, qui ne contiennent que des réglages (`delete_saved_report` refuse un état qu'un bloc affiche). Deux tests gardent cette frontière (`test_no_delete_tool_exposed_for_accounts`, `test_no_rule_activate_or_apply_tool`).
4. Un test avec `mcp.Client`, puis `python scripts/gen_docs.py`.

Entrées des outils : un argument que l'outil ne déclare pas, à toute profondeur, fait échouer l'appel et il est nommé (`backend/mcp/argument_check.py`), car le SDK l'ignorerait en silence. Un paramètre qui reçoit un objet est donc typé par un modèle pydantic, pas par `dict`. Les montants enregistrés sont finis et bornés (`Money`, `backend/schemas.py`).

### Ajouter un onglet

1. Un bouton dans `.tab-bar` (sur une seule ligne, avec son icône et son libellé dans `.nav-text`) et un panneau `section.tab-panel` dans `index.html`, construit selon [Structure d'une page](#structure-d-une-page).
2. Un fichier `frontend/js/<onglet>.js` qui s'initialise sur `DOMContentLoaded` et charge ses données dans `window.onTabShown("tab-<onglet>", ...)`, et sa balise `<script>` après `tabs.js`.
3. Un bouton d'aide dans `.page-title` : `<button type="button" class="help-link" data-help="guide-utilisateur#<ancre>" title="Aide" aria-label="Aide sur cet onglet">` contenant l'icône `circle-help`.
4. Une section `## Onglet <Nom>` dans le guide utilisateur ; l'ancre du bouton doit être celle de ce titre.
5. Les tests de `tests/test_frontend.py` et `tests/test_docs_sync.py` doivent passer.

### Changer d'agrégateur bancaire

Seul `backend/services/bank_api.py` connaît Enable Banking : c'est le seul fichier à réécrire.

1. Garder la classe `BankApi(app_id, key_pem)` et ses méthodes (`application`, `banks`, `start_authorization`, `create_session`, `session`, `close_session`, `balances`, `transactions`), ainsi que `normalize_key`, `parse_return_url`, `fetch_logo` (à adapter à l'hôte des logos du nouvel agrégateur) et les deux erreurs `BankApiRefused` et `BankApiUnavailable` (jamais 401 ni 423, que l'interface prend pour un verrouillage).
2. Traduire les réponses du nouvel agrégateur dans la forme rendue aujourd'hui (banque : `name`, `country`, `maximum_consent_validity`, `beta`, `logo` ; session : `session_id`, `access.valid_until`, `accounts` avec `uid`, `identification_hash`, `cash_account_type` ; opérations au format lu par `bank_statement.py`). `bank_sync.py`, `bank_statement.py`, les routes et l'interface ne changent pas.
3. Adapter les tests de `bank_api` (`httpx.MockTransport`, aucun appel réseau), puis vérifier que ceux de `bank_sync` et de `bank_statement` passent sans retouche.

### Ajouter une migration

1. Modifier le modèle dans `backend/models.py`.
2. Si des bases existantes doivent changer, écrire `migrate_<sujet>(engine)` dans `backend/database.py` : détecter le besoin, ne rien faire sinon, préserver les données, refuser une migration interrompue. L'appeler dans `init_db` avant `create_all`. Une migration qui reconstruit une table (SQLite ne sait pas retirer un `NOT NULL`) écrit son `CREATE TABLE` en clair, figé, au lieu de le tirer du modèle SQLModel : une colonne ajoutée plus tard au modèle ne doit pas changer ce que fait une ancienne migration (voir `_RULES_TABLE_WITH_TRANSFER_TARGET`).
3. Ajouter 1 à `SCHEMA_VERSION` (`backend/database.py`), pour toute table modifiée ou ajoutée, toute migration, tout changement de sens d'une donnée enregistrée : c'est ce qui fait refuser la base par une version plus ancienne de NovaCompte. Reporter le nouveau numéro et l'empreinte dans `SCHEMA_FINGERPRINTS` (`tests/test_schema_version.py` ; le message du test donne l'empreinte), sans toucher à la ligne d'un numéro déjà publié.
4. Un test de migration sur une base à l'ancien format (voir `tests/test_migration_*.py`).
5. `python scripts/gen_docs.py` pour le schéma.

## Documentation

- Tout module, classe ou fonction, nouveau ou modifié, a sa docstring (Python, en anglais) ou son commentaire JSDoc. Un changement visible met à jour le guide utilisateur dans le même commit.
- Les blocs `<!-- AUTO:... -->` de `architecture.md` sont générés par `scripts/gen_docs.py`.
- `tests/test_docs_sync.py` échoue si un bloc est périmé, si un document manque, contient un tiret cadratin, ou si un bouton "?" pointe vers une ancre absente.
- Les documents de l'onglet Aide sont déclarés dans `help_docs.DOCS`, leurs versions anglaises dans `ENGLISH_DOCS`.

## Ce qui est à venir

- Écran de confirmation des virements probables.

Limites connues à garder en tête :

- Supprimer un compte ne supprime pas ses transactions : SQLite n'applique pas les clés étrangères sans `PRAGMA foreign_keys`, et rien ne les nettoie aujourd'hui.
- Les libellés de l'interface sont sans accents ("Categories", "Regles") : plusieurs tests les citent tels quels.

## Versions

Le fichier `VERSION`, à la racine, contient la seule source du numéro de version (`MAJEUR.MINEUR.CORRECTIF`, suffixe `-dev` pendant le développement). `backend/version.py` le lit une fois ; `GET /health` le renvoie (`{"status": "ok", "version": "2.1.0-dev", "app": "new-money"}`) et l'interface l'affiche en bas du menu et dans Options > A propos. `docs/changelog.md` décrit chaque version en français (Ajouts, Corrections) ; un test vérifie qu'il a une section pour la version en cours.

Publier une version :

1. Passer `VERSION` de `X.Y.Z-dev` à `X.Y.Z`, et dater la section `## [X.Y.Z]` de `docs/changelog.md`.
   Écrire aussi la page publique `docs/notes-de-version/X.Y.Z.md` (voir [Notes de version publiques](#notes-de-version-publiques)) : `tests/test_notes_version.py` l'exige dès que `VERSION` n'a plus de suffixe `-dev`.
2. Commiter sur `main`, puis poser le repère : `git tag -a vX.Y.Z -m "NovaCompte X.Y.Z"`.
3. Ouvrir la version suivante : `VERSION` à `X.Y+1.0-dev` et nouvelle section `## [X.Y+1.0] - en cours` dans `docs/changelog.md`.
4. Construire les livrables (`packaging\build.ps1`, voir [Construire](#construire)) : leurs noms portent la version. Le numéro de version est lu dans `VERSION` du commit construit (`HEAD` par défaut) : commiter puis reconstruire après tout changement. Pour une version de test, `-Version X.Y.Z-dev.<nom>` donne son numéro à la construction sans toucher au dépôt.
   Pour une version publique, `python packaging/notes_version.py X.Y.Z --dist <dossier des livrables>` écrit `notes-X.Y.Z.md` à côté des fichiers, avec leurs empreintes SHA-256 : c'est le texte de la page Releases de GitHub.
5. Mettre à jour le serveur, version de test comprise : voir [Mettre à jour le serveur](#mettre-à-jour-le-serveur).

## Conventions pour agents IA

> **Règles strictes**
>
> - Ne jamais deviner une API, une version ou un nom de paquet : vérifier dans le code ou la documentation.
> - Toute logique métier va dans `backend/services/`. Une route REST ou un outil MCP ne fait qu'appeler un service.
> - Tout nouveau code a sa docstring (anglais) ou son JSDoc. Tout changement visible met à jour `docs/guide-utilisateur.md` ; tout changement de modèle, de route ou d'outil MCP met à jour `docs/architecture.md` ou ce document, puis `python scripts/gen_docs.py`.
> - Documents en français, titres `#` uniquement, Mermaid pour les schémas, ni emoji ni tiret cadratin.
> - Claude via MCP ne supprime aucun compte et ne catégorise pas de lui-même : il propose. Il ne corrige ou ne supprime des opérations, des mouvements de titres ou une règle qu'à la demande explicite de l'utilisateur, après une sauvegarde. Il gère directement les états sauvegardés et les blocs du tableau de bord.
> - Jamais d'accès aux vrais dossiers `data/`, `backups/`, `imports/` dans un test ; `conftest.py` s'en charge.
> - Avant de dire qu'une tâche est finie : `python -m pytest` passe en entier.
>
> **Points d'entrée par tâche**
>
> | Tâche | Commencer par |
> | --- | --- |
> | Import, formats de fichier | `services/import_dispatch.py`, puis `bank_import.py` ou `qif_money_import.py` |
> | Catégorisation | `services/categorizer.py`, `services/rules_service.py`, `services/classifier.py`, `services/suggestions_service.py`, `frontend/js/rules.js` |
> | Virements | `services/transfer_matcher.py`, `routers/transfers.py` |
> | Annulation d'import, pointage, rapprochement, bénéficiaires | `services/imports_service.py`, `services/reconciliation.py`, `services/payees.py`, `frontend/js/reconcile.js`, `frontend/js/payees.js` |
> | États | `services/pivot.py`, `services/periods.py`, `services/net_worth.py`, `services/net_worth_daily.py`, `frontend/js/reports.js`, `frontend/js/pivot.js`, `frontend/js/networth-daily.js`, `services/review.py`, `frontend/js/review.js` |
> | Outils Claude | `backend/mcp/tools.py` (`register_tools`, `TOOL_KINDS`) |
> | Schéma de base | `backend/models.py`, `backend/database.py` (migrations) |
> | Interface | `frontend/index.html`, `frontend/css/style.css`, `frontend/js/ui.js`, `frontend/js/<onglet>.js`, `frontend/js/api.js` |
> | Aide | `services/help_docs.py`, `frontend/js/help.js`, `docs/` |
