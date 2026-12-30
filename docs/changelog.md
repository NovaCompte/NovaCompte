# Journal des versions

Toutes les évolutions visibles de NovaCompte (nommé New Money jusqu'à la version 3.0.0), version par version. La version en cours est dans le fichier `VERSION` et s'affiche dans l'onglet Options et en bas du menu.

Numérotation `MAJEUR.MINEUR.CORRECTIF` :

- **MAJEUR** : changement qui casse une habitude ou demande une action (nouvelle base, reprise de données).
- **MINEUR** : nouvelles fonctions.
- **CORRECTIF** : corrections seules.

Une version en développement porte le suffixe `-dev` (par exemple `1.1.0-dev`). Chaque version publiée a son repère git `vX.Y.Z`.

## [3.5.0] - en cours

### Nouveautés

- **Bilan enrichi** : une zone « À retenir » en quelques phrases, où est allé l'argent gardé, vos dernières années côte à côte, combien de mois couvre votre épargne et vos charges fixes. Des modèles tout prêts : dossier banque, point à deux, placements seuls (I-334).
- **Bilan, vos titres du meilleur au moins bon** : performance de la période, dividendes compris, écart avec la moyenne de vos titres ou avec un titre de votre choix, et ce qui mérite un regard : titres en baisse, en perte, loin derrière, cours trop ancien (I-334).
- **Bilan imprimé** : les tableaux ne se coupent plus après une ligne, les libellés de la banque sont plus lisibles.
- **Carte à débit différé** : le prélèvement du mois, viré vers un compte de type Carte, crée seul le règlement en face. Avec une règle, la carte se solde à chaque import, sans aucun clic. Si le relevé de la carte contient le règlement, sa ligne prend la place de l'opération créée, jusqu'à 15 jours d'écart. Marche à suivre dans le guide, « Carte à débit différé ». Le remboursement d'un achat n'est jamais pris pour le règlement (I-299, C-329).
- **Une carte au solde positif est signalée** au tableau de bord : il manque des achats, ou un règlement est en trop. « Que vérifier ? » ouvre la liste des causes dans le guide, « C'est normal » arrête l'alerte pour une carte prépayée. Claude la voit aussi avec `check_data` (I-330).
- **Premier relevé d'un titre** : NovaCompte demande s'il s'agit d'une position de départ avant de l'enregistrer. Sa valeur entre dans le patrimoine sans être une plus-value ; pour un titre payé avec les espèces du compte, l'achat est proposé à la place. Claude reçoit le même avertissement (I-333).
- **Relevé de carte aux signes inversés** : un avertissement s'affiche avant l'import quand les achats semblent écrits en positif (C-328).

### Corrections

- **Règles** : un motif comme « CARTE DIFFEREE » ou « VIR DUPONT » reconnaît maintenant un libellé qui commence par ces mots. Une règle de ce genre, restée sans effet jusqu'ici, peut donc s'appliquer aux prochains imports (C-327).
- **États > Patrimoine** : la variation de la période s'affiche, et elle part du solde de la veille. Au mois, sur « Année en cours », la première ligne est le 31 janvier : une variation lue dans le tableau oubliait janvier. Le pas « jour », le pas « mois » et le Bilan donnent le même montant (C-332).

## [3.4.0] - 2026-12-29

Import des fichiers CSV, onglet Abonnements, bilan à imprimer, et NovaCompte en français ou en anglais. La base est mise à niveau au premier lancement, après une copie automatique ; elle ne s'ouvre plus ensuite avec une version plus ancienne.

### Nouveautés

- **Import des fichiers CSV** de toutes les banques (onglet Import). NovaCompte trouve seul la date, le libellé et le montant, puis vérifie sa lecture en recalculant les soldes écrits dans le fichier. Une carte montre les colonnes et permet de les corriger ; le choix est retenu pour les fichiers suivants. Les lignes illisibles sont citées, jamais écartées en silence. Claude peut aussi analyser un CSV (I-302).
- **Onglet Abonnements** : NovaCompte trouve les paiements réguliers (abonnements, factures, assurances) dans vos opérations. Vous choisissez ceux à suivre et leur donnez le nom et le type qui vous parlent (abonnement, facture, assurance, prêt, ou un type à vous) ; l'onglet donne leur compte, leur coût par mois et par an, leurs changements de prix et la date du prochain paiement. Si la banque change le libellé d'un paiement, NovaCompte le reconnaît ou propose de le rattacher, et retient le nouveau nom. La liste est à gauche ; un clic sur une ligne montre à droite son prix, sa courbe, ses opérations et ce qu'on peut en faire. "Comparer" superpose les courbes de plusieurs paiements, sur la période de votre choix. Les listes se trient par colonne, se resserrent, et vous choisissez les colonnes, les comptes et les personnes à voir. Une alerte, reprise au tableau de bord, prévient d'une augmentation, d'un paiement qui manque ou d'un paiement passé après une résiliation. Claude peut lire et tenir la liste.
- **Bilan à imprimer** (États > Bilan) : votre année, ou la période de votre choix, sur quelques feuilles : chiffres clés, patrimoine, revenus et dépenses, catégories, grosses dépenses, abonnements, placements, crédits. Cochez les zones à montrer, ajoutez un titre et une note, imprimez ou enregistrez en PDF. Le bilan explique aussi pourquoi le patrimoine a changé. Claude peut le lire.
- **NovaCompte en français ou en anglais** : le choix se fait dans l'installateur, en haut de l'écran de démarrage et de verrouillage, ou dans Options > Affichage. Le français reste la langue de départ. Tout suit : écrans, messages, dates et montants, aide, bilan à imprimer, icône près de l'horloge. Vos données ne sont jamais traduites (I-239).
- **Installation Docker plus simple** : NovaCompte se télécharge prêt à l'emploi depuis `ghcr.io/novacompte/novacompte`, pour les processeurs Intel, AMD et ARM 64 bits. Un seul fichier, `compose.yaml`, suffit à l'installer ; `docker compose pull` puis `docker compose up -d` le met à jour, ou le bouton de Portainer ou d'un NAS. Le paquet `NovaCompte-Web` reste disponible, et ses utilisateurs changent de façon sans perdre leurs données.
- **Une nouvelle version s'annonce dans le menu** : NovaCompte vous demande une fois si vous voulez être prévenu. Si vous acceptez, il demande à GitHub le numéro de la dernière version, une fois par jour au plus, et « Version X.Y.Z disponible » apparaît en bas du menu. Rien de vos comptes n'est envoyé. Sans votre accord, rien ne change ; une case d'Options > À propos permet de changer d'avis.

## [3.3.0] - 2026-12-27

Le patrimoine se suit jour par jour, avec les filtres du tableau croisé, et NovaCompte arrive sur Mac en bêta. La base ne change pas.

### Nouveautés

- **NovaCompte pour Mac, en bêta** : une vraie application Mac, avec sa fenêtre, son icône dans le Dock et ses menus, pour les Mac à puce Apple sous macOS 14 ou plus récent. Les comptes d'un PC s'ouvrent sur un Mac et inversement. Elle n'est pas signée : la première ouverture demande un passage par les Réglages Système. Elle est essayée automatiquement sur des Mac de GitHub, pas encore par une personne sur son propre Mac. Voir « Sur un Mac (bêta) » dans le guide (I-287).
- **Patrimoine jour par jour** (États > Patrimoine) : une courbe en escalier montre l'effet de chaque opération et de chaque cours enregistré. Choisissez les comptes avec les listes du tableau croisé : comptes, personnes, types de compte, disponibilités. Les comptes suivis à part se montrent avec les vôtres, ou seuls. "Regrouper par" propose aussi le type de compte. La liste sous la courbe donne chaque opération avec le solde après elle. Glissez la souris sur la courbe pour agrandir une zone : la liste suit. "Exporter CSV" enregistre ce qui est affiché. Le "Pas" Mois garde l'ancienne vue.

### Changements

- **Banques** : dans le détail d'une banque, « Masquer les comptes non rattachés » ne laisse que les comptes que vous importez. Le choix est retenu banque par banque.
- **Python 3.13.17** dans la version Windows et l'image du serveur (3.13.2 avant), avec ses correctifs de sécurité.

### Corrections

- **Mode discret** : deux clics rapides sur l'oeil pouvaient garder le mauvais choix. Les montants se masquaient ou se réaffichaient seuls au chargement suivant. Le dernier clic l'emporte maintenant, pour ce réglage comme pour le thème et les autres préférences (C-292).
- **Banques** : faute corrigée dans les fenêtres « Déconnecter » et « Tout effacer » (« NovaCompte oublie », et non « oublié ») (C-294).

## [3.2.1] - 2026-12-23

Petite version : elle dit clairement ce qui part quand un assistant IA est connecté, et simplifie le ménage des copies non chiffrées. La base ne change pas.

### Changements

- **Copies non chiffrées** (Options > Sécurité) : le bouton « Tout supprimer » supprime toutes les copies en clair d'un coup, après confirmation, sans les cocher une par une.
- **Assistants IA** (Options) : un avertissement, sous l'interrupteur général, dit que les données lues par un assistant en ligne, Claude compris, partent chez son éditeur. Il n'était visible que dans la carte « Autre assistant » (C-285).

## [3.2.0] - 2026-12-23

Version de fiabilité : une relecture complète du logiciel. Des montants, des imports et des sauvegardes deviennent justes dans des cas qui ne l'étaient pas. Quelques totaux peuvent donc changer : voir Devises, Épargne et Patrimoine ci-dessous.

### Changements

- **Bibliothèques à jour** : FastAPI, Starlette et leurs dépendances passent à des versions sans faille connue. Le fichier `constraints.txt` fixe la version de chaque bibliothèque : une installation neuve et l'image Docker reçoivent exactement celles qui ont été testées.
- **Ventilation** : le montant d'une opération ventilée ne change plus sans ses parts. Une ventilation peut maintenant être retirée (enlever toutes ses lignes et enregistrer).
- **Comptes** : un compte sur lequel un crédit est prélevé ne se supprime plus tant que le crédit le désigne.
- **Recherche dans un compte** : elle ignore les accents et les majuscules, comme la recherche dans tous les comptes.
- **Base d'une version plus récente** : la base porte maintenant un numéro. NovaCompte refuse d'ouvrir ou de restaurer une base écrite par une version plus récente que lui, sans rien y modifier, et demande de le mettre à jour. Vos bases et sauvegardes actuelles s'ouvrent comme avant. Les versions 3.1.0 et antérieures ne font pas ce contrôle (C-269).
- **Claude** : un paramètre inconnu est refusé et nommé au lieu d'être ignoré ; `update_loan` sait vider un champ facultatif (I-212).
- **Mise à jour de la base** : avant de mettre à jour une base plus ancienne, NovaCompte en garde une copie nommée « avant mise à jour de la base ». Elle permet de revenir à la version précédente (I-283).
- **Fichiers importés** : la copie gardée dans le dossier `imports` est chiffrée. « Ouvrir une copie chiffrée », dans l'historique des imports, redonne le fichier d'origine. Options liste les anciennes copies en clair pour les supprimer (C-270).
- **Devises** : des montants de devises différentes ne sont plus additionnés dans Comptes, le tableau de bord et la courbe du patrimoine ; chaque devise a son sous-total (C-278). Les états, le Sankey et le bilan du mois donné à Claude portent aussi sur une seule devise et nomment celles qu'ils laissent de côté (C-284).
- **États sur téléphone** : le champ « Nom du favori » n'est plus écrasé et ses boutons tiennent dans l'écran.
- **Épargne** : un virement entre deux de vos livrets, ou vers un compte suivi à part, n'est plus compté comme de l'épargne (I-274).
- **Patrimoine** : une opération datée dans le futur ne compte qu'à partir de sa date. Le tableau de bord et la courbe donnent le même total (I-274).
- **Placements** : le cours d'un achat ou d'une vente d'une obligation cotée en pourcentage peut être tapé en pourcentage. Les opérations déjà enregistrées ne changent pas (C-276).
- **Claude** : `list_pending_suggestions` donne le total et 100 propositions au plus ; `check_data` signale les références vers des éléments disparus (C-280, C-273).

### Corrections

- **Import de relevés** : des opérations ne sont plus perdues ni ignorées à tort (identifiant vide dans l'OFX, deux opérations identiques le même jour, dernière ligne d'un QIF). Les OFX en UTF-8, avec BOM, au format XML ou à virgule décimale sont lus. Un fichier de plusieurs comptes ou illisible est refusé avec un message.
- **Import** : un même fichier validé deux fois en même temps n'écrit plus les opérations en double. « Annuler » est grisé pendant l'écriture ; un nouvel aperçu ouvert entre-temps reste affiché. La relecture d'un long historique est bien plus rapide.
- **États et tableau de bord** : le graphique « Dépenses et revenus » respecte les périodes où les remboursements dépassent les dépenses. « Top catégories du mois » et le bilan du mois ne laissent plus une rentrée d'argent masquer des dépenses non catégorisées. La comparaison avec l'année précédente inclut le 29 février. L'export CSV n'écrit plus « -0,00 ».
- **États enregistrés et blocs** : un état ne reprend plus une autre catégorie après une suppression ou une fusion ; un bloc reste juste quand son état change de sens. Un favori chargé suit les changements faits ailleurs : un bloc ajouté entre-temps demande confirmation, un état supprimé est recréé à l'enregistrement.
- **Transactions** : deux modifications rapides ou un double clic ne perdent ni ne dupliquent plus rien. Une catégorie ne change plus toute seule (liste vidée puis Tab, propositions à valider, parent archivé). La dernière page ne s'affiche plus vide après une suppression. Un montant collé avec le signe « − » est accepté.
- **Virements** : une opération ventilée n'est plus proposée comme virement ; une paire qui ne forme pas un virement est refusée.
- **Règles** : elles ne classent plus les mensualités de crédit sans opération bancaire. Elles s'appliquent bien plus vite sur un gros historique (C-279). Une expression régulière complexe ne peut plus bloquer NovaCompte ; une règle jamais appliquée est signalée (C-008). L'aperçu d'une règle de virement ne compte plus les opérations du compte visé (I-037).
- **Connexion bancaire** : une reconnexion, ou un second accès à la même banque, ne supprime plus vos rattachements, compte joint compris (C-271, I-223). Une référence réutilisée par la banque ne fait plus perdre une opération. Les messages d'erreur sont en français (C-227, C-228).
- **Import** : une année à deux chiffres ne tombe plus loin dans le futur ; un fichier de plus de 10 Mo est refusé (C-272). L'aperçu d'une annulation compte les ventilations que vous avez modifiées (C-005).
- **Dates** : une année hors de 1900 à 2200 est refusée avec un message clair (C-280).
- **Suppressions** : supprimer un compte, une catégorie ou une personne ne laisse plus de référence qu'un nouvel élément pourrait reprendre (rattachement bancaire, propriétaire, catégorie d'un crédit).
- **Crédits** : après un recalage, la fiche affiche aussitôt le capital donné par la banque, sans fausse alerte « Solde ». Une échéance au 29, 30 ou 31 reste en fin de mois quand le tableau est recalculé. Deux affichages simultanés n'écrivent plus deux fois les intérêts du jour (C-216). Un recalage plus ancien remplace le plus récent au lieu de corriger deux fois ; l'écart accepté sur un tableau de la banque ne déclenche plus l'alerte « Solde » (C-275). Le rattachement de plusieurs prélèvements se fait en entier ou pas du tout.
- **Placements** : une date très ancienne saisie par erreur ne bloque plus l'écran ; les dividendes d'un titre vendu dont le coût était inconnu ne comptent plus comme une perte.
- **Comptes** : un compte en devise étrangère garde sa devise quand on le modifie ; un double clic ne crée plus de doublon.
- **Sauvegardes** : une sauvegarde prise pendant une écriture est cohérente, porte la date de sa prise et n'est jamais tronquée si le disque est plein. Le nettoyage garde bien les plus récentes. Une restauration attend la fin des opérations en cours et ne fige plus le serveur.
- **Export complet** : si le fichier de clés ne peut pas être remplacé, l'ancienne base est conservée. Les messages sont plus clairs pour un export abîmé ou un disque plein.
- **Ancien dossier de données** : la suppression n'est plus annoncée quand le dossier n'a pas pu être lu (C-245).
- **Montants et noms** : un montant infini ou démesuré et un nom vide sont refusés partout.
- **Messages** : les erreurs (import illisible, saisie refusée, serveur arrêté) s'affichent en français, avec leur raison. Les derniers messages sans accents sont corrigés.
- **Catégories** : « Voir les transactions » vide la recherche et la période restées dans Transactions ; modifier une catégorie ne supprime plus son icône.
- **Restauration et déplacement des données** : la page ne se recharge plus pendant la saisie du mot de passe, ce qui l'effaçait.
- **Tableau de bord** : un bloc retiré pendant un rechargement de la page ne revient plus, et peut être remis aussitôt.
- **Accessibilité** : une liste avec recherche annonce son vrai libellé aux lecteurs d'écran.
- **Extension Claude Desktop** : la connexion reprend après un redémarrage ou un verrouillage de NovaCompte.
- **Affichage** : un clic sur le thème, la densité ou l'œil n'est plus annulé par un réglage chargé en retard.

