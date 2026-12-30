# Guide utilisateur

Ce guide explique comment se servir de NovaCompte, onglet par onglet. Pas besoin de connaissances en informatique. Les mots en gras sont expliqués dans le [glossaire](#glossaire).

Pour installer et lancer le logiciel, voir [Installer et lancer NovaCompte](#installer-et-lancer-novacompte) ; le [document de démarrage](demarrage.md) donne le résumé et le lancement depuis le code source.

## Installer et lancer NovaCompte

Les sections suivantes décrivent NovaCompte sous Windows. Sur un Mac, lisez [Sur un Mac (bêta)](#sur-un-mac-beta) : l'installation, la fenêtre et l'arrêt y sont différents. Le reste du guide vaut pour les deux.

### Installer

Vous recevez deux fichiers au choix, sans rien d'autre à installer (ni Python, ni Java) :

- **`NovaCompte-Setup-<version>.exe`**, l'installateur. Double-cliquez dessus, choisissez votre langue (le français est proposé d'abord, voir [Affichage et densité](#affichage-et-densite)), puis suivez les écrans. Il n'a pas besoin des droits administrateur : NovaCompte s'installe pour vous seul. L'écran du dossier de destination propose `%LOCALAPPDATA%\Programs\NovaCompte` ; le bouton "Parcourir" permet d'en choisir un autre (par exemple sur le disque D:), et `NovaCompte` est ajouté au nom du dossier choisi. Le dossier doit être vide ou nouveau, et accessible sans droits administrateur : un dossier qui contient déjà d'autres fichiers, ou `C:\Program Files`, est refusé avec un message. Cet écran n'apparaît qu'à la première installation : une mise à jour s'installe dans le même dossier que la précédente. Il ajoute un raccourci "NovaCompte" dans le menu Démarrer et, si vous laissez la case cochée, sur le bureau. À la fin, la case "Lancer NovaCompte" ouvre le logiciel tout de suite.
- **`NovaCompte-<version>.zip`**, la version à décompresser. Décompressez le dossier `NovaCompte` où vous voulez, puis double-cliquez sur `NovaCompte.bat` à l'intérieur. Une fenêtre noire apparaît un instant, puis NovaCompte s'ouvre. Rien n'est ajouté au menu Démarrer : créez vous-même un raccourci vers `NovaCompte.bat` si vous le souhaitez.

Pour mettre à jour, lancez simplement le nouvel installateur : il remplace le programme et ne touche pas à vos données. Fermez NovaCompte avant (menu de l'icône près de l'horloge, "Quitter") ; l'installateur essaie aussi de le fermer lui-même. Avec le zip : quittez NovaCompte, supprimez l'ancien dossier `NovaCompte` et décompressez le nouveau à sa place ; vos données, rangées dans un autre dossier, ne bougent pas.

### Avertissement de Windows (SmartScreen)

NovaCompte n'est pas signé numériquement : à l'ouverture de l'installateur, Windows peut afficher un écran bleu "Windows a protégé votre ordinateur". Il signale seulement que le fichier n'est pas signé et que Windows ne le connaît pas encore. Cliquez sur **"Informations complémentaires"**, puis sur **"Exécuter quand même"**. Ne le faites que pour un fichier dont vous connaissez la provenance.

### Premier lancement et choix du dossier

Au tout premier lancement, NovaCompte demande **où ranger vos données** : la base, ses sauvegardes et vos imports. Le dossier proposé est `NovaCompte` dans votre dossier Documents de Windows (OneDrive compris). Pour en choisir un autre, cliquez sur **"Parcourir..."** à côté du champ : la fenêtre "Rechercher un dossier" de Windows s'ouvre (on peut aussi y créer un nouveau dossier), et le dossier choisi s'inscrit dans le champ. Vous pouvez aussi coller un chemin complet. Si la fenêtre ne se voit pas, elle est peut-être derrière une autre : NovaCompte le signale si vous recliquez.

- Préférez un disque de cet ordinateur. Si vous indiquez un dossier sur un partage réseau, NovaCompte prévient : "Une base sur un partage réseau peut s'abîmer si la connexion coupe pendant une écriture. Préférez un disque de cet ordinateur et mettez vos sauvegardes sur le réseau." Vous pouvez quand même l'utiliser ("Utiliser ce dossier quand même"), ou en choisir un autre.
- Le dossier est créé s'il n'existe pas. S'il contient déjà une base NovaCompte (par exemple après une réinstallation ou un changement d'ordinateur), elle est reprise telle quelle, sans rien écrire par-dessus.
- Le dossier ne peut pas être à l'intérieur du dossier du programme : une réinstallation l'effacerait. NovaCompte le refuse.
- Si une base NovaCompte se trouvait déjà à côté du programme (cas de l'utilisation depuis le code source), la case "Déplacer ma base actuelle" la copie dans le nouveau dossier, vérifie chaque fichier, puis seulement la supprime de l'ancien emplacement. Arrêtez d'abord l'ancienne version de NovaCompte si elle tourne encore (`stop.bat` dans son dossier, ou fermez sa fenêtre noire) : tant qu'elle tient la base ouverte, le déplacement est refusé avec "Fermez l'ancien NovaCompte avant de déplacer vos données." et rien n'est touché.
- Si le dossier choisi contient déjà une base, la vôtre n'est pas déplacée : NovaCompte le signale ("Le dossier choisi contient déjà une base NovaCompte : elle est utilisée telle quelle.") et votre ancienne base reste à côté du programme.
- Après le déplacement, NovaCompte signale les fichiers non chiffrés arrivés dans le nouveau dossier avec vos données : extraction Money (`data\mny_extract`), relevés bancaires restés en clair (`data\import_cache` et `imports`), anciennes sauvegardes en clair (`backups`). Ils contiennent vos données en clair. Rien n'est supprimé d'office : supprimez-les vous-même une fois votre base vérifiée.

En haut de cet écran, "Français" et "English" changent la langue de NovaCompte. Le français est la langue de départ, sauf si vous avez choisi l'anglais dans l'installateur.

Une fois le dossier enregistré, NovaCompte redémarre en quelques secondes et affiche l'assistant du mot de passe (voir [Sécurité et mot de passe](#securite-et-mot-de-passe)). Le choix est gardé dans `%APPDATA%\New Money\settings.json`, en dehors du programme : mettre à jour ou réinstaller NovaCompte ne le change pas.

Le dossier choisi entre dans la liste de vos dossiers de comptes, sous un nom tiré du dossier sur le disque (voir [Plusieurs dossiers de comptes](#plusieurs-dossiers-de-comptes)) : vous pourrez en ajouter d'autres et le renommer.

Si le dossier choisi devient introuvable plus tard (disque externe débranché, partage réseau éteint), NovaCompte affiche "Le dossier de données est introuvable : <chemin>. Branchez le disque ou choisissez un autre dossier." et ne crée jamais de base vide à la place. Rebranchez le disque puis cliquez sur "Réessayer", ou cliquez sur "Choisir un autre dossier" : cela efface seulement le dossier retenu, sans toucher à la liste de vos dossiers de comptes. L'écran de choix du dossier propose alors, sous le champ, ceux de la liste qui sont déjà connus ("Ou ouvrez un de vos dossiers de comptes :"), et le même bloc figure sous "Réessayer" tant que le dossier manque.

### La fenêtre et l'icône

NovaCompte s'ouvre dans sa propre fenêtre (sans barre d'adresse ni onglets). Il place aussi une icône à côté de l'horloge. Un clic droit dessus propose "Ouvrir NovaCompte", "Verrouiller" et "Quitter" ; un simple clic ouvre la fenêtre.

Windows 11 range les nouvelles icônes dans la zone cachée : cliquez sur la petite flèche **^** à gauche de l'horloge, l'icône NovaCompte s'y trouve (son infobulle indique NovaCompte et l'adresse locale). Pour la garder visible, faites-la glisser de cette zone vers la barre des tâches, à côté de l'horloge. L'icône n'est pas indispensable : la fenêtre suffit pour travailler.

### Fermer la fenêtre : quitter ou réduire

Il n'y a pas de fenêtre noire à surveiller. **Quand vous fermez la fenêtre de NovaCompte (la croix), NovaCompte vous demande, quelques secondes plus tard, si vous voulez le quitter** :

- **Oui** : NovaCompte s'arrête.
- **Non** : NovaCompte est réduit dans la zone de notification, près de l'horloge. Il continue de tourner sans fenêtre ; un clic sur son icône rouvre la fenêtre. Le verrouillage automatique s'applique comme d'habitude : après le délai d'inactivité, le mot de passe est redemandé.
- **Annuler** (ou la croix de la question) : la fenêtre se rouvre.

La question n'apparaît qu'à la fermeture de la dernière fenêtre NovaCompte : fermer l'une de deux fenêtres, ou recharger la page, ne demande rien. La fenêtre de NovaCompte est une fenêtre de Microsoft Edge, qui ne peut pas poser cette question avant de se fermer : c'est pourquoi elle arrive juste après. Le bouton "Réduire" habituel de la fenêtre (le trait, en haut à droite) la range dans la barre des tâches, sans question.

Si l'icône près de l'horloge n'a pas pu s'afficher, il n'y aurait aucun moyen de revenir à un NovaCompte réduit : dans ce cas, fermer la fenêtre arrête NovaCompte une dizaine de secondes plus tard, sans question.

- NovaCompte ne s'arrête jamais en plein import ou en pleine conversion : il attend la fin de l'opération.
- Il s'arrête aussi si plus aucune fenêtre ne donne signe de vie pendant trois minutes (par exemple après une mise en veille de l'ordinateur).
- Quand Claude utilise NovaCompte (voir [Assistants IA](#assistants-ia)), l'arrêt est repoussé de cinq minutes après sa dernière question.
- "Quitter" dans le menu de l'icône arrête NovaCompte tout de suite, qu'il soit réduit ou non.

Si vous lancez NovaCompte alors qu'il tourne déjà, il ne démarre pas une deuxième copie : il ouvre une fenêtre sur celle qui tourne. NovaCompte utilise le port 8000 de cet ordinateur, ou le premier libre jusqu'au 8010.

### Désinstaller

Paramètres Windows > Applications > NovaCompte > Désinstaller. Le programme est supprimé, **vos données restent** : le dossier choisi au premier lancement (base, sauvegardes, imports, journaux) et le réglage `%APPDATA%\New Money\settings.json` ne sont pas touchés. Réinstaller NovaCompte plus tard retrouve donc votre base. Pour effacer définitivement vos données, supprimez vous-même ce dossier. Avec le zip, il n'y a rien à désinstaller : quittez NovaCompte et supprimez le dossier `NovaCompte` décompressé ; vos données restent de la même façon.

### Si NovaCompte ne démarre pas

Un message indique le problème (un autre programme occupe les ports 8000 à 8010, installation incomplète, démarrage impossible). Le détail est dans le journal `newmoney.log`, dans le dossier `logs` de votre dossier de données (ou dans `%APPDATA%\New Money\logs` tant qu'aucun dossier n'est choisi ou atteignable). Il ne contient aucun mot de passe.

### Sur un Mac (bêta)

NovaCompte existe aussi pour Mac, en **bêta** : les fonctions sont les mêmes que sous Windows, mais cette version est récente. Gardez une sauvegarde sur un autre disque (voir [Sauvegarde et restauration](#sauvegarde-et-restauration)). Il faut un Mac à puce Apple (M1 ou plus récent) et macOS 14 ou plus récent. Un Mac à processeur Intel ne convient pas.

#### Installer sur un Mac

1. Ouvrez le fichier `NovaCompte-<version>-mac.dmg`, puis glissez **NovaCompte** dans le dossier **Applications**.
2. Éjectez l'image disque "NovaCompte" dans le Finder.
3. Ouvrez NovaCompte depuis le dossier Applications. macOS refuse la première fois : NovaCompte n'est pas signé auprès d'Apple. Fermez le message sans mettre l'application à la corbeille.
4. Ouvrez **Réglages Système > Confidentialité et sécurité**, descendez jusqu'au message qui nomme NovaCompte et cliquez sur **"Ouvrir quand même"**. macOS demande une confirmation, et parfois votre mot de passe de session.

Ne le faites que pour un fichier dont vous connaissez la provenance. La question ne revient qu'après une mise à jour.

NovaCompte ne s'utilise pas depuis l'image disque : si vous l'ouvrez là, il demande d'abord d'être glissé dans Applications, puis s'arrête.

Pour mettre à jour : quittez NovaCompte (Cmd+Q), puis glissez la nouvelle version dans Applications et acceptez de remplacer l'ancienne. Vos données sont dans un autre dossier et ne bougent pas.

#### Où ranger ses données sur un Mac

Le dossier proposé est `NovaCompte` dans votre dossier personnel (celui qui porte votre nom, avec la petite maison dans le Finder). Ce n'est pas Documents : beaucoup de Mac envoient Documents et Bureau dans iCloud, qui peut retirer un fichier du disque pour gagner de la place. NovaCompte prévient si vous choisissez Documents, Bureau, iCloud Drive, OneDrive, Dropbox ou un disque du réseau. Vous pouvez quand même confirmer.

Un dossier de comptes passe d'un PC à un Mac et inversement : quittez NovaCompte, copiez le dossier entier, puis indiquez-le au premier lancement ou dans Options, "Ouvrir un dossier existant". L'export complet convient aussi (voir [Sauvegarde et restauration](#sauvegarde-et-restauration)).

#### Fermer ou quitter sur un Mac

| Geste | Effet |
| --- | --- |
| Bouton rouge ou Cmd+W | La fenêtre se cache. NovaCompte continue, et un assistant IA connecté aussi. |
| Clic sur l'icône du Dock | La fenêtre revient comme vous l'aviez laissée. |
| Cmd+Q, ou "Quitter" dans le Dock | NovaCompte s'arrête et verrouille vos données. |

NovaCompte ne pose donc pas la question "quitter ou réduire" et ne s'arrête jamais de lui-même. Le verrouillage après inactivité s'applique fenêtre cachée ou non, et le temps de veille du Mac compte. Si une saisie n'est pas enregistrée, Cmd+Q demande d'abord confirmation.

La barre de menus propose aussi "Verrouiller NovaCompte" (Cmd+L), "Actualiser" (Cmd+R) et la taille du texte (Cmd+plus, Cmd+moins, Cmd+0).

Chaque téléchargement (sauvegarde, export, fichier CSV, clé de secours) ouvre la fenêtre "Enregistrer" du Mac. Les liens vers un autre site, dont celui de votre banque, s'ouvrent dans votre navigateur habituel.

#### Désinstaller sur un Mac

Quittez NovaCompte, puis mettez-le à la corbeille depuis le dossier Applications. **Vos données restent** : votre dossier de comptes, et le réglage `~/Library/Application Support/NovaCompte`. Supprimez-les vous-même si vous voulez tout effacer.

#### Ce qui reste à vérifier sur un Mac

La version Mac est essayée automatiquement sur les Mac de GitHub (macOS 15 et 26). Une personne sur son propre Mac n'a pas encore confirmé :

- la première ouverture avec "Ouvrir quand même" ;
- macOS 14 ;
- l'installation de l'extension dans Claude Desktop pour Mac ;
- l'impression de la clé de secours sur une vraie imprimante ;
- la mise en veille d'un portable pendant une longue durée.

## Installer NovaCompte sur un serveur

Cette section s'adresse à qui veut NovaCompte en service permanent sur un serveur (par exemple un homelab sous Docker), consulté depuis plusieurs appareils : portable, poste fixe, tablette. L'installateur Windows reste valable et ne change pas ; le mode serveur est une autre façon de livrer le même logiciel.

### Ce qu'il faut

NovaCompte se télécharge prêt à l'emploi : un seul fichier, `compose.yaml`, suffit à Docker pour l'installer et le mettre à jour. La [procédure pas à pas](https://github.com/novacompte/novacompte/blob/main/docs/installation-web.md) couvre l'installation simple à la maison, sans reverse proxy : NovaCompte répond alors en HTTP sur le réseau local. Le reste de cette section décrit l'installation derrière un reverse proxy HTTPS.

- Une machine qui fait tourner Docker (processeur Intel, AMD ou ARM 64 bits), et le fichier [compose.yaml](https://github.com/novacompte/novacompte/blob/main/packaging/docker/compose.yaml) avec son `.env.example`.
- Un reverse proxy en HTTPS devant NovaCompte (par exemple Nginx Proxy Manager), qui transmet les en-têtes `X-Forwarded-For` et `X-Forwarded-Proto`.
- Dans le fichier `.env` : `NEWMONEY_ALLOWED_HOSTS` (le nom du site, par exemple `money.exemple.fr`) et `NEWMONEY_TRUSTED_PROXIES` (l'adresse exacte du reverse proxy, par exemple `192.168.1.10`, sans `/24`). Quand l'adresse du proxy est renseignée, il est seul à pouvoir parler à NovaCompte : tout accès direct est refusé, y compris depuis le réseau local.
- Rien à préparer pour les données : elles vont dans le volume Docker `newmoney-data`. Si vous préférez un dossier de la machine (`./data:/data` dans `compose.yaml`), créez-le **avant** le premier démarrage et confiez-le à l'utilisateur 1000 du conteneur : `mkdir -p data && chown 1000:1000 data`. Sinon Docker le crée au nom de root et NovaCompte ne peut pas y écrire.

Pour mettre à jour : faites un export complet, puis `docker compose pull` et `docker compose up -d`, ou le bouton équivalent de Portainer ou de votre NAS. NovaCompte est ensuite verrouillé jusqu'à ce que vous saisissiez le mot de passe.

Un conteneur n'a qu'**un seul dossier de comptes** : celui du volume. La liste des dossiers, la carte "Dossiers de comptes" et le lien "Changer de dossier" n'existent pas en mode serveur, et les jetons de Claude restent dans la base. Pour deux dossiers séparés, lancez deux conteneurs avec chacun son volume (voir [Plusieurs dossiers de comptes](#plusieurs-dossiers-de-comptes)).

### Si le site ne répond pas

Le journal du serveur se lit avec `docker compose logs newmoney`.

- NovaCompte s'arrête au démarrage, avec un message en français, seulement dans ces cas : une valeur illisible (par exemple `NEWMONEY_TRUSTED_PROXIES` avec une faute de frappe, ou une adresse suivie de `/24`), une adresse de bouclage (`127.0.0.1`) parmi les proxies, la variable `NEWMONEY_DATA_DIR` absente, ou un dossier de données où il ne peut pas écrire (le message donne la commande `chown`).
- « Adresse non autorisée » (erreur 400) sur toutes les pages : le nom tapé dans le navigateur n'est pas dans `NEWMONEY_ALLOWED_HOSTS`.
- « Accès direct refusé : passez par l'adresse du serveur » (erreur 403) : la requête n'arrive pas de l'adresse déclarée dans `NEWMONEY_TRUSTED_PROXIES`. Chaque ligne d'accès du journal donne l'adresse qui a appelé NovaCompte, juste avant la page demandée (par exemple `192.168.1.10:51234 - "GET / HTTP/1.1" 403`) : c'est l'adresse du proxy vue depuis le conteneur, à recopier dans `NEWMONEY_TRUSTED_PROXIES`.
- `NEWMONEY_TRUSTED_PROXIES` vide : NovaCompte accepte alors les accès directs en HTTP, sans proxy. Le journal le signale au démarrage par un avertissement ; à n'utiliser que pour un essai.
- Dossier de données introuvable (écran de verrouillage) : le volume n'est pas monté où l'indique `NEWMONEY_DATA_DIR`. Corrigez `compose.yaml` puis redémarrez le conteneur.

### Premier lancement : le jeton d'installation

Sur un serveur, n'importe quel appareil du réseau pourrait tenter de créer le mot de passe à la place du propriétaire. NovaCompte demande donc un **jeton d'installation**, affiché une seule fois dans le journal du serveur au premier démarrage :

1. Démarrez le conteneur, puis lisez le journal : `docker compose logs newmoney`. La ligne « Jeton d'installation NovaCompte : ... » donne le jeton.
2. Ouvrez l'adresse du site dans un navigateur. L'assistant du premier lancement demande le jeton avant de créer le mot de passe (ou de restaurer un export complet).
3. Le jeton cesse de servir dès que la base existe. Si vous le perdez avant, redémarrez le conteneur : un nouveau jeton est tiré.

Le reste de l'assistant (mot de passe, clé de secours) est celui décrit dans [Premier lancement](#premier-lancement). Il n'y a pas de choix du dossier de données : il est fixé par le serveur, et les écrans et boutons qui s'y rapportent sont masqués.

### Reprendre sa base d'un PC (migration)

Une seule fois, sans perte, par un export complet :

1. Fermez NovaCompte sur tous les PC.
2. Dans l'exe, faites l'**export complet** (base chiffrée, fichier de clés, imports récents).
3. Au premier démarrage du serveur, saisissez le jeton, puis choisissez « Restaurer un export complet » avec le mot de passe de l'export.
4. Comparez les soldes de quelques comptes avec ceux de l'exe.
5. **Renommez l'ancien dossier de données** (par exemple en ajoutant « - archive 2026-12 ») pour que l'exe ne le rouvre pas par habitude : deux bases qui évoluent chacune de leur côté ne se rejoignent plus. Ne le supprimez pas.

Une base non chiffrée (d'avant la 2.0.0) ne peut pas être convertie sur le serveur : l'écran de verrouillage le dit. Convertissez-la d'abord dans l'exe, puis passez par l'export complet.

### Utiliser le site depuis ses appareils

- Ouvrez l'adresse du site dans le navigateur de chaque appareil et saisissez le mot de passe : chaque appareil ouvre sa propre session.
- Dans Edge, le menu Applications, « Installer ce site comme application » crée un raccourci qui s'ouvre dans sa propre fenêtre, comme l'exe.
- **Le verrouillage est commun à tous les appareils.** Après un redémarrage du conteneur ou de la machine, NovaCompte est verrouillé jusqu'à ce que l'un des appareils saisisse le mot de passe. Le bouton « Verrouiller » et le délai d'inactivité valent pour tout le monde : verrouiller depuis la tablette verrouille aussi le portable, et l'activité sur un appareil repousse le verrouillage pour tous. Un appareil laissé sans activité pendant le délai redemande quand même le mot de passe, même si un autre reste actif.
- Les sauvegardes sont faites comme d'habitude, dans le dossier de données du serveur (le volume), chiffrées. Prévoyez la sauvegarde de ce volume.
- Le redémarrage demandé par NovaCompte lui-même est assuré par Docker (`restart: unless-stopped`) ; la page attend et revient.

### Connecter Claude au serveur

Dans Options > Assistants IA, activez l'interrupteur puis créez le jeton de chaque client, comme décrit dans [Assistants IA](#assistants-ia). Deux différences sur un serveur :

- **Claude Desktop** : « Télécharger l'extension » donne un fichier `.mcpb` dont l'adresse est celle du site (`https://.../mcp`). Installez-le dans Claude Desktop depuis son dossier de téléchargement et collez le jeton. Le bouton qui ouvre le dossier de l'extension n'existe pas sur un serveur.
- **Claude Code** : sa carte est dans le bloc replié « Mode avancé » en bas d'Options > Assistants IA. Le bouton « Connecter Claude Code » n'existe pas (le serveur n'a pas Claude Code). Créez le jeton `claude_code` : la commande `claude mcp add` à copier, avec l'adresse du site et le jeton, s'affiche ; lancez-la dans le terminal du poste où se trouve Claude Code.
- L'outil `import_analyze` de Claude ne lit pas les fichiers de votre PC : importez vos relevés par l'onglet Import.

## Premiers pas

1. Lancez NovaCompte avec son raccourci (voir [Installer et lancer NovaCompte](#installer-et-lancer-novacompte)) ; depuis le code source, c'est un double-clic sur `start.bat`. Au premier lancement, NovaCompte demande le dossier de vos données, puis un assistant vous fait choisir un mot de passe et vous remet une clé de secours à ranger ; ensuite, le mot de passe est demandé à chaque démarrage (voir [Sécurité et mot de passe](#securite-et-mot-de-passe)).
   Pour utiliser NovaCompte depuis un autre appareil de la maison (portable, téléphone), lancez `start.bat 0.0.0.0` : la procédure et les précautions sont dans le [document de démarrage](demarrage.md). Le premier lancement (création du mot de passe, ou reprise d'une base existante) se fait sur le PC lui-même : depuis un autre appareil, l'assistant répond "La création du mot de passe se fait depuis l'ordinateur qui fait tourner NovaCompte". L'autre appareil ouvre NovaCompte par l'adresse IP du PC ou par son nom (`http://<nom du PC>:8000`) ; toute autre adresse est refusée ("Adresse non autorisée").
2. Allez dans l'onglet **Catégories** et cliquez sur "Importer les catégories par défaut". Vous obtenez une liste complète de catégories de dépenses et de revenus, que vous pourrez modifier.
3. Allez dans l'onglet **Comptes** :
   - ajoutez les personnes de la famille ("Ajouter une personne") ;
   - ajoutez chaque compte bancaire ("Ajouter un compte") avec son propriétaire, son solde initial et sa date d'ouverture.
4. Allez dans l'onglet **Import** et importez vos relevés ou votre historique Microsoft Money. Pour reprendre tout Money en une fois, faites-le avant d'ajouter des comptes à la main : voir [Reprendre votre historique Microsoft Money](#reprendre-votre-historique-microsoft-money).
5. Vérifiez les opérations dans l'onglet **Transactions**, puis consultez vos chiffres dans **Tableau de bord** et **États**.

### Se repérer dans l'interface

Le menu à gauche donne accès aux pages du logiciel, que ce guide appelle des onglets : Tableau de bord, Transactions, États et Import pour le suivi courant, puis Comptes, Catégories et Règles pour l'organisation. Options et Aide sont en bas du menu.

- Le bouton en haut du menu le réduit à une colonne d'icônes, pour laisser plus de place aux tableaux. Un second clic le rétablit. Sur un écran étroit le menu est réduit d'office ; sur un téléphone il s'ouvre avec le bouton en haut à gauche.
- En bas du menu, "Thème sombre" (ou "Thème clair") change l'affichage. Votre choix est retenu ; sans choix, NovaCompte suit le réglage de votre ordinateur.
- En bas du menu, "Masquer les montants" (l'œil barré) floute tous les chiffres, sur tous les onglets : voir [Masquer les montants](#masquer-les-montants).
- L'adresse affichée par le navigateur suit l'onglet ouvert (par exemple `#transactions`) : recharger la page ou utiliser le bouton de retour du navigateur ne vous ramène pas au début.
- Les boutons d'une ligne (modifier, supprimer...) sont des icônes : laissez la souris dessus pour lire leur nom.
- Toute suppression demande une confirmation dans une fenêtre. La touche Échap ou "Annuler" la referme sans rien faire.
- Les montants s'affichent à la française : `1 234,50`. Les montants négatifs sont en rouge.
- Quand NovaCompte travaille (lecture des cours sur internet, sauvegarde, import, calcul d'un état...), une fine barre bleue défile en haut de la page et la zone qui se met à jour s'estompe. Pour les opérations longues, une petite étiquette en bas à droite dit ce qui se passe (par exemple « Lecture des cours en ligne... ») et affiche le temps écoulé après 8 secondes. Tant qu'elle est là, l'application n'est pas bloquée : attendez qu'elle disparaisse.

## Onglet Tableau de bord

Le tableau de bord. Il est fait de **blocs** que vous choisissez, rangez et dimensionnez vous-même. Deux sortes de blocs :

- les **blocs intégrés**, présents au départ :
  - "Patrimoine" : le patrimoine total (la somme des soldes des comptes ouverts, hors [comptes suivis à part](#compte-suivi-a-part)), avec sa variation sur le mois en cours et depuis le début de la courbe (un compte clôturé depuis garde son passé dans la courbe : en sortir l'argent n'est pas un gain) ;
  - "À faire" : opérations sans catégorie (les virements n'en font jamais partie, ni les comptes marqués "Exclure du total des non catégorisées"), virements probables à confirmer, virements en attente de leur contrepartie, alertes des [abonnements](#onglet-abonnements) suivis et paiements réguliers à examiner. "Voir ces transactions" et "Voir ces virements" ouvrent Transactions sur "Tous les comptes", filtré sur exactement les lignes comptées ; pour les virements probables, "Voir ces virements" ouvre la liste [Virements probables](#confirmer-les-virements-probables). Ce bloc ne s'affiche que s'il a quelque chose à signaler ;
  - "Évolution du solde" : le solde total sur les 12 derniers mois ;
  - "Top catégories du mois" : les 5 catégories où vous avez le plus dépensé ce mois-ci (les revenus, comme le salaire, n'y figurent pas ; virements entre comptes exclus), avec une barre proportionnelle à la plus grosse ;
  - "Par compte" et "Par personne" : les soldes (cliquer sur un compte ouvre ses opérations). "Par compte" affiche aussi le type de chaque compte et se trie d'un clic sur un en-tête : "Compte" (nom), "Type" ou "Solde". Un second clic inverse l'ordre ; le tri choisi est retenu d'une ouverture à l'autre ;
- les **blocs alimentés par un état** : un favori de l'onglet États, affiché en tableau ou en graphique.

Les soldes du tableau de bord sont ceux d'aujourd'hui : une opération datée dans le futur ne compte pas encore dans le patrimoine, "Par compte" ni "Par personne". La page Comptes, elle, affiche le solde avec toutes les opérations saisies.

Les montants de devises différentes ne sont jamais additionnés, car NovaCompte ne garde pas de taux de change. "Patrimoine total", sa courbe et "Top catégories du mois" portent sur les comptes en euros ; chaque autre devise a son propre chiffre ("Comptes en USD"). Si aucun de vos comptes n'est en euros, ces chiffres sont dans la devise de la plupart de vos comptes.

Les chiffres sont recalculés à chaque ouverture de l'onglet : après un import ou une saisie, revenir sur le tableau de bord suffit pour les voir à jour. Un bloc garde le réglage de son état, pas ses chiffres : un état sur "Année en cours" ou "12 derniers mois" avance tout seul avec le calendrier. Chaque bloc se charge séparément ; si l'un échoue, il affiche "Réessayer" et les autres restent lisibles.

Le titre d'un bloc alimenté par un état ouvre cet état dans l'onglet États, où vous pouvez le modifier et voir le détail des montants : la petite flèche à côté du titre le rappelle.

Un bloc affiché en tableau garde une hauteur limitée : quand le tableau est plus long, une barre de défilement apparaît à droite du bloc, et un bouton à double flèche "Afficher tout le tableau" apparaît dans son en-tête. Un clic déroule le tableau en entier, sans barre de défilement : la page défile pour le lire. Le même bouton, "Réduire le tableau", le ramène à sa hauteur limitée. Le choix est retenu pour chaque bloc, d'une ouverture à l'autre, sur cet ordinateur ou ce navigateur.

### Masquer les montants

Le bouton en forme d'œil, en haut à droite du tableau de bord (et "Masquer les montants" en bas du menu), floute tous les montants : quelqu'un regarde votre écran, vous partagez l'écran, vous êtes dans un lieu public. Les montants restent en place, flous et illisibles ; le reste (noms de comptes, catégories, dates) reste lisible.

- Le mode vaut pour tous les onglets : soldes et totaux des comptes, tuiles et tableaux du tableau de bord, colonnes Débit, Crédit et Solde des transactions, cellules et graphiques des états.
- Les graphiques sont floutés en entier, puisque leurs chiffres sont dessinés dans l'image.
- L'œil ouvert ("Afficher les montants") les rend lisibles à nouveau.
- Le choix est retenu : si vous fermez NovaCompte en mode masqué, il rouvre en mode masqué, sans montrer les chiffres au démarrage.
- Pour que les montants soient masqués à chaque déverrouillage, même si vous les aviez affichés la fois précédente, choisissez "Toujours masqués (mode discret)" dans Options > Affichage, liste "Montants au déverrouillage" : voir [Affichage et densité](#affichage-et-densite).
- Pour saisir un montant, cliquez dans sa case : elle redevient lisible tant que vous y écrivez.
- Les fenêtres de confirmation (suppression, changement de montant, ventilation) affichent toujours les montants : elles ne s'ouvrent que sur une action de votre part.

### Personnaliser le tableau de bord

Cliquez sur "Personnaliser", en haut à droite. Chaque bloc montre alors son rang et ses réglages. Chaque changement est enregistré tout de suite ; "Terminer" quitte ce mode.

- **Déplacer** : les flèches "Déplacer avant" et "Déplacer après" échangent le bloc avec son voisin. Les blocs se lisent comme un texte, de gauche à droite puis à la ligne : le rang (1, 2, 3...) fixe l'ordre, et la place à l'écran en découle. Un bloc passe à la ligne quand il ne tient plus dans la rangée.
- **Largeur** : "1/3", "1/2" ou "Pleine largeur". Pour qu'un bloc commence une nouvelle rangée, élargissez le précédent ou mettez-le en pleine largeur. Sur un écran étroit, les blocs prennent toute la largeur.
- **Affichage** (blocs alimentés par un état) : voir [Les affichages d'un état](#les-affichages-d-un-etat).
- **Solde de la période** (graphiques Barres, Courbe, Aire et Anneau) : cochée, la case ajoute sous les dates du bloc une ligne "Solde de la période +X €", le solde de toute la période de l'état (revenus moins dépenses). Pratique pour un graphique mois par mois, qui ne montre pas de total. Le réglage est enregistré avec le bloc.
- **Retirer** : la corbeille. Pour un bloc alimenté par un état, NovaCompte demande s'il faut aussi supprimer l'état ; "Garder l'état" le laisse dans l'onglet États. Un bloc intégré retiré se remet avec "Ajouter un bloc".

"Ajouter un bloc" propose trois sources :

- "Un état enregistré" : un de vos favoris ;
- "Un nouvel état" : donnez-lui un nom, une période, un sens, des lignes et des colonnes. L'état est créé en même temps que le bloc ; ses autres réglages (filtres, comparaison) se font ensuite dans l'onglet États ;
- "Un bloc intégré" : ceux qui ne sont pas déjà affichés.

### Les affichages d'un état

| Affichage | Ce qu'il montre | Condition |
| --- | --- | --- |
| Tableau | Le tableau croisé complet, avec ses totaux et son solde. | Aucune. |
| Barres | Barres empilées par période, ou barres horizontales des plus grosses lignes. | Aucune. |
| Courbe | Une courbe par ligne, dans le temps. | Colonnes par mois, trimestre ou année. |
| Aires | Comme la courbe, en aires empilées : l'épaisseur montre le poids de chaque ligne. | Colonnes par mois, trimestre ou année. |
| Anneau | La part de chaque ligne dans le total de la période. | Aucune. |
| Chiffre cle | Un total en grand (dépenses, revenus ou solde), et l'écart si l'état compare à une autre période. | Aucune. |
| Sankey | Les flux d'argent, voir [Diagramme de Sankey](#diagramme-de-sankey). | Lignes "Catégories (arbre)". |

Un graphique dessine une partie de l'état à la fois : les dépenses par défaut, ou les revenus (réglage du bloc en mode Personnaliser, ou liste à côté de l'affichage dans l'onglet États). Les barres ont un troisième choix, "Dépenses et revenus" : pour chaque période, les revenus montent en vert au-dessus de zéro, les dépenses descendent en rouge en dessous, et une courbe noire suit le solde (revenus moins dépenses) ; sans colonnes de période, une seule colonne "Total". La courbe a le même choix : une courbe verte pour les revenus, une rouge pour les dépenses (toutes deux positives, l'écart entre elles se lit directement) et le solde en pointillés, rempli en vert quand il est au-dessus de zéro et en rouge en dessous ; la ligne zéro est marquée. Les périodes où vous avez dépensé plus que vous n'avez gagné se voient d'un coup d'oeil. Au-delà de 8 lignes, les plus petites sont regroupées dans "Autres". Un écart défavorable (plus de dépenses, moins de revenus) est en rouge.

Si vous modifiez un état de sorte que l'affichage de son bloc ne convient plus (par exemple une courbe pour un état qui n'a plus de colonnes par mois), le bloc affiche le tableau et le signale. Choisissez alors un autre affichage.

### Diagramme de Sankey

Un dessin où l'épaisseur de chaque bande suit le montant. Trois formes, au choix dans le bloc :

- "Dépenses" : le total des dépenses, puis les catégories, puis les sous-catégories ;
- "Revenus" : les sous-catégories, puis les catégories, puis le total des revenus ;
- "Flux complet" : à gauche les catégories de revenus, au centre le "Total", puis les catégories de dépenses, l'épargne et ce qui reste, et enfin les sous-catégories de dépenses. Cette forme demande un état dont le "Sens" couvre dépenses et revenus.

"Profondeur" choisit entre les catégories seules et les catégories avec leurs sous-catégories. Dans le flux complet, les revenus s'arrêtent à la catégorie pour que le dessin reste lisible ; la forme "Revenus" en donne le détail.

Le Sankey reprend les filtres de l'état (période, comptes, personnes, catégories exclues, "Petite somme"). Les virements ne sont jamais comptés dans les catégories. Une bande trop fine pour porter un libellé lisible (quelques pixels) reste sans libellé, pour que les noms ne se chevauchent pas : survolez la bande pour lire son nom et son montant, ou augmentez "Petite somme" pour regrouper ces petits montants.

**L'épargne**, dans le flux complet, est ce que vous avez réellement mis de côté : le net des virements entre vos comptes du quotidien et vos comptes d'épargne. Un compte d'épargne est un compte dont la [disponibilité](#disponibilite) est "Épargne disponible", "Épargne bloquée" ou "Investissements" (onglet Comptes). Selon les cas :

- vous avez épargné : une bande "Épargne" part du Total ; "Reste sur les comptes" est ce qui n'a été ni dépensé ni viré ;
- vous avez repris de l'argent sur l'épargne : "Repris sur l'épargne" arrive à gauche ;
- vous avez dépensé plus que vos rentrées : "Puisé sur les comptes" arrive à gauche ;
- aucun compte n'a de disponibilité d'épargne, ou l'état filtre par catégorie, texte ou montant : le dessin montre seulement le "Solde" (revenus moins dépenses), et le bloc le dit.

Sous le dessin, le bloc signale ce qu'il n'a pas pu représenter : une catégorie dont le net est de signe contraire (des remboursements supérieurs aux dépenses, par exemple) ne peut pas être dessinée, elle est citée avec son montant. Il liste aussi les comptes sans disponibilité, à renseigner pour un calcul d'épargne fiable.

Les sauvegardes, auparavant en bas de cet onglet, sont dans l'onglet Options (voir [Sauvegarde et restauration](#sauvegarde-et-restauration)).

## Onglet Comptes

Les comptes sont regroupés par propriétaire, avec le total de chaque groupe. Chaque ligne montre le nom, le type, la **disponibilité**, l'établissement, le nombre d'opérations à classer et le solde actuel. Un groupe qui mêle plusieurs devises affiche un total par devise : elles ne sont jamais additionnées.

- Cliquer sur le nom d'un compte ouvre ses opérations dans l'onglet Transactions.
- La pastille "N à classer" compte les opérations du compte sans catégorie (virements et opérations ventilées exclus). Cliquer dessus ouvre le compte dans l'onglet Transactions, filtré sur "(non catégorisées)". Pas de pastille quand tout est classé. Elle est grise pour un compte exclu du total (voir [Exclure un compte du total des non catégorisées](#exclure-un-compte-du-total-des-non-categorisees)).
- La colonne **Dernière opération** donne l'âge des données du compte : "aujourd'hui", "hier", "il y a 12 j", "il y à 3 mois". Elle compte depuis la date de la dernière opération, pas depuis l'import : un relevé importé aujourd'hui mais arrêté il y a dix jours laisse un compte vieux de dix jours. Les opérations datées dans le futur ne comptent pas. Pour un compte alimenté par des imports, la pastille est verte jusqu'à 7 jours, orange jusqu'à 30 et rouge au-delà ; elle reste grise pour un compte jamais importé (tenu à la main ou repris de Money) et pour un compte clos. Survolez-la pour lire la date exacte de la dernière opération et du dernier import. Voir aussi [Fraîcheur des comptes](#fraicheur-des-comptes) dans l'onglet Import.
- Les compteurs se mettent à jour quand vous revenez sur l'onglet Comptes.
- Le crayon ("Modifier") ouvre le formulaire rempli avec le compte, en haut de la page. Changez ce qu'il faut puis cliquez sur "Enregistrer", ou sur "Annuler".
- Les comptes clôturés sont masqués. Cochez "Afficher les comptes clôturés" pour les voir, en grisé avec la mention "(clos)".
- Le champ "Filtrer les comptes", en haut à droite, ne garde que les comptes dont le nom, l'établissement ou le propriétaire contient le texte tapé (sans tenir compte des accents ni des majuscules).
- La liste "Tri" classe les comptes de chaque propriétaire par nom (A-Z ou Z-A), par type (A-Z ou Z-A), par montant décroissant ou par montant croissant. À égalité, l'ordre alphabétique des noms s'applique. Les totaux par propriétaire ne changent pas.
- Les titres **Compte**, **Type** et **Solde** au-dessus de la liste trient de la même façon : un clic trie par cette colonne (le solde commence par le plus gros), un second clic inverse l'ordre, et une petite flèche montre le tri en cours. La liste "Tri" suit votre clic. Les favoris restent en tête de leur propriétaire. Sur un écran étroit, ces titres sont masqués : utilisez la liste "Tri".
- Le tri choisi est retenu : la page Comptes le reprend à la prochaine ouverture de NovaCompte. Il est enregistré dans la base, donc gardé aussi par les sauvegardes et l'export complet.
- L'étoile au bout d'une ligne met le compte en **favori** (elle se remplit) ; un nouveau clic l'enlève. Les favoris passent en tête de leur propriétaire, quel que soit le tri, et en tête de toutes les listes de comptes de NovaCompte (Transactions, Import, Règles, États), les autres comptes suivant par ordre alphabétique.
- La corbeille ("Supprimer") supprime le compte, après confirmation, seulement s'il n'est plus utilisé : sans opération, sans import dans l'historique, sans règle qui le vise ou s'y limite, sans crédit prélevé sur lui et sans virement en attente vers lui. Son rattachement à un compte bancaire (onglet Banques) et ses rapprochements passés disparaissent avec lui. Sinon NovaCompte refuse et dit ce qui le retient. Pour un compte qui ne sert plus mais garde son historique, cochez plutôt "Compte clôturé" dans sa fiche.

### Ajouter ou modifier une personne

Cliquez sur "Ajouter une personne" en haut à droite, saisissez un nom, choisissez une couleur, puis "Ajouter". La croix du formulaire le referme.

Pour modifier une personne, cliquez sur le crayon à côté de son nom, en tête de ses comptes : le formulaire s'ouvre avec son nom et sa couleur, puis "Enregistrer" (ou "Annuler"). Une personne sans compte a aussi son bloc, pour pouvoir lui en rattacher.

Le formulaire liste les comptes de la personne (cochés) et les comptes sans propriétaire (décochés), comptes clos compris :

- cochez un compte sans propriétaire pour le rattacher à la personne ;
- décochez un de ses comptes pour le remettre "Sans propriétaire".

Les comptes d'une autre personne n'y figurent pas : pour en changer le propriétaire, modifiez le compte lui-même. Ces cases servent aussi à l'ajout : une nouvelle personne peut recevoir des comptes dès sa création.

### Ajouter un compte

Cliquez sur "Ajouter un compte" en haut à droite et remplissez :

| Champ | À quoi il sert |
| --- | --- |
| Nom du compte | Le nom affiché partout. Pour un import Money, il doit être identique au nom du compte dans Money (voir [virements](#virement-entre-comptes)). |
| Proprietaire | La personne à qui appartient le compte, ou "(sans propriétaire)". |
| Type | Le produit exact : Courant, Carte, Especes, Livret / epargne disponible, Epargne bloquee (PEL, CEL, CAT), Assurance vie, PEA, PER (retraite), PEE / epargne salariale ou Compte titres. Choisir un type remplit la disponibilité qui va avec (voir le tableau ci-dessous). Le type Crédit ne se choisit pas ici : un compte Crédit est créé avec sa fiche dans l'[onglet Crédits](#onglet-credits). Sur un compte Crédit, le type et la disponibilité sont affichés mais verrouillés. |
| Disponibilite | Déduite du type, elle sert à calculer l'épargne disponible (voir [glossaire](#disponibilite)). Vous pouvez la changer pour un cas particulier, par exemple un PER que vous considérez comme un placement : choisissez alors le type d'abord, puis la disponibilité. Un compte Crédit a la disponibilité "Dettes", donnée à sa création. |
| Etablissement | La banque, pour mémoire. |
| Solde initial | Le solde du compte à sa date d'ouverture. |
| Date d'ouverture | À partir de quand le compte compte dans le patrimoine. |
| Compte cloture | Cochez quand le compte est fermé (voir [Compte clôturé](#compte-cloture)). |
| Suivre les titres de ce compte | Cochez pour un PEA, PEE, PER, une assurance vie ou un compte titres (voir [Onglet Placements](#onglet-placements)). |
| Exclure du total des non categorisees | Cochez pour un compte dont vous ne classez pas les opérations (voir ci-dessous). |

Disponibilité donnée par chaque type :

| Type | Disponibilité |
| --- | --- |
| Courant, Carte, Especes | Compte courant |
| Livret / epargne disponible | Epargne disponible |
| Epargne bloquee (PEL, CEL, CAT), PER (retraite), PEE / epargne salariale | Epargne bloquee |
| Assurance vie, PEA, Compte titres | Investissements |

Les comptes créés avant cette version ont reçu leur type exact d'après leur nom : un compte "Titres" nommé "... Assurance Vie" est devenu Assurance vie, un compte "Épargne" nommé "PEL ..." est devenu Epargne bloquee. Leur disponibilité n'a pas changé. Vérifiez la liste une fois et corrigez un type mal deviné.

Cliquez sur "Ajouter".

### Exclure un compte du total des non catégorisées

Certains comptes ne valent pas la peine d'être classés, par exemple un compte commun tenu par quelqu'un d'autre. Modifiez le compte, cochez "Exclure du total des non catégorisées", puis "Enregistrer".

- Ses opérations sans catégorie ne comptent plus dans l'alerte du tableau de bord, ni dans les contrôles et le bilan du mois que Claude consulte.
- Sa ligne garde sa pastille "N à classer", en gris, et la mention "Hors total non catégorisées" : vous pouvez toujours les ouvrir et les classer.
- Les montants du compte comptent toujours dans les soldes, le patrimoine et les états.
- Dans "Tous les comptes" avec le filtre "(non catégorisées)", ses opérations apparaissent aussi.

Décochez la case pour le faire compter de nouveau.

### Compte suivi à part

Certains comptes se suivent dans NovaCompte sans être votre argent : le compte commun du foyer, le compte d'un enfant. Ce que vous y versez est une **dépense** pour vous (par exemple la catégorie "Compte Commun Virement"), et de l'autre côté un renflouage ou un revenu pour ce compte. Ce n'est pas un virement entre deux de vos comptes.

Modifiez le compte, cochez "Compte suivi à part", puis "Enregistrer". Sa ligne porte la mention "Suivi à part". Ensuite :

- Il ne compte plus dans le tableau de bord : patrimoine, répartition par personne et par compte, évolution du solde, top catégories du mois. Une personne qui n'a que des comptes suivis à part n'y apparaît plus.
- Il n'entre jamais dans les virements probables : vos versements vers lui restent des dépenses, ils ne ressortent pas en "virement à confirmer".
- Il ne compte pas dans la vue Patrimoine des états, sauf si vous choisissez "Avec" ou "Seulement" dans "Comptes suivis à part", ou si vous cochez le compte lui-même ou sa personne.
- Il ne compte pas dans l'épargne disponible ni dans le bilan du mois que Claude consulte ; un virement vers lui n'est pas de l'épargne, ni pour ce bilan ni dans le Sankey.

Ce qui ne change pas :

- **Le tableau croisé** : chaque état garde son filtre de comptes. Décochez ce compte dans vos états personnels, et créez des états dédiés à ce compte pour suivre ce qu'il consomme (électricité, crédit, courses du foyer).
- Ses opérations sans catégorie restent dans "à classer", pour que vous puissiez les catégoriser.
- Vous pouvez toujours déclarer un virement vers ce compte vous-même (liste des catégories, règle "virement" ou fichier Money).

Pour classer automatiquement les renflouages, créez des règles limitées à ce compte, par exemple "Libellé contient MARGOT" vers "Virement Margot". Décochez la case pour qu'il redevienne un compte comme les autres : rien n'est modifié dans ses opérations.

### Carte à débit différé

Avec une carte à débit différé, la banque prélève tous les achats du mois en une seule fois. Dans NovaCompte, cette carte a son propre compte :

- chaque achat est une dépense du compte Carte, à sa date et dans sa catégorie ;
- le prélèvement du mois est un virement du compte courant vers la carte, pas une dépense : rien n'est compté deux fois.

Pour la mettre en place :

1. Ajoutez un compte de type "Carte" (voir [Ajouter un compte](#ajouter-un-compte)). Dans "Solde initial", mettez la somme déjà dépensée avec la carte et pas encore prélevée à la date d'ouverture, en négatif : par exemple -180,00. Sans elle, le premier prélèvement laisserait un solde trop haut.
2. Dans l'[onglet Règles](#onglet-regles), créez une règle qui reconnaît le libellé du prélèvement, par exemple "Libellé contient CARTE DIFFEREE", et choisissez "Virement : <votre carte>". Recopiez les mots tels que votre banque les écrit, accents compris (par exemple "Relevé différé Carte" chez Boursorama). Prenez des mots que les achats du compte courant n'ont pas. Limitez la règle au compte courant.
3. Importez le relevé de la carte dans le compte Carte, et celui du compte courant dans le compte courant.

Ensuite, il n'y a plus rien à faire chaque mois. Quand le prélèvement arrive, NovaCompte cherche le règlement dans le compte Carte (même montant, 15 jours d'écart au plus) et relie les deux. S'il n'y est pas, il le crée : la dette de la carte redescend tout de suite. Si le relevé de la carte contient ce règlement plus tard, sa ligne prend la place de l'opération créée (statut "Virement déjà saisi"), sans doublon.

Sans règle, choisissez vous-même "Virement : <votre carte>" sur la ligne du prélèvement : le règlement est créé de la même façon.

- Un prélèvement antérieur à la date d'ouverture du compte Carte ne crée rien : il est déjà dans le solde initial.
- Un virement vers la carte resté "en attente" depuis une version précédente le reste : cliquez sur son icône flèches ("Créer l'opération en face").
- Il faut le détail des achats dans un relevé à part. Si votre banque ne donne que le total sur le compte courant, ne créez pas de compte Carte : [ventilez](#ventiler-une-operation) ce total entre vos catégories.
- Si le détail et le total sont tous les deux sur le relevé du compte courant, chaque achat compterait deux fois : ne gardez que le détail, et supprimez la ligne du total.
- La date d'un achat est celle que donne le relevé. Certaines banques y mettent la date du prélèvement pour tous les achats.
- Un achat remboursé reste un remboursement, même si son montant est celui du prélèvement : NovaCompte reconnaît l'achat d'origine (même montant, même commerçant) et ne le prend pas pour le règlement.
- Si le relevé de la carte écrit les achats sans signe moins, un avertissement s'affiche au-dessus de l'aperçu d'import. Avec un fichier CSV, cochez "Inverser les signes" puis "Relire le fichier". Avec un autre format, n'importez pas le fichier : prenez le CSV de la banque.

#### Si la carte a un solde positif

Une carte à débit différé doit de l'argent, ou rien juste après le prélèvement. Si son solde passe au-dessus de zéro après un règlement, le tableau de bord le signale. Vérifiez dans cet ordre :

1. Le relevé de la carte est-il importé ? Si vous importez le compte courant en premier, l'alerte disparaît avec les achats.
2. Le "Solde initial" du compte Carte contient-il, en négatif, ce qui était déjà dépensé à la date d'ouverture ?
3. Le règlement est-il présent deux fois dans le compte Carte, une fois créé par NovaCompte ("Virement : <compte courant>") et une fois venu du relevé ? Cela arrive quand la banque les date de plus de 15 jours d'écart. Supprimez la ligne venue du relevé, et gardez celle de NovaCompte, déjà reliée au prélèvement.
4. Avez-vous supprimé le prélèvement du compte courant ? Supprimez aussi le règlement resté dans le compte Carte.
5. Les achats sont-ils en positif dans le compte Carte ? Annulez l'import, puis inversez les signes.

Un remboursement reçu après le prélèvement donne aussi un solde positif, jusqu'aux achats suivants : il n'y a rien à corriger. Pour une carte prépayée, cliquez sur "C'est normal" : l'alerte ne revient plus pour cette carte.

### Compte clôturé

Un compte clôturé ne compte plus dans le présent, mais son passé est gardé :

- Il disparaît du tableau de bord, de l'épargne disponible, des contrôles et de la liste des comptes d'import.
- Ses opérations sans catégorie ne comptent plus dans le total des non catégorisées (alerte du tableau de bord, contrôles et bilan du mois que Claude consulte), comme pour un compte [exclu du total](#exclure-un-compte-du-total-des-non-categorisees) : sa pastille "N à classer" reste, en gris.
- Dans le Patrimoine, il compte jusqu'au mois de sa dernière opération (jusqu'au jour dans la vue par jour), puis plus du tout, même s'il garde un reste de solde.
- Ses anciennes opérations comptent toujours dans les états (case "Inclure les comptes clos" du tableau croisé, cochée par défaut).
- Ses opérations restent consultables dans l'onglet Transactions, où il apparaît sous "Comptes clôturés".

Pour rouvrir un compte, décochez "Compte clôturé" dans son formulaire.

## Onglet Catégories

Les catégories servent à savoir où va l'argent. Il y a deux niveaux : une **catégorie** (Alimentation) et ses **sous-catégories** (Supermarché, Restaurant). Elles sont classées par type : Dépenses, Revenus, Transferts.

Le type **Transfert** sert à l'argent qui ne se gagne ni ne se dépense : un prêt reçu, le capital d'une mensualité remboursé, une avance qu'on vous rend. Les opérations rangées dans une catégorie de ce type sont écartées des revenus et des dépenses partout : états, tableau de bord, bilan du mois et Sankey, comme les virements entre comptes. Pour une mensualité, ventilez-la : les intérêts en dépense, le capital dans une catégorie de type Transfert. Pour revoir ces opérations dans un état, décochez "Exclure les transferts" : elles sont alors comptées en revenu ou en dépense selon leur signe.

- "Importer les catégories par défaut" ajoute la liste fournie avec le logiciel. Les catégories déjà présentes ne sont pas dupliquées : vous pouvez cliquer sans risque. Une catégorie déjà là sous un nom proche est reconnue : majuscules, accents, singulier ou pluriel ("Assurance" pour "Assurances") et quelques synonymes (Impôts pour Impôts et taxes, Vêtements pour Habillement, Frais de banque pour Frais bancaires, Prêts pour Emprunts, Voyages pour Vacances, Médical pour Santé). Les sous-catégories fournies se rangent alors sous la vôtre, sans créer de doublon, et le message en haut de la page liste ces rapprochements ("Assurances = Assurance").
- Les catégories sont classées par ordre alphabétique, chacune suivie de ses sous-catégories.
- Le champ "Filtrer les catégories" ne garde que les catégories dont le nom contient le texte tapé. Une sous-catégorie trouvée reste affichée sous sa catégorie parente ; une catégorie parente trouvée montre toutes ses sous-catégories.

Chaque ligne porte cinq icônes :

- la liste ("Voir les transactions") ouvre l'onglet Transactions filtré sur cette catégorie, les autres filtres (recherche, période) vidés ;
- le crayon ("Modifier") ouvre le formulaire rempli, en haut de la page. Si vous changez le nom, le type ou la catégorie parente d'une catégorie qu'utilisent des règles automatiques (elle ou ses sous-catégories), "Enregistrer" affiche d'abord la liste de ces règles : elles classeront leurs opérations dans la catégorie modifiée. "Enregistrer quand même" valide, "Annuler" ne change rien ;
- la boîte ("Archiver") retire une catégorie des listes de choix sans la supprimer : les anciennes opérations la gardent. La même icône ("Désarchiver") la remet ;
- les deux flèches qui se rejoignent ("Fusionner") font passer tout ce qui utilise la catégorie sur une autre, voir [Fusionner deux catégories](#fusionner-deux-categories) ;
- la corbeille ("Supprimer") supprime la catégorie, après confirmation. La fenêtre de confirmation dit combien d'opérations et de parties de ventilation l'utilisent : elles deviennent "sans catégorie". La suppression est refusée, avec un message, si la catégorie a des sous-catégories, si une règle automatique l'utilise ou si elle est tenue par l'onglet Crédits. Pour garder l'historique, préférez "Archiver".

### Fusionner deux catégories

Quand deux catégories désignent la même chose (par exemple "Abonnement/factures > TV/cable" de l'ancien arbre Money et "Factures > Abonnement TV/cable"), fusionnez l'une dans l'autre :

1. Cliquez sur "Fusionner" sur la ligne de la catégorie à faire disparaître.
2. La fenêtre dit combien d'opérations, de parties de ventilation, de règles et de tiers mémorisés l'utilisent, et nomme les règles concernées.
3. Choisissez dans "Fusionner dans" la catégorie qui la remplace (tapez une partie de son nom pour la trouver), puis "Fusionner".

Les opérations, ventilations, règles et la mémoire des tiers passent sur la catégorie choisie, puis l'ancienne est supprimée. Une sauvegarde "avant fusion de catégories" est faite juste avant (Options > Sauvegardes). Seule une catégorie du même sens (dépense ou revenu) et non archivée peut la remplacer. Une catégorie qui a des sous-catégories ne se fusionne pas directement : fusionnez d'abord chacune de ses sous-catégories, puis la catégorie elle-même. "Crédits > Intérêts d'emprunt" et "Crédits > Assurance emprunteur" ne se fusionnent pas et ne se suppriment pas : l'onglet Crédits y réécrit chaque jour les intérêts et l'assurance de vos prêts, et les recréerait. Vous pouvez en revanche fusionner une autre catégorie dans l'une d'elles. Vous pouvez les renommer ou les déplacer : l'onglet Crédits les reconnaît quel que soit leur nom. Les états enregistrés qui filtraient sur l'ancienne catégorie (incluse ou exclue) filtrent ensuite sur la nouvelle.

### Ajouter une catégorie ou une sous-catégorie

Ouvrez "Ajouter une catégorie ou sous-catégorie" :

1. Saisissez le nom et choisissez le type.
2. Pour une sous-catégorie, choisissez sa "Catégorie parente". Laissez "(catégorie principale)" pour une catégorie de premier niveau.
3. Le "Groupe de rapport" (facultatif) regroupe plusieurs catégories dans les états, par exemple "Logement" pour Loyer, Électricité et Assurance habitation.
4. La "Couleur" est la pastille affichée devant la catégorie dans la liste.
5. Cliquez sur "Enregistrer".

Claude peut aussi donner ou changer la couleur d'une catégorie (demandez par exemple "Mets Alimentation en vert"). La couleur s'écrit `#rrggbb` ; une valeur mal écrite est refusée avec un message, et Claude peut retirer la couleur d'une catégorie. Dans le formulaire, la case "Aucune couleur" (cochée par défaut pour une nouvelle catégorie) laisse la catégorie sans couleur ; décochez-la pour choisir une couleur.

### Exporter et importer les catégories

Le bouton "Exporter / importer" ouvre un panneau pour sauvegarder vos catégories dans un fichier, ou les remplacer par celles d'un fichier. Exemple : installer NovaCompte sur une base neuve, puis remettre vos propres catégories.

**Exporter.** Choisissez le format, puis cliquez sur "Télécharger" :

- **CSV** : s'ouvre dans Excel, facile à modifier. Une ligne par catégorie, avec les colonnes Type (DÉPENSES, REVENUS ou TRANSFERTS), Catégorie, Sous-catégorie, Groupe de catégories, Couleur (`#rrggbb`), Archivée (`oui` ou vide) et Nb opérations (pour information, ignorée à l'import) ;
- **JSON** : la copie complète, icônes comprises.

**Importer.** Choisissez un fichier CSV ou JSON, puis cliquez sur "Analyser le fichier". Rien n'est encore modifié : NovaCompte affiche ce que l'import va faire.

- Le fichier fait foi : il remplace toutes vos catégories.
- Une catégorie est reconnue par son type, sa catégorie parente et son nom, sans tenir compte des majuscules ni des accents. Une catégorie reconnue garde ses opérations ; son groupe, sa couleur et son archivage prennent les valeurs du fichier.
- "Nouvelles catégories" et "Catégories modifiées" listent ce qui sera créé et modifié.
- **Catégories perdues** : ce sont les catégories de votre base absentes du fichier. Elles seront supprimées. Pour chacune, le tableau donne son nombre d'opérations et de règles, et une liste "Remplacer par" :
  - une catégorie du fichier : ses opérations, ses règles et la mémoire des libellés passent sur cette catégorie ;
  - "Sans catégorie" (choix par défaut) : ses opérations deviennent non catégorisées, et ses règles sont supprimées, car une règle a toujours besoin d'une catégorie.
- Pour gagner du temps, cochez plusieurs lignes (ou la case de l'en-tête pour toutes), choisissez une catégorie dans "Pour les lignes cochées", puis cliquez sur "Appliquer à la sélection".

Cliquez sur "Importer" et confirmez. Une sauvegarde de la base est faite juste avant, et vous pouvez revenir en arrière depuis l'onglet Options. "Annuler" abandonne l'analyse sans rien changer.

Si le fichier contient une erreur (type inconnu, couleur mal écrite, même nom de catégorie principale sous deux types), le message donne la ligne en cause et rien n'est importé.

## Onglet Règles

Une **règle** donne automatiquement une catégorie aux opérations qui lui correspondent, par exemple : libellé contient "TESLA" et mémo contient "ABONNEMENT", alors Voiture > Entretien. Les règles s'appliquent à chaque import de relevé.

L'onglet a quatre parties, à choisir en haut de la page : "Règles" (la liste et l'éditeur), "Diagnostic" (conflits et libellés non reconnus), "Bénéficiaires" et "Classifieur".

### Créer ou modifier une règle

1. Cliquez sur "Nouvelle règle", ou sur le crayon d'une règle dans la liste : l'éditeur s'ouvre au-dessus de la liste, et sa croix le referme. Depuis l'onglet Transactions, l'icône baguette d'une opération pré-remplit une règle.
2. Ajoutez une ou plusieurs conditions ("Ajouter une condition") : un champ (Libellé, Mémo ou Libellé brut), un type de correspondance ("contient", "est exactement", "commence par", "correspond à (regex)") et un motif. Toutes les conditions doivent être vraies. "Libellé" est le libellé sans son début CARTE, PRLV ou VIR, ni les dates : "CARTE" seul n'y trouve donc pas les paiements par carte (prenez "Libellé brut"), mais "CARTE DIFFEREE" trouve bien un libellé qui commence par ces mots. Une expression régulière dont l'évaluation pourrait bloquer NovaCompte (par exemple avec une référence arrière `\1` et plusieurs répétitions) est refusée ; une règle ancienne dans ce cas n'est plus appliquée et l'onglet Règles le signale sous la règle.
3. Si besoin, limitez la règle : "Sens" (dépense ou revenu), montant minimum et maximum, un seul compte.
4. Choisissez la catégorie, ou un virement : la liste contient un groupe "Virements" avec une entrée "Virement : <compte>" par compte ouvert. Une règle "virement" fait de chaque opération reconnue un virement vers ce compte (voir [Choisir un virement](#choisir-un-virement)). La "Priorité" départage deux règles qui correspondent à la même opération : la plus haute gagne.
5. Pendant la saisie, l'aperçu indique combien d'opérations existantes la règle reconnaît, combien n'ont pas de catégorie et combien changeraient. Une règle de virement ne compte pas les opérations du compte qu'elle vise : elle ne peut pas les changer.
6. Cliquez sur "Enregistrer".

Une règle enregistrée ne s'applique qu'aux imports suivants. Pour l'appliquer aux opérations déjà présentes : "Appliquer aux non catégorisées" (sans toucher aux opérations déjà classées) ou "Appliquer à toutes".

### Gérer les règles

- La liste peut être filtrée par texte ou par catégorie. La colonne "Opérations" indique combien d'opérations chaque règle reconnaît.
- L'interrupteur "Actif" active ou désactive une règle sans la supprimer.
- La corbeille supprime la règle, après confirmation. Les opérations déjà catégorisées gardent leur catégorie.

### Règles proposées par Claude

Si Claude est connecté, il peut proposer des règles. Elles apparaissent en haut de la partie "Règles", dans "Règles proposées", avec la raison donnée. "Activer" la met en service, "Rejeter" l'écarte. "Tout activer", en haut du bloc, met en service toutes les règles proposées d'un coup, après confirmation. Une règle activée sert aux prochains imports ; pour reclasser les opérations déjà présentes, ouvrez-la avec "Modifier" et utilisez "Appliquer". Un nombre sur l'onglet Règles signale les propositions en attente.

Claude peut aussi corriger une règle existante, mais seulement avec votre accord dans la conversation : la modifier (par exemple la faire viser une autre catégorie quand vous rangez vos catégories), la désactiver ou la supprimer. Il donne chaque fois la raison, qui s'ajoute, datée, à la note de la règle ("11/12/2026, Claude : désactivée. Prêt soldé") : vous la lisez sur la carte de la règle. Une règle désactivée se réactive ici ; avant une suppression, une sauvegarde de la base est faite. Les opérations déjà catégorisées par la règle ne changent pas. Claude ne peut ni activer une règle, ni l'appliquer aux opérations : cela reste à vous, ici.

### Conflits et libellés non reconnus

Dans la partie "Diagnostic" :

- "Conflits entre règles" liste les opérations reconnues par plusieurs règles qui donnent des catégories différentes, et la règle qui gagne.
- "Libellés non reconnus" liste les libellés fréquents qu'aucune règle ne reconnaît : un bon point de départ pour créer de nouvelles règles ("Créer une règle").

### Classifieur

Quand ni une règle ni vos choix passés ne reconnaissent une opération, le classifieur devine la catégorie d'après les mots du libellé et du mémo, en apprenant de vos opérations déjà catégorisées. Tout se passe sur votre ordinateur. Il ne fonctionne qu'à partir de 20 opérations catégorisées. Il se tait pour un libellé qui, sur ce compte, est plus souvent un virement qu'une opération catégorisée : il n'apprend pas des virements et prendrait le vôtre pour une dépense au libellé voisin. La ligne reste alors sans catégorie ; pour qu'elle devienne un virement dès l'import, créez une règle de virement. Ses réglages sont dans la partie "Classifieur".

- "Seuil de proposition" : en dessous de cette confiance (entre 0 et 1), le classifieur ne dit rien ; au-dessus, il propose la catégorie dans "À valider".
- "Seuil d'application automatique" : au-dessus, il applique directement la catégorie. 1 veut dire jamais : tout passe par "À valider".
- "Évaluer le classifieur" indique, pour plusieurs seuils, quelle part des opérations il saurait classer (couverture) et avec quelle justesse (précision).

### Bénéficiaires

La partie "Bénéficiaires" liste les libellés (tiers) de vos opérations : nombre d'opérations, total, dernière date, nombre de comptes et catégorie la plus fréquente. Le champ de filtre réduit la liste ; au-delà de 1000 libellés, un message invite à affiner la recherche.

- **Créer une règle** : "Créer une règle" ouvre l'éditeur de règle pré-rempli pour ce libellé (voir [Créer ou modifier une règle](#creer-ou-modifier-une-regle)).
- **Renommer** : cochez un libellé, saisissez le nouveau nom dans "Nouveau libellé", puis "Renommer / fusionner la sélection".
- **Fusionner** : cochez plusieurs libellés qui désignent le même tiers (par exemple "CARREFOUR 123" et "CARREFOUR MARKET"). Le premier coché propose son nom, que vous pouvez changer. Après confirmation, toutes leurs opérations prennent ce nom.

## Onglet Transactions

La liste des opérations d'un compte, les plus récentes en premier, 100 par page (Options > Affichage permet de les mettre en bas de la dernière page, comme dans Money). En bas à droite du tableau, "Par page" permet d'en afficher 100, 200 ou 500 (le choix est retenu, aussi dans la base : il revient à chaque ouverture de NovaCompte), et les flèches vont à la première page, à la précédente, à la suivante et à la dernière. Le tableau occupe la hauteur de la fenêtre et son en-tête reste visible quand vous faites défiler. À chaque changement de compte, de filtre ou de tri, la liste se place sur l'opération la plus récente : la première ligne de la première page, ou la dernière ligne de la dernière page si vous avez choisi l'affichage comme Money.

En haut, choisissez le compte (ou "Tous les comptes", voir [Rechercher dans tous les comptes](#rechercher-dans-tous-les-comptes)), puis filtrez si besoin :

- par catégorie, ou "(non catégorisées)" pour ne garder que les opérations sans catégorie (virements et opérations ventilées exclus), ou "(virements en attente)" pour les virements qui attendent encore leur opération en face. Dans "Tous les comptes", "(non catégorisées)" laisse de côté les comptes marqués "Exclure du total des non catégorisées", comme le compteur du tableau de bord ;
- par texte ("Recherche" cherche dans le libellé et le mémo, sans tenir compte des accents ni des majuscules) ;
- par période : "Toutes dates", ou les mêmes choix que l'onglet États (mois en cours, mois précédent, trimestre en cours ou précédent, année en cours ou précédente, 12 derniers mois). Ils couvrent exactement les mêmes jours que dans les états : une période "en cours" s'arrête aujourd'hui, les "12 derniers mois" sont les 12 mois complets avant le mois en cours. "Plage personnalisée" affiche deux champs de date (du, au).

Dès qu'un filtre est posé, le bouton "Effacer les filtres" les retire tous d'un coup (le compte choisi reste).

Dans toute l'application, un champ de filtre ou de recherche qui contient du texte montre une croix à droite : elle vide le champ. C'est le cas ici pour "Recherche", et aussi pour les filtres des onglets Comptes, Catégories et Règles, la liste des bénéficiaires et la recherche de l'aide.

Comme dans Money, le montant est réparti en deux colonnes, **Dépense** et **Revenu**, et la colonne **Solde** donne le solde du compte juste après chaque opération, calculé sur tout l'historique du compte et virements compris. Il permet de vérifier ligne à ligne la concordance avec le relevé de la banque. Avec un filtre, chaque ligne garde le vrai solde du compte à sa date. Pour plusieurs opérations le même jour, l'ordre est celui de la saisie ou de l'import. La colonne Solde n'apparaît que sur un seul compte, trié par date.

### Trier la liste

Cliquez sur le titre d'une colonne pour trier : **Date**, **Libellé** (ordre alphabétique), **Catégorie**, ou **Dépense** / **Revenu** (par montant, de la plus grosse dépense au plus gros revenu). Un second clic inverse l'ordre ; une petite flèche montre le tri en cours. Le tri porte sur toutes les opérations, pas seulement sur la page affichée : la page 2 continue la page 1. Les tableaux de l'onglet Règles (règles, conflits, libellés non reconnus, bénéficiaires) et l'historique des imports se trient de la même façon.

### Modifier une opération

Chaque case de la ligne se modifie directement : date, libellé, catégorie, mémo, dépense ou revenu. La modification est enregistrée dès que vous quittez la case, et un message le confirme. Quitter une case sans rien changer n'enregistre rien. Une date dont l'année n'est pas comprise entre 1900 et 2200 est refusée : c'est une faute de frappe.

Les cases **Dépense** et **Revenu** sont verrouillées, pour qu'un clic ou quelques touches tapées au mauvais endroit ne changent pas un montant. Pour les modifier : double-cliquez dessus, cliquez (ou touchez sur téléphone) une seconde fois la case déjà sélectionnée, ou appuyez sur Entrée. La case s'encadre et son montant est sélectionné. Entrée enregistre, Échap abandonne la saisie et remet l'ancien montant. Taper dans une case encore verrouillée affiche simplement un rappel.

Le montant s'écrit sans signe, avec une virgule ou un point (`21,20` ou `21.20`) : la colonne donne le sens. Taper un montant dans Dépense en fait une dépense, dans Revenu une rentrée. Un montant illisible est refusé et l'ancienne valeur est rétablie.

Pour éviter une erreur de colonne, NovaCompte demande confirmation avant de changer le sens d'une opération (une dépense qui deviendrait un revenu, ou l'inverse), avant de mettre un montant à zéro et avant de modifier le montant d'un virement. Le bouton par défaut du dialogue est "Annuler" : Entrée ne valide donc rien par mégarde. Pour un virement relié, l'opération en face prend le montant opposé, pour que les deux côtés restent d'accord. Après chaque modification de montant, le message "Transaction mise à jour" propose pendant quelques secondes un bouton "Annuler" qui remet l'ancien montant.

### Choisir une catégorie

Cliquez sur la case Catégorie : la liste s'ouvre, chaque catégorie suivie de ses sous-catégories en retrait. Tapez quelques lettres, n'importe où dans le nom et sans vous soucier des accents ni des majuscules : "pisc" trouve "Logement > Piscine" et "Logement > Pret Piscine". La catégorie parente reste affichée au-dessus des sous-catégories trouvées, et taper le nom d'une catégorie parente montre toutes ses sous-catégories. Les flèches haut et bas se déplacent dans la liste, Entrée choisit, Échap annule. La même liste sert pour le filtre par catégorie, la ventilation, la saisie manuelle, les propositions à valider et l'éditeur de règles.

Quand vous choisissez une catégorie pour une opération, NovaCompte retient le lien entre ce libellé et cette catégorie. Aux imports suivants, il donnera la même catégorie au même libellé.

Une petite lettre à côté de la catégorie indique d'où elle vient (survolez-la pour le détail) : R règle, M mémoire de vos choix, C classifieur, U choix manuel, I fichier importé, V proposition validée.

L'icône baguette d'une ligne ("Créer une règle depuis cette opération") ouvre l'onglet Règles avec une règle pré-remplie d'après cette opération (voir [Onglet Règles](#onglet-regles)).

### Choisir un virement

Pour dire qu'une opération est un virement vers un autre de vos comptes, ouvrez la liste de sa catégorie : le groupe "Virements" propose une entrée "Virement : <compte>" par compte ouvert (hors le compte de la ligne). Un virement n'a pas de catégorie : celle de l'opération est effacée.

Deux cas, selon ce que contient l'autre compte :

- **L'opération en face existe déjà** (montant opposé, 3 jours d'écart au plus, 15 avec un compte Carte) : les deux sont reliées. Le message "Virement relié à l'opération en face" le confirme.
- **Elle n'existe pas encore** : une fenêtre "Créer l'opération en face ?" propose aussitôt de la créer dans l'autre compte. Elle s'adapte à ce compte :
  - **il n'a jamais reçu de relevé** (aucun fichier importé) : "Créer" est le bouton par défaut. L'opération opposée est créée à la même date, sous le libellé "Virement : <compte de départ>", et les deux sont reliées ;
  - **c'est un compte Carte et l'opération est un débit** : aucune fenêtre, le règlement est créé tout de suite (voir [Carte à débit différé](#carte-a-debit-differe)) ;
  - **il reçoit des relevés** : la fenêtre prévient que l'opération arrivera avec le prochain import. Le bouton par défaut est "Laisser en attente" ; "Créer quand même" reste possible : au prochain import, la ligne du relevé prendra la place de l'opération créée (statut "Virement déjà saisi"), sans doublon.

Avec "Laisser en attente" (ou la touche Échap), l'opération passe "en attente" (pastille orange). Au prochain import du relevé de l'autre compte, NovaCompte la relie toute seule. Le tableau de bord indique combien de virements attendent. Sur une ligne en attente, l'icône flèches ("Créer l'opération en face") rouvre la même fenêtre.

Un compte "reçoit des relevés" dès qu'un fichier QIF ou OFX y a été importé. La reprise complète d'un fichier Money ne compte pas : elle apporte l'historique de tous les comptes, pas un relevé.

Pour défaire un virement, choisissez "(sans catégorie)" ou une vraie catégorie dans la liste : les deux côtés se délient et redeviennent des opérations ordinaires, rien n'est supprimé. Modifier le montant d'un côté change aussi l'autre (montant opposé), après confirmation. La date et le libellé ne changent que le côté modifié : chaque compte garde sa propre version.

Un compte clôturé n'est plus proposé dans la liste ni dans les règles. Les virements qui le relient déjà restent affichés tels quels. On ne peut plus y ajouter d'opération à la main (le serveur le refuse aussi) ; ses opérations existantes restent modifiables, et un import de relevé reste possible pour compléter son historique.

### Ventiler une opération

Une opération peut couvrir plusieurs catégories, par exemple un ticket de supermarché avec de l'alimentation et des produits d'entretien. C'est la **ventilation**.

1. Cliquez sur l'icône de ventilation de la ligne (deux flèches qui se séparent).
2. Pour chaque partie, choisissez une catégorie et saisissez un montant (et un mémo si vous voulez). "Ajouter une ligne" ajoute une partie, la croix en enlève une.
3. Le total affiché doit être égal au montant de l'opération, au centime près.
4. Cliquez sur "Enregistrer la ventilation".

Le montant d'une opération ventilée ne se change pas directement : ses parts ne seraient plus justes. Ouvrez sa ventilation, retirez toutes les lignes avec la croix et enregistrez (la ventilation disparaît), changez le montant, puis ventilez à nouveau.

L'icône de ventilation d'une opération ventilée est en couleur, et sa catégorie n'est plus modifiable directement : les états utilisent les parties.

Un virement ne se ventile pas : donnez-lui d'abord une catégorie (il redevient une opération ordinaire), puis ventilez-le.

Si Claude est connecté, il peut aussi lire et modifier une ventilation à votre demande, après vous avoir montré les parties avant et après (voir [Ce que Claude peut faire](#ce-que-claude-peut-faire)).

Une partie sans catégorie (venue d'un ancien fichier Money, par exemple) ne compte pas dans "à classer", car l'opération ventilée n'est plus "non catégorisée". Les contrôles que Claude consulte la signalent : demandez-lui "quelles ventilations ont une partie sans catégorie ?", puis rouvrez la ventilation pour lui en donner une.

### Ajouter une opération à la main

Cliquez sur "Nouvelle transaction" en haut à droite, remplissez la date, le libellé, le montant (négatif pour une dépense), éventuellement le mémo et la catégorie, puis "Ajouter".

Pour saisir directement un virement vers un autre de vos comptes, choisissez "Virement : <compte>" dans la liste "Catégorie" du formulaire (groupe "Virements", sous "(sans catégorie)" ; tapez par exemple "PEA" pour le trouver). L'opération est créée puis traitée comme un virement choisi sur une ligne : reliée à l'opération en face si elle existe déjà, sinon la fenêtre "Créer l'opération en face ?" propose de la créer ou de laisser le virement "en attente" (voir [Choisir un virement](#choisir-un-virement)). La liste propose les comptes ouverts, hors celui où vous saisissez.

### Valider les propositions

Deux sources peuvent proposer une catégorie sans l'appliquer : le **classifieur** à l'import (voir [Onglet Règles](#classifieur)), et Claude s'il est connecté (voir [Onglet Options](#onglet-options)). Le bouton "À valider (N)", en haut à droite, montre le nombre de propositions en attente ; ce nombre apparaît aussi dans le menu, à côté de Transactions.

1. Cliquez sur "À valider".
2. Pour chaque ligne, lisez la catégorie proposée, sa source (Claude ou Classifieur) et la raison. Vous pouvez choisir une autre catégorie dans la liste, ou, en bas de la liste, "Virement : <compte>" si l'opération est en réalité un virement vers un de vos comptes (tapez par exemple "PEA" pour le trouver). Accepter un virement le relie à l'opération en face si elle existe déjà, sinon il attend l'import de l'autre compte, comme dans la grille.
3. Cliquez sur "Accepter" ou "Refuser". "Tout accepter" accepte toutes les propositions d'un coup, après confirmation.

### Confirmer les virements probables

NovaCompte repère des paires d'opérations qui ressemblent à un virement entre deux de vos comptes : l'une contient le mot VIR, l'autre est dans un autre compte, de montant opposé, à 3 jours d'écart au plus. Une opération dont le libellé contient le mot CARTE n'est jamais proposée : un paiement par carte chez un commerçant n'est pas un virement, même si un remboursement du même montant arrive le lendemain. Les comptes [suivis à part](#compte-suivi-a-part) n'y entrent jamais, ni les opérations ventilées. Le bouton "Virements probables (N)", en haut de Transactions, en donne le nombre ; l'alerte du tableau de bord y mène aussi.

1. Cliquez sur "Virements probables".
2. Chaque ligne montre la date, le compte d'où part l'argent et son libellé, le compte où il arrive et son libellé, le montant et l'écart en jours.
3. Cliquez sur "Relier" pour en faire un virement : les deux opérations perdent leur catégorie et sont reliées, comme si vous aviez choisi "Virement : <compte>".
4. Cliquez sur "Pas un virement" si ce sont deux opérations sans rapport (deux paiements du même montant par hasard) : la paire n'est plus jamais proposée, et rien n'est modifié dans les opérations.

Un virement relié par erreur se défait comme les autres, en lui donnant une catégorie (voir [Choisir un virement](#choisir-un-virement)).

### Supprimer une opération

La corbeille d'une ligne efface l'opération, après confirmation, avec sa ventilation et ses propositions de catégorie. Si c'était un virement, l'opération liée dans l'autre compte reste un virement **en attente** vers le compte de l'opération supprimée : réimporter le relevé de ce compte la relie de nouveau. Pour en faire une opération ordinaire, donnez-lui une catégorie.

### Marquer une opération "!" pour y revenir

Quand une opération vous laisse un doute (achat inconnu, erreur possible, question à poser à quelqu'un), marquez-la pour la retrouver plus tard :

1. Cliquez sur le point d'exclamation au bout de la ligne.
2. Tapez une note courte si vous voulez (200 caractères au plus, par exemple "achat de ma fille ?"), puis "Marquer" ou Entrée.

La ligne prend une teinte orangée et son point d'exclamation reste visible ; survolez-le pour relire la note. Cochez "Marquées" dans la barre de filtres pour ne voir que les opérations marquées (dans un compte ou dans "Tous les comptes"). Pour retirer le marqueur, recliquez sur le point d'exclamation : la note s'affiche, "Retirer" efface le marqueur et la note. Le marqueur ne change rien d'autre à l'opération.

Si Claude est connecté, il peut aussi marquer une opération ou retrouver les opérations marquées (demandez par exemple "Marque le prélèvement PayPal de 2,99 du 2 novembre, je dois demander à ma fille").

### Pointer une opération

La première colonne indique si l'opération a été vérifiée sur le relevé de la banque (le **pointage**) :

- vide : non pointée ;
- "c" : pointée ;
- "R" : rapprochée (voir [Rapprochement bancaire](#rapprochement-bancaire)).

Cliquez sur la pastille pour pointer ou dépointer l'opération. Dépointer une opération rapprochée demande une confirmation. Le pointage d'un fichier QIF de Money ou de la banque est repris à l'import.

### Rapprochement bancaire

Le **rapprochement** vérifie que le compte est d'accord avec le relevé de la banque, puis fige les opérations vérifiées.

1. Choisissez un compte (pas "Tous les comptes") et cliquez sur "Rapprocher".
2. Saisissez la "Date du relevé" et le "Solde du relevé" indiqués par la banque (par exemple `1 234,56`). Le panneau rappelle le solde déjà rapproché et le dernier rapprochement.
3. La liste montre les opérations non rapprochées jusqu'à cette date ; celles déjà pointées sont cochées. Cochez celles qui figurent sur le relevé. La case en tête de colonne ("Tout cocher") coche ou décoche toute la liste d'un coup ; elle apparaît à moitié cochée quand seule une partie l'est.
4. "Total pointe" additionne les opérations cochées ; "Écart" est la différence avec le solde du relevé.
5. Quand l'écart est nul (au centime près), cliquez sur "Terminer le rapprochement" : les opérations cochées passent à "R". "Annuler" ferme le panneau sans rien changer.

Si l'écart ne tombe pas à zéro, cherchez une opération oubliée, en double ou au mauvais montant.

### Rechercher dans tous les comptes

Choisissez "Tous les comptes" dans la liste des comptes pour chercher une opération sans savoir sur quel compte elle est passée.

- Une colonne "Compte" s'ajoute et un champ "Montant" apparaît.
- Le montant est cherché exactement, au centime près, sans tenir compte du signe : `21,20` trouve les dépenses et les revenus de 21,20 €. Écrivez `-21,20` pour ne garder que les dépenses, `+21,20` pour les revenus.
- Les filtres de catégorie, de texte et de dates s'appliquent aussi.
- Les lignes se modifient comme d'habitude. La ventilation, l'ajout d'opération et le rapprochement demandent de choisir un compte.

## Onglet États

L'onglet "États" produit vos rapports. Il a trois vues : "Tableau croisé", "Patrimoine" et "Bilan".

### Tableau croisé

Un tableau qui additionne les montants selon ce que vous choisissez en lignes et en colonnes.

1. Choisissez la "Période" : mois en cours, trimestre, année, 12 derniers mois, tout, ou "Plage personnalisée" (deux dates).
2. Choisissez les "Lignes" : catégories en arbre, catégorie, sous-catégorie, groupe de catégories, compte, personne, type de compte, disponibilité ou **tiers**.
3. Choisissez les "Colonnes" : aucune, mois, trimestre, année, compte, personne, type de compte ou disponibilité.
4. Si vous voulez, "Comparer à" la période précédente ou à la même période de l'année précédente : le tableau ajoute l'écart en euros et en pourcentage.
5. Filtrez si besoin :
   - "Sens" : dépenses, revenus ou les deux ;
   - "Petite somme (%)" : voir plus bas (1 % par défaut, 0 pour tout afficher) ;
   - "Texte" : un mot du libellé ou du mémo ;
   - montant minimum et maximum ;
   - comptes, personnes, types de compte, disponibilités, catégories à garder ou à exclure (cases à cocher ; rien de coché veut dire tout) ;
   - "Exclure les transferts" (coché par défaut, pour ne pas compter deux fois l'argent qui passe d'un compte à l'autre) : écarte les virements entre comptes et les opérations rangées dans une catégorie de type Transfert ;
   - "Inclure les comptes clos" : décochée, les comptes clos sortent aussi de la liste "Comptes" ;
   - "Plus et moins-values des titres" : voir plus bas.
6. Cliquez sur "Générer".

Les listes à cocher s'adaptent à ce que vous cochez :

- Dès qu'une personne est cochée, la liste "Comptes" ne montre plus que les comptes de cette personne (ou de ces personnes) : un compte d'une autre personne donnerait un état vide. Les comptes qui sortent de la liste sont décochés. S'il ne reste rien, la liste l'indique : rattachez d'abord les comptes à leur titulaire dans l'onglet Comptes.
- Il en va de même pour "Types de compte" et "Disponibilités" : la liste "Comptes" ne garde que les comptes du type et de la disponibilité cochés. Ces filtres se croisent : "Livret / épargne disponible" et "Épargne disponible" cochés ne gardent que les comptes qui sont les deux à la fois.

Le type et la [disponibilité](#disponibilite) sont ceux de la fiche de chaque compte (onglet Comptes) :

- La liste "Types de compte" montre les types utilisés par au moins un compte. Cochez par exemple "Épargne" pour un état des intérêts reçus sur tous vos livrets, sans les cocher un par un : un livret ouvert plus tard y entrera tout seul.
- La liste "Disponibilités" propose "Compte courant", "Épargne disponible", "Épargne bloquée", "Investissements" et "Non renseigné" (les comptes dont la disponibilité est vide).
- En "Lignes" ou en "Colonnes", "Type de compte" et "Disponibilité" additionnent les opérations des comptes de chaque type ou de chaque disponibilité. Les colonnes par disponibilité suivent l'ordre de la fiche compte, du plus disponible au moins disponible.
- C'est la fiche du compte telle qu'elle est aujourd'hui qui compte, pour toute la période : si vous changez le type ou la disponibilité d'un compte, ses anciennes opérations changent de ligne aussi.
- Les listes "Catégories" et "Exclure catégories" ont un champ "Rechercher..." en haut. Tapez n'importe quelle partie du nom, sans vous soucier des accents ni des majuscules : "pisc" montre "Logement", "Piscine" et "Pret Piscine". Une sous-catégorie trouvée garde sa catégorie parente au-dessus d'elle, et le nom d'une catégorie parente montre toutes ses sous-catégories. La recherche ne change que ce qui est affiché : les cases déjà cochées le restent.

Un état porte sur une seule devise, car NovaCompte ne garde pas de taux de change. Avec des comptes en euros et d'autres en dollars, il compte les comptes en euros, et la ligne des dates le dit : "Montants en euros. Les comptes en USD ne sont pas comptés." Pour lire les dollars, cochez seulement les comptes en dollars dans la liste "Comptes" : l'état est alors en dollars. Il en va de même pour les graphiques, le Sankey et les blocs du tableau de bord.

Le tableau est découpé en deux blocs, comme dans Money :

- **Revenus** en haut, avec sa ligne "Total Revenus" ;
- **Dépenses** en dessous, avec sa ligne "Total Dépenses". Les dépenses y sont affichées en positif ;
- la dernière ligne, **Solde**, vaut revenus moins dépenses.

Pour que le tableau se lise d'un coup d'œil :

- chaque bloc a sa couleur, verte pour les revenus et orange pour les dépenses : une barre dans la marge et une ligne sur deux légèrement teintée ;
- la colonne **Total** est bleutée sur toute sa hauteur ;
- les lignes "Total Revenus" et "Total Dépenses" sont en gras sur fond gris, et le **Solde** est séparé du reste par un espace ;
- un montant nul laisse la case **vide** au lieu d'afficher 0,00. Un clic sur une case vide ouvre quand même son détail : un zéro peut être une dépense et son remboursement ;
- le tableau ne s'étale pas sur tout l'écran : il prend la largeur de ses colonnes.

Les blocs tableau du tableau de bord ont exactement la même présentation.

Une opération va dans le bloc de sa catégorie (revenu ou dépense). Sans catégorie, c'est son signe qui décide. Avec "Sens" sur dépenses ou revenus, il n'y a qu'un bloc.

**Petite somme** : dans chaque bloc, les lignes qui pèsent moins que le pourcentage choisi du total du bloc sont regroupées dans une ligne "Petite somme", en fin de bloc. Exemple : avec 1 % et 57 000 € de dépenses sur l'année, toute catégorie sous 570 € peut y passer. La ligne "Petite somme" elle-même reste sous ce pourcentage : les plus petites lignes y entrent d'abord, et le regroupement s'arrête avant que leur total atteigne la limite (570 € dans l'exemple). Les autres petites lignes restent visibles. Cliquez sur la flèche de "Petite somme" pour voir ce qu'elle contient. En arbre, une catégorie est regroupée entière, avec ses sous-catégories. Il faut au moins deux lignes à regrouper. "(non catégorisé)", "(catégorie inconnue)" et "(autres)" ne sont jamais regroupées, pour rester visibles.

**Plus et moins-values des titres** : cochée, cette case ajoute deux lignes calculées depuis les cours de l'onglet Placements, sans rien saisir : "Plus-values des titres" dans Revenus et "Moins-values des titres" dans Dépenses. Elles disent, mois par mois, ce que vos titres ont gagné ou perdu en valeur (nouveaux cours, frais d'achat et de vente, écart d'une vente avec le dernier cours, relevés). Le détail de chaque montant est dans la vue [Variations](#variations) de l'onglet Placements.

- Ce n'est pas de l'argent reçu ou dépensé : le solde de vos comptes n'en dépend pas. La case est décochée par défaut, et un état enregistré sans elle ne change pas.
- Les dividendes et intérêts des titres n'y sont pas : ce sont déjà des revenus, présents dans l'état avec ou sans la case.
- Le premier cours d'un titre ajouté avec un coût mais sans cours ne compte pas comme un gain : voir [Titre ajouté sans cours](#titre-ajoute-sans-cours-le-premier-cours-ne-compte-pas).
- En lignes par catégorie, sous-catégorie ou groupe, ce sont deux lignes ; en arbre, chacune a une sous-ligne par titre. Par compte, par personne ou par tiers, les montants rejoignent la ligne du compte, de la personne ou du titre. Ces deux lignes ne passent jamais dans "Petite somme".
- Les filtres de comptes, de personnes, de sens, de montant et de texte (nom du titre) s'y appliquent ; les filtres de catégorie non : la case seule décide.
- Le même calcul vaut pour la période comparée, le graphique (Sankey compris), l'export CSV et les blocs du tableau de bord.
- Un clic sur un montant de ces lignes liste ses variations : titre, cause ("Achat + cours" quand un cours a été enregistré le jour d'un achat), ancien et nouveau cours. Le nom du titre ouvre sa fiche, où un cours faux se corrige ou se supprime : à la fermeture de la fiche, le tableau est regénéré si un cours a changé. Le nom est grisé quand le cours est celui d'un achat ou d'une vente : il se corrige sur ce mouvement, dans l'onglet Placements. "Voir le journal", présent seulement sur un montant qui contient des variations de titres, ouvre la vue Variations sur le même mois et les mêmes comptes (ceux de la ligne ou de la colonne cliquée).
- Avec la case cochée, la période "Tout" commence au premier mouvement de titres s'il est plus ancien que la première opération bancaire, comme la vue Variations.
- Si vous saisissiez jusqu'ici un ajustement à la main (catégorie de plus-values ou de régulation) à chaque actualisation, arrêtez pour les comptes dont les titres sont suivis dans Placements : sinon les deux se cumulent dans le tableau croisé. Vos anciens ajustements restent dans l'historique tels quels.
- Un mois sans nouveau cours affiche 0 pour ce titre : la variation tombe le mois où le cours est enregistré.

**Capital remboursé des crédits** : cochée, cette case dit combien d'argent est vraiment sorti de vos comptes dans le mois, crédits compris. Une mensualité rattachée à un crédit de l'onglet [Crédits](#onglet-credits) est un virement vers le compte Crédit : avec "Exclure les transferts", seuls ses intérêts et son assurance comptent comme dépenses, le capital remboursé n'apparaît nulle part. La case ajoute la ligne "Capital remboursé" sous la catégorie "Crédits", à côté des intérêts et de l'assurance : les trois font la mensualité.

- C'est le compte qui paie qui compte. Une mensualité payée depuis un compte de l'état y entre en entier (capital, intérêts, assurance) ; une mensualité payée depuis un autre compte, par exemple le compte commun pour un crédit suivi à part, n'y entre pas du tout, même si le compte Crédit vous appartient. Sans la case, les intérêts suivent le compte Crédit, comme avant.
- Les trois montants sont datés du jour du prélèvement, pas de l'échéance : la mensualité tombe dans le mois où l'argent est sorti.
- Un prélèvement sans échéance à moins de 20 jours (remboursement anticipé, prélèvement en double) compte en entier comme capital. Un clic sur le montant de la ligne liste les prélèvements, et le marque.
- La quotité d'un crédit n'y change rien : elle ne vaut que pour le patrimoine. Un recalage n'est pas touché.
- Les mois d'avant le rattachement des prélèvements, une mensualité restée une simple dépense (par exemple dans une catégorie "Mouvements de dettes") compte comme avant, une seule fois.
- La case demande d'exclure les transferts : elle est grisée sinon. Elle est décochée par défaut, et un état enregistré sans elle ne change pas. Le même calcul vaut pour la période comparée, le graphique (Sankey compris), l'export CSV et les blocs du tableau de bord.

Quand le tableau a des colonnes de période (mois, trimestre, année...), les colonnes "Total" et "Moy. mensuelle" sont séparées des périodes par un trait vertical et légèrement teintées. Un tableau plus large que l'écran défile de côté : tant que le bas du tableau est sous le bord de la fenêtre, une barre de défilement horizontale reste collée en bas de l'écran, sans avoir à descendre jusqu'au tableau. Il en va de même pour le tableau de Patrimoine. En lignes "catégories en arbre", tous les libellés d'un même niveau commencent au même endroit, qu'ils aient ou non une flèche de dépliage.

Sous le tableau, la carte "Graphique" dessine l'état. Sa liste propose les mêmes affichages que le tableau de bord (barres, courbe, aires, anneau, chiffre clé, Sankey, selon l'état, voir [Les affichages d'un état](#les-affichages-d-un-etat)) : essayez-les ici avant d'envoyer l'état au tableau de bord.

- **Voir le détail** : cliquez sur un montant, y compris sur "Petite somme", un total de bloc ou le solde. La liste des opérations qui le composent s'affiche, avec leur signe d'origine (une dépense reste négative) ; "Fermer" la referme.
- **Exporter** : "Exporter CSV" télécharge le tableau (`etat.csv`), lisible directement dans Excel, avec les mêmes blocs, totaux et solde qu'à l'écran.
- **Favoris** : en haut de la page, saisissez un nom et cliquez sur "Enregistrer" pour retrouver ce réglage plus tard. Un clic sur un favori le recharge et génère le tableau ; sa croix le supprime, après confirmation. Si vous modifiez un favori chargé et l'enregistrez sous le même nom, il est mis à jour.
- **Envoyer au tableau de bord** : saisissez un nom, choisissez l'affichage dans la carte "Graphique" ("Tableau seul" pour envoyer le tableau), puis cliquez sur "Envoyer au tableau de bord". L'état est enregistré comme favori et un bloc est ajouté à la fin du tableau de bord.
- **États du tableau de bord** : un favori affiché sur le tableau de bord est masqué de la liste, pour ne pas le modifier par accident. Cochez "Afficher les états du tableau de bord" pour les voir ; ils portent la mention "Tableau de bord". Enregistrer par-dessus un tel favori demande confirmation, car son bloc change aussi ; le supprimer retire aussi son bloc.

### Patrimoine

L'évolution de la valeur de vos comptes dans le temps, jour par jour ou à la fin de chaque mois. À la date du jour, le total est le même que le "Patrimoine total" du tableau de bord.

1. Choisissez la "Période" : 2 dernières années (par défaut), 5 dernières années, 12 derniers mois, année en cours ou précédente, trimestre en cours ou précédent. Les dates "Du" et "Au" se remplissent et le résultat s'affiche. Pour d'autres dates, tapez-les : la période passe alors sur "Plage personnalisée".
2. Choisissez "Regrouper par" : total, compte, personne, type de compte ou disponibilité.
3. Choisissez le "Pas" : jour (par défaut) ou mois. Votre choix est retenu.
4. Pour ne voir que certains comptes, servez-vous des mêmes listes que dans le tableau croisé : "Comptes", "Personnes", "Types de compte", "Disponibilités". Rien de coché : tous vos comptes.
5. Si vous avez tapé des dates, cliquez sur "Afficher". Les autres choix s'appliquent tout de suite.

**Choisir les comptes.** Les listes se combinent : la personne "Camille" et le type "PEA" donnent le PEA de Camille. La liste "Comptes" ne montre que les comptes des autres listes. Quand vous cochez des comptes, un seul donne une courbe, plusieurs donnent une courbe chacun, plus le total. Le bouton "N comptes comptés" donne leurs noms : ceux qui comptent à un moment de la période. "Tout effacer" vide les listes.

Les [comptes suivis à part](#compte-suivi-a-part) (compte commun, compte d'un enfant, leurs crédits) ont leur réglage, "Comptes suivis à part" :

- "Sans" (par défaut) : le même patrimoine que le tableau de bord ;
- "Avec" : vos comptes et les comptes suivis à part ;
- "Seulement" : les comptes suivis à part, sans les vôtres.

Une personne ou un compte coché passe avant ce réglage, qui devient gris : ses comptes sont toujours montrés, même suivis à part ou clôturés.

**Jour par jour.** La courbe monte et descend en escalier : chaque marche est une opération, ou un cours que vous avez enregistré. Entre deux cours enregistrés, la valeur des titres ne bouge pas : NovaCompte n'invente aucun cours. Avec une seule courbe, le plus haut et le plus bas sont écrits dessus. La bulle d'un jour donne sa valeur et la variation du jour.

Sous la courbe, la liste donne les opérations de la période, de la plus ancienne à la plus récente, avec le solde après chacune. Le dernier solde d'un jour est la valeur de la courbe ce jour-là. En tête, "Variation" est l'écart entre le solde initial (la veille du premier jour) et le solde de fin. Trois sortes de lignes en italique ne sont pas des opérations :

- "Titres : variation de valeur" : l'effet, ce jour-là, d'un nouveau cours, d'un achat ou d'une vente de titres, frais compris ;
- "Ouverture du compte" : le solde de départ, avec les opérations datées avant l'ouverture ;
- "Compte clôturé" : le reste de solde qui sort du total.

Pour regarder une zone de plus près :

1. Glissez la souris sur la courbe, du début à la fin de la zone. Vous pouvez aussi tourner la molette avec la touche Ctrl, ou écarter deux doigts sur un écran tactile.
2. La liste et ses soldes de début et de fin suivent la zone.
3. Cliquez sur "Tout voir" pour revenir à la période entière.

Un clic sur un jour de la courbe amène la liste à ce jour.

**Au mois.** La courbe a un point par fin de mois, et un tableau donne les montants. En tête du tableau, "Variation" part du solde de la veille de la période : pour l'année en cours, le 31 décembre. Le mois de janvier y est donc compté, alors que la première ligne du tableau est le 31 janvier. Le pas "jour" et le [Bilan](#bilan) donnent la même variation.

"Exporter CSV" enregistre pour Excel ce que la page montre sous la courbe : toutes les opérations de la zone affichée, ou le tableau des fins de mois.

Le graphique trace au plus 8 courbes, plus le total : au-delà (par exemple par compte), les comptes au plus petit solde en fin de période sont additionnés dans une courbe grise "Autres (N)". Le tableau, lui, garde une colonne par compte.

Au mois, le point du mois en cours donne la valeur à la date du jour : une opération datée plus tard n'y est pas. Jour par jour, elle apparaît à sa date si la période va jusque-là. Seuls les comptes en euros sont tracés (ou dans la devise de la plupart de vos comptes, si aucun n'est en euros) ; une ligne sous le titre nomme les devises laissées de côté.

Un compte ne compte qu'à partir de sa date d'ouverture. Un compte clôturé compte jusqu'au mois de sa dernière opération (jusqu'au jour de cette opération dans la vue par jour), puis plus du tout ; il ne compte jamais dans la valeur du jour. Un crédit partagé compte pour sa quotité, écrite à côté du nom du compte dans la liste.

Ce total ne se compare pas au "Solde" du tableau croisé. Le Solde additionne les revenus et les dépenses d'une période. Le patrimoine est la valeur de vos comptes à une date. Par exemple, le capital remboursé d'un crédit peut être une dépense dans le tableau croisé, alors qu'il ne change pas votre patrimoine : le compte baisse, la dette aussi.

### Bilan

Le bilan résume une période sur quelques feuilles, prêtes à imprimer ou à garder en PDF : bilan de l'année, dossier pour la banque, point à deux.

1. Cliquez sur "Bilan", en haut à droite de l'onglet États.
2. Choisissez la "Période" et les "Comptes" : les vôtres, avec les [comptes suivis à part](#compte-suivi-a-part), ou ceux d'une personne.
3. Choisissez un "Modèle", ou cochez vous-même les zones à montrer. La feuille change tout de suite.
4. Écrivez, si vous voulez, un titre et une note en tête.
5. Cliquez sur "Imprimer ou enregistrer en PDF". Dans la fenêtre d'impression, choisissez votre imprimante ou "Enregistrer au format PDF".

Vos choix sont retenus pour la fois suivante. Les modèles :

| Modèle | Ce qu'il garde |
| --- | --- |
| Complet | Toutes les zones |
| Dossier banque | Chiffres clés, matelas et charges fixes, patrimoine, revenus et dépenses, crédits |
| Point à deux | L'argent de tous les jours : sans matelas, patrimoine, placements ni crédits |
| Placements seuls | Les placements, rien d'autre |

Les zones :

| Zone | Ce qu'elle montre |
| --- | --- |
| À retenir | Les phrases à lire en premier : patrimoine, dépenses, titres, épargne, opérations sans catégorie |
| Chiffres clés | Patrimoine à la fin, revenus, dépenses, reste, pourquoi le patrimoine a changé et où est allé l'argent gardé |
| D'une année à l'autre | Revenus, dépenses, reste et patrimoine de vos cinq dernières années, celle en cours comprise |
| Matelas et charges fixes | Combien de mois couvre votre épargne disponible, ce qui part chaque mois quoi qu'il arrive |
| Patrimoine | La courbe jour par jour, puis chaque compte au début et à la fin de la période |
| Revenus et dépenses par mois | Un graphique et un tableau ; au-delà de 24 mois, une ligne par année |
| Catégories | Dépenses et revenus par catégorie, avec leur part du total |
| Plus grosses dépenses | Les 10 plus grosses dépenses, une par une |
| Abonnements et factures | Les paiements suivis dans l'[onglet Abonnements](#onglet-abonnements) et leur coût par an |
| Placements | Ce que chaque compte a reçu et rapporté, les titres du meilleur au moins bon, ce qui mérite un regard |
| Crédits | Reste à rembourser, capital remboursé et intérêts de la période |

**Pourquoi le patrimoine a changé** : la variation est la somme de trois causes. "Revenus moins dépenses" est ce que vous avez gardé. "Plus ou moins-values des titres" vient des cours. "Autres mouvements" n'est ni un revenu ni une dépense : un virement vers un compte non compté dans ce bilan (le compte commun, par exemple), le capital d'un crédit, un compte ouvert avec un solde.

**Où est allé l'argent gardé** : le reste, réparti selon la [disponibilité](#disponibilite) des comptes. Les hausses et baisses des titres n'y sont pas : ce n'est pas de l'argent que vous avez mis. "Crédits remboursés" est le capital rendu à la banque. Un montant négatif est de l'argent sorti de ces comptes.

**Matelas** : l'épargne disponible, divisée par ce qui sort en un mois ordinaire de la période : les dépenses, les mensualités de crédit et l'argent envoyé vers un compte non compté dans ce bilan. Il faut avoir indiqué la disponibilité "Épargne disponible" sur au moins un compte. Les charges fixes additionnent les mensualités de vos crédits et vos paiements suivis. Un crédit suivi aussi comme abonnement compterait deux fois : gardez-le dans un seul des deux.

**Les titres, du meilleur au moins bon** : la performance compte le cours et les dividendes, sur la période. Un achat en cours d'année ne la change pas : elle dit ce qu'a fait le titre, pas combien vous y avez mis. Les achats, ventes et frais d'un jour y comptent au cours de ce jour. L'écart se lit en points, par rapport à la moyenne de vos titres. Pour comparer à autre chose, choisissez un titre dans "Comparer les titres à", par exemple un ETF Monde que vous détenez ou dont vous saisissez le cours. Un titre acheté ou vendu en route est comparé sur les jours où vous l'aviez.

Une case vide veut dire "inconnu" : aucun cours saisi pendant la période. "Cours trop ancien" signale un cours vieux de plus d'un mois au début ou à la fin : la performance est alors approchée. Un fonds en euros n'a pas de cours ; sa performance apparaît quand ses intérêts sont saisis sur la période, et il n'entre pas dans la moyenne.

**À regarder de près** montre des faits, jamais un conseil d'achat ou de vente.

**Comparer à l'année d'avant** : la même période, un an plus tôt. La comparaison n'apparaît pas si vos opérations ne couvrent pas le début de cette période : une année à moitié remplie donnerait de fausses hausses.

Une période en cours s'arrête à aujourd'hui. Les montants sont dans une seule devise ; les comptes dans une autre devise sont cités en tête, non comptés. Si les montants sont masqués (mode discret), ils sont flous aussi sur le papier. Un PDF enregistré n'est pas chiffré : rangez-le en lieu sûr.

## Onglet Placements

L'onglet "Placements" tient les titres de vos comptes (actions, ETF, fonds, obligations, fonds en euros) : combien vous en avez, leur cours, leur valeur et leur gain. La valeur des titres entre dans le solde du compte, dans le tableau de bord et dans l'évolution du patrimoine. Tout fonctionne sans internet : vous saisissez les cours. Si vous le souhaitez, l'application peut aussi lire les cours en ligne (voir plus bas).

### Suivre un compte

Choisissez un compte dans "Suivre les titres d'un autre compte", puis cliquez sur "Suivre". Vous pouvez aussi cocher "Suivre les titres de ce compte" dans l'onglet Comptes. Le compte doit être en euros.

Pour ne plus suivre un compte, ouvrez-le et cliquez sur "Ne plus suivre" (ou décochez la case dans l'onglet Comptes). C'est refusé tant que le compte a des mouvements de titres (achat, vente, relevé) : supprimez-les d'abord dans sa vue "Historique". Le compte et ses opérations restent dans l'onglet Comptes.

L'accueil liste vos comptes : nombre de titres, espèces, valeur totale, plus-value, rendements (voir "Évaluation") et date de la dernière mise à jour. "À actualiser" signale un compte sans mise à jour depuis plus de 31 jours. Cliquez sur un compte pour l'ouvrir.

Au-dessus, des tuiles donnent les totaux des comptes ouverts : valeur totale, titres, espèces et plus-value. La plus-value n'additionne que les comptes dont le coût est connu ; s'il en manque, la tuile s'appelle "Plus-value (partielle)" et son info-bulle nomme les comptes laissés de côté.

Sous les tuiles, choisissez la vue "Comptes" (la liste ci-dessus) ou "Rendements" : une ligne par compte ouvert avec la valeur de ses titres, l'évolution sur la semaine, 4 semaines, 3 mois, l'année en cours, 1 an et 3 ans, le RT tout et le rendement annuel. La ligne Total porte sur tous les titres de tous les comptes à la fois : ce n'est pas une moyenne des comptes. Une case vide signale qu'aucun cours n'est assez proche du début de la période. Cliquez sur un compte pour voir le détail par titre.

Pour le détail d'un compte (rendements par titre, historique, journal des variations), ouvrez-le et choisissez la vue en haut : Titres, Évaluation, Rendements, Espèces, Historique ou Variations. Le bouton "Variations" de l'accueil donne le journal des variations de tous les comptes.

### Tous les titres

Le bouton "Titres" de l'accueil liste tous les titres enregistrés, même ceux qui ne figurent sur aucun relevé : nom, symbole, code ISIN, nature, comptes où ils apparaissent et utilisation (mouvements, revenus). Le nom ouvre la fiche du titre. La corbeille supprime un titre qui n'a ni mouvement ni revenu, par exemple un titre créé par erreur ; elle est grisée pour les autres.

### Saisir un relevé

C'est le geste principal : ayez le relevé de la banque sous les yeux.

1. Ouvrez le compte, vue "Titres", et choisissez la date du relevé.
2. La première fois, cliquez sur "Ajouter un titre" pour chaque ligne du relevé (nom, nature, code ISIN facultatif). Dès deux lettres tapées dans "Nom du titre", une liste propose les titres trouvés sur Yahoo Finance (nom, symbole, place) : en choisir un remplit le nom, la nature et la place de cotation (un cours en dollars est converti en euros, voir plus bas). Le code ISIN est rempli aussi : celui que vous avez tapé, ou, pour une place Euronext (Paris, Amsterdam, Bruxelles, Lisbonne, Oslo), celui que donne le site d'Euronext. Ailleurs (fonds, autres places), saisissez-le à la main. Une fiche de titre sans ISIN mais avec une place Euronext propose de même son ISIN : enregistrez pour le garder. Rien trouvé, ou pas d'internet : gardez simplement votre saisie. Seuls le texte tapé et le symbole choisi partent sur internet (Yahoo, Euronext). La même aide est proposée pour un nouveau titre dans Achat. Si le titre choisi est déjà dans vos titres (même symbole ou même ISIN), NovaCompte le sélectionne au lieu d'en créer un second et l'annonce par « Déjà dans vos titres ». Quand le relevé est daté du jour, le cours lu en ligne pour le titre choisi est prérempli dans sa case Cours, en orange comme une saisie : vérifiez-le, il n'est enregistré qu'avec "Enregistrer le relevé". Pour un relevé d'un autre jour, la case reste vide, le cours en ligne étant celui du jour.
3. Corrigez le nombre et le cours de ce qui a changé. Le coût total est facultatif : c'est ce que le titre vous a coûté en tout, il sert au calcul du gain. Sans lui, le gain reste vide.
4. Cliquez sur "Enregistrer le relevé".

Quand le relevé fait entrer un titre que le compte n'avait pas, NovaCompte demande s'il s'agit d'une position de départ. Si oui, enregistrez : sa valeur s'ajoute à votre patrimoine, sans compter dans les [variations](#variations) ni toucher aux espèces. Si vous venez de le payer avec les espèces du compte, annulez et saisissez un achat.

Un nombre modifié devient un relevé à cette date, sans effet sur les espèces : c'est ainsi que vous notez les frais prélevés en parts, les parts gratuites, l'abondement, un réinvestissement ou une division. Un écart de plus de 20 % vous est signalé avant l'enregistrement. Un cours vaut pour tous les comptes qui ont le titre.

Un fonds en euros vaut toujours 1,00 : le nombre est le montant en euros. "Sans cours" signale un titre qui compte à son coût, faute de cours.

### Actualiser tous les cours

Sur l'accueil, "Actualiser tous les cours" montre tous les titres détenus sur un seul écran. Choisissez la date, remplissez les cours qui ont changé, puis "Enregistrer les cours". Un cours ne peut pas être daté dans le futur. Pour une obligation cotée en % du nominal, vous pouvez taper le cours du relevé tel quel (103,85) : il est enregistré divisé par 100 (1,0385).

### Cours en ligne

Sur l'écran "Actualiser tous les cours", le bouton "Cours en ligne" lit le dernier cours de chaque titre détenu sur Yahoo Finance. Seuls les codes des titres (ISIN, symbole) partent sur internet, jamais vos montants ni vos comptes.

La liste montre, pour chaque titre, le cours lu, sa date et l'écart avec le dernier cours enregistré (colonne "Variation", en vert quand le cours monte, en rouge quand il baisse) :

| Etat | Sens | Coché au départ |
| --- | --- | --- |
| OK | cours récent et proche du précédent | oui |
| À vérifier | cours de plus de 7 jours, plus ancien que le dernier cours enregistré, ou écart de plus de 20 % | non |
| Déjà enregistré | ce cours est déjà noté à cette date | ne se coche pas |
| Erreur | symbole inconnu, ou cours dans une monnaie dont le taux de change est introuvable | ne se coche pas |

Cochez ce que vous gardez, puis "Enregistrer les cours cochés" : chaque cours est enregistré à sa propre date, celle de la dernière cotation donnée par Yahoo (la veille pour un fonds coté une fois par jour). Les titres sans place de cotation sont listés à part, et les fonds en euros ne sont jamais concernés. Les cours sont demandés en même temps pour tous les titres : sans connexion, le message arrive en quelques secondes.

Un cours dans une autre monnaie (une action américaine en dollars) est converti en euros au dernier taux de change connu de Yahoo. La remarque donne le calcul, par exemple « Converti : 400,00 USD x 0,9142 ». C'est approximatif : le taux est en léger différé et ce n'est pas celui de votre banque. Pour un cours directement en euros, choisissez plutôt une place européenne (voir ci-dessous).

### Place de cotation

Pour lire un cours en ligne, un titre a besoin de sa place de cotation (son symbole Yahoo, par exemple celui de Paris). Dans la fiche du titre, la recherche par ISIN propose les places trouvées ; "Choisir" lit le cours de la place et la garde ; un cours dans une autre monnaie est affiché converti en euros au taux du jour (par exemple « 400 USD x 0,9142 = 365,68 EUR »), approximatif. Les places de la zone euro (Paris, Xetra, Francfort, Amsterdam...) sont en tête de liste et sur fond coloré. Yahoo ne donne que sept réponses au plus : pour une action américaine, si vous préférez un cours directement en euros et qu'aucune place en euros n'apparaît, cherchez le nom complet (« Tesla Inc ») ou le symbole allemand (« TL0 », place Xetra). Vous pouvez aussi écrire le symbole à la main, ou le laisser vide ("aucun") : le titre se saisit alors à la main.

Pour un ISIN, Yahoo ne donne souvent que la place principale du titre (Tesla : le NASDAQ, en dollars). La recherche par ISIN est donc suivie d'une recherche par le nom du titre, dont les places sont listées sous "Par le nom" : c'est là que se trouvent souvent les places en euros (Xetra, par exemple). Un ISIN cherché remplit aussi le champ "Code ISIN" s'il est vide.

Une place choisie propose "Garder ce cours" : le cours lu (converti en euros s'il le faut) est enregistré à sa date, comme un cours en ligne, sans passer par "Actualiser tous les cours".

"Ajouter à Bourse" ajoute le symbole retenu à la liste de surveillance de l'onglet Bourse ; le bouton est grisé s'il y est déjà ou s'il n'y a pas de symbole.

La liste "Cours enregistrés" de la fiche donne la source de chaque cours : Saisi (à la main), En ligne (lu sur Yahoo) ou Money (repris de Money). Le cours d'un achat ou d'une vente n'y figure pas : il se corrige sur le mouvement.

Une obligation cotée en pourcentage du nominal (103,85 pour 103,85 %) se signale en cochant "Coté en % du nominal" : le cours lu en ligne est alors divisé par 100 (1,0385 par part), de même qu'un cours de 10 ou plus saisi à la main, dans un relevé, ou comme cours d'un achat ou d'une vente. Le "Nombre" d'une telle obligation est le nominal détenu : 1 000 à 103,85 coûtent 1 038,50 €. Les achats et ventes déjà enregistrés gardent leur montant, même si vous les modifiez sans toucher à leur cours.

### Évaluation

La vue "Évaluation" d'un compte reprend le gestionnaire de portefeuille de Money, à la date choisie :

| Colonne | Calcul |
| --- | --- |
| Montant investi | coût moyen des parts détenues, frais compris |
| Valeur | parts x dernier cours |
| Revenu | dividendes et intérêts reçus pour ce titre |
| Gain sur cours | valeur - montant investi |
| Plus-value | gain sur cours + revenu |
| RT tout | (valeur + ventes + revenus - achats) / achats |
| Rend. annuel | taux de rendement interne de tous les mouvements datés, en années de 365 jours |

Les frais payés en espèces et rattachés à un titre (une opération de frais qui le nomme) réduisent le résultat mais ne comptent pas comme argent investi : 1 000 € achetés, 50 € de frais et une valeur de 1 000 € donnent -5 %.

Le rendement annuel reste vide pour moins d'un an d'historique : annualiser quelques semaines donnerait des taux absurdes. Une case vide signale aussi un coût inconnu (relevé sans coût) : passez la souris dessus pour la raison. Le total est alors marqué "partiel" : il ne compte que les titres au coût connu, si bien que son revenu plus son gain sur cours donnent toujours sa plus-value (le revenu d'un titre au coût inconnu reste visible sur sa ligne). Des titres vendus en entier n'ont plus de ligne, mais leur revenu, leur gain sur cours et leur résultat restent dans le total du compte, sur une ligne "Titres vendus". Quand des parts au coût inconnu sont vendues en entier (ou qu'un relevé donne enfin leur coût), le calcul repart de ce jour-là. Les parts reçues ou prélevées sans argent (parts gratuites, frais en parts) ne comptent pas comme un achat : elles se voient dans la valeur. Les pourcentages restent lisibles en mode discret.

### Rendements

La vue "Rendements" donne l'évolution du cours de chaque titre sur une semaine, 4 semaines, 3 mois, l'année en cours, 1 an et 3 ans, puis le RT tout et le rendement annuel. Le cours de départ d'une période est le dernier cours connu avant son début, aussi ancien soit-il (comme Money) : un titre dont vous mettez le cours à jour tous les 15 jours a donc bien un taux sur la semaine. Une période reste vide seulement quand le titre n'a aucun cours avant son début. Pour le total du compte, une période compare la valeur des titres détenus à la date choisie, au cours du début et au cours de la fin.

### Grouper par type

La case "Grouper par type", dans la barre des vues "Titres", "Évaluation" et "Rendements", range les titres par nature : actions, ETF, fonds, obligations, fonds en euros, puis "Autre". Chaque nature commence par une ligne grisée avec son nom, son nombre de titres et son sous-total ; ses titres suivent, en retrait ; le total du compte reste en bas.

| Vue | Sous-total de chaque nature |
| --- | --- |
| Titres | valeur et gain (la valeur suit ce que vous tapez, précédée de « environ ») |
| Évaluation | montant investi, valeur, revenu, gain sur cours, plus-value, RT tout et rendement annuel |
| Rendements | valeur, évolution sur chaque période, RT tout et rendement annuel |

Les rendements d'une nature sont calculés sur ses seuls titres, comme ceux du total : le rendement annuel est le taux de rendement interne de leurs mouvements, pas une moyenne des lignes. Une nature dont un titre a un coût inconnu est marquée "partiel". Les titres vendus en entier restent sur la ligne "Titres vendus", hors des natures.

Le choix est gardé par le navigateur et vaut pour tous les comptes. Décochez la case pour revenir à la liste par nom.

La nature d'un titre se choisit à sa création et se corrige dans sa fiche (cliquez sur son nom), champ "Nature". Un titre repris de Money est classé "Action" s'il en est une pour Money, "Autre" sinon : un ETF ou un fonds repris de Money est à reclasser dans sa fiche pour rejoindre sa nature.

### Achat, vente, revenu

Dans un compte, les boutons du haut ouvrent une fenêtre qui montre l'effet sur les espèces :

| Bouton | Nombre de titres | Espèces |
| --- | --- | --- |
| Achat | augmente | diminuent du prix et des frais |
| Vente | diminue | augmentent du prix, moins les frais |
| Revenu | ne change pas | augmentent (dividende, intérêts) |

Un achat ou une vente n'est ni une dépense ni un revenu : il n'apparaît pas dans les états. Un revenu est une opération ordinaire, avec sa catégorie. Un arbitrage se note par une vente et un achat. Les versements et les frais prélevés en espèces se saisissent dans Transactions.

### Corriger ou supprimer

- Vue "Historique" : le crayon corrige un achat, une vente ou un relevé, la corbeille le supprime. Une correction qui rendrait une vente impossible est refusée.
- Vue "Espèces" : le crayon et la corbeille corrigent un revenu ; "Ouvrir dans Transactions" montre toutes les opérations.
- Nom d'un titre : ouvre sa fiche, avec ses cours enregistrés, que vous pouvez supprimer un par un.

Un compte dont les titres sont suivis ne se rapproche pas : ses achats et ventes n'ont pas d'opération à pointer.

### Variations

La vue "Variations" liste ce qui a fait monter ou baisser la valeur de vos titres. Elle existe pour un compte (à côté de "Historique") et pour tous les comptes (bouton "Variations" de l'accueil). Ce sont les mêmes montants que les lignes "Plus-values des titres" et "Moins-values des titres" de l'onglet États (voir [Tableau croisé](#tableau-croise)). Rien n'est saisi : tout est recalculé depuis vos cours et vos mouvements, donc un cours corrigé corrige aussi la vue.

Choisissez la "Période" (les mêmes qu'en États, plus "Tout" et "Plage personnalisée") et, si besoin, un titre. Chaque ligne donne :

| Colonne | Sens |
| --- | --- |
| Cause | Cours (nouveau cours), Achat, Vente ou Relevé ; "Achat + cours" ou "Vente + cours" quand un cours a aussi été enregistré ce jour-là |
| Ancien cours, Cours | le cours avant et après, avec leur date |
| Variation | l'écart entre les deux cours, en % |
| Effet | le gain (en vert) ou la perte (en rouge), en euros ; au survol d'un achat, d'une vente ou d'un relevé, son détail |

Le pied du tableau donne le total des plus-values, des moins-values et le solde de la période.

- Un nouveau cours vaut nombre de parts x (nouveau cours - ancien cours).
- Les frais d'un achat ou d'une vente comptent en moins-value ; une vente compte l'écart entre son prix et le dernier cours connu.
- La vue donne une ligne par titre et par jour. Un achat (ou une vente) et un cours enregistré le même jour, saisi ou lu en ligne, tiennent donc en une seule ligne, "Achat + cours" : le nouveau cours n'est pas oublié, il est compté dans cette ligne. Laissez la souris sur son effet pour le détail : "Parts déjà détenues" (leur hausse ou leur baisse depuis l'ancien cours), "Parts achetées" ou "Parts vendues" (l'écart entre le cours du jour et le prix du mouvement) et "Frais". Les trois s'additionnent pour donner l'effet. Exemple : 10 parts détenues à 100, 6 achetées à 109 avec 2 de frais le jour où le cours passe à 110, soit +100 + 6 - 2 = +104.
- Un relevé qui part de zéro (position de départ, reprise Money, titre ajouté) ne compte pas : seules les variations suivantes comptent. Un relevé qui change un nombre déjà détenu compte la valeur ajoutée ou retirée, moins le versement qu'il déclare (coût total). Saisir ou corriger seulement le coût total, sans changer le nombre, ne compte pas. C'est ainsi qu'un fonds en euros ou un PEE mis à jour par relevé montre ses intérêts ou son abondement.
- Un mois sans nouveau cours n'a pas de ligne pour ce titre : la variation tombe le mois où le cours est enregistré.
- Des parts passées d'un compte à l'autre par deux relevés donnent une perte dans le compte qui les perd, rien dans celui qui les reçoit s'il n'en avait pas.

"À vérifier" signale un cours qui a varié de plus de 20 % : souvent une faute de frappe. Sans cours précédent, le cours est comparé au coût moyen d'une part. Le crayon (ou le nom du titre) ouvre sa fiche, où le cours se corrige ou se supprime ; il est grisé quand le cours vient d'un achat ou d'une vente d'un autre compte, qui se corrige sur ce mouvement. Sur une ligne d'achat, de vente ou de relevé, l'icône d'historique ouvre le mouvement dans "Historique" ; sur une ligne "Achat + cours" ou "Vente + cours", un crayon ouvre en plus la fiche du titre, pour corriger le cours du jour. Les montants sont floutés en mode discret ; les pourcentages restent lisibles.

#### Titre ajouté sans cours : le premier cours ne compte pas

Un titre ajouté avec un nombre de parts et un coût total, mais sans cours, vaut son coût tant qu'aucun cours n'est connu. Son premier cours ne compte ni en plus-value ni en moins-value : comme un relevé de départ, il fixe la valeur, et seules les variations suivantes comptent. L'écart avec le coût se voit dans la vue "Évaluation" (gain sur cours), pas dans un mois des états.

| Date | Ce que vous faites | Valeur retenue | Plus-values du mois |
| --- | --- | --- | --- |
| 10 janvier | "Ajouter un titre" : 100 parts, coût total 5 000 €, cours laissé vide | 5 000 € (le coût) | 0 € |
| février à avril | rien | 5 000 € | 0 € |
| 15 mai | vous saisissez le cours : 80 € | 100 x 80 = 8 000 € | 0 € |
| 20 juin | nouveau cours : 82 € | 8 200 € | +200 € |

Une exception : si ce premier cours est le prix d'une vente de ces parts, la vente garde son résultat (prix moins coût). Vendre les 100 parts à 80 € le 15 mai compte +3 000 € ce mois-là. Même règle pour un titre ajouté sans coût ni cours.

## Onglet Crédits

L'onglet "Crédits" suit vos emprunts (immobilier, consommation, véhicule) : le capital restant dû, les intérêts payés et restants, le pourcentage remboursé et la date de fin, échéance par échéance. Il porte le badge **beta** : la fonctionnalité est expérimentale, ses calculs et son écran peuvent encore changer. Vérifiez les chiffres avec ceux de votre banque et signalez tout écart.

Le principe : chaque crédit a un compte de type **Crédit** (disponibilité **Dettes**), dont le solde négatif est le capital restant dû. La mensualité prélevée sur votre compte bancaire devient un virement vers ce compte : la part de capital n'est plus une dépense (c'est de l'épargne), seuls les intérêts et l'assurance le sont. Le crédit agit ainsi partout : patrimoine, états, épargne, Sankey.

L'accueil liste vos crédits : reste dû, part (quotité), pourcentage remboursé, intérêts payés et restants, mois de la dernière échéance et nombre de contrôles en défaut. Le pourcentage remboursé est accompagné d'une barre qui se remplit au fil des échéances. Cliquez sur un titre de colonne pour trier la liste (un second clic inverse l'ordre ; les montants, pourcentages et dates commencent par le plus grand ou le plus récent). Cliquez sur un nom pour ouvrir sa fiche.

### Créer un crédit

Cliquez sur "Nouveau crédit" et recopiez votre contrat :

| Champ | À quoi il sert |
| --- | --- |
| Nom, Établissement | Le nom du compte Crédit créé avec la fiche, et la banque. |
| Compte de prélèvement | Le compte d'où partent les mensualités ; il limite la recherche des prélèvements à rattacher. Créez-le d'abord dans l'onglet Comptes s'il manque. |
| Type | Immobilier, Consommation, Véhicule ou Autre. |
| Capital emprunté, Taux nominal annuel | Le taux du contrat hors assurance (3,445 pour 3,445 %), pas le TAEG. Le TAEG se note à part, pour mémoire. |
| Première échéance, Nombre d'échéances | La date du premier prélèvement et la durée en mois (600 au plus, soit 50 ans). Les échéances suivantes tombent le même jour du mois (le dernier jour pour un mois plus court). |
| Mensualité hors assurance | Remplie par le calcul dès que capital, taux et durée sont saisis. Si le contrat donne un autre chiffre (arrondi de la banque), gardez celui du contrat : l'écart est signalé sous le formulaire. |
| Assurance par mois | L'assurance emprunteur, fixe, en plus de la mensualité. |
| Quotité (%) | Votre part du crédit : 100 si vous le portez seul, 50 pour un crédit à deux (voir plus bas). |
| Point de départ | "Depuis l'origine" ou "En cours de route", avec la date et le capital restant dû connu à cette date. |
| Suivi à part | Proposé comme le compte de prélèvement ; voir [Compte suivi à part](#compte-suivi-a-part). |

"Depuis l'origine" suit le crédit dès sa première échéance : les prélèvements passés peuvent être rattachés, ce qui les retire des dépenses des années passées (les états deviennent justes). "En cours de route" part d'un capital restant dû connu : seules les échéances suivantes comptent, les prélèvements plus anciens restent des dépenses.

Le compte Crédit est créé avec la fiche et apparaît dans l'onglet Comptes. Sa fiche se modifie ici, par "Modifier" : changer le capital, le taux ou la durée d'un crédit calculé recalcule tout son tableau.

### La fiche d'un crédit

- En tête, le reste dû, votre part quand la quotité n'est pas de 100 %, les intérêts payés et restants et le coût total (intérêts et assurance), puis une barre qui montre la part du capital remboursée et la prochaine échéance.
- Les **contrôles** (voir plus bas).
- Les boutons "Rechercher les prélèvements", "Recaler" et "Reprendre le tableau de la banque".
- Les caractéristiques du crédit.
- Le **tableau d'amortissement** : pour chaque échéance la mensualité, le capital, les intérêts, l'assurance et le capital restant dû. Une échéance passée est marquée "Payée", "Manquante", "Écart", "Relevé manquant" ou "Payée ailleurs" (voir plus bas) ; la prochaine est mise en évidence.

Pour chaque échéance échue, NovaCompte écrit lui-même dans le compte Crédit une opération d'intérêts (catégorie "Intérêts d'emprunt") et, s'il y a une assurance, une opération d'assurance (catégorie "Assurance emprunteur"), sous le parent "Crédits". Ces opérations sont réécrites depuis le tableau à chaque changement du crédit et une fois par jour, dès le premier affichage d'un solde (tableau de bord, Comptes, États, Crédits ou Claude) : une échéance échue compte partout sans ouvrir l'onglet Crédits. Les modifier à la main ne sert à rien, la modification est défaite à la synchronisation suivante.

Quand le capital restant dû atteint zéro, la fiche propose "Clôturer le compte" : une clôture ordinaire (voir [Compte clôturé](#compte-cloture)).

"Supprimer" efface le crédit, son compte Crédit, son tableau et les opérations écrites par NovaCompte. Les prélèvements rattachés redeviennent des opérations ordinaires, sans catégorie. C'est refusé tant qu'une règle ou un import vise encore le compte.

### Rechercher les prélèvements

"Rechercher les prélèvements" examine toutes les échéances échues du crédit et cherche, sur **tous vos comptes**, les débits qui pourraient les payer. Le compte de prélèvement a pu changer en cours de prêt : chaque opération proposée montre son compte et sa catégorie. La fenêtre a deux parties.

- **Avant le début du suivi** : un crédit créé "en cours de route" n'est suivi qu'à partir de sa date de départ. Les mensualités payées avant restent des opérations ordinaires, souvent rangées dans une catégorie de type transfert (par exemple "Mouvements de dettes > Capital remboursé" après une reprise Money) : elles n'apparaissent alors dans aucun état. Cette partie les retrouve. Les échéances plus anciennes que votre première opération dans NovaCompte ne sont pas examinées.
- **Depuis le début du suivi** : les échéances sans prélèvement, puis, repliées, celles déjà rattachées.

Chaque échéance a un état :

- **trouvée** : un débit du montant exact (mensualité plus assurance, au centime), à 7 jours de l'échéance au plus, avec le libellé habituel du crédit. Un débit trouvé seul en face de son échéance est déjà choisi. Ces échéances sont repliées sous une ligne qui dit combien seront rattachées, compte par compte ("24 échéances trouvées, toutes à rattacher").
- **douteuse** : un débit qui ne remplit pas toutes ces conditions. Le motif s'affiche : "montant" (à 10 % au plus), "date" (à 20 jours au plus) ou "libellé" (montant exact, mais libellé inconnu). Il n'est jamais choisi d'avance.
- **manquante** : rien trouvé. "Désigner une opération" liste les débits de tout montant à 45 jours de l'échéance : choisissez le bon. Sinon, deux choix :
  - **"Relevé manquant"** : le relevé de ce mois n'est pas dans NovaCompte. Rien ne prouve le paiement : l'échéance n'est jamais marquée "Payée", elle reste **à retrouver**, et la fiche du crédit le rappelle. Le jour où vous importez le relevé, "Rechercher les prélèvements" propose le vrai prélèvement, qui prend la place.
  - **"Payée ailleurs"** : vous savez que l'échéance a été payée, depuis un compte absent de NovaCompte (ancien compte, compte d'un proche).

  Dans les deux cas, NovaCompte écrit une opération sur le compte Crédit : la dette baisse comme le prévoit le tableau, aucun de vos comptes ne bouge et l'échéance ne compte dans aucun état.

NovaCompte apprend le **libellé habituel** du crédit tout seul : celui des prélèvements déjà rattachés, et celui qui paie le montant exact d'au moins trois échéances (il peut y en avoir plusieurs, si la banque a changé). Les numéros du libellé sont ignorés. Dès qu'un libellé est connu, un achat d'un montant proche n'est plus proposé.

Les échéances qui attendent un choix de votre part restent toujours visibles. Celles d'avant le premier prélèvement connu, sans aucune opération, sont repliées à part.

Une seule opération par échéance, et une opération n'est proposée que pour une échéance.

**Dates qui changent.** Si plusieurs échéances de suite sont payées avec le même retard (la banque a changé le jour de prélèvement), une ligne les groupe : "À partir de l'échéance 12, les prélèvements arrivent 8 jours après la date prévue". "Tout accepter" les choisit toutes. Un prélèvement que vous avez choisi ne déclenche plus le contrôle "Date". Si rien n'a été prélevé un mois entre deux échéances payées, la fenêtre suggère un **report** d'échéance : reprenez alors le tableau d'amortissement de la banque, qui porte les nouvelles dates (bouton "Reprendre le tableau de la banque"), puis relancez la recherche.

**La date de départ recule.** Quand vous faites un choix pour chaque échéance qui précède le début du suivi, sans trou, le suivi recommence plus tôt. La fenêtre affiche "Le suivi commencera à l'échéance N" et le met à jour à chaque choix. Une échéance laissée sans choix arrête la reprise : le suivi avance mois par mois, sans en sauter, et les échéances plus anciennes restent **en attente**, même trouvées. Un encadré en haut de la fenêtre nomme alors les mois qui manquent ("Il manque 3 mois : octobre 2021, novembre 2021, juin 2022"), avec un bouton pour les marquer tous "Relevé manquant" ; "Valider" demande confirmation avant de laisser des échéances en attente. Si vous avez le relevé, importez-le plutôt, puis relancez la recherche. Le tableau d'amortissement ne change pas. Le compte Crédit s'ouvre plus tôt, avec le capital restant dû du tableau. À l'ancienne date de départ, l'écart éventuel avec le chiffre de la banque saisi à la création est écrit en "Recalage". Les intérêts et l'assurance des échéances reprises apparaissent ensuite dans les états passés, et l'option "Compter le capital remboursé" (onglet États) compte ces mensualités.

"Valider" applique tout en une fois. NovaCompte fait d'abord une **sauvegarde** de la base (nommée "avant rattachement crédit" suivi du nom du crédit, voir [Sauvegarde et restauration](#sauvegarde-et-restauration)). Chaque débit choisi devient ensuite un virement vers le compte Crédit : il quitte les dépenses et sa catégorie est mise de côté. Le montant et la date de l'opération bancaire ne changent jamais.

**Défaire.** "Délier" défait un rattachement, un à la fois, dans la fenêtre (échéances déjà rattachées) ou dans les contrôles : le débit redevient une opération ordinaire et retrouve la catégorie qu'il avait avant (un débit rattaché avant cette version reste sans catégorie). "Annuler" retire une échéance marquée "Relevé manquant" ou "Payée ailleurs". La date de départ ne bouge pas : l'échéance redevient manquante. Pour annuler une grosse erreur d'un coup, restaurez la sauvegarde.

Pour les mois suivants, une règle de virement vers le compte Crédit (onglet Règles) rattache les prochains prélèvements à l'import. Claude peut la proposer. Un débit envoyé vers un compte Crédit, par une règle, dans l'aperçu d'un import ou à la main dans l'onglet Transactions, y crée aussitôt sa contrepartie : le compte Crédit n'est jamais importé, il n'y a pas d'autre côté à attendre, et la dette baisse tout de suite. Un virement vers le compte Crédit resté "en attente" (fait avant cette version) est proposé dans "Rechercher les prélèvements" : le rattacher crée sa contrepartie.

### Contrôles

Les contrôles comparent le tableau et les prélèvements rattachés, sans rien corriger :

- "Manquant" : une échéance échue sans prélèvement rattaché ;
- "Montant" : un prélèvement différent de la mensualité plus l'assurance (l'écart est affiché) ;
- "Date" : un prélèvement à plus de 7 jours de son échéance ;
- "Solde" : le solde du compte Crédit diffère du capital restant dû du tableau à la dernière échéance échue, ou du chiffre d'un recalage daté après elle.

Le bouton "Délier" d'un prélèvement en écart défait son rattachement : le débit redevient une opération ordinaire, avec la catégorie qu'il avait avant d'être rattaché (la sauvegarde faite avant le rattachement permet de tout retrouver). Un prélèvement que vous avez désigné vous-même, dans "Rechercher les prélèvements", ne déclenche pas le contrôle "Date".

### Recaler

Votre banque affiche un capital restant dû à une date (relevé annuel, espace client) : "Recaler" aligne le crédit sur ce chiffre. NovaCompte écrit l'écart dans le compte Crédit, une opération "Recalage" datée de ce jour-là, pour que le solde égale le chiffre de la banque. Pour un tableau calculé, la fiche affiche aussitôt ce chiffre comme reste dû, jusqu'à l'échéance suivante (zéro après un remboursement anticipé total).

- Pour un tableau calculé, les échéances suivantes sont recalculées depuis ce capital, avec la même mensualité : après un remboursement anticipé, la durée raccourcit. Le recalage est gardé : si vous modifiez ensuite le crédit (l'assurance, par exemple), le tableau recalculé repart de ce chiffre à cette date et le remboursement anticipé n'est pas perdu. La fiche indique le dernier recalage ; la "Durée du contrat" reste celle du contrat, la dernière échéance réelle est donnée en tête de fiche.
- Pour un tableau repris de la banque, rien n'est recalculé : un écart de plus d'un euro est refusé ; reprenez alors le nouveau tableau de la banque. L'écart accepté (un euro au plus) ne déclenche pas le contrôle "Solde".

Le dernier chiffre saisi fait foi. Un recalage daté avant un recalage déjà fait le remplace : l'opération "Recalage" plus récente est retirée, pour ne pas corriger deux fois le même écart.

La date du chiffre de la banque ne peut être ni dans le futur ni avant l'ouverture du compte Crédit (le point de départ du crédit). Reprendre le tableau de la banque efface le dernier recalage : le tableau de la banque contient déjà ce qui s'est passé.

### Reprendre le tableau de la banque

Le tableau calculé peut différer de celui de la banque de quelques centimes (arrondis), et il ne connaît ni les intérêts intercalaires ni les paliers. Si vous avez le tableau d'amortissement de la banque, copiez-le depuis Excel ou un PDF et collez-le dans "Reprendre le tableau de la banque", une ligne par échéance : date, mensualité hors assurance, capital, intérêts, assurance (facultative) et capital restant dû, séparés par des tabulations ou des points-virgules. Une ligne de titres en tête est ignorée. Claude peut aussi lire le tableau dans un PDF ou une capture et le reprendre pour vous.

Chaque ligne est vérifiée (aucun montant négatif, capital plus intérêts égal à la mensualité, capital restant dû qui suit, dates croissantes, et un capital emprunté positif en première ligne) ; une incohérence est refusée avec le numéro de la ligne fautive. Le tableau repris remplace l'ancien et fait foi : ses conditions (taux, durée, mensualité) ne se modifient plus qu'en reprenant un nouveau tableau.

### Quotité et suivi à part

- La **quotité** ne touche que le patrimoine : un crédit à 50 % compte pour la moitié de son solde dans le patrimoine du tableau de bord et des états. Le compte Crédit garde le capital restant dû total (onglets Comptes et Crédits), et les intérêts, l'assurance et les mensualités restent comptés en entier.
- **Suivi à part** est celui du compte Crédit : un crédit suivi à part (le crédit du compte commun) sort du patrimoine et de l'épargne comme tout [compte suivi à part](#compte-suivi-a-part).

### Limites de la beta

- Pas de taux variable, de différé d'amortissement, de modulation d'échéances ni de prêt à paliers saisis par paramètres : reprenez dans ces cas le tableau de la banque, qui n'est jamais recalculé.
- Un remboursement anticipé garde la mensualité (la durée raccourcit) ; si la banque a baissé la mensualité, reprenez son nouveau tableau.
- La quotité porte sur la dette seule, sans la valeur du bien : un crédit immobilier à 50 % fait entrer la moitié de la dette dans le patrimoine alors que la maison n'y est pas encore.
- Un crédit compté dans le patrimoine mais prélevé sur un compte suivi à part (le compte commun) fait entrer du capital dans votre patrimoine sans revenu en face : le capital remboursé par le compte commun. Aucun traitement particulier en beta ; choisissez crédit par crédit.
- Les contrôles ne remontent pas dans l'alerte "À faire" du tableau de bord.
- La reprise d'un fichier Money ne crée pas de crédit.

## Onglet Abonnements

L'onglet "Abonnements" répond à trois questions : combien coûtent vos paiements réguliers sur une année, lesquels ont augmenté, lesquels s'arrêtent ou continuent alors qu'ils ne devraient pas. NovaCompte les trouve dans vos opérations ; vous décidez lesquels suivre. L'onglet ne modifie jamais une opération.

### Les paiements réguliers trouvés

L'onglet "À trier" liste les dépenses qui reviennent au même rythme : chaque semaine, chaque mois, tous les 2 mois, chaque trimestre, tous les 6 mois ou chaque année. Deux sortes de paiements sont reconnues :

- les paiements **au même prix** : une plateforme de films, une assurance, un forfait. Un changement de prix ne coupe pas la série, il est noté comme une augmentation ou une baisse ;
- les **factures dont le montant change** à chaque fois : l'énergie, l'eau, la cantine. Le prix affiché est alors une moyenne de la dernière année, écrite "env.".

Il faut en général trois paiements au même rythme ; deux suffisent pour un paiement annuel, six sont demandés pour un paiement hebdomadaire. Les virements entre vos comptes et les lignes produites par l'onglet Crédits ne sont pas comptés.

Deux lignes peuvent avoir le même nom, le même prix et la même date : le compte est alors écrit après le nom. Une banque prend par exemple les mêmes frais de tenue de compte sur chacun de vos comptes. Ce sont deux paiements : chaque ligne se suit, s'écarte et se renomme sans toucher à l'autre. Sur un même compte, deux paiements égaux sont séparés par leur date : un forfait pris le 5, un autre le 19. Pris le même jour sur le même compte, ils sont additionnés.

1. Cliquez sur une ligne pour voir à droite les opérations trouvées et leur courbe.
2. Cliquez sur "Suivre" pour le garder, ou sur "Écarter" pour qu'il ne soit plus proposé. Le paiement suivant s'affiche à sa place : vous pouvez trier toute la liste sans quitter le panneau.
3. Si le nom ne vous dit rien, cliquez sur "Modifier..." : donnez le vôtre, ajoutez une note si besoin, puis cliquez sur "Suivre".
4. "Tout suivre" garde toute la liste d'un coup. "Tout écarter" l'écarte, après une question : les paiements passent dans l'onglet "Écartés".

Le type proposé se change dans le détail, avant de cliquer sur "Suivre" : voir [Choisir ou ajouter un type](#choisir-ou-ajouter-un-type).

Un magasin où vous allez souvent peut être proposé par erreur : écartez-le.

### Les paiements suivis

En haut, une phrase donne le coût des paiements suivis : par mois en moyenne, puis par an. Les montants de devises différentes ne sont jamais additionnés : chaque devise a sa ligne.

Dessous, l'écran a deux parties : la liste à gauche, le détail à droite. Quatre onglets choisissent la liste ; un onglet vide ne s'affiche pas.

| Onglet | Ce qu'il contient |
| --- | --- |
| Suivis | Les paiements que vous suivez |
| À trier | Ceux que NovaCompte a trouvés et qui attendent votre choix |
| Résiliés | Ceux que vous avez arrêtés |
| Écartés | Ceux que vous ne voulez pas suivre |

La liste des paiements suivis donne pour chacun :

| Colonne | Ce qu'elle dit |
| --- | --- |
| Nom | Votre nom, puis votre note ; le compte, si deux paiements ont le même nom ; le libellé de la dernière opération s'affiche quand la souris est sur le nom |
| Nb | Le nombre de paiements trouvés, sur cinq ans au plus ; la souris dessus donne la date du premier |
| Prix | Le dernier prix payé et son rythme, ou la moyenne de la dernière année pour une facture ("env.") ; une hausse de moins d'un an est écrite devant |
| Par an | Le prix ramené à une année |
| Prochain | La date attendue du prochain paiement, ou "En retard" (paiement attendu, pas vu), "Arrêté ?" (plusieurs paiements manqués), "Aucun paiement" |

Au-dessus, des boutons montrent un seul type de paiement : abonnements, factures, assurances...

"En retard" ne s'affiche que si le compte a des opérations plus récentes que la date attendue : un relevé pas encore importé n'est pas un paiement manqué.

### Le détail d'un paiement

Cliquez sur une ligne : le panneau de droite montre ce paiement, et la ligne reste marquée. Vous y trouvez son prix, son dernier changement de prix, son type, sa catégorie, son compte, le nombre de paiements et la date du prochain, puis sa courbe, les boutons pour agir et ses dernières opérations. "Voir les ... paiements" les affiche toutes.

La croix ferme le détail. Le panneau montre alors le total suivi et sa part par type : abonnements, factures, assurances, prêts, vos types.

Sur un petit écran, le détail prend la place de la liste ; "Retour à la liste" y revient.

### Voir et comparer les courbes

La courbe du panneau est celle du paiement choisi, suivi ou non. Sans paiement choisi, c'est le total des paiements suivis. Les paiements résiliés y comptent jusqu'à leur dernier paiement, sinon le passé paraîtrait moins cher qu'il ne l'était.

Pour comparer plusieurs paiements suivis :

1. Cliquez sur "Comparer", au-dessus du panneau : une case s'affiche devant chaque nom.
2. Cliquez sur les lignes voulues. Seize courbes au plus s'affichent ensemble ; à partir de la neuvième, les couleurs reviennent, en pointillés.
3. "Tout décocher" revient au total. Cliquez de nouveau sur "Comparer" pour revenir au détail ; vos cases sont gardées.

Choisissez la période au-dessus de la courbe : 1 an, 3 ans, 5 ans, ou "Dates" pour donner les vôtres. La courbe compte en mois entiers et remonte à cinq ans au plus.

| Choix | Pour un paiement | Pour le total |
|---|---|---|
| Par mois | Son prix ramené à un mois : 60 € par an comptent pour 5 € | Le coût mensuel de tous les paiements |
| Prix payé | Le dernier prix payé, tel quel | La somme vraiment payée chaque mois |

"Par mois" permet de comparer un paiement annuel et un paiement mensuel. Une facture dont le montant change y compte pour son montant du mois : la fin de la courbe peut donc différer un peu de la moyenne écrite en haut de l'onglet. Un paiement n'a pas de courbe avant sa première opération connue : le total des mois les plus anciens peut être incomplet.

Des montants de deux devises ne s'additionnent pas : le total garde la devise principale et dit laquelle il laisse de côté.

NovaCompte se souvient de la période, du choix des montants et des cases cochées.

### Trier, choisir les colonnes, serrer les lignes

- Cliquez sur le titre d'une colonne pour trier la liste ; cliquez encore pour inverser l'ordre. Une petite flèche montre la colonne du tri.
- Le bouton "Colonnes", au-dessus du détail, choisit celles à afficher dans "Suivis" et dans "À trier". Vous pouvez y ajouter "Catégorie", "Compte", "Type", "Rythme", "Par mois", "Évolution", "Dernier", "État", "Libellé" et "Note", que le détail donne aussi. "Colonnes d'origine" revient au choix de départ.
- "Lignes serrées", en haut du même menu, tient chaque paiement sur une ligne. Un texte coupé s'affiche en entier quand la souris est dessus. Décochez-la pour des lignes plus aérées.

NovaCompte se souvient de ces choix, liste par liste.

### Choisir ou ajouter un type

Le type est une liste, dans le détail d'un paiement et dans la colonne "Type" si vous l'affichez : cliquez dessus pour le changer. NovaCompte connaît Abonnement, Facture, Assurance, Prêt et Autre.

Pour ajouter le vôtre, choisissez "Nouveau type...", donnez son nom (par exemple "Dons" ou "École"), puis enregistrez. Il est ensuite proposé pour tous les paiements, avec son total et son filtre. Un type que plus aucun paiement ne porte disparaît de la liste.

Un prêt déjà suivi dans l'[onglet Crédits](#onglet-credits) n'apparaît pas ici si ses prélèvements y sont rattachés : il serait compté deux fois.

### Rapprocher les opérations d'un paiement

Une banque change parfois le libellé d'un prélèvement, et le même paiement n'a pas toujours le même nom selon la façon de l'importer. NovaCompte reconnaît seul la plupart de ces changements. Quand il n'y arrive pas, le paiement passe "En retard" alors qu'il a bien été prélevé. Si des opérations du même prix sont passées aux dates attendues, le détail affiche alors "1 opération proche" : cliquez dessus.

Cette fenêtre s'ouvre aussi par le bouton "Rapprocher..." du détail :

- **Rattacher une opération** : les opérations qui ressemblent au paiement sont proposées, les plus probables en premier. Vous pouvez aussi en chercher une par son nom. Cliquez sur "Rattacher".
- **Noms reconnus** : le nom d'une opération rattachée est retenu, et les paiements suivants sous ce nom sont reconnus seuls. La croix oublie un nom, avec les opérations rattachées sous ce nom.
- **Opérations de ce paiement** : "Détacher" en retire une qui n'a rien à y faire. Elle n'y reviendra pas toute seule.
- **Opérations détachées** : "Remettre" en rend une au paiement.

Une opération n'appartient qu'à un seul paiement : la rattacher ici la retire de l'autre. Le rapprochement ne modifie jamais l'opération elle-même.

Si un paiement proposé est en fait un paiement déjà suivi sous un autre libellé, le même bouton de son détail permet de choisir lequel : toutes ses opérations y sont rattachées.

### Modifier, résilier, ne plus suivre

Cliquez sur la ligne d'un paiement suivi, puis sur "Modifier...". Vous pouvez changer son nom, son type, son rythme et écrire une note (une date d'engagement, par exemple). Le nom et la note s'affichent dans la liste ; ils ne changent ni vos opérations ni la reconnaissance des paiements suivants.

- **"Résilié..."** demande la date de résiliation. NovaCompte ne résilie rien à votre place : faites la démarche auprès du fournisseur. Le paiement sort des totaux et passe dans l'onglet "Résiliés". Si un paiement passe quand même après cette date, une alerte vous prévient.
- **"Ne plus suivre"** oublie votre choix : le paiement est de nouveau proposé s'il est toujours régulier.
- Les onglets "Résiliés" et "Écartés" ont un bouton "Suivre de nouveau".

### Les alertes

Trois alertes s'affichent en haut de l'onglet et dans le bloc "À faire" du tableau de bord : un prix a augmenté (dans les 100 derniers jours), un paiement attendu n'est pas venu, un paiement est passé après une résiliation. "Voir" affiche le paiement ; "Vu" efface l'alerte ; une nouvelle augmentation en crée une autre. Les alertes ne citent aucun montant : elles restent lisibles quand les montants sont masqués.

### Ajouter un paiement à la main

NovaCompte ne peut pas deviner un abonnement annuel payé une seule fois. Cliquez sur "Ajouter un paiement", cherchez une de ses opérations par son nom, choisissez-la, donnez son rythme, puis cliquez sur "Suivre". Les paiements suivants seront rattachés seuls.

### Choisir les comptes

Les listes en haut de l'onglet filtrent les paiements par compte et par personne. Un paiement est rangé sous le compte qui l'a payé en dernier. Les totaux et les alertes de l'onglet suivent ce choix, que NovaCompte retient.

Les [comptes suivis à part](#compte-suivi-a-part) (compte commun, compte d'un enfant) sont laissés de côté au départ. Choisissez "Avec" ou "Seulement" dans "Comptes suivis à part" pour les voir. Un compte ou une personne coché est toujours montré.

Quand des paiements suivis sont sur d'autres comptes, une ligne sous la liste dit combien. "Voir tous les comptes" les affiche.

## Onglet Bourse

L'onglet "Bourse" vous permet de suivre des valeurs (actions, ETF, indices, cryptomonnaies) et de regarder leurs courbes, comme dans une application de bourse. C'est une liste de surveillance : elle n'a aucun lien avec vos comptes, vos opérations ou votre patrimoine, et vous n'y saisissez ni quantité ni prix d'achat.

### Ajouter, ranger et retirer une valeur

1. Tapez au moins deux lettres du nom ou du symbole dans "Ajouter : nom ou symbole" (par exemple "air liquide", "CAC 40" ou "bitcoin").
2. Cliquez sur la valeur voulue dans la liste qui s'ouvre. Une même société peut être cotée sur plusieurs places : la place est indiquée sous le nom (Paris, XETRA...).

Chaque ligne montre le nom, le symbole et la place, une petite courbe, le dernier cours et la variation (verte si elle monte, rouge si elle baisse). Les flèches de la ligne la déplacent avant ou après ; la corbeille la retire de la liste.

Les boutons "Petites courbes", sous la recherche, choisissent la période de ces petites courbes pour toute la liste : "1J" (le jour, choix par défaut), "1S", "1M", "6M", "1A", "5A" ou "Max". La variation de chaque ligne suit la même période : celle du jour sur "1J", depuis le début de la période sinon (survolez-la pour le rappel). Ce choix est indépendant de la période de la grande courbe et il est gardé pour vos prochaines visites.

### Courbes et périodes

Cliquez sur une valeur pour afficher sa courbe à droite. Les boutons "1J", "1S", "1M", "6M", "1A", "5A" et "Max" choisissent la période : un jour, une semaine, un mois, six mois, un an, cinq ans ou tout l'historique. La courbe est verte si la valeur a monté sur la période, rouge si elle a baissé, et la variation sur la période s'affiche à côté du cours. Survolez la courbe pour lire le cours à une date. Sous la courbe : ouverture, plus haut et plus bas du jour, plus haut et plus bas sur un an, devise. La période choisie est gardée pour vos prochaines visites.

### D'où viennent les cours

Les cours viennent de Yahoo Finance. Ils sont différés (de quelques minutes à un quart d'heure selon la place) et mis à jour quand vous ouvrez l'onglet ou cliquez sur "Actualiser" ; pendant le chargement, le haut de l'onglet affiche "Chargement des cours..." et le bouton reste grisé. NovaCompte les garde quelques minutes pour ne pas redemander à Yahoo à chaque clic : l'heure affichée ensuite ("Mis à jour a ...") est celle où Yahoo a réellement été lu, pas celle du clic.

NovaCompte va sur internet à trois endroits seulement : les cours (cet onglet et l'onglet Placements), la connexion bancaire si vous l'avez configurée, et la recherche d'une nouvelle version (à votre clic, ou une fois par jour si vous avez accepté d'être prévenu). Pour les cours, les demandes partent de votre ordinateur, pour votre usage personnel. Seuls les symboles que vous suivez et le texte que vous recherchez sont envoyés à Yahoo : jamais vos comptes, vos montants ou vos données personnelles. La liste des valeurs suivies est enregistrée dans votre base chiffrée, avec vos sauvegardes.

Sans connexion, ou si Yahoo ne répond pas, l'onglet affiche "Cours indisponibles : pas de connexion ou service Yahoo injoignable." Votre liste n'est pas perdue : cliquez sur "Actualiser" une fois la connexion revenue (NovaCompte attend une minute avant de redemander à Yahoo un cours qui n'a pas répondu). Une valeur que Yahoo ne connaît plus (société radiée, symbole changé) affiche un tiret à la place du cours, sans ce message : retirez-la de la liste.

Si Claude est connecté, il peut lire cette liste et ses cours avec l'outil `list_watchlist` (lecture seule). Le mode discret ne masque pas les cours : ce ne sont pas des données personnelles.

## Onglet Import

Pour ajouter les opérations d'un relevé bancaire ou de votre historique Money.

Les opérations peuvent aussi venir directement de la banque, sans fichier : voir [Connexion bancaire](#connexion-bancaire). Le bloc « Depuis la banque » apparaît alors en haut de l'onglet.

```mermaid
flowchart LR
    A[Choisir le compte et le fichier] --> B[Analyser]
    B --> C{Aperçu correct ?}
    C -- oui --> D[Importer]
    C -- non --> A
    D --> E[Onglet Transactions : vérifier les opérations sans catégorie]
    E --> F[Valider les propositions de Claude, si connecté]
```

1. Choisissez le compte qui reçoit les opérations.
2. Choisissez le fichier : `.ofx`, `.qif` ou `.csv`.
3. Cliquez sur "Analyser". Rien n'est encore enregistré. L'aperçu affiche le nombre d'opérations, de nouvelles, de **doublons**, d'opérations sans catégorie et de virements, puis chaque ligne avec son statut :
   - "Nouvelle" : sera importée ;
   - "Doublon" : déjà présente, sera ignorée ;
   - "Doublon probable" : ressemble à une opération déjà présente (même montant, date à 3 jours près, libellé voisin ou tronqué), qui est affichée sous le statut ("Déjà présent : ..."). Elle sera ignorée, sauf si vous cochez "Importer quand même". Un avertissement au-dessus de l'aperçu en donne le nombre ;
   - "Virement déjà saisi" : un virement dont l'opération en face a été créée plus tôt dans NovaCompte ("Créer l'opération en face"), affichée sous le statut ("Remplace : ..."). Même montant, date à 3 jours près (15 pour un compte Carte), quel que soit le libellé. La ligne du relevé prend sa place : l'opération garde son lien avec l'autre compte et reçoit la date et le libellé de la banque, pour qu'elle ne soit pas comptée deux fois. Cochez "Importer à part" si ce n'est pas le même virement : la ligne est alors importée comme une nouvelle opération ;
   - "Non catégorisée" : sera importée sans catégorie ;
   - "Transfert" : virement vers un autre compte ;
   - "Ventilé" : opération répartie sur plusieurs catégories.
   Quand le fichier contient des doublons, la case "Masquer les doublons", en haut à droite de l'aperçu, les retire de la liste pour ne laisser que les lignes à regarder. Les doublons probables restent affichés, puisqu'ils attendent votre choix, et les compteurs ne changent pas. Le choix est retenu pour les imports suivants.
   La colonne "Catégorie" montre la catégorie que la ligne recevra (par une règle, la mémoire des libellés ou le classifieur), ou "Virement : <compte>" pour une règle de virement ; "(sans catégorie)" pour une ligne qui restera sans catégorie.
   Vous pouvez la changer avant d'importer : cliquez dans la case et tapez une partie du nom pour filtrer la liste ("bou" trouve "Alimentation > Boulangerie"), ou choisissez "(sans catégorie)". Le groupe "Virements", en haut de la liste, propose "Virement : <compte>" pour chaque compte ouvert autre que celui importé ("vir" le trouve) : la ligne devient un virement, reliée à l'opération d'en face si l'autre compte l'a déjà, sinon en attente jusqu'à l'import de l'autre compte, comme dans l'onglet Opérations. Le statut passe de "Non catégorisée" à "Nouvelle" quand vous donnez une catégorie, à "Transfert" pour un virement. Une catégorie choisie ici compte comme un choix à la main : la mémoire des libellés la retient pour les prochains imports.
   La colonne "Commentaire" reprend le commentaire du fichier (champ M d'un QIF ; vide pour un OFX) et se modifie de la même façon. Les doublons exacts, jamais importés, ne sont pas modifiables.
   Pour un fichier OFX, ou un CSV dont le solde est vérifié, le solde indiqué par la banque est affiché : comparez-le au solde du compte.
   Le bouton "Annuler", à côté de "Importer", abandonne l'analyse sans rien enregistrer et vide l'aperçu, par exemple quand toutes les lignes sont des doublons et que "Importer" reste grisé. La copie du fichier que NovaCompte gardait pour l'import est alors effacée. Une analyse laissée en plan sans "Annuler" (écran quitté, fenêtre fermée) est effacée d'elle-même au bout de 24 heures.
   Les dates d'un fichier QIF sont lues jour en premier (JJ/MM/AAAA, comme les banques françaises et Money) ou mois en premier (MM/JJ/AAAA, à l'américaine) : c'est le fichier entier qui décide. Une année écrite sur deux chiffres est lue dans les années 2000 tant qu'elle ne dépasse pas l'année en cours de plus de 10 ans ; au-delà elle est lue dans les années 1900 (« 99 » donne 1999). Un fichier de plus de 10 Mo est refusé. Une date dont le premier nombre dépasse 12 (25/04) prouve le jour en premier, une date dont le second dépasse 12 (04/25) prouve le mois en premier. Un fichier lu mois en premier l'indique au-dessus de l'aperçu. Si aucune date ne permet de trancher (tous les jours sont à 12 ou moins, par exemple un relevé du 1er au 10 du mois), les dates sont lues jour en premier et un avertissement vous demande de les vérifier dans l'aperçu avant d'importer.
   Si le fichier ne peut pas être lu (une date de forme inconnue, une date impossible comme le 31/02, ou des dates des deux formats mélangées), un message "Fichier illisible" l'explique et rien n'est importé.
4. Cliquez sur "Importer (N)", N étant le nombre d'opérations qui seront écrites. Une sauvegarde est faite juste avant.
5. Le message "Import terminé." propose "Voir les N opérations importées" : l'onglet Transactions s'ouvre sur le compte, limité aux opérations que cet import vient d'ajouter. Une pastille "Import : N opérations" le rappelle dans la barre de filtres ; sa croix (ou le choix d'un autre compte) remet la liste complète.

Vous pouvez réimporter un relevé qui chevauche le précédent : les opérations déjà présentes sont reconnues et ignorées.

### Quels fichiers

- **OFX** : le format le plus fiable des banques. Chaque opération a un identifiant unique, ce qui évite les doublons à coup sûr. Le mémo d'une ligne (champ `MEMO`), quand la banque en met un, devient le mémo de l'opération. Les fichiers en UTF-8 ou Windows, au format OFX 1 ou OFX 2 (XML), sont lus, avec des montants à virgule ou à point.
- **QIF de la banque** : pas d'identifiant unique ; les doublons sont reconnus à la date, au montant et au libellé. Comme le libellé d'une même opération varie d'un export à l'autre (coupé à 32 caractères, "VIR VIREMENT COMPTE COMMUN" puis "VIR Compte commun"), NovaCompte signale aussi les doublons probables, voir ci-dessus. Les montants sont lus avec une virgule décimale, à la française (`-139,20`, `1 234,56`), comme avec un point (`-139.20`, ou `-1,234.56` dans un export de Money). Deux opérations identiques le même jour comptent pour deux : si la base n'en a qu'une, la seconde est importée.

- **CSV de la banque** : le format que toutes les banques proposent. NovaCompte reconnaît les colonnes et les vérifie avec le solde, voir [Fichier CSV](#fichier-csv).

Pour les relevés de banque (OFX, QIF et CSV), NovaCompte attribue la catégorie automatiquement : d'abord par les [règles](#onglet-regles), puis d'après vos choix passés pour le même tiers, enfin par le [classifieur](#classifieur), qui applique ou propose selon ses seuils. Les autres opérations restent sans catégorie.
- **QIF exporté de Microsoft Money** : reconnu automatiquement. Les catégories, les ventilations et les virements de Money sont repris. Les catégories doivent exister avec le même nom dans NovaCompte (par exemple après "Importer les catégories par défaut").
- **Fichier Money complet (.mny)** : repris directement par la carte "Importer depuis Microsoft Money" de cet onglet, avec son mot de passe. Une reprise complète apporte tout le contenu de Money (comptes, catégories, tiers, opérations, ventilations, virements, pointage, titres) dans un dossier de données neuf : voir [Reprendre votre historique Microsoft Money](#reprendre-votre-historique-microsoft-money).

Un fichier OFX ou QIF ne doit contenir qu'un seul compte : un fichier de plusieurs comptes, un QIF de titres ou un fichier d'un autre format est refusé avec un message, et rien n'est enregistré. Un classeur Excel (`.xlsx`) est refusé aussi : enregistrez-le depuis Excel au format « CSV UTF-8 ».

### Fichier CSV

Toutes les banques proposent un export CSV, mais chacune à sa façon. NovaCompte cherche seul les colonnes : la date, le libellé, le montant (en une colonne, en débit et crédit, ou sans signe avec une colonne qui dit D ou C), le solde et le commentaire. Il lit les fichiers séparés par des points-virgules, des virgules ou des tabulations, avec ou sans ligne de titres, et ignore les lignes d'informations que la banque écrit au-dessus ou au-dessous du tableau.

**La vérification par le solde.** Quand le fichier donne le solde du compte, NovaCompte refait le calcul : chaque solde doit être le précédent plus l'opération. Si tout se recalcule, un message vert « Lecture vérifiée » s'affiche et vous pouvez importer sans crainte. Si le solde ne suit pas à une date, un message la cite : une opération manque peut-être dans le fichier.

```mermaid
flowchart LR
    A[Fichier CSV] --> B[Colonnes reconnues]
    B --> C{Les soldes se recalculent ?}
    C -- oui --> D[Lecture vérifiée]
    C -- non, ou pas de solde --> E[Contrôlez les colonnes dans la carte]
    E --> F[Relire le fichier]
    F --> B
```

**Corriger les colonnes.** La carte « Lecture du fichier CSV » montre le choix fait, avec un exemple pris dans chaque colonne. Elle est repliée quand tout va bien : cliquez sur son titre pour l'ouvrir.

1. Changez les colonnes qui ne vont pas. "Montant" passe d'une seule colonne à deux colonnes, débit et crédit.
2. Cochez "Inverser les signes" si les achats apparaissent en positif : certains relevés de carte n'écrivent pas le signe moins.
3. Réglez "Ordre des dates" si le jour et le mois sont échangés.
4. Cliquez sur "Relire le fichier". L'aperçu est refait ; rien n'est encore enregistré.

Vos choix sont retenus après l'import : le prochain fichier de la même banque est lu de la même façon.

- **Plusieurs comptes dans un fichier** : choisissez le compte dans "Compte à importer", puis "Relire le fichier". Importez ensuite les autres, un par un.
- **Lignes non lues** : une ligne qui ressemble à une opération, mais sans date ou sans montant lisible, est citée avec son numéro. Rien n'est écarté en silence.
- **Doublons** : un CSV n'a pas d'identifiant d'opération. Les doublons sont reconnus comme pour un QIF, à la date, au montant et au libellé.
- **Catégories de la banque** : elles ne sont pas reprises. NovaCompte applique vos règles et vos habitudes.

Si votre banque propose aussi l'OFX, préférez-le : ses doublons sont reconnus à coup sûr.

### Reprendre votre historique Microsoft Money

Pour quitter Money en gardant tout son historique, NovaCompte lit directement votre fichier Money (`.mny`) : il n'y a plus d'outil à part ni de fichier intermédiaire. Vous donnez le fichier et son mot de passe, NovaCompte reprend tout et affiche le solde de chaque compte pour que vous les compariez à ceux de Money.

Avant de commencer :

- Gardez votre fichier Money (`.mny`) et son mot de passe s'il en a un. Fermez Money : votre fichier n'est pas modifié, NovaCompte en lit une copie.
- La reprise n'est possible que dans une base **sans compte ni opération**, pour ne rien mélanger à vos données. Si vous venez d'installer NovaCompte, c'est déjà le cas : ne créez ni compte ni opération avant la reprise.

**Depuis l'assistant du premier lancement (cas normal d'un nouvel arrivant).** Sur le premier écran, cochez "Je viens de Microsoft Money" : l'assistant compte alors quatre étapes au lieu de trois. Après la clé de secours, la quatrième étape demande votre fichier `.mny` et son mot de passe (laissez le champ vide s'il n'y en a pas), puis "Reprendre mon historique". Pendant la reprise, la barre d'activité en haut de la page indique "Reprise du fichier Money...". Si le fichier est refusé (mauvais mot de passe, fichier illisible), le message s'affiche dans l'étape, le fichier reste choisi, le champ du mot de passe est vidé : retapez le mot de passe, ou cliquez sur "Passer cette étape" pour ouvrir NovaCompte sans reprise et la faire plus tard depuis l'onglet Import. Quand la reprise est faite, NovaCompte s'ouvre et affiche le solde de chaque compte. Si Java n'est pas disponible dans cette installation, l'étape le dit et un bouton "Continuer" ouvre NovaCompte.

**Depuis l'onglet Import.**

1. Ouvrez l'onglet **Import**, carte "Importer depuis Microsoft Money".
2. Choisissez votre fichier Money (`.mny`).
3. Saisissez le mot de passe du fichier Money (rien ne s'affiche pendant la saisie ; laissez vide si le fichier n'en a pas). Le mot de passe n'est écrit nulle part : il sert à lire le fichier, puis le champ est vidé.
4. Cliquez sur "Reprendre mon historique" et patientez, cela peut prendre une minute ou plus ; l'indicateur en haut de la page montre que la reprise travaille. Ne rechargez pas la page et n'ouvrez pas NovaCompte une deuxième fois, sinon le nouvel essai répond "Une opération est en cours". Toute la base de ce dossier est remplacée par le contenu de Money : elle n'a encore ni compte ni opération, mais ce que vous y auriez déjà réglé (personnes, règles, réglages, jetons de Claude) est perdu, d'où l'intérêt de faire la reprise en premier. Une sauvegarde de la base est faite juste avant.
5. Le résultat affiche le nombre de comptes, d'opérations, de catégories, de virements liés et d'opérations non catégorisées, puis le solde de chaque compte. **Comparez ces soldes avec ceux de Money** : ils doivent être identiques.

Pour lire le fichier, NovaCompte en fait une copie temporaire dans le dossier temporaire de l'ordinateur ; cette copie est supprimée à la fin de la reprise, réussie ou non, ou au déverrouillage suivant si Windows la retient encore à ce moment-là (ou si NovaCompte a été arrêté brutalement). Rien d'autre n'est laissé sur le disque : vous n'avez aucun fichier à supprimer. Seule exception : après une coupure de courant pendant la reprise, le fichier temporaire que le serveur web écrit pour tout envoi peut rester dans ce dossier temporaire, jusqu'à ce que le système le nettoie ; c'est une copie de votre fichier Money tel que vous l'avez donné, pas des données extraites.

**Si la carte ne propose pas le formulaire.**

- Elle explique que la reprise se fait dans un dossier neuf : la base contient déjà des comptes ou des opérations. Ne la remplacez pas par ce chemin. Dans l'application Windows, créez un dossier de comptes depuis les **Options**, carte "Dossiers de comptes", bouton "Nouveau dossier" (le bouton "Aller aux Options" de la carte y mène, voir [Plusieurs dossiers de comptes](#plusieurs-dossiers-de-comptes)) ; dans l'assistant qui s'ouvre, cochez "Je viens de Microsoft Money", ou laissez-le créer le dossier vide et faites la reprise depuis l'onglet Import. Sur un serveur (Docker), il n'y a qu'un seul dossier de comptes et pas de carte "Dossiers de comptes" : la carte dit alors qu'une reprise Money demande une nouvelle installation, c'est-à-dire un nouveau dossier de données.
- Elle indique que la reprise Money n'est pas disponible dans cette installation : le programme qui lit le fichier Money (Java) n'y figure pas.

**Si la reprise échoue.** Le message s'affiche et rien n'est modifié : vérifiez le mot de passe, que le fichier est bien un fichier Money et que Money est fermé, puis recommencez. Si la connexion est coupée pendant la reprise (sur un serveur, un délai dépassé), NovaCompte vérifie lui-même si elle a abouti : tant qu'elle travaille encore, la page attend (l'indicateur en haut de la page reste affiché), puis elle affiche le résultat ou vous demande de contrôler vos comptes et leurs soldes dans l'onglet Comptes ; si la base est restée vide, elle dit que la reprise n'a pas abouti et vous pouvez réessayer. Si NovaCompte travaille encore au bout de dix minutes, ou ne répond plus, la page dit qu'on ne sait pas encore : rechargez-la plus tard, la carte affiche "Une reprise Money est en cours" tant qu'elle n'est pas finie, puis son résultat. Dans l'assistant, cliquez alors sur "Passer cette étape" : l'onglet Import dira si elle a abouti. Si l'échec vient de ce que "Windows refuse de remplacer le fichier de la base", un autre programme (antivirus, synchronisation ou sauvegarde du dossier Documents) garde la base ouverte : NovaCompte réessaie pendant une dizaine de secondes, puis abandonne en conservant votre base. Excluez le dossier de données de ce programme, ou déplacez vos données hors de Documents (Options, Sécurité, "Déplacer mes données"), puis relancez la reprise.

**Titres et placements.** Les comptes de placement de Money sont repris avec leurs titres, leurs achats, ventes, revenus et cours, et arrivent dans l'onglet [Placements](#onglet-placements). Un compte de placement et son compte "(Liquidités)" deviennent un seul compte. Les dividendes et intérêts deviennent des revenus, les frais des dépenses ; un achat ou une vente n'est ni l'un ni l'autre. Le résultat affiche :

- pour chaque compte, sa valeur et **si elle est identique à Money** : la valeur de Money est recalculée à part, directement depuis le fichier. En orange, les espèces et les nombres de parts sont identiques mais la valeur n'est pas comparable, faute de cours assez récent dans Money ; en rouge, un écart à vérifier ;
- "À vérifier" : chaque cas que la reprise a dû trancher (nombre de parts corrigé, cours ajusté, activité inconnue dont seul l'argent est repris...) ;
- "Lignes du fichier" : toutes les lignes lues sont reprises, fusionnées ou écartées, et les écartées le sont avec leur raison.

Un réinvestissement des dividendes ou des intérêts ajoute des parts à leur coût, sans mouvement d'espèces. Une division de titre ("Diviser les actions" dans Money) est signalée dans "À vérifier" mais ne change pas le nombre de parts : Money lui-même ne l'applique pas à ce nombre, ni à la valeur du compte. Si le nombre de parts est faux après une division, corrigez-le par un relevé dans l'onglet Placements.

Les titres d'un compte tenu dans une autre monnaie que l'euro ne sont pas repris, et un titre en devise est compté à ce qu'il a coûté. La nature d'un titre (fonds, obligation, ETF) est à compléter dans sa fiche : Money ne la distingue pas sûrement.

Les catégories de Money sont reprises telles quelles, avec leurs ventilations. Une fois l'import contrôlé, continuez par l'onglet **Transactions** pour classer ce qui reste sans catégorie.

### Fraîcheur des comptes

La carte "Fraîcheur des comptes", en haut de l'onglet Import, dit quels comptes attendent un nouveau relevé. Elle liste les comptes ouverts déjà alimentés par un import, les plus en retard en premier : date de la dernière opération, âge (pastille verte jusqu'à 7 jours, orange jusqu'à 30, rouge au-delà) et date du dernier import. Cliquer sur le nom d'un compte le choisit comme compte de destination ; il ne reste qu'à choisir le fichier.

Les comptes jamais importés (tenus à la main ou repris de Money) ne sont que comptés sous le tableau : leur âge est dans la colonne "Dernière opération" de l'onglet Comptes. La carte n'apparaît pas tant qu'aucun compte n'a été importé. Elle se met à jour à chaque ouverture de l'onglet, après un import et après une annulation.

### Historique et annulation d'un import

La carte "Historique des imports" liste vos imports, du plus récent au plus ancien : date, compte, fichier, format, nombre d'opérations nouvelles et nombre d'opérations qui restent. La liste peut être filtrée par compte.

NovaCompte garde une copie **chiffrée** de chaque fichier importé dans le dossier `imports` de vos données (`<date>_<heure>_<nom>.enc`). Pour retrouver le fichier d'origine : cliquez sur "Ouvrir une copie chiffrée", choisissez le fichier `.enc`, et NovaCompte le télécharge déchiffré. Le fichier téléchargé n'est plus chiffré : supprimez-le après usage. Seule la base qui a écrit une copie peut l'ouvrir. Avec NovaCompte sur un serveur, prenez d'abord le fichier `.enc` dans le dossier `imports` du serveur.

Pour annuler un import (mauvais compte, mauvais fichier) :

1. Cliquez sur "Annuler" sur sa ligne.
2. Lisez le résumé : nombre d'opérations supprimées, dont celles modifiées depuis l'import ou déjà rapprochées, virements liés dans d'autres comptes qui repasseront en attente, ventilations et propositions supprimées.
3. Cliquez sur "Annuler l'import" pour confirmer, ou "Garder".

L'import Money d'un compte avec des titres ne s'annule pas ainsi : restaurez la sauvegarde faite avant l'import. Une sauvegarde est faite juste avant. Le bouton est grisé quand il ne reste plus aucune opération de cet import. Après l'annulation, l'autre côté d'un virement vers un autre compte reste un virement en attente vers le compte de l'import annulé : réimportez le bon fichier et il est relié de nouveau tout seul.

## Onglet Banques

Fonction en beta. L'onglet Banques réunit la connexion à vos banques par Enable Banking : en haut, votre application Enable Banking ; dessous, une tuile par banque connectée, puis la tuile « + Connecter une banque ».

- **Une tuile par banque.** Elle montre le logo de la banque avec son nom dessous, ou, sans logo, le nom de la banque en grand ; l'état de l'accès (« Autorisée jusqu'au ... » en vert, « À reconnecter » en rouge) ; le nombre de comptes de la banque rattachés à un compte NovaCompte (« 2 comptes rattachés »).
- **Un clic sur une tuile** affiche sous la grille le détail de la banque : ses comptes, le compte NovaCompte de chacun, la date de la dernière récupération et le bouton « Récupérer », ainsi que « Renouveler » et « Déconnecter ». Une seule banque est ouverte à la fois, sa tuile est encadrée. Avec une seule banque connectée, son détail est ouvert d'office ; une banque qui vient d'être connectée s'ouvre aussi d'elle-même.
- **Le logo** est téléchargé une fois, depuis le site d'Enable Banking, à la fin de la première connexion de la banque, puis gardé dans votre base : afficher l'onglet n'appelle pas internet. Si le logo n'a pas pu être téléchargé, la tuile montre le nom ; la connexion suivante réessaie.

![Onglet Banques : deux banques connectées, l'une avec son logo, l'autre à son nom, et le détail de la première ouvert sous la grille](/static/assets/aide/connexion-bancaire/banques-tuiles.png)

### Connexion bancaire

Fonction en beta : NovaCompte lit les opérations de vos comptes directement chez votre banque, sans fichier à télécharger, par l'intermédiaire d'Enable Banking (accès DSP2 aux informations de compte, en lecture seule). Elle reste éteinte tant que vous n'avez pas déclaré votre application dans l'onglet Banques.

La mise en place se fait une fois, en quatre temps : créer votre application sur le site d'Enable Banking, la déclarer dans NovaCompte, connecter votre banque, puis choisir le compte NovaCompte de chaque compte de la banque. Ensuite, un clic sur « Récupérer », dans l'onglet Import, suffit. Il vous faut une adresse mail et vos codes d'accès en ligne à votre banque.

#### À quoi ça sert

- **Récupérer les opérations sans fichier.** Le bouton « Récupérer », dans l'onglet Import, ramène les nouvelles opérations d'un compte dans l'aperçu habituel : doublons signalés, catégories proposées par vos règles, rien n'est enregistré avant « Importer ». Le lot apparaît dans l'historique des imports et s'annule comme un fichier.
- **Ce que les banques donnent.** En principe, les comptes courants et les cartes : c'est ce que les banques ouvrent au titre de la DSP2 pour les informations de compte. Les livrets, PEA, assurances vie et crédits ne sont en général pas proposés : continuez à les suivre comme aujourd'hui (import de fichier, relevés de l'onglet Placements, onglet Crédits).
- **Rien n'est lu sans un clic.** Ni au démarrage, ni à l'ouverture d'un onglet : afficher l'onglet Banques ou l'onglet Import ne lit que la base de NovaCompte, logos compris. Enable Banking n'est appelé qu'à la suite d'une action de votre part : un bouton de l'onglet Banques (enregistrer l'application, connecter, renouveler, déconnecter, tout effacer) ou « Récupérer » ; choisir le compte NovaCompte d'un compte de la banque ne l'appelle pas.
- **Ce qui sort de votre machine.** Vers Enable Banking : un jeton signé avec votre clé, le nom de la banque choisie, son pays et l'adresse de retour, le code de retour donné par la banque et, pour lire un compte, l'identifiant que la banque a donné à ce compte et la date de début. À la fin de la connexion d'une banque, NovaCompte télécharge aussi son logo depuis `enablebanking.com`, une seule fois, sans rien envoyer d'autre que la demande de l'image. Aucun compte, montant, catégorie ni opération de NovaCompte ne part.
- **Ce qui reste chez vous.** La clé privée, les banques connectées, leurs logos et les rattachements sont rangés dans votre base chiffrée. La clé n'est jamais réaffichée, ni écrite dans un journal. Les opérations reçues ne sont écrites qu'au clic sur « Importer ».
- **Gratuit pour un particulier.** Une application activée en liant vos propres comptes fonctionne en mode restreint chez Enable Banking : gratuit pour un usage personnel, et seuls les comptes que vous avez liés vous-même peuvent être lus. ⚠ Pour ajouter une autre banque, liez d'abord ses comptes sur le site d'Enable Banking (voir l'encadré de [Créer son application Enable Banking](#creer-son-application-enable-banking)).
- **Un accès limité dans le temps.** La banque accorde l'accès pour une durée qu'elle fixe (180 jours chez Boursorama) ; il faut ensuite le renouveler, en quelques clics (voir [Renouveler, déconnecter, tout effacer](#renouveler-deconnecter-tout-effacer)).

#### Créer son application Enable Banking

Chacun utilise sa propre application Enable Banking : NovaCompte n'a pas de clé commune. Elle se crée une fois, sur le site d'Enable Banking (en anglais).

1. Inscrivez-vous sur `enablebanking.com`, puis ouvrez le panneau de contrôle (« Control panel ») et sa rubrique « API applications ».
2. Créez une nouvelle application dans l'environnement « Production » : c'est lui qui donne accès à vos vraies banques.
3. Pour la clé, choisissez « Generate in the browser » : le navigateur crée la paire de clés et télécharge la clé privée dans un fichier `<identifiant de l'application>.pem`. Rangez ce fichier hors des dossiers partagés ou synchronisés (OneDrive, Dropbox, dossier partagé du NAS) et ne l'envoyez à personne : il donne accès à vos comptes. NovaCompte le garde ensuite dans sa base chiffrée.
4. Donnez un nom à l'application, par exemple « Mon budget ».
5. Dans « Redirect URLs », déclarez l'adresse où la banque vous renverra après votre accord. Elle doit commencer par `https` : une adresse en `http://localhost...` est refusée avec le message « uses unsupported scheme ».
   - Avec NovaCompte installé sur votre PC : `https://localhost:8000/retour-banque`. Cette page ne s'affichera pas, c'est prévu : NovaCompte n'a besoin que de son adresse.
   - Avec NovaCompte sur un serveur en `https` : l'adresse `/retour-banque` de ce serveur, par exemple `https://<nom du serveur>/retour-banque`. La banque vous ramène alors droit dans NovaCompte, qui termine la connexion tout seul (voir l'étape 5 ci-dessous).
   - Vous pouvez en déclarer plusieurs (le PC et le serveur) : NovaCompte vous demandera laquelle utiliser.
6. En production, quatre champs sont obligatoires :
   - la description, par exemple « Usage personnel : lecture de mes propres comptes dans mon logiciel de budget » ;
   - votre adresse mail de contact ;
   - l'adresse d'une politique de confidentialité et celle de conditions d'utilisation : une page personnelle est acceptée.

   <!-- capture Enable Banking : formulaire-creation.png -->

7. Cliquez sur « Register ». L'application apparaît, marquée « Inactive ».

   <!-- capture Enable Banking : application-inactive.png -->

8. Activez-la par **« Activate by linking accounts »**, et non par « Request activation » (cette demande-là ouvre l'examen payant réservé aux entreprises). Choisissez votre banque : sa propre page de connexion s'ouvre ; identifiez-vous et acceptez. Liez tous les comptes que NovaCompte devra lire : en mode restreint, seuls ceux-là sont lisibles. Pour en ajouter un plus tard, liez-le de la même façon, puis renouvelez la connexion de la banque dans NovaCompte.

   <!-- capture Enable Banking : comptes-lies.png -->

9. Copiez l'identifiant de l'application, affiché sur sa fiche (c'est aussi le nom du fichier `.pem`).

> ⚠ **Une banque = des comptes liés d'abord sur Enable Banking.** Une application de particulier reste en accès restreint (« Restricted ») : elle ne lit que les comptes liés sur le site d'Enable Banking. À l'activation, vous liez les comptes d'une première banque. Pour chaque autre banque, revenez sur la fiche de l'application ([panneau d'Enable Banking](https://enablebanking.com/cp/applications)), cliquez sur « Link accounts » et connectez-vous à cette banque, **puis seulement** connectez-la dans NovaCompte. Sans cela, la connexion réussit mais la banque ne donne aucun compte. Ne cliquez pas sur « Request unrestriction » : l'accès sans restriction est payant et réservé aux entreprises.


#### Déclarer l'application dans NovaCompte

![Onglet Banques avant configuration : le formulaire de l'application Enable Banking](/static/assets/aide/connexion-bancaire/banques-vide.png)

1. Ouvrez l'onglet Banques, dans la barre de gauche, sous Import.
2. Collez l'identifiant de l'application dans « Identifiant de l'application ».
3. Choisissez le fichier `.pem` dans « Clé privée (fichier .pem) », ou collez tout son contenu, de la ligne `-----BEGIN` à la ligne `-----END`, dans la zone de texte.
4. Cliquez sur « Vérifier et enregistrer ». NovaCompte interroge Enable Banking : rien n'est enregistré si l'identifiant ou la clé sont refusés, et les champs restent remplis pour être corrigés.

Une fois l'application acceptée, les deux champs de la clé sont vidés : la clé ne reste pas dans la page. L'onglet affiche en haut l'identifiant et le compte rendu d'Enable Banking : « Application « Mon budget » vérifiée (PRODUCTION) », suivi des adresses de retour déclarées. Ce compte rendu s'affiche en rouge, avec ce qu'il faut faire, si l'application n'est pas encore active ou n'a aucune adresse de retour. Il reste à l'écran jusqu'au prochain rechargement de la page.

« Changer d'application » rouvre le formulaire à la place de l'application et des tuiles. Avec le même identifiant, seule la clé change et les banques connectées restent ; avec un autre identifiant, les banques connectées et leurs rattachements sont oubliés, car la nouvelle application ne peut pas les lire. « Annuler » referme le formulaire sans rien changer.

#### Connecter une banque

> ⚠ **Nouvelle banque : liez d'abord ses comptes sur Enable Banking.** Bouton « Link accounts » de la fiche de votre application, sur le [panneau d'Enable Banking](https://enablebanking.com/cp/applications). Le panneau de connexion de NovaCompte le rappelle pour toute banque pas encore connectée. Une banque connectée sans comptes liés affiche « ⚠ Aucun compte donné » sur sa tuile : liez ses comptes, puis cliquez sur « Renouveler ».

1. Cliquez sur la tuile « + Connecter une banque », la dernière de la grille : le panneau de connexion s'ouvre sous la grille. NovaCompte lit chez Enable Banking la liste des banques de France ; changez le pays si besoin, et tapez une partie du nom dans « Rechercher une banque » pour retrouver la vôtre. Une banque marquée « (beta) » est récente chez Enable Banking et la connexion peut échouer.
2. Choisissez votre banque : la durée de l'accès qu'elle accorde s'affiche dessous (« Accès accordé pour 180 jours au plus. »). Si l'application a plusieurs adresses de retour, choisissez celle de cette installation dans « Adresse de retour ».

   ![Panneau « Connecter une banque » : pays, recherche et liste des banques, durée de l'accès](/static/assets/aide/connexion-bancaire/banques-configuree.png)

3. Cliquez sur « Se connecter à la banque » : la page de votre banque s'ouvre dans un nouvel onglet. Si rien ne s'ouvre (fenêtre bloquée), utilisez le lien « ouvrez la page de la banque ».
4. Sur le site de la banque, identifiez-vous (avec la validation habituelle de votre banque) et acceptez l'accès.
5. La banque vous renvoie vers l'adresse de retour.
   - **Avec NovaCompte sur un serveur en `https`** dont l'adresse `/retour-banque` est déclarée dans l'application : NovaCompte s'ouvre dans cet onglet et termine la connexion tout seul (« Banque connectée »). S'il est verrouillé, déverrouillez-le : la connexion se termine juste après. L'onglet resté sur la page de connexion le voit en revenant dessus et referme son champ. Si la fin automatique échoue, l'adresse de retour est mise dans le champ à coller : corrigez-la ou cliquez sur « Terminer ».
   - **Sinon** (NovaCompte installé sur votre PC, ou serveur sans `https`) : la page peut afficher une erreur du navigateur ou rien du tout, c'est normal. Cliquez dans la barre d'adresse de cet onglet et copiez l'adresse **complète** : elle contient `code=` et `state=`.
6. Dans le second cas, revenez dans NovaCompte, collez l'adresse dans le champ « Collez ici l'adresse de la page où la banque vous a renvoyé », puis cliquez sur « Terminer » (ou appuyez sur Entrée). Ce champ reste toujours disponible, même avec le retour automatique.

   ![Champ où coller l'adresse de retour de la banque, avec ses explications](/static/assets/aide/connexion-bancaire/banques-adresse.png)

La banque apparaît dans la grille : sa tuile porte la date de fin de l'accès (« Autorisée jusqu'au ... »), et son détail s'ouvre sous la grille avec la liste de ses comptes, à rattacher. Son logo est téléchargé à ce moment-là, quand Enable Banking en a un.

Faites ces étapes d'une traite : la demande ouverte par « Se connecter à la banque » est oubliée au bout d'une heure. Une adresse déjà utilisée, ou venue d'une demande oubliée, est refusée : relancez « Connecter une banque ». « Annuler » referme le panneau ; une demande déjà envoyée expire d'elle-même. Pour connecter une autre banque, recommencez avec la tuile « + Connecter une banque » : chaque banque a sa tuile.

#### Rattacher les comptes

Dans le détail de la banque (un clic sur sa tuile), chaque compte qu'elle a donné est listé avec son nom, son IBAN raccourci (par exemple `FR76...0143`) et son type. Pour chacun, choisissez dans la liste « Compte NovaCompte » le compte qu'il alimente, ou laissez « Ne pas importer », le choix de départ. Le choix est enregistré aussitôt, sans autre bouton : la tuile compte les comptes rattachés, le compte rattaché reçoit son bouton « Récupérer », et le bloc « Depuis la banque » apparaît dans l'onglet Import.

![Banque connectée : le compte courant rattaché à un compte NovaCompte, la carte laissée de côté avec son avertissement](/static/assets/aide/connexion-bancaire/banques-rattachement.png)

- La liste ne propose que les comptes ouverts : créez d'abord le compte dans l'onglet Comptes si besoin (voir [Ajouter un compte](#ajouter-un-compte)).
- Deux comptes de la banque ne peuvent pas alimenter le même compte NovaCompte : un compte déjà pris est marqué « (déjà alimenté) » et grisé.
- Pour arrêter d'importer un compte, revenez à « Ne pas importer ». Les opérations déjà importées restent.
- Une fois vos comptes rattachés, « Masquer les comptes non rattachés », en haut du détail, ne laisse que ceux que vous importez. « Afficher les comptes non rattachés », suivi de leur nombre, les fait revenir. Le choix est retenu pour chaque banque. Le bouton n'apparaît que si la banque a au moins un compte rattaché et un compte qui ne l'est pas. Après « Renouveler », tous les comptes sont de nouveau affichés : la banque a pu en donner de nouveaux.

> **Cartes.** Une carte à débit immédiat répète les opérations de son compte courant : ne la rattachez pas, chaque paiement serait compté deux fois. Ne rattachez une carte que si elle est à débit différé, à un compte NovaCompte de type carte : voir [Carte à débit différé](#carte-a-debit-differe).

#### Récupérer les opérations

Dès qu'un compte est rattaché, l'onglet Import affiche en haut un bloc « Depuis la banque », une ligne par compte rattaché : banque, compte de la banque, compte NovaCompte et date de la dernière récupération importée (« Jamais » au début). Le même bouton « Récupérer », avec sa date « Depuis le », se trouve aussi dans le détail de la banque, onglet Banques : il fait la même lecture et ouvre l'onglet Import sur l'aperçu.

![Bloc « Depuis la banque » de l'onglet Import, avec un compte rattaché](/static/assets/aide/connexion-bancaire/import-depuis-la-banque.png)

1. Laissez « Depuis le » vide, en général. La lecture reprend alors 10 jours avant la dernière opération importée du compte (par un fichier ou par la banque) : la banque comptabilise parfois une opération quelques jours après sa date, et ce qui est déjà là ressort en doublon sans être réimporté. Sans aucune opération importée, la première lecture remonte aussi loin que la banque le permet (deux ans chez Boursorama). Indiquez une date pour lire une autre période ; elle ne peut pas être dans le futur.
2. Cliquez sur « Récupérer ». NovaCompte lit la banque (la barre d'activité indique « Lecture de la banque... »), puis affiche l'aperçu habituel, comme pour un fichier (voir [Onglet Import](#onglet-import)).
3. Vérifiez l'aperçu : catégories, doublons, solde donné par la banque, à comparer avec celui du compte. Corrigez une catégorie ou un commentaire si besoin.
4. Cliquez sur « Importer (N) ». « Annuler » abandonne la lecture sans rien enregistrer.

![Aperçu après « Récupérer » : résumé, solde de la banque, lignes écartées et opérations à importer](/static/assets/aide/connexion-bancaire/import-apercu.png)

Ce qu'il faut savoir sur l'aperçu :

- **Lignes écartées.** Les opérations en attente (une carte pas encore débitée) ne sont pas reprises : elles le seront à une récupération suivante, une fois comptabilisées par la banque. Les lignes dans une autre devise, sans date ou au montant illisible sont aussi écartées. L'avertissement au-dessus de l'aperçu les compte (« Lignes écartées : 1 opération en attente. »).
- **Libellé et mémo.** Le libellé est la première ligne envoyée par la banque (« VIR SEPA MME DUPONT CLAIRE », « PRLV SEPA ASSUREUR DU SUD ») : c'est la seule qu'elle donne pour les opérations anciennes, il reste donc le même d'une récupération à l'autre, et la mémoire des libellés comme les règles s'y retrouvent. Les lignes suivantes qui disent quelque chose (le motif d'un virement, « Loyer janvier » ; l'objet d'un prélèvement, « ASSURANCE HABITATION ») vont dans le mémo de l'opération, modifiable dans l'aperçu. Les numéros de mandat (RUM), les références et les codes ne sont pas repris.
- **Doublons exacts.** Une opération déjà reçue de la banque revient avec le même identifiant : elle est marquée « Doublon » et n'est pas réimportée.
- **Doublons probables.** Une opération saisie à la main ou importée d'un fichier (QIF ou OFX téléchargé) n'a pas l'identifiant de la banque : quand elle ressemble à une ligne reçue (même montant, date proche, libellé voisin), la ligne est marquée « Doublon probable » et n'est importée que si vous cochez « Importer quand même ». Vérifiez-les une à une.
- **Passage des fichiers à la banque.** Pour la première récupération d'un compte jusque-là alimenté par des fichiers, indiquez dans « Depuis le » le lendemain de la dernière opération importée par fichier : les opérations du fichier et celles de la banque n'ont pas le même identifiant, et un libellé trop différent pourrait échapper aux doublons probables.

Le lot est enregistré dans l'historique des imports sous le nom `banque-<banque>-<date>.ofx` : il s'annule comme un fichier, depuis l'onglet Import (voir [Historique et annulation d'un import](#historique-et-annulation-d-un-import)).

#### Renouveler, déconnecter, tout effacer

NovaCompte demande un accès d'un jour de moins que ce que la banque permet (179 jours chez Boursorama, qui en permet 180) ; la tuile de la banque et son détail affichent sa date de fin (« Autorisée jusqu'au ... »).

- **Renouveler** : « Renouveler », dans le détail de la banque, refait la connexion avant l'échéance, avec les mêmes étapes que [Connecter une banque](#connecter-une-banque) ; la banque est déjà choisie dans la liste. Les rattachements sont repris, compte par compte. Un compte que la banque redonne passe à la nouvelle connexion, avec son rattachement. L'ancienne connexion est retirée quand il ne lui reste aucun compte. Sinon elle garde sa tuile avec les comptes restants : comptes non cochés cette fois sur le site de la banque, ou comptes propres à un autre accès (dans un couple, le compte joint passe au dernier accès connecté, les autres restent). Vos rattachements ne sont pas perdus ; déconnectez la tuile devenue inutile.
- **Reconnecter** : une fois l'accès expiré, la banque est marquée « À reconnecter », sur sa tuile comme dans l'onglet Import (où « Ouvrir l'onglet Banques » remplace « Récupérer »), et le bouton du détail devient « Reconnecter ». Mêmes étapes, rattachements repris. Un accès retiré du côté de la banque (depuis son site ou son application) ne se voit qu'à la lecture suivante, par un refus d'Enable Banking : reconnectez de la même façon.
- **Déconnecter** : après confirmation, NovaCompte oublie la banque et ses rattachements, et ferme l'accès chez Enable Banking. Si Enable Banking ne répond pas, la banque est quand même oubliée dans NovaCompte et l'accès expire de lui-même. Son logo est gardé, pour une reconnexion.
- **Tout effacer** : après confirmation, NovaCompte oublie l'application, sa clé, toutes les banques, leurs logos et tous les rattachements. L'application reste dans votre panneau de contrôle d'Enable Banking : supprimez-la là-bas si vous n'en voulez plus.

Dans tous les cas, les opérations déjà importées restent ; un import se retire depuis l'historique des imports.

#### En cas de problème

Les messages ci-dessous sont ceux que NovaCompte affiche, sous un champ de l'onglet Banques, dans le panneau de connexion ou dans un message en bas de l'écran. « ... » tient la place d'un nom, d'un code ou d'un texte qui varie.

| Message | Cause | Que faire |
| --- | --- | --- |
| « uses unsupported scheme » (sur le site d'Enable Banking) | L'adresse de retour commence par `http://`. | Déclarez une adresse en `https`, par exemple `https://localhost:8000/retour-banque`. |
| « Indiquez l'identifiant de l'application, copié depuis le panneau de contrôle d'Enable Banking. » | Le champ « Identifiant de l'application » est vide. | Copiez l'identifiant depuis la fiche de l'application (c'est aussi le nom du fichier `.pem`). |
| « Identifiant de l'application manquant : copiez-le depuis le panneau de contrôle d'Enable Banking. » | Même cause, vue par le serveur. | Même chose. |
| « Un fichier est choisi et une clé est collée : gardez l'un des deux. » | Les deux champs de la clé sont remplis. | Videz la zone de texte, ou retirez le fichier choisi. |
| « Choisissez le fichier .pem de la clé privée, ou collez son contenu. » | Ni fichier choisi, ni texte collé. | Choisissez le fichier `.pem` téléchargé à la création de l'application. |
| « Le fichier de la clé n'a pas pu être lu. » | Le fichier choisi a été déplacé, supprimé ou est inaccessible. | Choisissez-le de nouveau, ou collez son contenu dans la zone de texte. |
| « Clé privée illisible : attendu le fichier .pem téléchargé depuis Enable Banking. » | Ce n'est pas une clé privée RSA : autre fichier, texte collé incomplet. | Choisissez le bon fichier `.pem`. S'il est perdu, créez une nouvelle application et déclarez-la. |
| « Enable Banking a refusé la demande (...) : ... » | Enable Banking a répondu par une erreur, dont le code et le texte suivent. Par exemple : identifiant et clé qui ne vont pas ensemble, application pas encore active, compte non lié en mode restreint, accès retiré par la banque... | Lisez le texte après le code. Vérifiez l'application dans le panneau de contrôle (active, adresses de retour, comptes liés). Si l'erreur arrive à la lecture d'un compte, reconnectez la banque. Rien n'a été enregistré. |
| « Enable Banking est injoignable. » ou « Enable Banking est injoignable : ... » | Pas de connexion internet, service indisponible ou trop lent. | Réessayez plus tard : rien n'a été modifié. |
| « Lecture arrêtée chez la banque : la banque renvoie deux fois la même clé de suite. » | La banque renvoie sans fin les mêmes pages d'opérations. | Réessayez plus tard, ou indiquez une date plus récente dans « Depuis le ». |
| « Lecture arrêtée chez la banque : réponse trop longue à venir. » | La lecture du compte (soldes et opérations) a duré plus de 45 secondes ; chaque appel à Enable Banking attend 20 secondes au plus. | Indiquez une date plus récente dans « Depuis le », puis réessayez. Rien n'a été importé. |
| « POST /bank-sync/links/.../fetch failed: 504 » (NovaCompte sur un serveur) | Le relais placé devant NovaCompte (reverse proxy, par exemple Nginx Proxy Manager) a cessé d'attendre la réponse : la lecture a duré plus que son délai (60 secondes par défaut avec nginx, 90 avec Nginx Proxy Manager). | Réessayez, ou indiquez une date plus récente dans « Depuis le ». Si cela se répète, portez le délai de lecture du relais à 120 secondes (`proxy_read_timeout 120s;` pour nginx, dans l'onglet « Advanced » de l'hôte avec Nginx Proxy Manager). Rien n'a été importé. |
| « Lecture arrêtée chez la banque : plus de 500 pages de transactions. » | Période trop longue pour la banque. | Indiquez une date plus récente dans « Depuis le ». |
| « Elle n'est pas encore active : dans le panneau de contrôle d'Enable Banking, liez vos comptes (« Activate by linking accounts »). » | L'application est encore « Inactive ». | Activez-la par « Activate by linking accounts », pas par « Request activation ». |
| « Elle n'a aucune adresse de retour : ajoutez-en une dans le panneau de contrôle d'Enable Banking. » | Aucune « Redirect URL » déclarée. | Ajoutez-en une (voir [Créer son application Enable Banking](#creer-son-application-enable-banking)). |
| « L'application Enable Banking n'a aucune adresse de retour : ajoutez-en une dans le panneau de contrôle d'Enable Banking, puis recommencez. » | Même cause, au moment de se connecter à la banque. | Même chose, puis relancez « Connecter une banque ». |
| « Cette adresse de retour n'est pas déclarée dans l'application Enable Banking. Adresses déclarées : ... » | L'adresse choisie a été retirée de l'application depuis l'ouverture du panneau. | Fermez le panneau par « Annuler », puis rouvrez « Connecter une banque ». |
| « Connexion bancaire non configurée : déclarez d'abord l'application Enable Banking dans l'onglet Banques. » | L'application a été effacée (« Tout effacer »), par exemple dans une autre fenêtre. | Déclarez de nouveau l'application. |
| « Pays invalide : attendu un code de deux lettres, par exemple FR. » | Pays mal écrit (cas d'un appel direct, la liste n'en propose que de valides). | Choisissez le pays dans la liste. |
| Votre banque n'est pas dans la liste | Elle n'est pas proposée par Enable Banking pour ce pays, ou sous un autre nom (celui du groupe, par exemple). | Vérifiez le pays, tapez une partie du nom seulement. Sinon, continuez avec l'import de fichiers. |
| « Choisissez une banque dans la liste. » | Aucune banque choisie au clic sur « Se connecter à la banque ». | Cliquez sur votre banque dans la liste. |
| « Banque en beta chez Enable Banking : la connexion peut échouer. » | Information : la banque est récente chez Enable Banking. | Essayez ; en cas d'échec, réessayez plus tard. |
| « Banque « ... » introuvable pour le pays FR. » | La banque a disparu de la liste d'Enable Banking depuis son affichage. | Rouvrez « Connecter une banque » pour relire la liste. |
| La tuile affiche « ⚠ Aucun compte donné » et le détail « La banque n'a donné aucun compte » | L'application Enable Banking est en accès restreint (« Restricted ») et aucun compte de cette banque n'y est lié : seuls les comptes liés sont lisibles. | Dans le [panneau d'Enable Banking](https://enablebanking.com/cp/applications), fiche de l'application, cliquez sur « Link accounts » et connectez-vous à cette banque. Vérifiez que ses comptes apparaissent sous « Linked accounts », puis cliquez sur « Renouveler » dans NovaCompte. |
| La page de retour ne s'affiche pas, ou affiche une erreur | C'est prévu : rien ne répond à cette adresse, seule l'adresse compte. | Copiez l'adresse complète de la barre d'adresse et collez-la dans NovaCompte. |
| La page de retour affiche « Session expirée : déverrouillez NovaCompte » ou « NovaCompte est verrouillé » (NovaCompte sur un serveur) | L'adresse de retour déclarée n'est pas `/retour-banque` (par exemple `/retour-enablebanking`) : le serveur répond ainsi à toute autre adresse quand ce navigateur n'a pas de session. | Copiez l'adresse complète et collez-la dans NovaCompte. Pour le retour automatique, déclarez `https://<nom du serveur>/retour-banque` dans l'application Enable Banking. |
| Après le retour de la banque, NovaCompte s'ouvre sur l'onglet Banques avec un message d'erreur et l'adresse dans le champ | La fin automatique a échoué (code déjà utilisé ou expiré, Enable Banking injoignable). | Lisez le message. Code expiré ou déjà utilisé : recommencez « Connecter une banque ». Sinon, cliquez sur « Terminer » pour réessayer. |
| « Collez l'adresse de la page où la banque vous a renvoyé. » | Le champ est vide au clic sur « Terminer ». | Collez l'adresse copiée dans la barre d'adresse. |
| « L'adresse de retour de la banque est incomplète : il manque le « code » ou le « state ». » | L'adresse a été coupée au copier, ou ce n'est pas l'adresse de retour (par exemple celle de la page de la banque). | Recopiez toute l'adresse de la page où la banque vous a renvoyé. |
| « La banque a refusé l'autorisation : ... » | Accès refusé ou annulé sur le site de la banque ; la suite est le code d'erreur de la banque. | Relancez « Connecter une banque » et acceptez l'accès jusqu'au bout. |
| « La banque a refusé l'autorisation : server_error » | Erreur chez la banque ou chez Enable Banking, pas un refus de votre part. Vu le 10/12/2026 avec Fortuneo, marquée « beta » chez Enable Banking (son raccordement y est encore en essai). | Vérifiez que les comptes de cette banque sont liés sur Enable Banking (« Link accounts »), puis réessayez. Si l'erreur revient, réessayez plus tard : le raccordement de cette banque chez Enable Banking peut être en défaut. |
| « Cette adresse ne correspond à aucune connexion en cours. Relancez la connexion à la banque. » | Le « state » de l'adresse ne correspond à aucune demande en cours : l'adresse a déjà servi, la demande a plus d'une heure, ou elle a été faite ailleurs (autre installation de NovaCompte, ou avant « Tout effacer »). | Relancez « Connecter une banque » et collez l'adresse de cette nouvelle tentative. |
| « Connexion bancaire illisible : ... » (dans l'onglet Banques) | NovaCompte n'a pas pu lire l'état de la connexion dans sa base. | Cliquez sur « Réessayer », ou rechargez la page. |
| « Comptes NovaCompte illisibles : ... » | La liste des comptes n'a pas pu être lue. | Rechargez la page. |
| « Compte NovaCompte introuvable. » | Le compte choisi a été supprimé entre-temps. | Rechargez la page et choisissez un autre compte. |
| « Le compte « ... » est clos : choisissez un compte ouvert. » | Le compte choisi est clôturé. | Choisissez un compte ouvert, ou rouvrez celui-ci dans l'onglet Comptes. |
| « Le compte « ... » est déjà alimenté par « ... ». Deux comptes de la banque ne peuvent pas alimenter le même compte NovaCompte. » | Ce compte NovaCompte reçoit déjà un autre compte de la banque. | Choisissez un autre compte, ou mettez d'abord l'autre sur « Ne pas importer ». |
| « Compte de la banque introuvable. » ou « Connexion bancaire introuvable. » | La banque a été déconnectée entre-temps (autre fenêtre, reconnexion). | Rechargez la page. |
| « « ... » n'alimente aucun compte NovaCompte : choisissez un compte dans l'onglet Banques. » | Le rattachement a été retiré entre-temps. | Choisissez le compte NovaCompte dans le détail de la banque, onglet Banques. |
| « Le compte NovaCompte alimenté par « ... » n'existe plus ou est clos : choisissez un autre compte dans l'onglet Banques. » | Le compte rattaché a été supprimé ou clôturé. | Rattachez un autre compte dans le détail de la banque, onglet Banques. |
| « À reconnecter », ou « Connexion expirée : reconnectez la banque dans l'onglet Banques. » | L'accès accordé par la banque est terminé. | Onglet Banques, « Reconnecter » dans le détail de la banque. Les rattachements sont repris. |
| « La banque n'a pas donné d'identifiant pour « ... » : reconnectez la banque dans l'onglet Banques. » | La banque n'a pas fourni de quoi lire ce compte. | Reconnectez la banque ; si le message revient, ce compte ne peut pas être lu. |
| « La date de début ne peut pas être dans le futur. » | « Depuis le » est après aujourd'hui. | Videz le champ ou indiquez une date passée. |
| « Lignes écartées : ... » | Information : opérations en attente, en devise étrangère, sans date ou au montant illisible. | Les opérations en attente reviendront une fois comptabilisées. Saisissez à la main une opération en devise si besoin. |
| Des opérations en double après une reprise de fichiers QIF | Les opérations importées d'un QIF ont un autre libellé que celui de la banque. | Avant d'importer, laissez décochés les « Doublon probable » déjà présents. Après coup, annulez l'import (historique des imports) et refaites-le avec « Depuis le » au lendemain de la dernière opération du QIF. |
| Chaque paiement par carte apparaît deux fois | Une carte à débit immédiat est rattachée en plus du compte courant. | Mettez la carte sur « Ne pas importer », puis annulez son import depuis l'historique des imports. |

## Onglet Options

L'onglet a cinq parties : l'affichage, la sécurité, la connexion de Claude, les sauvegardes, puis la version installée. La connexion à vos banques a son propre onglet (voir [Onglet Banques](#onglet-banques)).

### Affichage et densité

La liste "Langue" règle la langue de NovaCompte : **Français** (au départ) ou **English**. La page se recharge et tout suit : les écrans, les messages, les dates et les montants (`1 234,56 €` en français, `1,234.56 €` en anglais), l'aide et le bilan à imprimer.

- Le choix est gardé avec vos comptes : chaque dossier de comptes a sa langue. Avant de saisir le mot de passe, "Français" et "English", en haut de l'écran de verrouillage, la changent aussi.
- L'icône près de l'horloge, les menus du Mac et les messages de démarrage suivent la dernière langue choisie, au prochain lancement.
- Vos données ne sont jamais traduites : noms des comptes, catégories, libellés. Un nouveau dossier reçoit ses catégories de départ dans la langue de sa création.
- Restent en français : les titres des colonnes des exports CSV, quelques libellés que NovaCompte écrit dans vos comptes (par exemple les intérêts d'un crédit), les réponses données à Claude et les deux documents techniques de l'aide.

La liste "Densité" règle l'espacement de toutes les pages :

- **Compacte** (par défaut) : marges et lignes resserrées, pour voir plus d'opérations et de comptes sans faire défiler ;
- **Confortable** : l'espacement plus aéré des versions précédentes.

La liste "Ordre des transactions" règle la façon dont s'ouvre la liste de l'onglet Transactions :

- **Les plus récentes en haut de la page 1** (par défaut) : tri par date décroissante, la dernière opération est la première ligne ;
- **Les plus récentes en bas de la dernière page (comme Money)** : tri par date croissante, la liste s'ouvre sur la dernière page et descend jusqu'à la dernière ligne, qui est l'opération la plus récente. Les pages précédentes remontent dans le temps.

Ce choix revient à chaque changement de compte ou de filtre. Un clic sur l'en-tête "Date" inverse toujours l'ordre pour la consultation en cours.

La liste "Montants au déverrouillage" règle l'état du [mode discret](#masquer-les-montants) quand vous saisissez votre mot de passe (au lancement, après un verrouillage ou une session expirée, ou après une reprise par la clé de secours) :

- **Comme à la dernière utilisation** (par défaut) : les montants restent masqués ou affichés comme vous les aviez laissés ;
- **Toujours masqués (mode discret)** : les montants sont floutés dès l'ouverture, même si vous les aviez affichés avant le verrouillage. L'œil les rend lisibles quand vous le décidez.

Le choix s'applique tout de suite et est retenu. Sur un écran tactile, les boutons et les champs gardent une taille suffisante pour le doigt, quelle que soit la densité.

### Plusieurs dossiers de comptes

Un **dossier de comptes** est un dossier de données complet et indépendant : sa base chiffrée, son fichier de clés, son mot de passe, sa clé de secours, ses sauvegardes, ses fichiers importés et ses réglages. Vous pouvez en avoir autant que vous voulez, par exemple "Comptes perso" et "Association", sans qu'ils se mélangent : chacun a son mot de passe, et une catégorie ou une règle créée dans l'un n'existe pas dans l'autre.

NovaCompte garde sur votre ordinateur la **liste de vos dossiers**, avec le nom que vous donnez à chacun, et un **seul dossier est ouvert à la fois**. Au lancement, il redemande directement le mot de passe du dernier dossier ouvert : il n'y a pas d'écran de choix à passer. Pour travailler sur un autre dossier, vous le changez, depuis l'écran du mot de passe ou depuis Options. Ouvrir deux dossiers en même temps n'est pas possible.

La liste et les noms sont rangés dans `%APPDATA%\New Money\settings.json`, comme le choix du dossier de données : ils ne sont pas dans les dossiers eux-mêmes, et une réinstallation de NovaCompte ne les change pas.

#### Où le nom du dossier s'affiche

- Sur l'écran du mot de passe, sous le titre : "Dossier : <nom>", avec le lien "Changer de dossier". Dès que la liste compte deux dossiers, les autres sont aussi proposés sous le bouton "Déverrouiller" ("Ou ouvrez un autre dossier :"), chacun avec son bouton "Ouvrir" : un clic suffit pour changer.
- Dans l'application, à côté du nom NovaCompte dans le menu (et dans la barre du haut sur un petit écran), et dans le titre de l'onglet ou de la fenêtre : "<nom> - NovaCompte". Ce nom n'apparaît que lorsque la liste compte **au moins deux dossiers** : avec un seul dossier, rien ne change à l'écran.
- Dans l'infobulle de l'icône près de l'horloge : "NovaCompte - <nom> (adresse)". L'infobulle est écrite au lancement de NovaCompte : après un renommage, elle garde l'ancien nom jusqu'au prochain redémarrage.

Ces noms ne s'affichent que sur l'ordinateur qui fait tourner NovaCompte. Un autre appareil du réseau, ou un serveur, ne voit ni le nom, ni le chemin, ni le lien "Changer de dossier".

#### Créer un nouveau dossier

Depuis l'écran du mot de passe (lien "Changer de dossier", puis "Nouveau dossier") ou depuis Options > Sécurité, carte "Dossiers de comptes" (bouton "Nouveau dossier") :

1. Donnez un **nom** (1 à 60 caractères, différent de celui d'un autre dossier de la liste, sans tenir compte des majuscules) : par exemple "Association".
2. Vérifiez l'**emplacement**. Il est proposé à côté du dossier de données par défaut, sous la forme `C:\Users\<vous>\Documents\NovaCompte - Association`, et suit le nom tant que vous ne le modifiez pas. Vous pouvez le changer avec "Parcourir..." ou en collant un chemin complet.
3. Cliquez sur "Créer et ouvrir". NovaCompte redémarre sur l'assistant habituel : mot de passe, clé de secours, et, si vous le voulez, restauration d'un [export complet](#export-complet) à la place d'une base neuve.

Le dossier doit être **vide ou ne pas exister encore**. NovaCompte le refuse dans ces cas, sans rien créer :

- il contient déjà une base NovaCompte : "Ce dossier contient déjà une base NovaCompte : utilisez Ouvrir un dossier existant." ;
- il n'est pas vide : "Ce dossier n'est pas vide : choisissez un dossier vide ou un nouveau nom." ;
- il est à l'intérieur d'un autre dossier de la liste, ou en contient un : "Le nouveau dossier et le dossier "<nom>" ne doivent pas être l'un dans l'autre : choisissez un dossier séparé. Rien n'a été créé." ;
- il est dans le dossier du programme, ou son chemin n'est pas complet : comme au premier lancement.

Un dossier sur un partage réseau est signalé comme au premier lancement, et vous pouvez l'utiliser quand même ("Utiliser ce dossier quand même").

Un nouveau dossier démarre avec l'accès de Claude **désactivé** : vous l'activez dans Options de ce dossier (voir [Assistants IA](#assistants-ia)).

#### Ouvrir un dossier existant

Pour ajouter à la liste un dossier qui contient déjà une base NovaCompte (créé sur un autre ordinateur, ou retiré de la liste plus tôt) : "Changer de dossier", puis "Ouvrir un dossier existant" sur l'écran du mot de passe, ou le bouton du même nom dans la carte d'Options. Indiquez le dossier ; le nom est facultatif, et laissé vide, le nom du dossier sur le disque est repris. Si le dossier est déjà dans la liste, il est simplement ouvert. Un dossier sans base est refusé : "Aucune base NovaCompte dans ce dossier : pour en créer une, utilisez Nouveau dossier."

#### Passer d'un dossier à l'autre

- **Depuis l'écran du mot de passe**, au lancement ou après un verrouillage : "Changer de dossier" affiche les autres dossiers, du plus récemment ouvert au plus ancien, avec leur chemin et leur dernière ouverture ("Dernière ouverture le JJ/MM/AAAA", ou "Jamais ouvert"). Un clic sur "Ouvrir" suffit. Un dossier dont le disque est absent est marqué "Introuvable" et n'a pas de bouton. Le lien "Retour" revient à l'écran du mot de passe. Cet écran n'a pas besoin du mot de passe : c'est voulu, pour pouvoir quitter un dossier dont on a perdu le mot de passe. Renommer, retirer et supprimer restent réservés à Options, donc après le mot de passe (et la suppression d'un dossier demande en plus le mot de passe de ce dossier).
- **Depuis Options** : la carte "Dossiers de comptes" (Options > Sécurité) liste tous les dossiers, un par ligne : le nom (avec "Ouvert" ou "Introuvable"), le chemin, la dernière ouverture, et les actions possibles. "Ouvrir" demande confirmation : `Ouvrir "<nom>" ?`, "NovaCompte va redémarrer et la session en cours sera fermée."

| Ligne | Actions |
| --- | --- |
| Dossier ouvert | Renommer, Supprimer définitivement |
| Autre dossier présent sur le disque | Ouvrir, Renommer, Retirer de la liste, Supprimer définitivement |
| Dossier introuvable | Retrouver, Renommer, Retirer de la liste |

Changer de dossier **verrouillé NovaCompte, enregistre le dossier voulu, puis le redémarre** : la session en cours est fermée, et ce qui n'était pas enregistré dans un formulaire est perdu. La page annonce ce qui se passe : `NovaCompte va redémarrer pour ouvrir "<nom>".`, puis `Ouverture de "<nom>"... NovaCompte redémarre, patientez quelques secondes.`, avec la barre d'activité en haut de l'écran.

- **Avec l'icône et le raccourci habituels** (le lanceur), NovaCompte se relance tout seul et la page se recharge d'elle-même sur l'écran du mot de passe du nouveau dossier, quelques secondes plus tard.
- **Avec `start.bat`**, NovaCompte ne se relance pas : la page dit "Relancez NovaCompte" et "NovaCompte s'est arrêté. Relancez-le, puis rechargez cette page.", avec le nom du dossier choisi. Relancez-le, puis rechargez la page.
- Si la page attend trop longtemps, elle le dit : "NovaCompte ne redémarre pas : relancez-le, puis rechargez cette page.", avec un bouton "Recharger".

Un dossier est ouvert tant que NovaCompte n'a pas redémarré : dans la liste, "le dossier ouvert" est toujours celui sur lequel tourne NovaCompte, même juste après avoir choisi un autre.

#### Renommer un dossier

Dans la carte d'Options, "Renommer" sur la ligne du dossier. Mêmes règles de nom que pour la création. Le nom ne sert qu'à l'affichage : **rien ne change sur le disque**, le dossier garde son nom et son emplacement. Les messages possibles : "Le nom du dossier ne peut pas être vide.", "Le nom du dossier ne peut pas dépasser 60 caractères.", "Un autre dossier porte déjà ce nom."

#### Retirer un dossier de la liste

"Retirer de la liste" sur un autre dossier que celui qui est ouvert : la confirmation donne le chemin (`Rien n'est supprimé. Les fichiers restent dans <chemin>.`). Le dossier disparaît de la liste, ses fichiers restent sur le disque, et vous pouvez le rajouter plus tard avec "Ouvrir un dossier existant". Le dossier ouvert ne se retire pas : "Le dossier ouvert ne se retire pas de la liste : ouvrez-en un autre d'abord."

#### Retrouver un dossier déplacé

Si le disque est débranché ou si le dossier a été renommé ou déplacé dans l'Explorateur, il reste dans la liste, marqué "Introuvable", et il ne s'ouvre pas. Rebranchez le disque, ou cliquez sur "Retrouver" dans la carte d'Options, puis indiquez le nouvel emplacement : le dossier choisi doit contenir sa base NovaCompte ("Aucune base NovaCompte dans ce dossier : choisissez celui qui contient vos données.") et ne pas être déjà dans la liste ("Ce dossier figure déjà dans la liste."). Le dossier garde son nom, rien n'est déplacé ni ouvert. "Retrouver" n'est offert que pour un dossier réellement introuvable.

Pour déplacer vous-même le dossier ouvert vers un autre disque, "Déplacer mes données" (voir [Emplacement des données](#emplacement-des-donnees)) copie tout et garde le nom du dossier dans la liste.

#### Supprimer définitivement un dossier

"Supprimer définitivement" efface du disque **n'importe quel dossier de la liste**, ouvert ou non, avec tout son contenu, à condition de donner son nom et **son propre mot de passe**. Un dossier introuvable (disque débranché) ne se supprime pas : seul "Retirer de la liste" lui est proposé. Pour un dossier dont le mot de passe est perdu, retirez-le de la liste et effacez-le dans l'Explorateur.

La fenêtre qui s'ouvre montre ce qui sera effacé : le chemin, la base et son fichier de clés, le nombre de sauvegardes, de fichiers importés et le journal ; puis les autres dossiers de la liste, qui ne sont pas touchés. Si le dossier est sur un partage réseau, elle rappelle que la corbeille du serveur de fichiers peut en garder une copie. Pour le dossier ouvert, le bouton "Faire un export complet d'abord" lance l'[export complet](#export-complet) sans fermer la fenêtre : vérifiez que le fichier est bien arrivé avant de continuer. Pour un autre dossier, ce bouton n'est pas proposé (l'export complet ne porte que sur le dossier ouvert) : ouvrez-le d'abord si vous voulez l'exporter.

Pour confirmer, il faut :

1. **retaper le nom du dossier**, exactement comme il est écrit dans la liste : le bouton "Supprimer définitivement" reste grisé tant que le nom est différent ;
2. saisir le **mot de passe de ce dossier**, celui du dossier que vous supprimez, pas forcément celui du dossier ouvert. Il est vérifié comme pour un changement de mot de passe : après plusieurs erreurs, NovaCompte fait attendre (1, 2, 4, 8, 16 puis 30 secondes) avant le nouvel essai. Ce délai est le même, quel que soit le dossier dont vous essayez le mot de passe.

Pour un dossier qui n'est pas ouvert, trois cas, que la fenêtre annonce dès son ouverture :

- **le dossier a son fichier de clés** : la fenêtre demande "le mot de passe de ce dossier, pas celui du dossier ouvert". Il est vérifié avec le fichier de clés de ce dossier, sans ouvrir sa base ;
- **le dossier n'a jamais été initialisé**, c'est-à-dire un dossier qui ne contient encore aucune donnée (ni fichier de clés, ni base, ni sauvegarde, ni fichier importé, par exemple un "Nouveau dossier" dont l'assistant n'a pas été terminé ; seul un journal peut s'y trouver) : il n'a pas de mot de passe, le nom suffit et le champ du mot de passe n'est pas affiché ;
- **le mot de passe ne peut pas être vérifié** : le fichier de clés est illisible, ou il manque alors que le dossier contient des données (une base, des sauvegardes, qui restent lisibles avec la clé de secours, des fichiers importés ou d'autres fichiers dans `data`), ou NovaCompte n'arrive pas à lire le dossier. La suppression est alors impossible depuis NovaCompte : retirez le dossier de la liste, puis supprimez-le vous-même dans l'Explorateur. La fenêtre l'explique, sans bouton de confirmation : "Le mot de passe de ce dossier ne peut pas être vérifié : son fichier de clés est absent ou illisible. Rien n'a été supprimé. Utilisez Retirer de la liste, puis supprimez le dossier vous-même dans l'Explorateur."

La suppression est **définitive : rien ne passe par la corbeille**. Elle est refusée, sans rien effacer, dans ces cas :

- le dossier contient autre chose que ce que NovaCompte y range (`data`, `backups`, `imports`, `logs`, et le dossier de travail d'un déplacement). Le refus nomme ce qui gêne, les dix premiers éléments au plus, et la fenêtre les liste dès son ouverture : "Ce dossier contient autre chose que des fichiers NovaCompte : <éléments>. Rien n'a été supprimé : déplacez ou supprimez ces éléments vous-même, puis réessayez." C'est ce qui protège vos propres fichiers, si vous aviez choisi un dossier où vous rangez autre chose ;
- il contient un lien ou une jonction, à n'importe quel niveau : NovaCompte ne suit jamais un lien, il refuse plutôt ;
- il est le même dossier sur le disque qu'un autre dossier de la liste (le dossier ouvert compris), ou l'un est dans l'autre.

**Un dossier qui n'est pas ouvert** est effacé sans rien interrompre : NovaCompte ne se verrouille pas et ne redémarre pas, le dossier ouvert reste ouvert. La fenêtre se ferme, la liste se met à jour et "Dossier supprimé" s'affiche. Si un fichier résiste, le message "Suppression incomplète" s'affiche comme ci-dessous et le dossier reste dans la liste ; si la liste ne peut pas être mise à jour après la suppression, un message demande de retirer le dossier de la liste.

**Pour le dossier ouvert**, quand tout est en ordre, NovaCompte se verrouille, efface les fichiers puis les dossiers, retire le dossier de la liste et redémarre sur **le dossier le plus récemment ouvert parmi ceux qui restent et qui existent encore**. S'il n'en reste aucun, il revient à l'écran du premier lancement. Sous `start.bat`, il s'arrête : "Dossier supprimé : relancez NovaCompte".

NovaCompte attend d'abord la fin des opérations qui utilisent encore la base (une page qui enregistre, un appel de Claude). Si elles ne finissent pas dans les dix secondes, ou si un import Money ou une restauration est en cours, la suppression est refusée : "Une opération est en cours : réessayez dans un instant". Si le dossier n'est plus sur le disque au moment de supprimer (disque débranché), elle est refusée aussi ("Dossier introuvable : ..."), et le dossier reste dans la liste. Dans ces cas rien n'est supprimé. **Un refus qui arrive une fois NovaCompte verrouillé** (l'attente des opérations en cours, ou un changement dans le dossier pendant la vérification) le laisse verrouillé : fermez la fenêtre, déverrouillez le dossier et recommencez.

La base est effacée en premier : si c'est elle qu'un programme tient ouverte, rien n'est supprimé. Si un autre fichier est tenu ouvert par un autre programme, NovaCompte efface tout ce qu'il peut et annonce ce qui reste : "Suppression incomplète : ces éléments du dossier <chemin> n'ont pas pu être supprimés : <éléments>. Tout le reste a été supprimé. Le dossier reste dans la liste : fermez les programmes qui utilisent ces éléments et supprimez-les vous-même, puis retirez le dossier de la liste." La base et le fichier de clés étant déjà effacés, le dossier ne peut plus être ouvert : NovaCompte reste en marche mais **verrouillé**. Cliquez sur "Changer de dossier" pour en ouvrir un autre, retirez ensuite le dossier à moitié supprimé de la liste, et effacez ce qui en reste dans l'Explorateur. Si la suppression a réussi mais que la liste n'a pas pu être mise à jour, un message le dit : relancez NovaCompte, puis retirez le dossier de la liste s'il y figure encore.

#### Ce qui suit le dossier, ce qui suit l'ordinateur

| Suit le dossier | Suit l'ordinateur |
| --- | --- |
| Base, fichier de clés, mot de passe, clé de secours | Liste des dossiers et leurs noms |
| Réglages, règles, catégories, banques connectées | Jetons de Claude (une empreinte, jamais le jeton lui-même) |
| Activation de Claude ("Autoriser les assistants IA à accéder à NovaCompte") | Journal de secours, quand aucun dossier n'est joignable |
| Sauvegardes, fichiers importés, journal | Un seul NovaCompte à la fois, et son port |

En pratique : changer de mot de passe, importer ou restaurer une sauvegarde ne concerne que le dossier ouvert ; le même Claude marche sur tous les dossiers (voir [Assistants IA](#assistants-ia)), mais ne voit que celui qui est ouvert.

#### Sur un serveur

Un serveur NovaCompte (Docker) a **un seul dossier par conteneur** : le dossier est fixé par `NEWMONEY_DATA_DIR`, la liste n'existe pas, et la carte "Dossiers de comptes", le lien "Changer de dossier" et toutes les routes de cette fonction sont absents ou refusés. Pour deux dossiers de comptes séparés sur un serveur, lancez deux conteneurs, chacun avec son volume (voir [Installer NovaCompte sur un serveur](#installer-novacompte-sur-un-serveur)).

### Sécurité et mot de passe

Depuis la version 2.0.0, vos données sont chiffrées : la base, ses sauvegardes et l'export ne sont lisibles qu'avec votre mot de passe ou votre clé de secours. Il n'existe pas de mode sans mot de passe. Même en copiant le dossier de NovaCompte sur un autre disque ou sur un NAS, personne ne peut lire vos données sans l'un des deux.

La section "Sécurité" de l'onglet Options permet de changer le mot de passe (saisissez l'ancien, puis le nouveau deux fois : votre clé de secours ne change pas), de régler le délai d'inactivité après lequel NovaCompte se verrouille (de 5 à 120 minutes) et de verrouiller l'application tout de suite. Changer le mot de passe déconnecte les autres navigateurs et appareils : ils doivent saisir le nouveau. Elle indique aussi où sont vos données (voir [Emplacement des données](#emplacement-des-donnees)), le dossier à sauvegarder en entier, base et fichier de clés ensemble, et liste les éventuelles copies non chiffrées (sauvegardes, et copies de relevés du dossier `imports`), que vous pouvez supprimer.

#### Premier lancement

Au premier lancement, après le choix du dossier de données (voir [Premier lancement et choix du dossier](#premier-lancement-et-choix-du-dossier)), un assistant s'affiche avant tout autre écran :

1. Une courte explication, puis "Commencer". Si vous venez de Microsoft Money, cochez "Je viens de Microsoft Money" : l'assistant gagne alors une étape à la fin (voir [Reprendre votre historique Microsoft Money](#reprendre-votre-historique-microsoft-money)).
2. Choisissez un mot de passe de 12 caractères au moins, sans autre règle, et saisissez-le deux fois. Il vous sera demandé à chaque démarrage de NovaCompte. Il ne peut pas être retrouvé sans la clé de secours.
3. NovaCompte affiche votre **clé de secours**, une seule fois. Imprimez-la ("Imprimer") ou enregistrez-la ("Télécharger en .txt"), puis rangez-la hors de l'ordinateur (coffre, classeur, clé USB). Cochez "J'ai mis ma clé de secours en lieu sûr" et saisissez les quatre premiers groupes de la clé pour confirmer.
4. Si une base non chiffrée existait déjà (cas d'une mise à jour), l'assistant la chiffre sur place. Une copie de sécurité en clair est faite avant, et si quelque chose échoue votre base d'origine reste intacte. L'assistant liste ensuite les copies en clair du dossier des sauvegardes et propose de les supprimer.

Sur une nouvelle installation, sans aucune base dans le dossier `data`, "Restaurer un export complet" remet dans ce dossier toutes les données d'un [export complet](#export-complet) : choisissez le fichier `.zip` et saisissez le mot de passe en cours au moment de l'export. Le bouton "J'ai déjà une base" permet de reprendre une base chiffrée existante : choisissez son fichier (`newmoney.db` ou une sauvegarde), saisissez sa clé de secours et choisissez un nouveau mot de passe. Cette variante n'écrase jamais une base déjà présente.

#### Emplacement des données

La carte "Emplacement des données" de Options > Sécurité montre le dossier où NovaCompte range la base, les sauvegardes et les imports du dossier de comptes ouvert, et permet de le déplacer.

Pour passer à **d'autres données** sans rien déplacer (par exemple un dossier "démo" et votre vrai dossier), ce n'est pas ici : c'est la carte "Dossiers de comptes", juste au-dessus, ou le lien "Changer de dossier" de l'écran du mot de passe (voir [Plusieurs dossiers de comptes](#plusieurs-dossiers-de-comptes)). Elle remplace l'ancien bouton qui ouvrait un autre dossier et sa liste de dossiers récents : chaque dossier de cette liste a maintenant un nom, et on peut le renommer, le retirer de la liste ou le supprimer.

**Déplacer mes données** copie les données du dossier ouvert dans un autre dossier et continue avec elles. Le dossier garde son nom dans la liste et change seulement de chemin :

1. Cliquez sur "Parcourir..." pour choisir le nouveau dossier dans la fenêtre de Windows (ou collez son chemin complet), puis cliquez sur "Déplacer mes données". Comme au premier lancement, le dossier ne peut pas être dans le dossier du programme et un partage réseau est signalé ; mais un dossier qui contient déjà une base NovaCompte est refusé, pour ne rien écraser.
2. NovaCompte verrouille la base, copie le contenu de `data`, `backups` et `imports`, vérifie chaque fichier, puis redémarre. Il faut ressaisir le mot de passe ensuite. Si une opération est en cours (un import Money, une restauration, une requête qui utilise encore la base), il demande de réessayer dans un instant. Comme au premier lancement, la carte signale ensuite les fichiers non chiffrés du nouveau dossier (extraction Money, relevés importés, sauvegardes en clair) : la page attend alors que vous cliquiez sur "Recharger la page", pour vous laisser le temps de lire.
3. L'ancien dossier n'est pas supprimé tout seul : la carte propose "Supprimer l'ancien dossier" (case à cocher, jamais cochée d'avance). Seuls les fichiers qui ont bien été copiés sont supprimés ; s'il reste autre chose dans l'ancien dossier, rien n'est supprimé et les fichiers concernés sont indiqués. Vous pouvez aussi le supprimer vous-même après vérification.

Le déplacement n'est possible que depuis l'ordinateur qui fait tourner NovaCompte. Un seul ancien dossier est mémorisé : après un deuxième déplacement, le premier ancien dossier se supprime à la main.

#### Conversion de la base existante et copies en clair

Les copies en clair du dossier `backups` (y compris la copie de sécurité faite juste avant la conversion) sont lisibles par n'importe qui tant qu'elles existent. Dans l'assistant, rien n'est coché par défaut : vous pouvez les garder le temps de vérifier que votre base chiffrée est correcte, puis cocher celles à supprimer. La même liste reste disponible plus tard dans Options > Sécurité, carte "Copies non chiffrées". Cette carte liste aussi les copies de relevés gardées en clair dans le dossier `imports` par les anciennes versions (noms commençant par `imports/`). Dans cette carte, cochez les copies à supprimer puis "Supprimer la sélection", ou choisissez "Tout supprimer" pour les supprimer toutes sans les cocher. Dans les deux cas, une fenêtre annonce combien de copies vont être supprimées et rien n'est supprimé sans votre accord.

Si un fichier de clés se trouve déjà à côté de la base en clair (par exemple parce que vous avez remis dans `data` la copie en clair faite avant une première conversion), il n'est pas écrasé : NovaCompte le renomme `newmoney.keys.<date_heure>.json.old` dans le dossier `data` et l'assistant vous le signale. Gardez ce fichier : avec votre ancien mot de passe, ou à défaut votre ancienne clé de secours, il ouvre les sauvegardes chiffrées faites avant cette nouvelle conversion. La nouvelle clé de secours, elle, ne les ouvre pas.

Seuls les fichiers `newmoney_*.db` non chiffrés du dossier des sauvegardes peuvent être supprimés de cette façon. Rappel : les copies déjà envoyées sur un NAS, un disque externe ou un cloud restent lisibles ; supprimez-les là-bas, NovaCompte n'y a pas accès.

#### Verrouillage automatique

NovaCompte se verrouille tout seul après 15 minutes sans activité (réglable de 5 à 120 minutes dans Options > Sécurité). Il se verrouille aussi quand vous cliquez sur "Verrouiller" dans le menu, ou sur "Verrouiller maintenant" dans Options.

- Compte comme activité : le clavier, les clics, le défilement (molette), et les questions que Claude pose à NovaCompte. Les rafraîchissements automatiques de l'écran ne comptent pas : un onglet oublié ouvert finit donc par se verrouiller. Pendant l'assistant du premier lancement, une fois le mot de passe créé, votre activité compte aussi : recopier la clé de secours à votre rythme ne fait pas verrouiller l'assistant. Si NovaCompte se verrouille quand même avant la suppression des copies en clair, l'assistant le dit, rien n'est supprimé, et le mot de passe est redemandé ; les copies restent supprimables depuis Options > Sécurité.
- Verrouillé, NovaCompte ne répond plus à personne : l'écran de verrouillage s'affiche et il faut ressaisir le mot de passe. Un travail en cours dans un formulaire non enregistré peut être perdu.
- Si le disque est plein, NovaCompte s'ouvre quand même et dit en haut de l'écran que la sauvegarde automatique n'a pas été faite : libérez de la place, puis créez une sauvegarde dans Options.
- Votre mot de passe ouvre une session pour le navigateur qui l'a saisi, et pour lui seul. Une session sans activité pendant le délai expire, même si Claude ou un autre appareil garde NovaCompte déverrouillé. Fermer le navigateur termine sa session. Un autre appareil du réseau local (mode `start.bat 0.0.0.0`) doit saisir le mot de passe à son tour ; il n'est jamais déverrouillé du seul fait que le PC l'est.
- Après plusieurs mots de passe erronés de suite, NovaCompte fait attendre avant le nouvel essai : 1, 2, 4, 8, 16 puis 30 secondes. Le délai est compté par appareil et ne devient jamais un blocage définitif. Un plafond s'ajoute pour les appareils jamais utilisés avec ce dossier, tous ensemble : après 30 essais faux, un essai toutes les 10 secondes. Vos appareils habituels ne sont pas concernés.
- À chaque lancement de NovaCompte (et à chaque redémarrage du serveur sous `start.bat` ou `restart.bat`), il est verrouillé : le mot de passe est redemandé. "Verrouiller" existe aussi dans le menu de l'icône près de l'horloge ; une page déjà ouverte ne s'en aperçoit qu'à sa prochaine action.

#### Mot de passe oublié

Sur l'écran de verrouillage, cliquez sur "Mot de passe oublié ?", saisissez votre clé de secours (majuscules ou minuscules, avec ou sans tirets ni espaces, peu importe ; un 0 tapé à la place d'un O, ou un 8 à la place d'un B, est corrigé de lui-même) et choisissez un nouveau mot de passe. Vos données sont conservées. Une faute de frappe dans la clé est détectée avant tout essai.

Sans votre clé de secours, vos données ne peuvent pas être récupérées : il n'existe aucun moyen de contourner le chiffrement, ni pour vous ni pour quiconque. Ne perdez pas cette clé.

La clé de secours sert aussi quand le fichier de clés (`newmoney.keys.json`) est perdu ou abîmé : l'écran de verrouillage le dit et propose de rouvrir la base avec la clé, puis de créer un nouveau fichier de clés.

#### Sauvegardes chiffrées et dossier `data`

- Les sauvegardes du dossier `backups` et l'export ("Exporter la base") sont chiffrés avec la clé de votre base. Votre clé de secours ouvre n'importe laquelle d'entre elles, même une sauvegarde faite avant un changement de mot de passe.
- Le fichier de clés n'est pas dans les sauvegardes. Le dossier `data` de votre dossier de données contient la base (`newmoney.db`) et le fichier de clés (`newmoney.keys.json`) : sauvegardez-les ensemble, c'est ce que vous copiez sur votre disque de sauvegarde ou votre NAS. Le chemin exact est affiché dans Options > Sécurité. Gardez la base elle-même sur un disque de cet ordinateur et mettez seulement vos copies sur le réseau.
- Restaurer une ancienne sauvegarde non chiffrée est accepté : elle est chiffrée au passage avec la clé de votre base.
- Une sauvegarde chiffrée avec une autre clé est refusée avec le message "sauvegarde chiffrée avec une autre clé : utilisez la clé de secours de cette base" : elle vient d'une autre base, ou d'une base dont la clé a été remplacée. Si elle date d'avant une nouvelle conversion, elle s'ouvre avec l'ancienne clé de secours (sur une installation vide, bouton "J'ai déjà une base"), ou avec l'ancien fichier de clés `.old` et l'ancien mot de passe : NovaCompte arrêté, mettez de côté le dossier `data` actuel, placez la sauvegarde dans un dossier `data` vide sous le nom `newmoney.db` et le fichier `.old` à côté sous le nom `newmoney.keys.json`, puis déverrouillez avec l'ancien mot de passe.
- Faites tourner un seul NovaCompte à la fois sur un même dossier de données.

#### Base d'une version plus récente

Une base ouverte par une version de NovaCompte ne s'ouvre plus avec une version plus ancienne, qui pourrait l'abîmer. NovaCompte affiche alors "Cette base vient d'une version plus récente de NovaCompte : mettez NovaCompte à jour pour l'ouvrir. Rien n'a été modifié." Le cas se présente si vous réinstallez une ancienne version, ou si vous ouvrez le même dossier depuis deux ordinateurs dont un seul est à jour. Le message est le même quand vous restaurez une sauvegarde ou un export complet venus d'une version plus récente.

Vos données sont intactes : installez la dernière version de NovaCompte sur cet ordinateur, puis recommencez. Ce contrôle existe depuis la version 3.2.0. Les versions 3.1.0 et antérieures ne le font pas : ne leur faites pas ouvrir une base déjà passée en 3.2.0.

Quand une nouvelle version de NovaCompte doit mettre la base à jour, elle en garde d'abord une copie nommée "avant mise à jour de la base" (Options > Sauvegardes). Le bouton "Nettoyer" ne la supprime jamais. Si la copie ne peut pas être écrite, par exemple parce que le disque est plein, NovaCompte ne s'ouvre pas et ne modifie rien : libérez de la place, puis recommencez.

**Revenir à la version précédente.** Remettez d'abord la copie à la main, puis ouvrez l'ancienne version. Une version 3.2.0 ou plus récente refuse la base mise à jour dès l'écran du mot de passe. La 3.1.0, elle, l'ouvre sans prévenir : ne la lancez pas avant l'étape 5. Les opérations saisies depuis la mise à jour ne sont pas dans cette copie.

1. Quittez NovaCompte.
2. Dans le dossier `data` de votre dossier de données, renommez `newmoney.db` en `newmoney-recent.db`. Ne touchez pas à `newmoney.keys.json`.
3. Dans le dossier `backups`, copiez le fichier `newmoney_<date>__avant mise à jour de la base.db` et collez-le dans le dossier `data`.
4. Renommez cette copie en `newmoney.db`.
5. Installez l'ancienne version, puis ouvrez NovaCompte avec votre mot de passe habituel.

#### Le jeton de Claude

Depuis la version 2.0.0, Claude a besoin d'un jeton d'accès pour parler à NovaCompte, en plus de l'interrupteur de l'onglet Options. Depuis la 3.0.0, Claude Desktop et Claude Code ont chacun le leur : régénérer l'un ne coupe plus l'autre. Le jeton que vous aviez avant devient celui de Claude Desktop, rien à refaire pour l'extension (voir [Assistants IA](#assistants-ia)). Si NovaCompte est verrouillé, Claude reçoit le message "NovaCompte est verrouillé : déverrouillez l'application".

Sur un serveur (voir [Installer NovaCompte sur un serveur](#installer-novacompte-sur-un-serveur)), c'est le reverse proxy qui assure le HTTPS. Sur le PC, le trafic reste en HTTP, y compris en mode réseau : le mot de passe protège les données sur le disque et à l'accès, mais ce qui circule entre le PC et un autre appareil n'est pas chiffré. À réserver à un réseau domestique de confiance.

### Assistants IA

C'est ici que vous autorisez Claude, ou un autre assistant IA, à accéder à NovaCompte. Chaque façon de se connecter a son propre jeton d'accès :

- **Claude Desktop**, l'application de bureau : conversations, Cowork et son onglet Code. C'est la façon normale, avec l'extension NovaCompte (carte "Claude Desktop").
- **Claude Code** en terminal ou dans VS Code : réservé aux développeurs, il est rangé dans le bloc replié "Mode avancé". Inutile si vous n'utilisez que Claude Desktop.
- **Un autre assistant** (LM Studio, VS Code, Cursor...) : carte "Autre assistant", voir [Autre assistant](#autre-assistant). Tous ces assistants partagent un seul jeton.

**Attention, vos données sortent alors de chez vous**, comme le rappelle l'encadré sous l'interrupteur. Un assistant en ligne, Claude compris, envoie à son éditeur ce qu'il lit dans vos comptes : soldes, opérations, libellés. N'activez cet accès que si vous l'acceptez. Un modèle qui tourne sur votre ordinateur, par exemple dans LM Studio, les garde chez vous.

Un jeton s'affiche une seule fois : NovaCompte n'en garde qu'une empreinte et ne peut plus le montrer ensuite. Régénérer le jeton d'un client fait cesser aussitôt son ancien jeton, mais ne touche pas les autres.

1. Activez l'interrupteur "Autoriser les assistants IA à accéder à NovaCompte". L'état passe à "Active".
2. Installez l'extension dans Claude Desktop (voir [Claude Desktop](#claude-desktop)), ou connectez Claude Code (voir [Claude Code (mode avancé)](#claude-code-mode-avance)).
3. Cliquez sur "Tester" pour vérifier que tout fonctionne. Si vous ne venez pas de créer un jeton, collez celui de votre configuration Claude dans le champ "Jeton à tester" : le test dit alors si ce jeton est encore valable.
4. Dans une nouvelle conversation, demandez par exemple : "Où j'en suis ce mois-ci ?"

Sous le bouton "Tester", une ligne indique le dernier accès accepté et le dernier refus depuis le lancement de NovaCompte, avec le client qui les a faits ; chaque carte rappelle aussi le dernier accès de son client. Un refus "Jeton MCP invalide" plus récent que le dernier accès (ligne en rouge) signifie qu'un client garde un ancien jeton : recollez le jeton dans l'extension, ou reconnectez Claude Code.

Après une mise à jour de NovaCompte (ou s'il a été arrêté), une conversation ou une session Claude déjà ouverte peut perdre les outils NovaCompte : ouvrez-en une nouvelle. C'est Claude qui gère cela, pas NovaCompte.

#### Claude et les dossiers de comptes

Avec plusieurs dossiers de comptes (voir [Plusieurs dossiers de comptes](#plusieurs-dossiers-de-comptes)), **le même Claude sert tous les dossiers de l'ordinateur** : vous n'avez pas à reconnecter Claude Desktop ou Claude Code quand vous changez de dossier. La carte d'Options le rappelle : "La connexion d'un assistant vaut pour tous les dossiers de cet ordinateur ; l'activation se fait dossier par dossier."

- **L'activation se fait dossier par dossier.** L'interrupteur "Autoriser les assistants IA à accéder à NovaCompte" est rangé dans la base de chaque dossier. Un dossier neuf démarre désactivé : Claude y est refusé tant que vous ne l'avez pas activé dans Options, une fois ce dossier ouvert et déverrouillé.
- **Claude ne voit que le dossier ouvert**, et seulement si ce dossier est déverrouillé. Il ne peut pas changer de dossier.
- **Claude est informé du dossier ouvert**, à trois endroits : dans les instructions que le serveur lui donne à la connexion (`Ce serveur donne accès au dossier de comptes "<nom>" de NovaCompte. Un seul dossier est ouvert à la fois ; chaque réponse d'outil rappelle lequel.`), dans une dernière ligne de chaque réponse d'outil (`Dossier de comptes ouvert : "<nom>".`), et dans les messages de refus (par exemple "NovaCompte est verrouillé : déverrouillez l'application (dossier "<nom>")"). Le rappel de chaque réponse suit un renommage tout de suite ; les instructions de la connexion gardent l'ancien nom jusqu'au prochain redémarrage de NovaCompte. Après un changement de dossier, ouvrez une nouvelle conversation : NovaCompte a redémarré, et une conversation déjà ouverte peut avoir perdu ses outils.
- **Un jeton créé, remplacé ou supprimé l'est pour tous les dossiers.** Le jeton suit l'ordinateur : "Créer le jeton", "Connecter Claude Code" ou une régénération rendent l'ancien jeton de ce client inutilisable partout, et la confirmation le rappelle ("L'ancien jeton cessera de marcher dans tous les dossiers."). Un jeton supprimé n'est plus accepté dans aucun dossier. Les jetons des autres clients ne sont pas touchés.
- **Rien n'est coupé par la mise à jour.** Le jeton que vous aviez déjà continue de marcher. Son empreinte est recopiée une fois sur l'ordinateur, au déverrouillage d'un dossier que NovaCompte connaissait déjà avant la mise à jour, et le Claude déjà relié marche alors sur tous les dossiers. Un dossier ajouté depuis (ouvert depuis un autre endroit, base importée, export restauré) ne recopie jamais son jeton : un ancien jeton propre à ce dossier reste valable dans ce dossier seulement, tant que vous n'avez pas créé ou supprimé le jeton de ce client depuis Options. Dès que vous créez ou supprimez le jeton d'un client, seul le jeton de l'ordinateur compte pour ce client, dans tous les dossiers.
- **Seule une empreinte du jeton est gardée** (SHA-256), dans le fichier de réglages de l'ordinateur ; le jeton lui-même n'est jamais écrit, et il ne s'affiche qu'une fois, à sa création. Ce fichier n'est pas chiffré (voir la note de sécurité de la documentation d'architecture).
- **Sur un serveur**, rien ne change : les jetons restent dans la base du conteneur, et il n'y a qu'un dossier par conteneur.

#### Claude Desktop

Claude Desktop (l'application de bureau) a sa propre configuration, séparée de Claude Code. Tout se passe dans la carte "Claude Desktop (application de bureau)".

L'extension NovaCompte est livrée avec l'application : le fichier `newmoney.mcpb` est installé dans le dossier `Claude Desktop` du dossier de NovaCompte. Pour l'installer dans Claude Desktop :

1. Cliquez sur "Créer le jeton Claude Desktop", puis sur "Copier le jeton". Si vous aviez déjà un jeton avant la version 3.0.0, c'est lui : l'extension déjà installée continue de marcher, ne le régénérez que si vous l'avez perdu.
2. Cliquez sur "Ouvrir le dossier de l'extension" : l'explorateur Windows s'ouvre avec le fichier `newmoney.mcpb` sélectionné, et son chemin s'affiche sous les boutons.
3. Cliquez sur "Copier la commande d'installation", ouvrez une fenêtre PowerShell (menu Démarrer, tapez PowerShell), collez la commande et validez. Elle a cette forme : `claude-desktop.exe 'C:\...\newmoney.mcpb'`. Claude Desktop passe au premier plan et demande "Installer l'extension ?" : confirmez. Node.js n'est pas nécessaire, il est fourni avec Claude Desktop.
4. Collez le jeton dans le champ demandé. L'adresse du serveur est déjà remplie. Claude Desktop demande de confirmer l'enregistrement : cliquez sur "Enregistrer".
5. Ouvrez une nouvelle conversation.

Ne double-cliquez pas sur le fichier `newmoney.mcpb` : avec Claude Desktop installé depuis le Microsoft Store, Windows ne sait pas l'ouvrir et demande avec quelle application le faire (fermez cette fenêtre). Depuis sa version 6, Claude Desktop n'a plus non plus de page Extensions dans ses paramètres : la commande est le chemin vérifié le 03/12/2026 avec la version 6.28899.6.0. Si PowerShell répond que `claude-desktop.exe` est introuvable, Claude Desktop n'est pas installé sur cet ordinateur, ou pas depuis le Microsoft Store.

Quand NovaCompte tourne sur un serveur (ou depuis un autre ordinateur du réseau), il n'y a pas de dossier à ouvrir : cliquez sur "Télécharger l'extension", puis lancez la commande affichée, qui vise le fichier dans votre dossier Téléchargements (`claude-desktop.exe "$env:USERPROFILE\Downloads\newmoney.mcpb"`). Si votre navigateur l'a enregistré ailleurs ou sous un autre nom, corrigez le chemin.

Si NovaCompte tourne sur un autre port que 8000, ou s'il est lancé depuis le code source, le bouton écrit un fichier à la bonne adresse dans le dossier `Claude Desktop` de votre dossier de données, et ouvre celui-là. Le dossier ne s'ouvre que sur l'ordinateur qui fait tourner NovaCompte : depuis un autre appareil du réseau, utilisez "Télécharger l'extension".

L'extension ne contient pas le jeton : Claude Desktop le garde de son côté. Après une régénération du jeton Claude Desktop, ouvrez les réglages de l'extension NovaCompte dans Claude Desktop et collez le nouveau jeton. Si NovaCompte a été arrêté puis relancé, l'extension reprend la connexion toute seule ; s'il n'est pas lancé, verrouillé ou si le jeton est refusé, Claude reçoit un message en français qui le dit. N'installez pas à la fois l'extension et l'entrée `newmoney` décrite ci-dessous.

**Sur un Mac**, "Ouvrir le dossier de l'extension" montre le fichier `newmoney.mcpb` dans le Finder ; il n'y a pas de commande PowerShell. Remettez ce fichier à Claude Desktop, puis collez le jeton. Ce parcours n'a pas encore été vérifié sur un vrai Mac.

Les autres méthodes sont rangées sous "Autres méthodes (sans extension)", en bas de la carte.

Avec le script, sous Windows, sans extension (il faut alors Node.js : vérifiez avec `npx -v` dans un terminal) :

1. Créez ou régénérez le jeton Claude Desktop : il est alors inséré dans le script. Sinon, le script vous le demande.
2. Cliquez sur "Copier le script d'installation", collez-le dans une fenêtre PowerShell et validez. Le script trouve le bon fichier de configuration (son emplacement change selon la version de Claude), en fait une sauvegarde, ajoute l'entrée `newmoney` sans toucher à vos autres serveurs, puis vérifie que NovaCompte accepte le jeton.
3. Quittez complètement Claude (icône près de l'horloge, puis Quitter ; fermer la fenêtre ne suffit pas), relancez-le, puis ouvrez une nouvelle conversation : une conversation déjà ouverte ne voit pas les nouveaux outils.

Installation manuelle :

1. Dans Claude Desktop, ouvrez Paramètres, Développeur, "Modifier la config". Ce bouton ouvre toujours le bon fichier.
2. Collez l'entrée affichée ("Copier l'entrée") à l'intérieur de `"mcpServers": { ... }`, avec une virgule après l'entrée précédente s'il y en a une. Si le fichier est vide, utilisez plutôt "Copier le fichier complet".
3. Enregistrez, quittez complètement Claude, relancez-le et ouvrez une nouvelle conversation.

Si `newmoney` n'apparaît pas dans Paramètres, Développeur, l'entrée n'est pas dans le fichier lu par Claude, ou le fichier n'est plus un JSON valide : Claude n'affiche alors aucune erreur. S'il apparaît en échec, le journal `mcp-server-newmoney.log`, dans le dossier `logs` à côté du fichier de configuration, en donne la raison. N'utilisez pas "Ajouter un connecteur personnalisé" dans Claude : ces connecteurs sont appelés depuis les serveurs d'Anthropic, qui ne peuvent pas joindre votre ordinateur.

#### Claude Code (mode avancé)

Pour Claude Code en terminal ou dans VS Code, ouvrez le bloc "Mode avancé : Claude Code (terminal, VS Code)", fermé par défaut. Tout ce qu'il contient ne touche que le jeton Claude Code.

- **Connecter Claude Code** : NovaCompte crée le jeton Claude Code et s'inscrit lui-même dans Claude Code, avec la commande `claude mcp add` de Claude Code (portée utilisateur, valable pour tous les projets). Ouvrez ensuite une nouvelle session Claude Code, ou faites Reconnect dans `/mcp`. Un nouveau clic remplace le jeton Claude Code, sans toucher Claude Desktop. Le bouton n'apparaît que si Claude Code est installé sur l'ordinateur qui fait tourner NovaCompte, et ne marche que depuis cet ordinateur.
- **Retirer de Claude Code** : retire l'entrée `newmoney` de Claude Code et supprime le jeton Claude Code.
- **Connexion à la main** : si Claude Code est ailleurs, ou si la connexion automatique échoue (le message le dit, et le jeton est alors affiché), cliquez sur "Créer le jeton Claude Code", puis copiez la commande, qui contient ce jeton, et lancez-la dans un terminal.
- **Fichier .mcp.json** : à placer à la racine d'un projet ("Copier" ou "Télécharger"), avec le jeton Claude Code.

#### Autre assistant

La carte "Autre assistant" relie NovaCompte à un assistant IA qui n'est pas Claude, à condition qu'il accepte les serveurs MCP (le moyen commun par lequel un assistant utilise un logiciel).

1. Activez l'interrupteur "Autoriser les assistants IA à accéder à NovaCompte".
2. Cliquez sur "Créer le jeton pour votre assistant". Il ne s'affiche qu'une fois, et il est aussitôt inséré dans le texte à copier.
3. Choisissez votre assistant : "LM Studio, Cursor", "VS Code", ou "Un autre, à la main", qui donne seulement l'adresse et l'en-tête d'autorisation.
4. Cliquez sur "Copier", puis collez le texte dans la configuration MCP de votre assistant (le plus souvent un fichier `mcp.json`). S'il contient déjà des serveurs, ajoutez seulement l'entrée `newmoney`.
5. Ouvrez une nouvelle conversation et demandez : "Quels sont mes comptes ?"

Tous vos autres assistants partagent ce jeton. Le régénérer ou le supprimer ("Supprimer le jeton") les coupe donc tous, mais ne touche jamais Claude.

Ce qui peut se connecter, d'après la documentation de chaque assistant lue le 20/12/2026 :

| Assistant | NovaCompte sur votre ordinateur | NovaCompte sur un serveur en HTTPS |
| --- | --- | --- |
| LM Studio, Cursor, VS Code | Oui | Oui |
| Le Chat (Mistral), dans un navigateur | Non : il ne peut pas joindre votre ordinateur | En principe, avec le jeton (type "Bearer") |
| ChatGPT, dans un navigateur | Non | Non : il n'accepte pas ce type de jeton |

**Où vont vos données ?** Un assistant en ligne envoie à son éditeur ce qu'il lit dans NovaCompte : soldes, opérations, libellés. Un modèle qui tourne sur votre ordinateur, par exemple dans LM Studio, les garde chez vous.

**Ce qu'il peut faire.** Un autre assistant reçoit les mêmes outils que Claude (voir [Ce que Claude peut faire](#ce-que-claude-peut-faire)), y compris ceux qui modifient vos données. La demande d'accord avant une modification dépend de l'assistant : un petit modèle peut l'oublier ou se tromper. Vérifiez ce qu'il fait, et faites une sauvegarde avant un premier essai.

### Ce que Claude peut faire

Claude passe par des outils, chacun en lecture (il consulte) ou en écriture (il modifie). De lui-même, Claude ne catégorise rien et ne crée aucune règle sans votre validation, et il ne supprime aucun compte. Il ne fusionne ou ne supprime une catégorie que si vous le lui demandez (voir plus bas).

Quand vous le lui demandez, Claude peut corriger des opérations :

- changer la catégorie ou le mémo d'une opération (par exemple "Mets l'opération Lumys Photo du 2 novembre en Divers" ou "Ajoute le mémo cadeau Noël à l'achat Fnac d'hier"). La date, le montant et le libellé ne changent pas ; Donner une catégorie à un virement en fait une opération ordinaire, comme dans l'onglet Transactions ;
- corriger le montant d'une ou plusieurs opérations, par exemple des centimes perdus ou un montant mal saisi. Comme pour une suppression, Claude doit d'abord vous montrer la liste des opérations avec leur nouveau montant et attendre votre accord. Les corrections d'une même demande partent ensemble, avec une seule sauvegarde de la base juste avant (Options > Sauvegardes) : pour revenir en arrière, c'est elle qu'il faut restaurer. C'est tout ou rien : si une ligne est refusée, rien n'est corrigé et Claude vous dit laquelle et pourquoi. Seul le montant change ; l'autre côté d'un virement relié prend le montant opposé. Le montant d'une opération ventilée se corrige dans l'application, avec sa ventilation ;
- changer la ventilation d'une opération, par exemple passer une partie d'un achat de Factures > Électricité à Logement > Travaux, répartir autrement le montant entre les parties, ou ventiler une opération qui ne l'était pas. Claude lit d'abord les parties actuelles, vous montre l'avant et l'après, et attend votre accord. Le montant total ne change pas : la somme des parties doit lui être égale. Une sauvegarde de la base est faite juste avant (Options > Sauvegardes). Retirer une ventilation reste à faire dans l'application ;
- supprimer des opérations, par exemple les doublons laissés par un import. Claude doit d'abord vous montrer la liste exacte et attendre votre accord. Une sauvegarde de la base est faite juste avant (Options > Sauvegardes), et rien n'est supprimé si un numéro d'opération est inconnu.

Quand vous le lui demandez, Claude peut aussi ranger vos catégories :

- fusionner une catégorie dans une autre, comme le bouton [Fusionner](#fusionner-deux-categories) de l'onglet Catégories : opérations, ventilations, règles et mémoire des tiers passent sur la catégorie choisie, sans que les opérations deviennent "catégorie manuelle", avec une sauvegarde juste avant. Claude doit d'abord vous dire ce qui sera déplacé et attendre votre accord. Les mêmes refus s'appliquent : sous-catégories à fusionner d'abord, sens différent, catégorie cible archivée, catégories de l'onglet Crédits ;
- supprimer une catégorie que plus rien n'utilise, par exemple une catégorie parente vidée par des fusions. Une catégorie qui porte encore des opérations, des ventilations ou des règles doit être fusionnée ou archivée.

Depuis la version 3.0.0, Claude a aussi accès à l'onglet Placements. Il lit vos comptes de titres, leurs lignes (nombre, cours, valeur, montant investi, gain), leur journal et les cours enregistrés. À votre demande, il peut :

- saisir un achat, une vente ou un relevé, le corriger, ou enregistrer un relevé complet en une fois, avec les mêmes contrôles que l'application : une vente qui dépasserait les parts détenues est refusée et rien n'est enregistré ;
- créer un titre, ou noter des cours à une date (jamais dans le futur) ;
- supprimer des mouvements du journal, après vous avoir montré la liste exacte et obtenu votre accord, avec une sauvegarde de la base juste avant ;
- saisir une opération ordinaire sur un compte (outil `create_transaction`), par exemple une régularisation : jamais un virement entre deux comptes.

Exemple : "Mon PEA Fortuneo a été saisi en relevés alors que les titres ont été achetés avec ses espèces : remplace-les par des achats au prix de revient." Un achat fait baisser les espèces du compte ; un relevé, non.

Avant une action importante ou une série de modifications, Claude peut aussi créer une **sauvegarde nommée** (outil `create_backup`), par exemple "avant suppression doublons Boursorama" : un seul point de retour pour toute la série, facile à retrouver dans Options > Sauvegardes, et qui n'est jamais supprimé par le bouton "Nettoyer". Vous pouvez le lui demander ("Fais une sauvegarde avant de commencer"). Claude ne restaure jamais une sauvegarde : c'est vous qui le faites, dans l'onglet Options.

Claude peut aussi vous aider à construire vos états et votre tableau de bord : demandez par exemple "Fais-moi un état des dépenses par catégorie sur 12 mois et mets-le en aires sur le tableau de bord", ou "Montre-moi le flux complet de l'année en Sankey". Ces changements s'appliquent tout de suite, sans validation : un état ou un bloc ne touche à aucune opération et se retire en un clic. Claude ne peut pas supprimer un état tant qu'un bloc l'affiche. Rouvrez l'onglet tableau de bord pour voir le résultat. L'application doit être lancée pour que Claude y accède : avec l'application installée, ouvrez sa fenêtre avant de poser votre question (elle reste active cinq minutes après la dernière question de Claude, même si vous fermez la fenêtre). Désactiver l'interrupteur coupe l'accès immédiatement.

La liste complète des outils, ceux qui consultent d'abord :

<!-- AUTO:mcp-tools-guide -->
| Type | Outil | Ce qu'il fait |
| --- | --- | --- |
| lecture | `available_savings` | Soldes des comptes ouverts regroupés par disponibilité : immediate (épargne disponible tout de suite, avec son total), locked (bloquée), invested (investie), daily (comptes courants, à part), et la liste des comptes dont la disponibilité n'est pas renseignée (unspecified_accounts), à signaler à l'utilisateur. |
| lecture | `category_usage` | Compte ce qui utilise une catégorie (category_id) : transactions, parts de ventilation (splits), règles, mémoires de libellés (memories), propositions en attente (suggestions), sous-catégories (children) et opérations écrites par le module Crédits (loan_operations, qui interdisent fusion et suppression). |
| lecture | `check_data` | Contrôle la qualité des données : transactions non catégorisées par compte (hors comptes marqués exclude_from_uncategorized et comptes clos), propositions de catégorie en attente, virements probables non confirmés, comptes sans disponibilité (hors comptes suivis à part), transactions ventilées dont la somme des parts diffère du montant, parts de ventilation sans catégorie (split_parts_without_category), références vers une ligne disparue (orphan_references), comptes Carte au solde positif après leur règlement (positive_cards : achat manquant ou règlement en trop), et date du dernier import par compte. |
| lecture | `get_dashboard` | Lit le tableau de bord (onglet Summary) : ses blocs dans l'ordre de lecture. |
| lecture | `get_loan` | Un crédit (loan_id, voir list_loans) : ses conditions (loan), son état (status, comme list_loans) et son tableau d'amortissement (installments : number, due_date, payment hors assurance, principal, interest, insurance, remaining). |
| lecture | `get_portfolio` | Titres détenus dans un compte (account_id), aujourd'hui ou à une date passée (as_of, AAAA-MM-JJ) : pour chaque ligne le titre (id, nom, ISIN, nature, symbole), quantity, price et price_date (dernier cours connu), value, cost (montant investi, null si inconnu), gain, income (dividendes), plus_value, rt_total, rt_annual ; puis cash (espèces du compte), total, les totaux et groups (sous-totaux par nature de titre, titres vendus exclus). |
| lecture | `get_review` | Bilan d'une période (vue Bilan de l'onglet États) : à utiliser pour « fais le bilan de mon année » ou « pourquoi mon patrimoine a-t-il changé ». date_from et date_to : JJ inclus, au format AAAA-MM-JJ (une fin future est ramenée à aujourd'hui). tracked : without (défaut, le patrimoine de l'utilisateur), with (avec les comptes suivis à part) ou only ; person_ids : les comptes de ces personnes. |
| lecture | `get_transaction_splits` | Lit la ventilation d'une opération (transaction_id) : ses parts, chacune avec sa catégorie (category_id, category_path), son montant signé et son mémo. search_transactions signale une opération ventilée par is_split. |
| lecture | `import_analyze` | Analyse un fichier de relevé (.qif, .ofx ou .csv, 10 Mo maximum) situé sur ce PC (file_path : chemin absolu) pour le compte account_id, sans rien importer. |
| lecture | `list_accounts` | Liste tous les comptes : id, nom, type, établissement, devise, propriétaire (owner_name, null si aucun), disponibilité (daily, immediate, locked, invested, debt ou null si non renseignée), compte fermé ou non (is_closed), compte suivi à part ou non (tracked_separately : compte commun ou d'un enfant, hors patrimoine de l'utilisateur) et solde courant (balance, arrondi à 2 décimales). |
| lecture | `list_categories` | Renvoie l'arbre des catégories : chaque catégorie a id, name, kind (depense, revenu ou transfert), report_group, color (#rrggbb ou null), is_archived et children (ses sous-catégories). |
| lecture | `list_loans` | Liste les crédits suivis dans l'onglet Crédits avec leur état : loan_id, account_id (le compte Crédit), name, kind, remaining (capital restant dû), remaining_share (part de l'utilisateur), principal, paid_ratio, interest_paid, interest_remaining, insurance_paid, total_cost, end_date, next_installment (number, due_date, amount mensualité + assurance), installment_gap et checks (écarts entre le tableau et les prélèvements rattachés : missing, amount, date). |
| lecture | `list_pending_suggestions` | Liste les propositions de catégorie en attente, avec la transaction concernée, la catégorie proposée et la raison. |
| lecture | `list_persons` | Liste les personnes (propriétaires de comptes) : id, nom, couleur. |
| lecture | `list_portfolio_accounts` | Liste les comptes dont les titres sont suivis dans l'onglet Placements : account_id, account_name, is_closed, cash (espèces), total (espèces + valeur des titres), instrument_count, plus_value, rt_total et rt_annual (fractions, 0,15 = 15 %) et last_date (dernier relevé ou cours). |
| lecture | `list_portfolio_gains` | Ce qui a fait monter ou baisser la valeur des titres, du plus récent au plus ancien : c'est la vue Variations de l'onglet Placements, et le détail des lignes « Plus-values des titres » et « Moins-values des titres » des états. |
| lecture | `list_portfolio_operations` | Journal des titres d'un compte (account_id), du plus récent au plus ancien : id, date, kind (buy, sell, statement), instrument_id et instrument_name, quantity, unit_price, fees, cost, note. |
| lecture | `list_rules` | Liste les règles de catégorisation automatique (actives, désactivées ou proposées) : id, name, conditions_text (conditions en clair, par exemple "Libelle contient TESLA et Memo contient ABONNEMENT"), category_path (chemin de la catégorie), status (active, disabled ou proposed), source (user ou claude), match_count (nombre d'opérations existantes que la règle reconnaît, seule), note, direction, amount_min, amount_max, scope_account_id et priority ; problem, présent seulement pour une règle jamais appliquée (motif regex trop coûteux). |
| lecture | `list_saved_reports` | Liste les états sauvegardés (favoris de l'onglet États) : id, name, config (paramètres du tableau croisé), on_dashboard (true si un bloc du tableau de bord l'affiche). |
| lecture | `list_securities` | Liste tous les titres enregistrés : id, name, isin, kind (action, etf, fonds, obligation, fonds_euros, autre), symbol (place de cotation Yahoo), quoted_in_percent, accounts (comptes qui l'utilisent), operation_count, income_count, price_count et deletable. |
| lecture | `list_security_prices` | Cours enregistrés d'un titre (instrument_id), du plus récent au plus ancien : date, price, source (manual = saisi, yahoo = lu en ligne, money = repris de Money). |
| lecture | `list_subscriptions` | Paiements réguliers de l'onglet Abonnements (abonnements, factures, assurances), calculés depuis les opérations. items : ceux que l'utilisateur suit ; proposals : ceux que NovaCompte a trouvés et qui attendent son choix (id null) ; ended : résiliés ; dismissed : écartés. |
| lecture | `list_unrecognized_payees` | Liste les libellés (normalisés) des opérations non catégorisées, regroupés : normalized_payee, count, total, last_date et sample_transaction_id, du plus fréquent au moins fréquent. limit (50 par défaut) borne le nombre de groupes. |
| lecture | `list_watchlist` | Liste de surveillance de l'onglet Bourse (lecture seule) : les valeurs suivies dans l'ordre de l'utilisateur, chacune avec symbol, name, exchange, currency et son cours du jour lu sur Yahoo (quote : price, change_pct en %, fetched_at en secondes epoch), ou error et error_kind (unknown = symbole inconnu ou radié, unavailable = pas de connexion). |
| lecture | `month_status` | Bilan d'un mois (month au format AAAA-MM, mois en cours par défaut), virements liés exclus : revenus, dépenses, mis de côté (revenus moins dépenses), taux d'épargne, virements du mois vers les comptes d'épargne, top des catégories de dépense et comparaison avec le mois précédent. |
| lecture | `preview_rule` | Simule une règle sans rien enregistrer. |
| lecture | `propose_loan_payments` | Bilan des prélèvements d'un crédit (loan_id), avant et depuis le début de son suivi, sur tous les comptes (le compte de prélèvement a pu changer). |
| lecture | `read_help` | Lit un document de l'aide de NovaCompte en Markdown : doc_id parmi demarrage, guide-utilisateur, architecture, developpeur. |
| lecture | `rule_conflicts` | Liste les opérations reconnues par plusieurs règles actives de catégories différentes : transaction_id, date, libellé, montant, les règles en conflit (id et category_path) et winner_rule_id, la règle qui l'emporte. |
| lecture | `run_pivot` | Lance un état du tableau croisé, soit sauvegardé (saved_report_id), soit décrit par params. params (paramètres d'un état du tableau croisé, tous facultatifs) : period (current_month, previous_month, current_quarter, previous_quarter, year = année en cours, previous_year, last_12_months, all, custom avec date_from et date_to au format AAAA-MM-JJ) ; rows = les lignes (category_tree = catégories et sous-catégories, category, subcategory, report_group, account, person, account_type = type du compte, availability = disponibilité du compte, payee) ; columns (none, month, quarter, year, account, person, account_type, availability) ; compare (none, previous_period, previous_year) ; direction (all, expense, income) ; filtres account_ids, person_ids, category_ids, exclude_category_ids (listes d'ids, une catégorie parente couvre ses sous-catégories), account_types (liste de types de compte tels que list_accounts les donne : courant, epargne, carte, especes, titres...) et availabilities (liste parmi daily, immediate, locked, invested, debt, et none pour les comptes sans disponibilité) : ces filtres de comptes se croisent entre eux ; text (tiers ou mémo), amount_min, amount_max ; exclude_transfers (true par défaut : écarte les virements entre comptes et les montants rangés dans une catégorie de type transfert) ; include_closed_accounts (true par défaut) ; small_threshold_pct (1 par défaut : les lignes pesant moins que ce pourcentage du total de leur section sont regroupées dans la ligne Petite somme, la plus petite d'abord, tant que cette ligne reste elle-même sous ce pourcentage ; 0 pour ne rien regrouper) ; include_securities_gains (false par défaut : ajoute les lignes Plus-values des titres et Moins-values des titres, calculées depuis les cours des titres, sans tenir compte des filtres de catégorie ; ce ne sont pas des opérations) ; include_loan_principal (false par défaut : ajoute aux dépenses la ligne Capital remboursé sous la catégorie des crédits, pour les mensualités payées depuis un compte de l'état ; intérêts et assurance suivent alors le compte qui paie et ne sont comptés qu'une fois ; sans effet si exclude_transfers vaut false). |
| lecture | `run_report` | Lance l'état (rapport) de l'application pour les questions que les autres outils ne couvrent pas. period : current_month, previous_month, year ou custom (custom exige date_from et date_to au format AAAA-MM-JJ). group_by : category, subcategory, report_group, month, account ou person. scope : all, account ou person (account et person exigent scope_id). exclude_transfers vaut true par défaut : il écarte les virements entre comptes et les montants rangés dans une catégorie de type transfert. |
| lecture | `run_sankey` | Calcule le diagramme de Sankey (flux d'argent) d'un état sauvegardé (saved_report_id) ou de params (mêmes paramètres que run_pivot ; rows, columns et compare sont ignorés, les virements sont toujours exclus des catégories). direction : expense (Dépenses vers catégories vers sous-catégories), income (sous-catégories vers catégories vers Revenus) ou flow (catégories de revenus vers Total vers catégories de dépenses, Epargne et reste ; exige direction = all dans l'état). depth : 1 (catégories) ou 2 (avec sous-catégories). |
| lecture | `search_help` | Cherche dans la documentation de NovaCompte (démarrage, guide utilisateur, architecture, documentation développeur). |
| lecture | `search_loan_payment` | Cherche à la main le prélèvement d'une échéance (loan_id, installment_number) que propose_loan_payments n'a pas trouvé : les débits de tout montant, sur tous les comptes non Crédit, à days jours (45 par défaut) de l'échéance, du plus proche au plus loin (transaction_id, account_id, date, amount, payee, category_path, reasons). |
| lecture | `search_transactions` | Cherche des transactions sur tous les comptes. |
| écriture | `add_dashboard_block` | Ajoute un bloc au tableau de bord : un état sauvegardé (saved_report_id, à créer d'abord avec save_report) ou un bloc intégré absent (builtin_key). display : table, bars, line et area (exigent des colonnes temporelles month, quarter ou year), donut, kpi (chiffre clé) ou sankey (exige rows = category_tree). width : third, half ou full (un tiers, la moitié ou toute la largeur). section : la partie de l'état dessinée par un graphique, expense (défaut) ou income, balance pour kpi seulement, et both pour bars et line seulement (bars : revenus au-dessus de zéro, dépenses en dessous, solde en courbe ; line : courbes des revenus, des dépenses et du solde, rempli en vert au-dessus de zéro et en rouge en dessous). |
| écriture | `add_portfolio_operation` | Ajoute un mouvement au journal des titres d'un compte suivi dans Placements (account_id, instrument_id, date AAAA-MM-JJ). kind : buy (achat : le nombre de parts augmente, les espèces du compte baissent de quantity x unit_price + fees), sell (vente : les parts baissent, les espèces montent de quantity x unit_price - fees) ou statement (relevé : fixe le nombre de parts détenu à cette date sans toucher aux espèces, avec cost = coût total facultatif, pour des frais pris en parts, des parts gratuites, un abondement ou une position de départ). |
| écriture | `archive_category` | Archive une catégorie (is_archived=True, par défaut) ou la désarchive (is_archived=False). |
| écriture | `assign_transfer` | Fait d'une opération un virement vers un autre compte (transaction_id, target_account_id). |
| écriture | `create_account` | Crée un compte. name, type et opening_date (AAAA-MM-JJ) sont obligatoires. type : courant, carte, especes (daily), epargne = livret (immediate), epargne_bloquee = PEL, CEL, CAT (locked), assurance_vie (invested), pea (invested), per (locked), pee = épargne salariale (locked), titres = compte titres (invested) ; un compte crédit se crée avec son prêt (create_loan). |
| écriture | `create_backup` | Crée tout de suite une sauvegarde complète de la base, avec un nom (name, obligatoire, 60 caractères au plus) qui dit à quoi elle sert, par exemple "avant suppression doublons Boursorama". |
| écriture | `create_category` | Crée une catégorie. name et kind (depense, revenu ou transfert) sont obligatoires ; parent_id en fait une sous-catégorie (2 niveaux maximum, même kind que le parent, nom unique parmi ses voisines) ; report_group et color (au format #rrggbb, ex. #3366ff) sont facultatifs. |
| écriture | `create_loan` | Crée un crédit à partir d'un contrat ou d'une capture que Claude a lu : name, kind (immobilier, consommation, vehicule, autre), principal (capital emprunté), nominal_rate, first_due_date, term_months (durée en mois). nominal_rate est le taux nominal annuel du contrat en % (4,6 pour 4,6 %), pas le TAEG (apr, facultatif, est le TAEG à titre d'information). installment est la mensualité hors assurance ; absente, elle est calculée avec le capital, le taux et la durée. insurance_monthly est l'assurance mensuelle, en plus de la mensualité. share est la quotité (1 = tout le crédit est à l'utilisateur, 0,5 = la moitié). first_due_date est la date de la première échéance. |
| écriture | `create_person` | Crée une personne (propriétaire possible de comptes) : name obligatoire, color facultative (ex. #3366ff). |
| écriture | `create_security` | Ajoute un titre à la liste des titres (avant un premier achat) : name, kind (action, etf, fonds, obligation, fonds_euros, autre ; autre par défaut), isin facultatif (refusé s'il est déjà celui d'un autre titre), symbol facultatif (symbole Yahoo de la place de cotation, par exemple CW8.PA), quoted_in_percent pour une obligation cotée en % du nominal. |
| écriture | `create_transaction` | Crée une opération saisie à la main sur un compte ouvert (account_id, date AAAA-MM-JJ, amount signé : négatif pour une dépense, payee = libellé), avec category_id et memo facultatifs, et instrument_id pour rattacher un dividende ou des frais à un titre. |
| écriture | `delete_category` | Supprime définitivement une catégorie (category_id) que plus rien n'utilise : aucune transaction, part de ventilation, règle ni sous-catégorie, par exemple un parent vidé par des fusions. |
| écriture | `delete_portfolio_operations` | Supprime définitivement des mouvements du journal des titres (operation_ids, 100 au plus). |
| écriture | `delete_rule` | Supprime définitivement une règle (rule_id). |
| écriture | `delete_saved_report` | Supprime un état sauvegardé. |
| écriture | `delete_transactions` | Supprime définitivement des opérations (transaction_ids, 100 au plus par appel), par exemple des doublons créés par un import. |
| écriture | `disable_rule` | Désactive une règle (rule_id) : elle ne catégorise plus les imports, et les opérations qu'elle a déjà catégorisées gardent leur catégorie. reason (obligatoire) est le commentaire ajouté, daté, à la note de la règle, pour que l'utilisateur sache plus tard pourquoi. |
| écriture | `flag_transaction` | Pose ou retire le marqueur "!" d'une opération (transaction_id) : un pense-bête pour la garder de côté quand l'utilisateur a un doute (achat inconnu, erreur possible, quelqu'un à qui demander). flagged=True (par défaut) la marque, avec une note courte facultative (note, 200 caractères au plus) ; flagged=False retire le marqueur et sa note. |
| écriture | `import_commit` | Importe définitivement un fichier analysé par import_analyze (token renvoyé par l'analyse). |
| écriture | `link_loan_payments` | Rattache à un crédit (loan_id) des prélèvements bancaires, après accord de l'utilisateur sur la liste exacte. |
| écriture | `link_subscription_transactions` | Rattache des opérations à un paiement suivi, ou les en détache (attached false), à la demande de l'utilisateur. |
| écriture | `merge_category` | Fusionne une catégorie (source_id) dans une autre (target_id) : les transactions, parts de ventilation, règles, mémoires de libellés (compteurs additionnés) et propositions passent sur la cible, sans marquer les opérations « catégorie manuelle », puis la source est supprimée. |
| écriture | `propose_categories` | Propose une catégorie pour des transactions (suggestions : liste de {transaction_id, category_id, reason}, 500 lignes maximum par appel ; reason, facultative, explique le choix). |
| écriture | `propose_rule` | Propose une règle de catégorisation. |
| écriture | `recalibrate_loan` | Aligne un crédit (loan_id) sur le capital restant dû donné par la banque à une date (date AAAA-MM-JJ, ni dans le futur ni avant l'ouverture du compte Crédit ; remaining = capital restant dû ce jour-là). |
| écriture | `remove_dashboard_block` | Retire un bloc du tableau de bord (block_id). |
| écriture | `save_portfolio_statement` | Enregistre un relevé de compte en une fois (account_id, date AAAA-MM-JJ, lines = liste de {instrument_id, quantity, price, cost}) : pour chaque titre, le nombre de parts détenu ce jour-là, son cours et le coût total, chacun facultatif (absent = inchangé). |
| écriture | `save_report` | Enregistre un état du tableau croisé : le crée (name et params), ou remplace le nom et les paramètres de l'état saved_report_id s'il est donné. params (paramètres d'un état du tableau croisé, tous facultatifs) : period (current_month, previous_month, current_quarter, previous_quarter, year = année en cours, previous_year, last_12_months, all, custom avec date_from et date_to au format AAAA-MM-JJ) ; rows = les lignes (category_tree = catégories et sous-catégories, category, subcategory, report_group, account, person, account_type = type du compte, availability = disponibilité du compte, payee) ; columns (none, month, quarter, year, account, person, account_type, availability) ; compare (none, previous_period, previous_year) ; direction (all, expense, income) ; filtres account_ids, person_ids, category_ids, exclude_category_ids (listes d'ids, une catégorie parente couvre ses sous-catégories), account_types (liste de types de compte tels que list_accounts les donne : courant, epargne, carte, especes, titres...) et availabilities (liste parmi daily, immediate, locked, invested, debt, et none pour les comptes sans disponibilité) : ces filtres de comptes se croisent entre eux ; text (tiers ou mémo), amount_min, amount_max ; exclude_transfers (true par défaut : écarte les virements entre comptes et les montants rangés dans une catégorie de type transfert) ; include_closed_accounts (true par défaut) ; small_threshold_pct (1 par défaut : les lignes pesant moins que ce pourcentage du total de leur section sont regroupées dans la ligne Petite somme, la plus petite d'abord, tant que cette ligne reste elle-même sous ce pourcentage ; 0 pour ne rien regrouper) ; include_securities_gains (false par défaut : ajoute les lignes Plus-values des titres et Moins-values des titres, calculées depuis les cours des titres, sans tenir compte des filtres de catégorie ; ce ne sont pas des opérations) ; include_loan_principal (false par défaut : ajoute aux dépenses la ligne Capital remboursé sous la catégorie des crédits, pour les mensualités payées depuis un compte de l'état ; intérêts et assurance suivent alors le compte qui paie et ne sont comptés qu'une fois ; sans effet si exclude_transfers vaut false). |
| écriture | `set_loan_schedule` | Remplace le tableau d'amortissement d'un crédit (loan_id) par celui de la banque, lu sur un PDF ou une capture : rows = liste de lignes. |
| écriture | `set_security_prices` | Enregistre le cours de plusieurs titres à une date (date AAAA-MM-JJ, jamais dans le futur ; prices = liste de {instrument_id, price}), comme "Actualiser tous les cours". |
| écriture | `track_subscription` | Suit (status active) ou écarte (status dismissed) un paiement régulier, à la demande de l'utilisateur. |
| écriture | `unlink_loan_payment` | Détache un prélèvement d'un crédit (loan_id) : transaction_id est le débit bancaire ou sa contrepartie sur le compte Crédit, ou une échéance déclarée payée ailleurs ou sans relevé (supprimée). |
| écriture | `update_account` | Modifie un compte (account_id). |
| écriture | `update_category` | Modifie ou déplace une catégorie (category_id). |
| écriture | `update_dashboard_block` | Modifie un bloc du tableau de bord (block_id, voir get_dashboard) : seuls les paramètres donnés changent. display : table, bars, line et area (exigent des colonnes temporelles month, quarter ou year), donut, kpi (chiffre clé) ou sankey (exige rows = category_tree). width : third, half ou full (un tiers, la moitié ou toute la largeur). section : la partie de l'état dessinée par un graphique, expense (défaut) ou income, balance pour kpi seulement, et both pour bars et line seulement (bars : revenus au-dessus de zéro, dépenses en dessous, solde en courbe ; line : courbes des revenus, des dépenses et du solde, rempli en vert au-dessus de zéro et en rouge en dessous). |
| écriture | `update_loan` | Modifie un crédit (loan_id) : seuls les champs donnés changent (mêmes champs que create_loan, tous facultatifs). nominal_rate est le taux nominal annuel du contrat en % (4,6 pour 4,6 %), pas le TAEG (apr, facultatif, est le TAEG à titre d'information). installment est la mensualité hors assurance ; absente, elle est calculée avec le capital, le taux et la durée. insurance_monthly est l'assurance mensuelle, en plus de la mensualité. share est la quotité (1 = tout le crédit est à l'utilisateur, 0,5 = la moitié). first_due_date est la date de la première échéance. |
| écriture | `update_person` | Modifie une personne (person_id). |
| écriture | `update_portfolio_operation` | Remplace un mouvement du journal des titres (operation_id, voir list_portfolio_operations) : tous ses champs sont réécrits, le mouvement reste dans son compte. kind : buy (achat : le nombre de parts augmente, les espèces du compte baissent de quantity x unit_price + fees), sell (vente : les parts baissent, les espèces montent de quantity x unit_price - fees) ou statement (relevé : fixe le nombre de parts détenu à cette date sans toucher aux espèces, avec cost = coût total facultatif, pour des frais pris en parts, des parts gratuites, un abondement ou une position de départ). |
| écriture | `update_rule` | Modifie une règle existante (rule_id), par exemple pour la faire viser une autre catégorie pendant un rangement des catégories. |
| écriture | `update_security` | Modifie un titre existant (instrument_id, voir list_securities) : seuls les champs donnés changent (name, kind, isin, symbol, quoted_in_percent). |
| écriture | `update_subscription` | Modifie un paiement suivi (subscription_id, voir list_subscriptions), à la demande de l'utilisateur ; un paramètre omis ne change pas : name, kind (un de kinds, ou un nouveau nom de type), rhythm, note (texte vide = effacer), status (active, ended = résilié, dismissed = écarté), ended_on (date de résiliation, AAAA-MM-JJ, aujourd'hui par défaut ; un paiement pris après cette date donne une alerte), seen (true = alertes vues, elles disparaissent). |
| écriture | `update_transaction` | Corrige directement la catégorie et/ou le mémo d'une opération (transaction_id), à n'utiliser que sur demande explicite de l'utilisateur : pour une simple suggestion, préférer propose_categories. category_id : nouvelle catégorie (non archivée) ; clear_category=True retire la catégorie (jamais avec category_id). memo : nouveau mémo, une chaîne vide l'efface ; absent, le mémo ne change pas. |
| écriture | `update_transaction_amounts` | Corrige le montant d'une ou plusieurs opérations (corrections : liste de {transaction_id, amount}, 100 au plus par appel), par exemple des centimes perdus ou un montant mal saisi. |
| écriture | `update_transaction_splits` | Remplace la ventilation d'une opération (transaction_id) : splits est la liste COMPLÈTE des nouvelles parts ({category_id, amount, memo facultatif}), deux au moins. |
<!-- /AUTO:mcp-tools-guide -->

### Sauvegarde et restauration

Dans la seconde partie de l'onglet Options :

- "Sauvegarder maintenant" crée une copie de toutes vos données dans le dossier `backups`.
- "Exporter la base" fait une sauvegarde puis la télécharge : votre navigateur l'enregistre dans son dossier de téléchargements, ou vous demande où la ranger. Pour un fichier qui contient tout et se rouvre avec votre mot de passe, préférez l'[export complet](#export-complet). Le fichier de "Exporter la base" est chiffré comme la base : seul, il ne s'ouvre qu'avec votre clé de secours (voir [Sécurité et mot de passe](#securite-et-mot-de-passe)). Rangez-le tout de même comme un relevé bancaire.
- Sous le titre de la section, NovaCompte indique où se trouvent le fichier de la base de données et le dossier des sauvegardes sur l'ordinateur qui fait tourner l'application. Un clic sur un chemin le sélectionne en entier, pour le copier.
- Le champ "Nom (facultatif)" à côté de ces deux boutons donne un nom à la sauvegarde qu'ils créent (par exemple "avant import Boursorama").
- Le crayon d'une ligne donne un nom à une sauvegarde existante, le change, ou le retire (champ laissé vide) : Entrée valide, Échap annule. Le nom fait partie du nom du fichier (`newmoney_<date>__<nom>.db`) : il reste attaché au fichier quand vous le téléchargez et le rangez ailleurs, et il réapparaît si vous remettez ce fichier dans le dossier `backups`. Les caractères que Windows refuse dans un nom de fichier (`/ \ : * ? " < > |`) sont remplacés par un tiret, et le nom est limité à 60 caractères.
- La flèche de téléchargement d'une ligne enregistre cette sauvegarde-là.
- La liste montre les sauvegardes existantes, la plus récente en premier, avec leur nom (ou, à défaut, le nom du fichier), leur date et leur taille. Le bouton "Restaurer" d'une ligne remplace toutes les données actuelles par celles de cette sauvegarde.
- "Restaurer depuis ce fichier" fait la même chose avec un fichier `.db` que vous choisissez.
- **Nettoyer** : les sauvegardes automatiques (sans nom, faites au démarrage, avant un import...) s'accumulent. Au-dessus de la liste, NovaCompte indique combien il y en a et la place qu'elles prennent. Choisissez combien garder (10 par défaut, le nombre est retenu), puis "Nettoyer" : une fenêtre annonce combien de sauvegardes seront supprimées et la place libérée, et rien n'est supprimé sans votre accord. Les plus récentes sont gardées, et **les sauvegardes nommées ne sont jamais supprimées** : donnez un nom à une sauvegarde pour la garder. La suppression est définitive.

Chaque restauration demande une confirmation. Avant de restaurer, NovaCompte sauvegarde automatiquement l'état actuel : une erreur se rattrape toujours. Une sauvegarde chiffrée avec une autre clé que celle de votre base est refusée, comme une sauvegarde faite par une version plus récente de NovaCompte (voir [Base d'une version plus récente](#base-d-une-version-plus-recente)). Une fois la restauration réussie, **NovaCompte redémarre tout seul** pour charger les données restaurées : un message "Restauration réussie" l'annonce, la page se recharge d'elle-même au bout de quelques secondes et demande votre mot de passe. Vous n'avez rien à faire. Depuis le code source (`start.bat`), NovaCompte s'arrête à la place : relancez `start.bat`, puis rechargez la page.

#### Export complet

La carte "Export complet" crée **un seul fichier** `NovaCompte-export-<date>.zip` qui contient tout ce qu'il faut pour retrouver vos données :

- toute la base : comptes, opérations, personnes, catégories, règles, vues enregistrées, tableau de bord et réglages (thème, densité, menu réduit ou non, nombre d'opérations par page, case "rapports du tableau de bord", délai de verrouillage, jeton Claude) ;
- le fichier de clés : l'export se rouvre avec **le mot de passe que vous aviez au moment de l'export**, sans clé de secours, sur ce PC ou sur un autre ;
- les fichiers d'import que vous choisissez : indiquez combien des plus récents garder (0 pour aucun ; le total est affiché à côté).

Les sauvegardes du dossier `backups` ne sont pas incluses : l'export est lui-même une sauvegarde. Aucune copie ne reste dans le dossier `backups` après l'export : rangez bien le fichier `.zip`. Le fichier est chiffré comme la base : sans le mot de passe, personne ne peut le lire.

**Restaurer un export complet**, dans la même carte : choisissez le fichier, saisissez le mot de passe de l'export, puis "Restaurer cet export". NovaCompte vérifie d'abord le fichier et le mot de passe : s'il y a un problème (pas un export, mot de passe faux, fichier abîmé, export d'une version plus récente), il le dit et ne touche à rien. Sinon il sauvegarde la base et le fichier de clés actuels dans `backups`, remplace vos données par celles de l'export, ajoute les fichiers d'import qui manquent (ceux déjà présents sont gardés), puis redémarre. **Après la restauration, c'est le mot de passe de l'export qui ouvre NovaCompte.**

Sur une installation neuve, ou dans un dossier vide ouvert depuis Options > Sécurité, l'assistant du premier lancement propose aussi "Restaurer un export complet" (voir [Premier lancement](#premier-lancement)).

**Base de démonstration** : le fichier `NovaCompte-demo.zip` est un export complet d'un foyer inventé (Camille et Julien, 9 comptes dont un PEA, une assurance vie et un PER avec leurs titres, environ 375 000 € d'avoirs, deux crédits, deux ans d'opérations jusqu'au jour où le fichier a été fait, règles, états, tableau de bord et liste de l'onglet Bourse). Son mot de passe est `demo`. Pour la découvrir sans toucher à vos données, ouvrez un dossier vide depuis Options > Sécurité > "Ouvrir un autre dossier", restaurez-y ce fichier à l'assistant du premier lancement, puis revenez à votre dossier par la liste des dossiers récents. Quelques lignes récentes restent à classer, une est marquée "!" et deux virements attendent d'être confirmés, pour que chaque écran ait quelque chose à montrer.

### A propos et version

La section "À propos", en bas de l'onglet Options, affiche la version installée de NovaCompte (par exemple `v1.1.0`). Elle apparaît aussi en petit en bas du menu. La section rappelle la licence du logiciel (GNU AGPL version 3, sans aucune garantie) et, quand le dépôt public du projet est connu, donne un lien « Code source ».

- `MAJEUR.MINEUR.CORRECTIF` : le deuxième chiffre augmente avec de nouvelles fonctions, le troisième avec des corrections seules.
- Le suffixe `-dev` signale une version en cours de développement.
- Le fichier `docs/changelog.md`, dans le dépôt, détaille ce que chaque version a ajouté ou corrigé (il n'est pas dans l'installateur).
- Le bouton « Vérifier les mises à jour » (affiché quand le dépôt public du projet est connu) demande à GitHub quelle est la dernière version publiée et la compare à la vôtre. Rien d'autre que la demande elle-même n'est envoyé (ni version installée, ni donnée, ni identifiant) ; comme tout site, GitHub voit l'adresse internet d'où elle part. Si une version plus récente existe, un lien « Voir la version » l'ouvre dans un nouvel onglet ; en mode serveur, pensez alors à mettre à jour l'image du serveur. Sans connexion, ou si GitHub refuse la demande, un message l'explique et vous pouvez réessayer plus tard.
- **Être prévenu d'une nouvelle version.** NovaCompte vous pose la question une fois, dans un bandeau en haut de la page. Avec « Oui, me prévenir », il demande lui-même à GitHub le numéro de la dernière version, une fois par jour au plus. Si elle est plus récente que la vôtre, « Version X.Y.Z disponible » apparaît en bas du menu : cliquez dessus pour ouvrir sa page. L'annonce disparaît une fois la mise à jour installée. Sans connexion, aucun message d'erreur : NovaCompte réessaie le lendemain.
- **Changer d'avis** : la case « Me prévenir quand une nouvelle version sort », sous le bouton. Sans votre accord, NovaCompte ne contacte GitHub qu'au clic sur « Vérifier les mises à jour ». La réponse et la recherche du jour sont propres à chaque dossier de comptes, et suivent la base dans un export ou une sauvegarde. Les versions d'essai (bêta) ne sont pas annoncées.

## Utiliser l'aide

L'onglet "Aide" affiche ce guide et les autres documents.

- La colonne de gauche liste les documents et le sommaire du document ouvert.
- Le champ de recherche trouve les sections qui contiennent tous les mots saisis, avec ou sans accents ni majuscules, y compris les mots comme "cœur" ou "œuvre". Cliquez sur un résultat pour l'ouvrir. Un schéma qui ne peut pas être dessiné reste affiché sous forme de texte.
- Dans chaque onglet, le bouton d'aide (un point d'interrogation dans un cercle) à côté du titre ouvre directement la bonne page de ce guide.

## Glossaire

### Catégorie

Le classement d'une opération (Alimentation, Salaire...). Une sous-catégorie précise une catégorie (Alimentation > Restaurant).

### Crédit

Un emprunt suivi dans l'[onglet Crédits](#onglet-credits). Il a un compte de type "Crédit", de disponibilité "Dettes", dont le solde négatif est le capital restant dû. Les mensualités y arrivent en virement ; NovaCompte y écrit les intérêts et l'assurance de chaque échéance échue.

### Disponibilité

À quelle vitesse l'argent d'un compte peut être utilisé :

- "Compte courant" : l'argent de tous les jours ;
- "Épargne disponible" : retirable tout de suite (livret A...) ;
- "Épargne bloquée" : bloquée pour un temps (PEL...) ;
- "Investissements" : placée (actions, assurance vie...) ;
- "Dettes" : un compte Crédit, dont le solde négatif est le capital restant dû ; il ne compte jamais comme épargne.

### Doublon

Une opération déjà présente dans NovaCompte. À l'import, elle est reconnue à sa date, son montant et son libellé (ou à l'identifiant de la banque en OFX), et ignorée. Un **doublon probable** a le même montant, une date proche et un libellé ressemblant sans être identique : il est ignoré aussi, sauf si vous le cochez dans l'aperçu.

### État

Un rapport : un tableau de montants regroupés par catégorie, compte, mois, etc.

### Favori

Un réglage d'état enregistré sous un nom, pour le relancer en un clic. Un favori peut alimenter un bloc du tableau de bord (onglet Tableau de bord).

### Classifieur

Le programme qui devine une catégorie d'après les mots du libellé, en apprenant de vos opérations déjà classées. Il fonctionne sur votre ordinateur, sans internet.

### Groupe de rapport

Un regroupement de catégories pour les états (par exemple "Logement").

### Mémo

Une note libre sur une opération, en plus du libellé.

### Patrimoine

La somme des soldes de vos comptes, hors comptes suivis à part. Un compte Crédit y compte en négatif, pour la quotité du crédit.

### Pointage

La marque qui indique qu'une opération apparaît sur le relevé de la banque. Elle est reprise des fichiers QIF à l'import et se modifie dans l'onglet Transactions (voir [Pointer une opération](#pointer-une-operation)).

### Rapprochement

La vérification d'un compte contre un relevé de banque : le solde du relevé doit être égal au solde des opérations cochées. Les opérations rapprochées sont marquées "R" (voir [Rapprochement bancaire](#rapprochement-bancaire)).

### Règle

Une consigne qui donne automatiquement une catégorie aux opérations qui remplissent ses conditions.

### Tiers

La personne ou l'entreprise d'une opération (le magasin, l'employeur). Pour reconnaître le même tiers d'une opération à l'autre, NovaCompte compare une version nettoyée du libellé, sans les préfixes ajoutés par la banque (CARTE, VIR, PRLV...) ni les dates.

### Ventilation

Une opération répartie sur plusieurs catégories (voir [Ventiler une opération](#ventiler-une-operation)).

### Virement entre comptes

Un mouvement d'argent d'un de vos comptes vers un autre. Il apparaît deux fois (une sortie, une entrée) ; NovaCompte relie les deux pour ne pas le compter comme une dépense. Les virements écrits dans un fichier Money (`[Nom du compte]`) sont reliés automatiquement, à condition que le compte porte le même nom dans NovaCompte. Vous pouvez aussi en créer vous-même avec le groupe "Virements" de la liste des catégories, voir [Choisir un virement](#choisir-un-virement) dans l'onglet Transactions. Les autres virements probables sont signalés dans tableau de bord ; leur confirmation en un clic est à venir. Un [compte suivi à part](#compte-suivi-a-part) n'entre jamais dans les virements probables.

## FAQ

### J'ai importé deux fois le même relevé, est-ce grave ?

Non. Les opérations déjà présentes sont reconnues comme doublons et ignorées. Si le second fichier vient d'un autre export, avec des libellés écrits autrement, elles apparaissent comme "Doublon probable" et sont ignorées aussi. Si des doublons sont déjà entrés, annulez l'import dans l'historique de l'onglet Import.

### Une opération n'a pas de catégorie après l'import

C'est normal la première fois qu'un tiers apparaît. Choisissez la catégorie dans l'onglet Transactions : NovaCompte la proposera ensuite pour ce tiers. Si c'est un mouvement vers un autre de vos comptes, choisissez plutôt "Virement : <compte>" : un virement n'a pas de catégorie et n'est pas compté comme non catégorisé.

### Les chiffres du mois me semblent faux

Vérifiez deux choses : des opérations sans catégorie (alerte du tableau de bord), et des virements entre vos comptes qui ne sont pas reliés. Un virement non relié vers un livret compte comme une dépense.

### J'ai fait une erreur, comment revenir en arrière ?

Pour un import fait par erreur, annulez-le depuis l'historique de l'onglet Import (voir [Historique et annulation d'un import](#historique-et-annulation-d-un-import)). Sinon, restaurez une sauvegarde depuis l'onglet Options. Il y en a une avant chaque import et à chaque démarrage.

### Claude dit que l'accès est désactivé

Cochez "Autoriser les assistants IA à accéder à NovaCompte" dans l'onglet Options, et vérifiez que l'application est lancée et déverrouillée. Claude a aussi besoin du jeton d'accès de son client (voir [Assistants IA](#assistants-ia)) : "Aucun jeton" ou "Jeton MCP invalide" signifie qu'il faut en créer un, ou recoller le jeton courant. Pour Claude Desktop, recollez le jeton Claude Desktop dans l'extension (voir [Claude Desktop](#claude-desktop)) ; pour Claude Code, cliquez sur "Connecter Claude Code" (voir [Claude Code (mode avancé)](#claude-code-mode-avance)). Si les outils NovaCompte ont disparu après une mise à jour de NovaCompte, ouvrez une nouvelle conversation ou session Claude.

### J'ai oublié mon mot de passe

Utilisez "Mot de passe oublié ?" sur l'écran de verrouillage avec votre clé de secours (voir [Mot de passe oublié](#mot-de-passe-oublie)). Sans la clé de secours, les données ne peuvent pas être récupérées.

### Je ne vois pas l'icône de NovaCompte près de l'horloge

Sur un Mac, il n'y en a pas : l'icône est dans le Dock.

Windows 11 range les nouvelles icônes dans la zone cachée. Cliquez sur la petite flèche **^** à gauche de l'horloge : l'icône y est. Faites-la glisser vers la barre des tâches pour la garder visible. Voir [La fenêtre et l'icône](#la-fenetre-et-l-icone).

### J'ai fermé la fenêtre, NovaCompte tourne-t-il encore ?

Sur un Mac, oui : la fenêtre est seulement cachée. Un clic sur l'icône du Dock la rouvre, Cmd+Q arrête NovaCompte. Sous Windows :

Pas forcément : à la fermeture de la dernière fenêtre, il demande s'il faut le quitter ou le réduire près de l'horloge. Une fois quitté, relancez-le avec son raccourci ; réduit, un clic sur son icône rouvre la fenêtre. Voir [Fermer la fenêtre : quitter ou réduire](#fermer-la-fenetre-quitter-ou-reduire).

### NovaCompte dit que le dossier de données est introuvable

Le disque ou le partage réseau qui contient votre dossier n'est pas branché. Rebranchez-le puis cliquez sur "Réessayer". NovaCompte ne crée jamais de base vide à la place : vos données sont intactes. Si le dossier a changé de place pour de bon, cliquez sur "Choisir un autre dossier" et indiquez le nouvel emplacement (une base qui s'y trouve est reprise telle quelle), ou ouvrez un autre dossier de la liste, proposé sous les boutons. Dans Options, un dossier de la liste dont le disque est absent est marqué "Introuvable" : "Retrouver" lui donne son nouvel emplacement (voir [Retrouver un dossier déplacé](#retrouver-un-dossier-deplace)).

### Claude est refusé après un changement de dossier

Après avoir ouvert un autre dossier, Claude peut recevoir un refus. Les deux causes habituelles, dans l'ordre :

1. **Le dossier est verrouillé** : "NovaCompte est verrouillé : déverrouillez l'application (dossier "<nom>")". Chaque changement de dossier redémarre NovaCompte, donc le verrouille. Saisissez le mot de passe de ce dossier.
2. **Claude n'est pas activé dans ce dossier** : l'activation se fait dossier par dossier. Dans Options de ce dossier, cochez "Autoriser les assistants IA à accéder à NovaCompte" (voir [Claude et les dossiers de comptes](#claude-et-les-dossiers-de-comptes)). Un dossier créé depuis la mise à jour démarre désactivé.

Le nom du dossier est dans le message de refus, pour vérifier que Claude parle bien du dossier ouvert. Si les outils NovaCompte ont disparu de la conversation, ouvrez-en une nouvelle : NovaCompte a redémarré. Un message "Jeton MCP invalide" ou "Aucun jeton" signifie qu'un jeton a été remplacé ou supprimé : il l'est pour tous les dossiers, recollez le jeton courant (voir [Assistants IA](#assistants-ia)).

### La suppression définitive d'un dossier est refusée

- **"Ce dossier contient autre chose que des fichiers NovaCompte : ..."** : le dossier contient des éléments que NovaCompte n'a pas créés (le message nomme les dix premiers). Déplacez ou supprimez-les vous-même, puis recommencez, ou retirez simplement le dossier de la liste et effacez-le dans l'Explorateur. Rien n'a été supprimé.
- **Un lien ou une jonction dans le dossier** : refusé de la même façon. NovaCompte ne suit jamais un lien pendant une suppression.
- **"Ce dossier et le dossier "<nom>" sont le même dossier sur le disque, ou l'un est dans l'autre : rien n'a été supprimé."** : le dossier recoupe un autre dossier de la liste. Retirez de la liste l'autre dossier, ou rangez les deux à des endroits séparés, puis recommencez.
- **"Suppression incomplète : ces éléments du dossier ... n'ont pas pu être supprimés"** : un fichier est tenu ouvert par un autre programme (un lecteur de PDF, l'Explorateur, un outil de synchronisation). Ce qui pouvait être effacé l'est déjà, base et fichier de clés compris : le dossier ne s'ouvre plus. Il reste dans la liste et NovaCompte reste verrouillé : ouvrez un autre dossier avec "Changer de dossier", retirez celui-ci de la liste, fermez le programme et effacez le reste dans l'Explorateur.
- **"La base ... est encore utilisée par NovaCompte ou un autre programme : rien n'a été supprimé."** ou **"Une opération est en cours : réessayez dans un instant"** : une opération utilisait encore la base, rien n'a été supprimé. NovaCompte a pu se verrouiller entre-temps : si l'écran du mot de passe revient, déverrouillez le dossier, puis recommencez un peu plus tard.
- **"Dossier introuvable : ... Rien n'a été supprimé et il reste dans la liste."** : le disque du dossier a été débranché pendant la suppression, ou, pour un dossier qui n'est pas ouvert, il n'est plus à son emplacement (disque débranché, dossier renommé ou déplacé). Rebranchez le disque puis recommencez, utilisez "Retrouver", ou retirez-le de la liste.
- **"Le mot de passe de ce dossier ne peut pas être vérifié : son fichier de clés est absent ou illisible."** : ce dossier, qui n'est pas ouvert, contient des données (base, sauvegardes, fichiers importés) sans fichier de clés utilisable, ou n'a pas pu être lu. Rien n'a été supprimé : utilisez "Retirer de la liste", puis supprimez le dossier vous-même dans l'Explorateur.
- **"Mot de passe actuel incorrect"** ou un compte à rebours : c'est le mot de passe du dossier que vous supprimez qui est demandé (pas celui du dossier ouvert, si vous supprimez un autre dossier). Il est vérifié comme pour un changement de mot de passe, avec les mêmes délais entre deux essais.

### Comment changer les règles de catégorisation automatique ?

Dans l'onglet Règles (voir [Onglet Règles](#onglet-regles)). NovaCompte apprend aussi de vos choix de catégories (voir [Modifier une opération](#modifier-une-operation)).
