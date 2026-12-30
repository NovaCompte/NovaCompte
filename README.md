# NovaCompte

**Français** | [English](README.en.md)

<p align="center">
  <img src="site/assets/favicon.svg" alt="" width="72" height="72">
</p>

<p align="center">
  <strong>Vos comptes personnels, chez vous.</strong><br>
  Un logiciel gratuit et libre pour Windows, qui prend la suite de Microsoft Money.
</p>

<p align="center">
  <a href="https://github.com/novacompte/novacompte/releases/latest"><strong>Télécharger</strong></a>
  &nbsp;·&nbsp;
  <a href="https://novacompte.github.io/NovaCompte/">Voir la présentation et la vidéo</a>
  &nbsp;·&nbsp;
  <a href="docs/guide-utilisateur.md">Guide utilisateur</a>
  &nbsp;·&nbsp;
  <a href="docs/demarrage.md">Démarrer</a>
  &nbsp;·&nbsp;
  <a href="docs/changelog.md">Journal des versions</a>
  &nbsp;·&nbsp;
  <a href="https://buymeacoffee.com/malotru2830"><strong>Soutenir le projet</strong></a>
</p>

![Le tableau de bord de NovaCompte : patrimoine total, tâches à faire, évolution du solde sur douze mois, catégories du mois et soldes par compte, sur des comptes inventés.](site/captures/tableau-de-bord.png)

NovaCompte sert à tenir ses comptes : savoir où part l'argent, suivre son patrimoine, préparer ses décisions. Il s'installe sur votre ordinateur, ou sur votre propre serveur pour retrouver vos comptes depuis vos autres appareils. Vos données y restent, dans une base chiffrée par votre mot de passe. Il n'y a ni inscription, ni abonnement, ni publicité.

NovaCompte n'a aucun lien avec Microsoft. Le nom Microsoft Money sert seulement à dire d'où peuvent venir vos données.

## Ce que fait NovaCompte

| | |
| --- | --- |
| **Comptes et opérations** | Plusieurs comptes et plusieurs personnes, virements reconnus entre vos comptes, pointage avec le relevé de la banque. |
| **Connexion à votre banque** (beta) | NovaCompte lit vos opérations directement à votre banque, en lecture seule : plus de fichier à télécharger. |
| **Import des relevés** | Fichiers OFX, QIF et CSV de votre banque, toujours avec un aperçu avant validation. |
| **Catégories et règles** | Les catégories sont proposées d'après vos habitudes et vos règles. Vous gardez la main sur chaque proposition. |
| **États** | Tableaux croisés, graphiques et évolution de votre patrimoine, sur la période de votre choix. |
| **Bilan à imprimer** (bêta 3.5.0) | Votre année en quelques feuilles ou en PDF : ce que vous avez gardé et où c'est allé, pourquoi votre patrimoine a changé, combien de mois couvre votre épargne, et vos titres du meilleur au moins bon. |
| **Placements** | Titres de vos PEA, assurances vie et comptes titres, avec leurs cours, leurs plus-values et leurs rendements. |
| **Abonnements** | Vos paiements réguliers retrouvés dans les opérations, leur coût par an, et une alerte quand un prix augmente. |
| **Crédits** (beta) | Emprunts avec leur tableau d'amortissement, contrôlé contre les prélèvements de la banque. |
| **Assistant IA, si vous le voulez** | Un serveur MCP est intégré, désactivé au départ. Une fois activé, Claude ou un autre assistant répond à vos questions, analyse vos dépenses et repère les problèmes (opérations sans catégorie, doublons, virements à confirmer). À votre demande, il corrige et range vos opérations et vos catégories, prépare et met à jour les règles de classement automatique, et construit vos états. |