### Sécurité

- Le verrouillage ferme les fenêtres ouvertes : rien ne reste lisible par-dessus l'écran de mot de passe, et le mot de passe se saisit normalement.
- Changer le mot de passe déconnecte les autres appareils. Les essais de mot de passe sont mieux freinés. Le délai d'inactivité est contrôlé à chaque requête.
- Mode serveur : un envoi sans session est borné et refusé avant lecture ; verrouiller demande une session ; les pages portent des en-têtes de protection.
- Il n'est plus possible de déverrouiller pendant un déplacement, une restauration ou une reprise Money.
- Chaque navigateur est déconnecté après son propre délai d'inactivité, même si Claude ou un autre appareil garde NovaCompte ouvert. Les essais de mot de passe ont un plafond commun à tous les appareils inconnus (I-277).
- Les pages n'exécutent que les scripts de NovaCompte. En mode serveur, HTTPS est imposé au navigateur et la page technique `/docs` n'existe plus (I-277).
- Un disque plein n'empêche plus d'ouvrir NovaCompte : un message dit que la sauvegarde n'a pas été faite (C-273). Au premier lancement, un fichier de plus de 2 Go est refusé clairement (C-073).
- Le jeton de Claude d'une base venue d'ailleurs n'est jamais repris par l'ordinateur (C-247).

## [3.1.0] - 2026-12-21

### Ajouts

- **Nouveau nom : NovaCompte** (ex New Money). Seul le nom affiché change. Une mise à jour garde vos comptes, vos réglages, votre dossier de données et vos assistants connectés ; l'installateur remplace les anciens raccourcis. Un export complet ou une sauvegarde d'avant se restaure normalement.
- **Licence libre** : NovaCompte est désormais sous licence GNU AGPL version 3 (fichier `LICENSE`, livré avec le logiciel). Il n'est pas encore publié.
- **Plusieurs dossiers de comptes** : NovaCompte garde une liste nommée de dossiers de comptes (base, mot de passe, sauvegardes et imports séparés, par exemple "Comptes perso" et "Association"), dont un seul est ouvert à la fois. On crée un dossier, on ouvre un dossier existant, on le renomme, on le retire de la liste, on retrouve un dossier déplacé, et on peut supprimer définitivement n'importe quel dossier de la liste (nom à retaper et mot de passe de ce dossier, rien dans la corbeille, refusé si le dossier contient autre chose que des fichiers NovaCompte ; un autre dossier que l'ouvert se supprime sans verrouillage ni redémarrage, un dossier qui ne contient encore aucune donnée sur son seul nom). On change de dossier depuis l'écran du mot de passe ("Changer de dossier") ou depuis Options > Sécurité, carte "Dossiers de comptes" : NovaCompte redémarre, annonce le redémarrage et recharge la page tout seul. Le nom du dossier ouvert s'affiche sur l'écran du mot de passe, dans le menu et le titre de l'onglet (à partir de deux dossiers) et dans l'infobulle de l'icône près de l'horloge (I-243).
- **Crédits : rechercher les prélèvements, passés compris** : le bouton "Rechercher les prélèvements" (ex "Rattacher des prélèvements") examine toutes les échéances échues, y compris celles d'avant la date de départ d'un crédit créé en cours de route, sur tous les comptes. Chaque échéance est trouvée, douteuse ou manquante ; on peut désigner une opération à la main, marquer un mois "Relevé manquant" (il reste à retrouver, et le vrai prélèvement le remplacera) ou "Payée ailleurs", accepter d'un coup des prélèvements décalés de quelques jours, et la date de départ recule d'elle-même. Les mensualités reprises comptent dans les états (intérêts, assurance, et le capital avec l'option "Capital remboursé"). "Délier" rend désormais au prélèvement sa catégorie d'avant (I-254).
- **Un seul Claude pour tous les dossiers** : les jetons de Claude Desktop et de Claude Code suivent l'ordinateur et plus le dossier. Le Claude déjà relié continue de marcher et passe sur tous les dossiers au premier déverrouillage de chacun ; un jeton créé, remplacé ou supprimé depuis Options l'est pour tous les dossiers. L'activation reste dossier par dossier, et Claude est informé du dossier ouvert (instructions du serveur, dernière ligne de chaque réponse d'outil, messages de refus).
- Options > A propos : un bouton « Vérifier les mises à jour » demande à GitHub la dernière version publiée, au clic seulement, et Options > A propos donne le lien « Code source ».
- **Un autre assistant que Claude** : Options > Assistants IA (ex « Connexion Claude ») donne la configuration à copier dans LM Studio, Cursor, VS Code ou un autre assistant qui accepte MCP, avec un jeton à part, partagé par ces assistants et supprimable. Les connexions de Claude ne changent pas.

### Changements

- **Libellés en bon français** : l'interface et les messages du logiciel retrouvent leurs accents (« États », « Règles », « Catégories », « Générer », « À faire »...), et l'onglet Summary s'appelle désormais **Tableau de bord**. Rien ne change dans vos données ; les noms de vos comptes, catégories et états restent tels que vous les avez saisis (I-017).
- **Reprise Microsoft Money dans l'application** : on choisit son fichier `.mny`, on saisit son mot de passe et l'historique est repris (comptes, catégories, opérations, virements, ventilations, titres), sans fenêtre noire ni outil à part. Deux entrées : la case "Je viens de Microsoft Money" de l'assistant du premier lancement, ou la carte "Importer depuis Microsoft Money" de l'onglet Import, sur un dossier encore vide. Le mot de passe du `.mny` n'est jamais écrit sur le disque ; la copie du fichier envoyé est effacée dans tous les cas et aucune donnée extraite n'est écrite en clair. Les soldes de chaque compte s'affichent à la fin pour les comparer à Money (I-240).
- L'outil à part "Reprise Money" (zip avec sa fenêtre noire) et l'import d'un fichier `.nmx` sont retirés : qui a encore un `.nmx` refait la reprise depuis son `.mny`. Un ancien `.nmx` resté sur le bureau ou dans Téléchargements contient toutes vos données en clair : supprimez-le (et videz la corbeille). L'installateur embarque désormais le Java réduit qui lit le `.mny` (environ 40 Mo de plus), et l'image Docker aussi (sa construction télécharge le JDK Temurin et trois bibliothèques de Maven Central, vérifiées par leur empreinte).
- Le bouton d'Options qui ouvrait un autre dossier, et sa liste de six dossiers récents sans nom, sont remplacés par la carte "Dossiers de comptes". Le fichier de réglages de l'ordinateur passe en version 2 au premier lancement : le dossier en cours et ses récents deviennent des dossiers nommés d'après leur dossier sur le disque, rien à faire.
- Mode serveur : sans changement, un conteneur n'a toujours qu'un dossier, et les jetons de Claude restent dans la base.

### Corrections

- **Même patrimoine dans le Summary et dans les états** : la vue Patrimoine des états laisse de côté les comptes suivis à part, comme le Summary. Une case "Inclure les comptes suivis a part" les ajoute.
- Summary : la variation du patrimoine garde le passé des comptes clôturés et respecte la date d'ouverture des comptes ; sortir l'argent d'un compte clôturé depuis n'apparaît plus comme un gain.
- Claude : le bilan du mois ne compte plus un virement vers un compte suivi à part comme de votre épargne, et le contrôle des données ne réclame plus la disponibilité de ces comptes.
- Réglages d'affichage (tri des comptes, ordre et taille des pages) : une lecture lente de la base à l'ouverture ne défait plus un choix que vous venez de faire.

## [3.0.0] - 2026-12-11

Première version publiée depuis la 2.1.0 : elle contient aussi la 2.2.0, jamais publiée seule, dont la section suit. La base d'une version précédente est mise à niveau toute seule au premier lancement.

### En bref

- **Placements** : un onglet pour les titres de vos PEA, PEE, PER, assurances vie et comptes titres (relevés, achats, ventes, cours lus en ligne, plus-values et rendements comme dans Money), repris depuis Money avec l'historique.
- **Crédits (beta)** : vos emprunts avec leur tableau d'amortissement, intérêts et assurance passés tout seuls à chaque échéance.
- **Connexion bancaire (beta)** : un onglet Banques pour lire vos comptes directement chez la banque (Enable Banking, lecture seule) et les importer dans l'aperçu habituel.
- **Mode serveur et paquet web** : New Money tourne aussi en service permanent (image Docker), consultable depuis plusieurs appareils.
- **Claude** : trente-cinq nouveaux outils (titres, crédits, catégories, règles, ventilations), toujours avec votre accord avant une modification.
- **Confort** : tableaux plus lisibles, indicateur d'activité, fraîcheur des comptes, types de compte précis, onglet Bourse, mode discret au déverrouillage.

### Action requise

- Si vous avez des comptes de titres (PEA, assurance vie, compte titres...) : leurs titres ne sont pas repris tout seuls. Dans l'onglet Placements, suivez chaque compte puis saisissez un premier relevé. Pour une base neuve reprise depuis Money, refaites l'export avec l'outil Reprise Money de cette version : un fichier `.nmx` fait avec un outil plus ancien reste importable, mais sans les titres.

### Ajouts