![La liste des opérations d'un compte joint, avec date, libellé, catégorie, montant et solde.](site/captures/operations.png)

![Les comptes de placement avec leurs titres, espèces, valeur totale, plus-value et rendements.](site/captures/placements.png)

![La première feuille d'un bilan annuel : les phrases à retenir, les chiffres clés, et où est allé l'argent gardé.](site/captures/bilan.png)

Toutes les images montrent des comptes inventés.

## Vous venez de Microsoft Money ?

NovaCompte lit directement votre fichier Money (`.mny`), avec son mot de passe. Il reprend vos comptes, vos catégories, vos opérations, vos ventilations, vos virements, votre pointage et vos titres. À la fin, il affiche le solde de chaque compte, pour que vous le compariez à Money.

Votre fichier Money n'est pas modifié. La marche à suivre est dans le [guide utilisateur](docs/guide-utilisateur.md#reprendre-votre-historique-microsoft-money).

## Vos données restent chez vous

Vos comptes sont dans un dossier de votre choix, sur votre machine, dans une base chiffrée par votre mot de passe. L'auteur du logiciel ne reçoit rien : ni vos données, ni mesure d'audience.

NovaCompte ne se connecte à internet que pour les fonctions suivantes, et seulement si vous les utilisez :

| Fonction | Ce qui part | Vers |
| --- | --- | --- |
| Onglet Bourse, cours des placements | Les symboles ou codes ISIN de vos titres, le texte recherché. Jamais vos quantités ni vos montants. | Yahoo Finance |
| Connexion bancaire | Vos demandes de lecture, avec votre propre compte Enable Banking | Enable Banking, puis votre banque |
| Vérifier les mises à jour, à votre clic, ou une fois par jour si vous avez accepté d'être prévenu | Rien d'autre que la demande | GitHub |

**Attention, si vous connectez un assistant IA en ligne, vos données sortent de chez vous** : il envoie à son éditeur ce qu'il lit dans vos comptes. Cette connexion est désactivée au départ. Un modèle installé sur votre ordinateur, lui, les garde chez vous.

**Vous êtes seul gardien de vos données.** Personne ne peut retrouver votre mot de passe ni votre clé de secours, et personne d'autre que vous n'a de copie de vos comptes. Faites des sauvegardes sur un autre disque.

## Installer

1. Téléchargez `NovaCompte-Setup-<version>.exe` sur la [page des versions](https://github.com/novacompte/novacompte/releases/latest).
2. Double-cliquez dessus. Aucun droit d'administrateur n'est demandé, et il n'y a rien d'autre à installer.
3. Au premier lancement, choisissez où ranger vos données, puis votre mot de passe. NovaCompte vous remet une clé de secours : imprimez-la et rangez-la hors de l'ordinateur.

Le logiciel n'est pas encore signé. À la première ouverture de l'installateur, Windows peut afficher « Windows a protégé votre ordinateur » : cliquez sur « Informations complémentaires », puis sur « Exécuter quand même ».

| Vous voulez | Fichier |
| --- | --- |
| Installer NovaCompte sur un PC Windows (conseillé) | `NovaCompte-Setup-<version>.exe` |
| Le lancer depuis un dossier, sans l'installer | `NovaCompte-<version>.zip` |
| L'installer sur un serveur ou un NAS chez vous, avec Docker | [La procédure Docker](docs/installation-web.md) : rien à télécharger ici |
| La même chose, en construisant le programme vous-même | `NovaCompte-Web-<version>.zip` |

Pour mettre à jour, lancez le nouvel installateur par-dessus l'ancien : vos données restent. Le [document de démarrage](docs/demarrage.md) détaille l'installation, le dossier des données, les sauvegardes et le lancement depuis le code source.

## Comment ce logiciel est fait

NovaCompte est conçu, dirigé et essayé au quotidien par un ancien utilisateur de Microsoft Money, sur ses propres comptes. Cette personne ne programme pas : le code est écrit par Claude, un assistant IA d'Anthropic. Plus de 3 700 tests automatiques vérifient les calculs et les imports, et chaque version les passe tous avant d'être publiée.

Aucun professionnel n'a fait d'audit de sécurité. Les relectures sont bienvenues : le code est là pour ça, et [SECURITY.md](SECURITY.md) dit comment signaler une faille.

## Limites connues

- NovaCompte fonctionne sur Windows 64 bits, ou sur un serveur avec Docker. Une version pour Mac à puce Apple (macOS 14 ou plus récent) est en bêta. Il n'existe pas de version pour téléphone.
- L'interface existe en français (au départ) et en anglais. Les en-têtes des exports CSV et les réponses à Claude restent en français.
- La connexion bancaire et l'onglet Crédits sont en beta : vérifiez leurs résultats. La connexion bancaire demande de créer votre propre accès, gratuit, chez Enable Banking.
- L'installateur n'est pas signé : Windows affiche un avertissement à la première ouverture.

## Documentation

La documentation est aussi lisible dans le logiciel, onglet Aide, avec une recherche.

- [Démarrer avec NovaCompte](docs/demarrage.md) : installer, lancer, protéger et sauvegarder ses données.
- [Guide utilisateur](docs/guide-utilisateur.md) : se servir du logiciel, onglet par onglet, glossaire et FAQ.
- [Architecture](docs/architecture.md) : vue d'ensemble technique, modèle de données, API, serveur MCP.
- [Documentation développeur](docs/developpeur.md) : fonctionnement détaillé, conventions et recettes pour faire évoluer le code.

## Participer et soutenir

Les signalements de défauts et les idées sont bienvenus, dans l'onglet [Issues](https://github.com/novacompte/novacompte/issues). Les contributions de code ne sont pas acceptées pour le moment.

NovaCompte est gratuit et le restera. Si vous voulez encourager son auteur bénévole, vous pouvez lui offrir un café :

**[Soutenir le projet sur Buy Me a Coffee](https://buymeacoffee.com/malotru2830)**

Rien n'y oblige, et un don ne donne droit à rien de plus.

## Licence

Copyright (C) 2026 NovaCompte.

NovaCompte est un logiciel libre, sous licence GNU AGPL version 3 (`AGPL-3.0-only`, texte complet dans le fichier `LICENSE`). Il est fourni **sans aucune garantie** : vous restez seul responsable de vos données et de leurs sauvegardes. Les composants d'autres auteurs et leurs licences sont listés dans `packaging/licenses/LICENCES-TIERCES.md` (dossier `licenses` du logiciel installé).