- **Claude modifie une ventilation, avec votre accord** : deux outils, `get_transaction_splits` (lire les parties d'une opération ventilée) et `update_transaction_splits` (changer la catégorie d'une partie, répartir autrement le montant, ou ventiler une opération). Claude montre l'avant et l'après et attend votre accord ; le total de l'opération ne change pas ; une sauvegarde est faite juste avant (I-237).
- **Claude corrige les règles, avec votre accord** : trois outils, `update_rule` (modifier une règle : catégorie visée, conditions, montants...), `disable_rule` (la désactiver) et `delete_rule` (la supprimer, après une sauvegarde). La raison donnée s'ajoute, datée, à la note de la règle, visible dans l'onglet Règles. Activer une règle ou l'appliquer aux opérations reste à vous (I-234).
- **Règles prévenues avant de changer une catégorie** : renommer une catégorie, changer son type ou sa catégorie parente affiche d'abord les règles automatiques qui la visent (elle ou ses sous-catégories) et demande confirmation ; la fenêtre de fusion nomme aussi ces règles. Claude, par l'outil `update_category`, montre la liste et attend votre accord ; `category_usage` renvoie les règles nommées (I-236).
- **Connexion bancaire (beta)** : dans le nouvel onglet Banques, déclarez votre propre application Enable Banking, connectez vos banques (accès DSP2 en lecture seule) et rattachez leurs comptes courants et cartes à vos comptes New Money. Chaque banque a sa tuile, avec son logo (téléchargé une fois depuis Enable Banking à la connexion, puis gardé dans votre base) ou son nom ; un clic sur la tuile montre ses comptes, leurs rattachements et « Récupérer ». Le bloc « Depuis la banque » de l'onglet Import récupère les nouvelles opérations d'un compte dans l'aperçu habituel : doublons reconnus, rien n'est enregistré avant « Importer », et rien n'est lu sans un clic. Le libellé est la première ligne donnée par la banque, le motif d'un virement ou l'objet d'un prélèvement va dans le mémo.
- **Connexion bancaire, comptes à lier d'abord** : le panneau de connexion rappelle, pour une banque pas encore connectée, de lier ses comptes sur Enable Banking (« Link accounts », avec un lien vers son panneau) ; une banque sans compte est signalée sur sa tuile (« ⚠ Aucun compte donné ») ; le guide l'encadre.
- **Connexion bancaire, banque sans compte** : quand la banque ne donne aucun compte (application Enable Banking en accès restreint dont les comptes de cette banque ne sont pas liés), l'onglet Banques dit quoi faire, et le journal du serveur note le nombre de comptes reçus et le motif d'un refus.
- **Connexion bancaire, retour automatique** : sur un serveur en `https`, la banque ramène droit dans New Money, qui termine la connexion tout seul (adresse de retour `https://<serveur>/retour-banque`). Le copier-coller de l'adresse reste possible partout.
- **Fraîcheur des comptes** : la colonne « Dernière opération » de l'onglet Comptes donne l'âge des données de chaque compte (pastille verte jusqu'à 7 jours, orange jusqu'à 30, rouge au-delà pour un compte alimenté par des imports), et la carte « Fraîcheur des comptes », en haut de l'onglet Import, liste les comptes importés les plus en retard en premier ; un clic sur un compte le choisit comme destination de l'import.
- **Import OFX** : le mémo d'une ligne (champ `MEMO`) devient le mémo de l'opération.
- **Tableaux plus lisibles** : dans les états et les blocs tableau du Summary, les revenus et les dépenses ont chacun leur couleur (barre dans la marge, une ligne sur deux teintée), la colonne Total est bleutée, les lignes de total sont en gras sur fond gris et le Solde est séparé par un espace. Un montant nul laisse la case vide, et un tableau ne s'étale plus sur tout l'écran. Toutes les listes (transactions, règles, crédits, placements...) ont un en-tête souligné et une ligne sur deux teintée. Les blocs tableau du Summary n'avaient jusqu'ici aucune de ces marques (C-219).
- **Tableau du Summary en entier** : un bloc affiché en tableau plus long que sa hauteur limitée montre dans son en-tête un bouton "Afficher tout le tableau", qui le déroule sans barre de défilement ; "Reduire le tableau" le ramène. Le choix est retenu pour chaque bloc.
- **Indicateur d'activité** : quand New Money attend le serveur ou internet, une fine barre défile en haut de la page et la zone qui se recharge s'estompe ; pour les opérations longues (cours en ligne, sauvegarde, restauration, import Money ou bancaire, fusion, application d'une règle, export), une étiquette en bas à droite dit ce qui se passe et compte les secondes après 8 s. Une attente ne ressemble plus à un plantage.
- **Types de compte précis** : le Type d'un compte nomme le produit (Livret, Epargne bloquee, Assurance vie, PEA, PER, PEE, Compte titres...) et remplit tout seul la disponibilité qui va avec, toujours modifiable pour un cas particulier. Au premier lancement, les comptes existants reçoivent leur type exact d'après leur nom, sans changer leur disponibilité, et les états filtrés sur un ancien type gardent les mêmes comptes. La reprise Money et les outils MCP `create_account` / `update_account` utilisent les mêmes types.
- **Crédits (beta)** : un onglet Crédits pour suivre vos emprunts. Chaque crédit a son compte (type Crédit), un tableau d'amortissement calculé ou collé depuis celui de la banque, et reçoit tout seul, à chaque échéance échue, une opération d'intérêts et une d'assurance ; le prélèvement de la banque se rattache à l'échéance (sauvegarde avant), et un recalage sur les chiffres de la banque corrige les écarts. La quotité d'un crédit détenu à plusieurs ne joue que dans le patrimoine. Neuf outils MCP (`list_loans`, `update_loan`...) pour que Claude lise et pilote les crédits.
- **Mode discret à chaque déverrouillage** : dans Options > Affichage, la liste « Montants au deverrouillage » propose « Toujours masques (mode discret) » ; les montants sont alors floutés dès la saisie du mot de passe, même s'ils étaient affichés avant le verrouillage. Par défaut, rien ne change : les montants restent comme vous les aviez laissés.
- **Paquet web** : `NewMoney-Web-<version>.zip` installe New Money en version web chez soi, sous Docker, sans reverse proxy : une commande construit et démarre le service, les données vont dans un volume qui survit aux mises à jour. La procédure `INSTALLATION.md` est dans le paquet (installation, accès depuis les autres appareils, HTTPS par un reverse proxy, reprise des données de la version Windows, sauvegarde, mise à jour).
- **Mode serveur (image Docker)** : le même New Money tourne en service permanent sur un serveur, derrière un reverse proxy HTTPS, et se consulte depuis plusieurs appareils (portable, poste fixe, tablette) avec le même mot de passe. Seul le proxy déclaré parle au serveur, les noms de site sont déclarés, le cookie de session est `Secure`. Le premier lancement demande un jeton d'installation lu dans le journal du serveur ; la base d'un PC se reprend par un export complet. Claude Desktop et Claude Code se connectent au serveur par son adresse HTTPS ; sur un serveur, les écrans propres au PC (dossier de données, explorateur, connexion automatique de Claude Code) sont masqués. L'installateur Windows ne change pas.
- **Onglet Placements** : les titres de vos comptes (PEA, PEE, PER, assurance vie, compte titres). Relevé à une date (nombre, cours, coût), achat, vente, revenu, tous les cours sur un écran, historique à corriger. La valeur des titres entre dans les soldes, le Summary et le patrimoine, y compris dans le passé. Les nombres sont exacts, sans arrondi.
- **Reprise Money avec les titres** : achats, ventes, dividendes, intérêts, frais, réinvestissements, ajouts et retraits de parts, cours. Le compte de liquidités rejoint son compte de placement. Chaque compte est comparé à un recalcul séparé fait depuis Money, chaque cas douteux est listé, et toutes les lignes lues sont comptées (reprises, fusionnées, écartées avec leur raison).
- **Cours en ligne** : le dernier cours de chaque titre lu sur Yahoo Finance, à cocher avant de l'enregistrer à sa date ; les cours anciens ou qui varient de plus de 20 % sont à vérifier ; la variation est en vert à la hausse, en rouge à la baisse. Place de cotation à choisir dans la fiche du titre, obligations cotées en % du nominal.
- **Recherche d'un nouveau titre** : le nom se complète en tapant (nom, symbole ou ISIN), comme dans l'onglet Bourse ; le titre choisi apporte sa nature, sa place de cotation en euros et son ISIN (tapé, ou lu sur Euronext pour une place Euronext). La saisie libre reste possible. Un titre déjà enregistré (même symbole ou même ISIN) est sélectionné au lieu d'être créé une seconde fois.
- **Type de compte et disponibilité dans les états** : deux listes à cocher du tableau croisé, « Types de compte » et « Disponibilites », gardent les comptes d'un type (Courant, Epargne, Carte, Especes, Titres) ou d'une disponibilité (dont « Non renseigne ») sans les cocher un par un ; « Type de compte » et « Disponibilite » se choisissent aussi en lignes et en colonnes. Aussi dans le Sankey, les états enregistrés, le tableau de bord et l'outil MCP `run_pivot` (`account_types`, `availabilities`).
- **Plus et moins-values des titres dans les états** : une case du tableau croisé ajoute « Plus-values des titres » (Revenus) et « Moins-values des titres » (Dépenses), calculées depuis les cours, sans rien saisir ; le détail d'une case montre les cours en cause et ouvre la fiche du titre ou le journal. Aussi dans le Sankey, le CSV, le tableau de bord et l'outil MCP `run_pivot`.
- **Variations** (onglet Placements) : chaque nouveau cours, achat, vente ou relevé avec l'ancien et le nouveau cours, l'écart en % et l'effet en euros ; un cours qui varie de plus de 20 % est « À vérifier », et sa fiche s'ouvre d'un clic pour le corriger. Rien n'est saisi, tout est recalculé.
- **Évaluation et Rendements** : montant investi, revenu, gain sur cours, plus-value, RT tout et rendement annuel comme dans Money, évolution du cours sur 6 périodes, totaux par compte ; plus-value et rendements aussi sur l'accueil de l'onglet.
- **Liste de tous les titres** (bouton « Titres » de l'onglet Placements) : symbole, ISIN, nature, comptes où ils apparaissent ; ouverture de la fiche, suppression d'un titre inutilisé.
- **Titres cotés en dollars** (ou autre devise) : le cours lu en ligne est converti en euros au dernier taux connu de Yahoo, approximatif, avec le calcul affiché ; dans la fiche du titre, les places de la zone euro sont en tête de liste et la liste est plus lisible.
- **Fiche du titre** : « Garder ce cours » enregistre le cours lu en choisissant la place ; la recherche par ISIN est suivie d'une recherche par le nom, qui trouve les places en euros ; « Ajouter à Bourse » suit le titre dans l'onglet Bourse ; la source de chaque cours est affichée (saisi, en ligne, Money).
- **Grouper par type** : une case des vues Titres, Évaluation et Rendements range les titres par nature (actions, ETF, fonds, obligations, fonds en euros, autre), avec le sous-total de chaque nature.
- « Ne plus suivre » un compte depuis l'onglet Placements (s'il n'a aucun mouvement de titres).
- Onglet Bourse : les boutons « Petites courbes » (1J à Max) choisissent la période des petites courbes de la liste ; la variation de chaque ligne suit la même période.
- Outil MCP `list_watchlist` : Claude lit la liste de l'onglet Bourse et ses cours.
- **Claude et les titres** : treize outils MCP. Claude lit les comptes de titres, leurs lignes, le journal et les cours ; à votre demande, il saisit ou corrige un achat, une vente ou un relevé, crée ou modifie un titre (nom, nature, ISIN, symbole : `update_security`), note des cours, supprime des mouvements (accord et sauvegarde d'abord) et saisit une opération ordinaire (`create_transaction`).
- **Ajouter un titre au relevé** : le cours lu en ligne pour le titre choisi est prérempli dans le relevé du jour, à valider par « Enregistrer le relevé ».
- **Un jeton d'accès par client Claude** : Claude Desktop et Claude Code ont chacun le leur, régénérer l'un ne coupe plus l'autre ; le jeton d'avant devient celui de Claude Desktop, l'extension continue de marcher. Claude Code passe dans un bloc « Mode avancé », fermé par défaut, avec un bouton « Connecter Claude Code » qui inscrit New Money dans Claude Code tout seul (et « Retirer de Claude Code »).
- Outil MCP `list_portfolio_gains` : Claude lit la vue Variations et ses totaux (plus-values, moins-values) sur une période, pour vérifier un mois.
- **Import : catégorie et commentaire modifiables dans l'aperçu**, avant d'importer. La catégorie choisie est retenue par la mémoire des libellés. Aussi pour Claude (paramètre `edits` de l'outil MCP `import_commit`).
- **Saisie d'un virement** : le formulaire « Nouvelle transaction » propose aussi « Virement : <compte> » dans sa liste de catégories, comme la liste d'une ligne ; l'opération créée est reliée à celle d'en face ou mise en attente.
- **Virement : l'opération en face proposée tout de suite** : quand vous choisissez « Virement : <compte> » (sur une ligne ou dans « Nouvelle transaction ») et que l'autre compte n'a pas l'opération opposée, une fenêtre propose de la créer, sans passer par l'icône flèches. Pour un compte qui reçoit des relevés, elle prévient du doublon à venir et le choix par défaut est de laisser le virement en attente.
- **Summary, bloc « Par compte » triable** : un clic sur l'en-tête « Compte », « Type » ou « Solde » trie la liste, un second clic inverse l'ordre ; le type de chaque compte est affiché et le tri choisi est retenu.
- **Variations : « Achat + cours »** : un achat (ou une vente) et un cours enregistré le même jour tiennent en une ligne, désormais nommée « Achat + cours » ; le survol de l'effet le détaille (parts déjà détenues, parts achetées, frais) et un crayon ouvre la fiche du titre pour corriger ce cours. Même libellé dans le détail d'une case des états ; pour Claude, `list_portfolio_gains` donne `entered_price` et les trois parts de l'effet.
- **Placements : plus-value et rendements de tous les comptes** : l'accueil ajoute une tuile « Plus-value » (« partielle » quand un compte a un coût inconnu, nommé au survol) et une vue « Rendements » : une ligne par compte ouvert (semaine, 4 semaines, 3 mois, année en cours, 1 an, 3 ans, RT tout, rendement annuel) et un total calculé sur tous les titres de tous les comptes, pas une moyenne.
- **Etats : revenus, dépenses et solde en courbe** : l'affichage « Courbe » propose, comme les barres, le choix « Depenses et revenus » : courbes des revenus et des dépenses, et solde rempli en vert au-dessus de zéro, en rouge en dessous. Aussi dans les blocs du Summary et par l'outil MCP `update_dashboard_block` (`section` = `both` avec `display` = `line`).
- **Claude range les catégories** : nouveaux outils MCP `category_usage` (ce qui utilise une catégorie), `merge_category` (la fusion de l'onglet Catégories, sauvegarde comprise, après votre accord) et `delete_category` (seulement une catégorie que plus rien n'utilise).
- **Catégories de l'onglet Crédits protégées** : "Intérêts d'emprunt" et "Assurance emprunteur" ne peuvent plus être fusionnées ni supprimées, dans l'application comme par Claude ; la synchronisation quotidienne des prêts aurait défait l'opération.

### Changements

- **Petite somme plafonnée** : dans les états et le Sankey, la ligne "Petite somme" reste elle-même sous le pourcentage choisi. Les plus petites catégories y entrent d'abord, les autres restent visibles. Avant, chaque catégorie sous 1 % y passait, et le groupe pouvait peser plusieurs fois ce seuil.

### Corrections

- **Catégories par défaut sans doublons** : "Importer les categories par defaut" reconnaît une catégorie déjà présente sous un nom proche (majuscules, accents, singulier ou pluriel, quelques synonymes) et range les sous-catégories fournies sous la vôtre : une base reprise de Money avec "Assurance" ne reçoit plus un second "Assurances". Le message liste les rapprochements faits (C-230).
- **Catégories de type Transfert hors des revenus et des dépenses** : une opération rangée dans une catégorie de type Transfert (prêt reçu, capital remboursé, avance rendue) n'est plus comptée en revenu ou en dépense selon son signe. Les états, le tableau de bord, le bilan du mois et le Sankey l'écartent, comme les virements entre comptes ; une partie ventilée de ce type part seule, le reste de l'opération reste compté. Décocher "Exclure les transferts" dans un état la fait revenir (C-235).
- **Catégories de l'onglet Crédits renommables** : « Intérêts d'emprunt » et « Assurance emprunteur » sont reconnues par leur identifiant ; renommées ou déplacées, elles ne sont plus recréées et les opérations des prêts y restent (C-233).
- **Rendements : dernier cours connu** : la semaine, les 4 semaines, les 3 mois, l'année en cours, l'an et les 3 ans partent du dernier cours connu avant le début de la période, aussi vieux soit-il, comme Money (avant, la case restait vide sans cours dans les 7 jours à 3 mois précédents). Une case reste vide seulement quand le titre n'a aucun cours avant le début de la période. Vérifié sur l'obligation LCL de la capture Money du 26/11/2026 (semaine 2,8 %, 4 semaines 0,9 %, RT tout 10,7 %).
- **Virement saisi avant le relevé** : une opération créée avec « Creer l'operation en face » dans un compte qui reçoit ensuite son relevé n'arrive plus en double. À l'import, la ligne de la banque de même montant (date à 3 jours près) prend sa place, statut « Virement deja saisi » dans l'aperçu ; « Importer a part » garde l'ancien comportement.
- **Import : virement choisi dans l'aperçu** : la liste de catégorie de l'aperçu propose « Virement : <compte> », comme l'onglet Opérations ; la ligne est importée en virement, reliée à l'opération d'en face ou en attente. Aussi pour Claude (`transfer_account_id` dans `edits` de l'outil MCP `import_commit`).
- **Extension Claude Desktop** : la carte « Claude Desktop » et le guide donnent la commande qui installe `newmoney.mcpb` (bouton « Copier la commande d'installation »). L'ancien chemin, Paramètres puis Extensions, n'existe plus dans Claude Desktop 6, et le double-clic sur le fichier n'ouvre pas Claude quand il vient du Microsoft Store.
- **Import depuis Money** : quand un antivirus ou un logiciel de synchronisation garde la base ouverte un instant, le remplacement de la base est retenté pendant une dizaine de secondes au lieu d'échouer, et s'il échoue encore, le message nomme la cause et la solution (C-192).
- Comptes : le tri choisi est retenu d'une ouverture de New Money à l'autre.
- Transactions : le nombre d'opérations par page est bien repris à l'ouverture, même quand la fenêtre a changé de port (la liste n'était pas redessinée avec la taille enregistrée). Après un changement de compte ou de filtre, la liste se place toujours sur l'opération la plus récente, en haut ou en bas selon l'option d'affichage.
- Transactions : un compte créé, renommé ou clôturé dans l'onglet Comptes, ou une catégorie créée dans l'onglet Catégories, arrive tout de suite dans le menu des comptes, les listes de catégorie et les cibles « Virement : » ; il fallait recharger la page (C-199).
- Import : le classifieur ne classe plus en dépense un libellé qui est d'habitude un virement sur ce compte (un virement mensuel vers un autre de vos comptes, par exemple). La ligne reste sans catégorie jusqu'à l'import de l'autre compte, où la paire est proposée en virement.
- Un titre supprimé depuis sa fiche disparaît aussi du relevé en cours (il y restait, avec le message "Titre introuvable").
- Reprise Money : les comptes PER, AV, CT, CTO et "compte titres" sont reconnus comme des placements, et les revenus des titres ne disparaissent plus dans des virements.
- Reprise Money : une date ou un montant illisible n'arrête plus tout l'import, la ligne est écartée et comptée.
- Reprise Money : un prêt ou un crédit nommé avec CT ou AV (« Prêt CT ») n'est plus pris pour un placement.
- Reprise Money : un réinvestissement des intérêts est repris (des parts ajoutées à leur coût, sans mouvement d'espèces) ; une division de titre est listée dans « À vérifier », sans changer le nombre de parts, comme dans Money.
- Import : plus d'erreur « Session expirée » dans la console quand l'application démarre verrouillée.
- Plus-values des titres : le premier cours d'un titre ajouté avec un coût mais sans cours ne compte plus comme un gain (sauf s'il est le prix d'une vente) ; sans cours précédent, un cours très loin du coût est « À vérifier ».
- États : le tableau est regénéré après la correction d'un cours dans la fiche ; « Voir le journal » n'apparaît que sur une case qui a des variations de titres et suit aussi la ligne compte ou personne ; la période « Tout » couvre les titres plus anciens que la première opération.
- Évaluation : les frais payés en espèces liés à un titre ne comptent plus comme argent investi (-5 % et non -4,76 % sur 1 000 achetés et 50 de frais) ; dans le total partiel, revenu + gain sur cours = plus-value.
- Cours en ligne : date de la dernière cotation et non du dernier point de la courbe ; un cours plus ancien que le dernier enregistré est à vérifier ; lecture en parallèle, réponse rapide sans connexion.
- Obligation cotée en % : un cours de 103,85 saisi à la main ou dans un relevé est enregistré 1,0385.
- Onglet Bourse : double ajout simultané, bandeau « pas de connexion » pour des symboles radiés, double chargement, suggestions qui se rouvraient, attente sans indicateur, heure de mise à jour, ouverture d'un jour précédent, lecteur d'écran.

## [2.2.0] - non publiée seule, incluse dans la 3.0.0

### Ajouts

- **Onglet Bourse** : suivez des valeurs (actions, ETF, indices, cryptomonnaies) et leurs courbes sur 1 jour, 1 semaine, 1 mois, 6 mois, 1 an, 5 ans ou tout l'historique. Recherche par nom ou symbole, variation du jour, cours différés lus sur Yahoo Finance. Sans lien avec vos comptes : seuls les symboles suivis partent sur internet.
- **Compte suivi à part** (case de l'onglet Comptes) : pour un compte que vous suivez sans qu'il soit votre argent, comme le compte commun du foyer ou celui d'un enfant. Il ne compte plus dans le Summary (patrimoine, répartitions, évolution du solde, top catégories), ni dans les virements probables, ni dans l'épargne disponible et le bilan du mois que Claude consulte ; vos versements vers lui restent des dépenses. Les états gardent leur propre filtre de comptes.
- **Doublons probables à l'import** : une ligne de même montant, à 3 jours près, au libellé voisin ou tronqué d'une opération déjà présente est signalée « Doublon probable », avec l'opération en face, et ignorée sauf si vous cochez « Importer quand meme ». La case « Masquer les doublons » retire les doublons exacts de l'aperçu.
- **Virements probables** (onglet Transactions) : une vue liste les paires d'opérations qui ressemblent à un virement entre deux de vos comptes, à « Relier » ou à écarter (« Pas un virement ») ; l'alerte du Summary l'ouvre. Le panneau « A valider » propose aussi « Virement : <compte> ».
- **Fusionner deux catégories** : les opérations, ventilations, règles et tiers mémorisés de l'une passent sur l'autre, puis elle est supprimée, après une sauvegarde.
- Options > Affichage, **Ordre des transactions** : les plus récentes en haut de la page 1, ou en bas de la dernière page comme dans Money.
- **Extension Claude Desktop** : le fichier `newmoney.mcpb` est livré avec l'application, le bouton « Ouvrir le dossier de l'extension » le montre dans l'explorateur, et il s'installe depuis les paramètres de Claude Desktop, sans Node.js à installer. Le bouton « Tester » accepte un jeton collé, et une ligne indique le dernier accès accepté et le dernier refus.
- Claude peut **corriger des montants** quand vous le lui demandez (outil `update_transaction_amounts`, 100 opérations au plus par appel, une sauvegarde avant).
- États et Patrimoine : sur un tableau plus large que l'écran, la barre de défilement horizontale reste collée au bas de l'écran.
- Import : bouton « Annuler » sur l'aperçu.
- Export complet : un seul fichier .zip avec toute la base, le fichier de clés et les fichiers d'import choisis (Options > Sauvegardes). Il se restaure d'un geste avec le mot de passe de l'export, depuis Options ou depuis le premier lancement, sans clé de secours.
- Options > Sécurité, "Ouvrir un autre dossier" : passer à un autre dossier de données sans rien déplacer (une base existante, ou un dossier vide pour un nouveau projet), avec la liste des dossiers ouverts récemment. "Changer de dossier" devient "Déplacer mes données".
- Le menu réduit, le nombre d'opérations par page et la case des rapports du tableau de bord sont aussi enregistrés dans la base : ils suivent les sauvegardes et l'export complet.

- Options > Sauvegardes : bouton **Nettoyer** qui ne garde que les N sauvegardes automatiques les plus récentes (10 par défaut), après une confirmation qui annonce le nombre et la place libérée. Les sauvegardes nommées ne sont jamais supprimées.
- Comptes : titres de colonnes **Compte**, **Type** et **Solde** cliquables pour trier (un second clic inverse l'ordre) ; la liste Tri gagne nom (Z-A) et type (Z-A).
- Tableau de bord : case **Solde de la periode** dans les réglages d'un bloc graphique (barres, courbe, aire, anneau) : le solde de toute la période s'affiche sous les dates. Une petite flèche à côté du titre d'un bloc signale qu'il ouvre l'état.
- Claude peut créer une **sauvegarde nommée** avant une action importante (outil `create_backup`, par exemple "avant suppression doublons") : un point de retour unique, jamais supprimé par "Nettoyer". La restauration reste dans Options > Sauvegardes.
- **Mode discret** : un bouton en forme d'oeil, en haut du Summary et en bas du menu, floute tous les montants (soldes, totaux, tableaux, graphiques) sur tous les onglets. Le choix est retenu, et l'application rouvre sans montrer les chiffres.
- Transactions : point d'exclamation au bout de chaque ligne pour **marquer une opération** dont on doute, avec une note courte ; case "Marquees" dans les filtres ; Claude peut aussi marquer une opération (outil `flag_transaction`) et retrouver les opérations marquées.
- Comptes : **étoile de favori** ; les favoris passent en tête de leur titulaire et de toutes les listes de comptes (Transactions, Import, Règles, États), les autres suivent par ordre alphabétique.
- Comptes : **modifier une personne** (crayon à côté de son nom) et lui rattacher ou détacher des comptes en les cochant.
- États, graphique Barres : choix **"Depenses et revenus"** (revenus au-dessus de zéro, dépenses en dessous, courbe du solde), aussi dans les blocs du tableau de bord.
- États : champ de recherche dans les listes "Categories" et "Exclure categories" ; la liste "Comptes" ne montre que les comptes des personnes cochées, et plus les comptes clos quand "Inclure les comptes clos" est décochée.
- Patrimoine : liste "Periode" (2 ou 5 dernières années, 12 derniers mois, année, trimestre) ; au-delà de 8 courbes, les plus petites sont regroupées dans "Autres".
- Import : bouton "Voir les N operations importees" après un import.
- Règles : bouton "Tout activer" pour les règles proposées.
- Catégories : case "Aucune couleur".
- Transactions : entrée "(virements en attente)" dans le filtre de catégorie.

### Changements

- Summary : "Top categories du mois" ne classe plus que les dépenses ; les alertes "non categorisees" et "virements en attente" ouvrent Transactions sur exactement les lignes comptées.
- États : dans un tableau en arbre, les libellés sans flèche s'alignent sur les autres ; les colonnes Total et Moy. mensuelle sont séparées des périodes.
- Transactions : la barre de filtres tient sur une ligne sur un grand écran ; sur téléphone, la date d'une ligne n'est plus coupée.
- Une opération saisie à la main est refusée sur un compte clos ; l'import et la modification restent possibles.
- Un compte encore utilisé (opérations, règles, imports, virements en attente) ne peut plus être supprimé : le message propose de le clôturer.
- Un virement ne se ventile plus ; une règle de virement limitée au compte qu'elle vise est refusée.
- Un paiement par carte (libellé contenant CARTE) n'est plus jamais proposé comme virement probable.
- Les comptes clos ne comptent plus dans le total des opérations sans catégorie.

### Corrections

- Import QIF : un montant écrit avec une virgule décimale, à la française (`-139,20`), était lu cent fois trop grand (`-13 920,00`). Les deux écritures sont maintenant reconnues, comme `1 234,56` ou `1.234,56` ; celle de Money (`-1,234.56`) ne change pas.
- Transactions, ordre "comme Money" : après un changement d'ordre dans Options, le retour sur Transactions descend bien jusqu'à la dernière ligne (la liste restait en haut de la dernière page) ; ouverte depuis Catégories, la liste filtrée arrive sur sa dernière page au lieu d'une page vide.
- Import : la colonne "Categorie" de l'aperçu montre la catégorie que la ligne recevra (elle restait vide).
- Import : un fichier aux dates illisibles (par exemple écrites mois en premier) donne un message "Fichier illisible" au lieu d'une erreur serveur.
- Import QIF : l'ordre jour / mois des dates est décidé sur tout le fichier. Un fichier écrit mois en premier est lu comme tel, un fichier qui mélange les deux est refusé, et un fichier que rien ne tranche est lu jour en premier avec un avertissement dans l'aperçu.
- Supprimer un côté d'un virement (à la main, en annulant un import ou par Claude) laisse l'autre « en attente » vers son compte, au lieu d'en faire une opération ordinaire.
- Sankey : les libellés des bandes trop fines ne se chevauchent plus.
- Une valeur non numérique imbriquée dans une requête refusée ne provoque plus d'erreur serveur.

## [2.1.0] - 2026-11-18

Première version publiée depuis la 1.2.0 : elle contient aussi la 2.0.0 (base chiffrée), jamais publiée seule. Lisez les deux sections "Action requise".

### Action requise

- Si vous lanciez New Money depuis le dépôt avec `start.bat` : au premier lancement de cette version, un écran demande où ranger vos données. Laissez cochée la case "Déplacer ma base actuelle" : la base, ses sauvegardes et vos imports sont copiés dans le dossier choisi, vérifiés fichier par fichier, puis supprimés du dépôt. New Money s'arrête ensuite : relancez `start.bat`. Arrêtez d'abord l'ancien serveur (`stop.bat`) : tant qu'il tourne, `start.bat` refuse de démarrer sur le port 8000 et le déplacement refuse une base ouverte. Après le déplacement, New Money signale les fichiers non chiffrés arrivés dans le nouveau dossier (extraction Money, relevés importés, sauvegardes en clair) : supprimez-les une fois la base vérifiée.
- Le dossier `Exemple file/` n'est plus dans le dépôt (les fichiers réels sont remplacés par des fichiers fictifs dans `tests/fixtures`). Fusionner cette version supprime donc le dossier de votre copie de travail : gardez-en une copie ailleurs avant si vous y tenez.

### Ajouts

- Installateur Windows (`NewMoney-Setup-<version>.exe`) et zip à décompresser (`NewMoney-<version>.zip`), construits par `packaging\build.ps1`. Python et les bibliothèques sont embarqués : l'ami qui reçoit New Money n'installe rien d'autre. L'installateur travaille sans droits administrateur, dans `%LOCALAPPDATA%\Programs\New Money`, avec des raccourcis dans le menu Démarrer et (au choix) sur le bureau. Il n'est pas signé : Windows affiche un avertissement SmartScreen ("Informations complémentaires", puis "Exécuter quand même").
- Lanceur sans console : New Money s'ouvre dans sa propre fenêtre (Edge en mode application, sans barre d'adresse ni onglets) avec une icône près de l'horloge (Ouvrir New Money, Verrouiller, Quitter). Fermer la fenêtre arrête New Money (voir plus bas la question posée à la fermeture), jamais pendant un import ou une conversion.
- Un seul New Money à la fois : un second lancement ouvre une fenêtre sur celui qui tourne. Le port est le 8000, ou le premier libre jusqu'à 8010.
- Premier lancement : New Money demande le dossier de vos données (`Documents\New Money` proposé). Le choix est gardé dans `%APPDATA%\New Money\settings.json`, hors du dossier de l'application, pour qu'une mise à jour ou une réinstallation n'y touche jamais. Un dossier qui contient déjà une base New Money est repris tel quel ; un dossier sur un partage réseau est signalé ; un dossier introuvable (disque débranché) est signalé sans jamais créer de base vide à sa place, avec le choix d'en désigner un autre.
- Options > Sécurité > Emplacement des données : "Changer de dossier" copie la base, les sauvegardes et les imports dans un nouveau dossier, vérifie chaque fichier, puis redémarre New Money. L'ancien dossier peut ensuite être supprimé d'un clic (seuls les fichiers copiés sont supprimés).
- Onglet Import : "Importer depuis Microsoft Money" lit un fichier `.nmx` et remplace toute la base (sur une base sans compte ni opération seulement, sauvegarde avant). Le fichier `.nmx` est produit par l'outil autonome "Reprise Money" (`NewMoney-RepriseMoney-<version>.zip`) : double-clic, choix du `.mny`, mot de passe Money, fichier sur le bureau. L'outil contient son propre Java réduit.
- Options > Sauvegardes : une sauvegarde peut recevoir un nom (champ "Nom (facultatif)" à la création, crayon sur chaque ligne pour nommer, renommer ou retirer le nom). Le nom fait partie du nom du fichier (`newmoney_<date>__<nom>.db`) : il suit le fichier quand on le télécharge.
- Icône de la zone de notification : "Quitter" arrête New Money en 10 secondes au plus (il attendait jusqu'à 60 secondes quand Claude était connecté, ce qui donnait l'impression que rien ne se passait), et "Verrouiller" fait apparaître l'écran de mot de passe dans la fenêtre ouverte en moins de 5 secondes.
- Démarrage : la fenêtre s'ouvre tout de suite sur une page "Démarrage en cours…" (le démarrage à froid prend une dizaine de secondes), puis passe d'elle-même à l'écran du mot de passe dès que New Money répond.
- Journal du lanceur dans `<dossier de données>\logs\newmoney.log` (tournant, sans mot de passe).
- Onglet Catégories : "Exporter / importer" enregistre les catégories en CSV (Excel) ou en JSON (complet), et remplace les catégories par celles d'un fichier CSV ou JSON. Avant d'importer, une analyse montre les catégories nouvelles, modifiées et perdues ; pour chaque catégorie perdue, on choisit par quoi la remplacer ("Sans categorie" par défaut), une à une ou pour plusieurs lignes cochées d'un coup. Sauvegarde de la base avant l'import.

- Claude peut corriger des opérations quand vous le lui demandez : changer la catégorie ou le mémo d'une opération, et supprimer des opérations (100 au plus à la fois, par exemple les doublons d'un import) après vous avoir montré la liste, avec une sauvegarde de la base juste avant.

### Corrections

- Import QIF Money : une catégorie dont le nom commence par une majuscule accentuée (`ÉPICERIE`) est de nouveau reconnue.

### Changements

- Installateur : le dossier d'installation se choisit à la première installation (`%LOCALAPPDATA%\Programs\New Money` proposé). Il doit être vide ou nouveau, et accessible sans droits administrateur ; une mise à jour s'installe dans le même dossier.
- Choix du dossier de données (premier lancement et Options > Sécurité) : bouton "Parcourir..." qui ouvre la fenêtre "Rechercher un dossier" de Windows, au lieu de coller le chemin à la main.
- Après une restauration réussie, New Money redémarre tout seul et la page se recharge (sous `start.bat`, il s'arrête et demande d'être relancé).
- Fermer la dernière fenêtre ne quitte plus New Money d'office : une question propose de le quitter, de le réduire dans la zone de notification (il continue de tourner, son icône rouvre la fenêtre) ou de rouvrir la fenêtre.
- La liste de catégories proposée par défaut (Catégories > catégories par défaut) est désormais générique : 28 catégories et 103 sous-catégories courantes, sans libellé propre à un foyer. Elle ne s'applique que sur demande et ne modifie jamais les catégories existantes.
- `start.bat` et `start.ps1` lancent `python -m backend.serve` et refusent de démarrer quand un autre New Money tourne (même verrou que le lanceur). Hors lanceur, New Money ne s'arrête jamais de lui-même.
- `stop.bat` et `stop.ps1` arrêtent un New Money de toute version (`backend.main:app`, `backend.serve`, lanceur), jamais un autre programme.
- Reprise Money écrit le `.nmx` dans Téléchargements plutôt que sur le bureau quand OneDrive synchronise le bureau, et dit où se trouve le fichier.
- `GET /health` renvoie aussi `"app": "new-money"`, pour ne pas confondre New Money avec un autre logiciel sur le même port.
- `scripts/import_mny.py` demande qu'un dossier de données soit déjà choisi (lancez New Money une fois). La reprise par ce script reste l'outil de développement ; les utilisateurs de l'application installée passent par "Reprise Money" et l'onglet Import.
- Les fichiers d'exemple réels sont remplacés par des fichiers fictifs (`tests/fixtures`), et les extraits de tests qui citaient de vraies coordonnées sont anonymisés.

## [2.0.0] - non publiée seule, incluse dans la 2.1.0

### Action requise

- Au premier lancement, créez votre mot de passe (12 caractères au moins) dans l'assistant, et rangez la clé de secours qu'il affiche hors de l'ordinateur : sans elle, un mot de passe oublié ne se récupère pas.
- Recréez la connexion de Claude : créez un jeton dans Options > Connexion Claude (MCP), puis recopiez la nouvelle commande de connexion, qui l'inclut. L'ancienne connexion cesse de fonctionner.

### Ajouts

- Base chiffrée (SQLCipher) : la base, ses sauvegardes et l'export ne sont lisibles qu'avec votre mot de passe ou votre clé de secours. Copier le dossier sur un NAS ou un disque externe ne révèle plus rien.
- Assistant de premier lancement : mot de passe, clé de secours à imprimer ou télécharger, puis chiffrement sur place de la base existante (copie de sécurité avant, base d'origine intacte en cas d'échec) ou création d'une base neuve. "J'ai déjà une base" reprend une base chiffrée sur une nouvelle installation.
- Écran de verrouillage : mot de passe à chaque démarrage, "Mot de passe oublié ?" avec la clé de secours, attente croissante après des essais erronés (jamais de blocage définitif).
- Verrouillage automatique après 15 minutes d'inactivité (réglable de 5 à 120 minutes) et bouton "Verrouiller" dans le menu.
- Options > Sécurité : changer le mot de passe (la clé de secours et les anciennes sauvegardes restent valables), délai d'inactivité, chemin du dossier de données et du fichier de clés, liste des copies non chiffrées à supprimer (rien n'est coché par défaut).
- Options > Connexion Claude : jeton d'accès, créé et régénéré d'un clic, affiché une seule fois.

### Changements

- Chaque navigateur ou appareil saisit le mot de passe : en mode réseau (`start.bat 0.0.0.0`), le PC déverrouillé n'ouvre pas les données aux autres appareils. L'avertissement de `start.bat` et de `start.ps1` rappelle que le trafic reste en HTTP.
- Le premier lancement (création du mot de passe, reprise d'une base) se fait sur le PC lui-même ; une adresse qui n'est ni `localhost`, ni une adresse IP, ni le nom du PC est refusée ("Adresse non autorisée").
- Un fichier de clés trouvé à côté d'une base en clair n'est plus écrasé par la conversion : il est conservé sous le nom `newmoney.keys.<date_heure>.json.old` et ouvre, avec l'ancien mot de passe, les sauvegardes faites avant.
- La clé de secours accepte 0 pour O et 8 pour B, confusions fréquentes en recopiant.
- Claude (MCP) exige un jeton d'accès, même sur ce PC, et répond "New Money est verrouillé" quand l'application l'est.
- Les sauvegardes et l'export sont chiffrés. Restaurer une ancienne sauvegarde non chiffrée est accepté (elle est chiffrée au passage) ; une sauvegarde chiffrée avec une autre clé est refusée avec un message qui renvoie à la clé de secours.
- `scripts/import_mny.py` demande le mot de passe en console et exige un fichier de clés existant : lancez d'abord New Money une fois.
- Un seul processus serveur est pris en charge ; `uvicorn --reload` reverrouille à chaque rechargement (développement).

## [1.2.0] - 2026-11-16

### Ajouts

- Summary : un tableau de bord que vous composez. Bouton "Personnaliser" pour ajouter, déplacer, redimensionner (1/3, 1/2, pleine largeur) et retirer des blocs. Les six blocs d'avant (patrimoine, à faire, évolution du solde, top catégories, par compte, par personne) sont toujours là au départ et se rangent comme les autres.
- Summary : blocs alimentés par vos états (favoris de l'onglet Etats), en tableau, barres, courbe, aires, anneau ou chiffre clé. Un bloc suit la période de son état : "Annee en cours" ou "12 derniers mois" avancent tout seuls. Chaque bloc se charge séparément.
- Diagramme de Sankey des flux d'argent, en trois formes : dépenses, revenus, ou flux complet (revenus, total, catégories de dépenses, épargne et reste, sous-catégories). L'épargne est le net des virements vers vos comptes d'épargne.
- Etats : la carte "Graphique" propose tous ces affichages, et "Envoyer au tableau de bord" ajoute l'état au Summary. Les états du tableau de bord sont masqués de la liste des favoris (case "Afficher les etats du tableau de bord") pour ne pas les modifier par accident.
- Options : "Exporter la base" télécharge une copie de toutes vos données, chaque sauvegarde de la liste se télécharge aussi, et la section indique où sont la base et le dossier des sauvegardes sur le disque.
- Transactions : filtre par période avec les mêmes choix que l'onglet Etats (mois en cours, année précédente, 12 derniers mois...), et bouton "Effacer les filtres".
- Une croix vide les champs de filtre et de recherche (Transactions, Comptes, Categories, Regles, Beneficiaires, Aide).
- Transactions : boutons "Premiere page" et "Derniere page", et choix du nombre d'opérations par page (100, 200 ou 500).
- Claude : neuf outils pour construire les états et le tableau de bord avec vous (lister, lancer, enregistrer et supprimer un état ; calculer un Sankey ; lire le tableau de bord, ajouter, modifier et retirer un bloc).

### Changements

- Supprimer un favori affiché sur le tableau de bord retire aussi son bloc, après confirmation.
- Le bloc "A faire" du Summary ne s'affiche plus quand il n'y a rien à signaler.

### Corrections

- Transactions : une dépense ne devient plus un revenu (ou l'inverse) par une saisie dans la mauvaise colonne sans confirmation ; mettre un montant à zéro ou modifier un virement demande aussi confirmation. Le message de mise à jour propose "Annuler" pour remettre l'ancien montant.
- Virements : modifier le montant d'un côté met l'autre côté à jour, les deux ne divergent plus.
- Transactions : les cases Dépense et Revenu sont verrouillées ; on les modifie après un double-clic, un second clic ou Entrée, et Échap annule la saisie.

## [1.1.0] - 2026-11-15

### Ajouts

- Numéro de version affiché dans l'onglet Options et en bas du menu, et ce journal des versions.
- Transactions : les opérations les plus récentes s'affichent en premier.
- Summary : les chiffres sont recalculés à chaque ouverture de l'onglet.
- Un chargement qui échoue affiche un message et un bouton Réessayer au lieu d'une page vide.
- Transactions façon Money : colonnes Dépense et Revenu, et colonne Solde (solde du compte après chaque opération, sur tout l'historique).
- Tri par clic sur les titres de colonnes : Transactions (date, libellé, catégorie, montant, sur toutes les pages), tableaux de l'onglet Règles et historique des imports.
- Choix d'une catégorie en tapant n'importe quelle partie de son nom, sans accents ni majuscules ; chaque catégorie suivie de ses sous-catégories.
- Champs de filtre sur les pages Comptes et Catégories.
- Affichage plus dense par défaut (marges, lignes et champs resserrés) ; Options > Affichage permet de revenir à l'espacement confortable.

### Corrections

- Summary et propositions de virements : environ 30 secondes de calcul ramenées sous la seconde. La page Comptes ne reste plus bloquée au chargement.
- Démarrage plus rapide : seule la page affichée charge ses données, les autres à leur ouverture. La page Comptes demande tous les soldes en une fois au lieu d'un appel par compte.
- Base : index sur les opérations pour accélérer listes, soldes et états.
- Après une mise à jour, le navigateur ne garde plus d'anciens scripts en cache.
- Plus d'erreurs rouges dans la console du navigateur pour les réglages jamais enregistrés.
- Les listes de catégories ne sont plus dans le désordre (ordre d'import) : parentes par ordre alphabétique, sous-catégories en dessous.

## [1.0.0] - 2026-11-15

Première version numérotée : parité avec Microsoft Money atteinte.

### Ajouts

- Comptes rattachés à des personnes, comptes clôturés, exclusion d'un compte du total des opérations à classer.
- Catégories et sous-catégories, archivage.
- Import QIF et OFX avec détection des doublons et annulation d'un import ; reprise d'un fichier Money `.mny`.
- Transactions : saisie, ventilation, pointage, rapprochement bancaire, recherche dans tous les comptes.
- Virements entre comptes : liés, en attente ou créés en face, choisis dans la liste des catégories.
- Règles de catégorisation multi-conditions, classifieur local, bénéficiaires.
- États : tableau croisé façon Money, comparaison de périodes, export CSV, favoris, patrimoine.
- Summary : soldes, historique sur 12 mois, principales catégories, alertes.
- Connexion de Claude (serveur MCP), sauvegardes et restauration, aide intégrée.
- Interface claire et sombre, menu réductible, accès depuis un autre appareil du réseau.
