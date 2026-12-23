# Notes de version publiques

Ce dossier contient le texte de la page **Releases** de GitHub, une page par version (`3.1.0.md`, `3.2.0.md`...). Ce texte est écrit pour un inconnu : un ancien utilisateur de Microsoft Money qui découvre NovaCompte, ou un utilisateur qui se demande s'il doit mettre à jour.

Le [journal des versions](../changelog.md) reste le relevé complet de chaque changement. Il est écrit pour l'équipe, et on ne le colle jamais tel quel sur la page Releases.

## Écrire les notes d'une version

1. Copier [modele.md](modele.md) sous le nom `X.Y.Z.md`.
2. Partir de la section de la version dans le journal, et garder ce qui compte pour l'utilisateur.
3. Vérifier : `python packaging/notes_version.py X.Y.Z`. Le script liste chaque problème, ou répond « prête à publier ».
4. Faire relire la page par l'auteur du logiciel.
5. Après la construction : `python packaging/notes_version.py X.Y.Z --dist <dossier des fichiers construits>`. Le script écrit `notes-X.Y.Z.md` à côté des fichiers, avec le tableau des empreintes SHA-256 à la place de la marque `<!-- empreintes -->`.
6. Coller ce fichier dans la page de la version sur GitHub (ou `gh release create vX.Y.Z --notes-file notes-X.Y.Z.md`).

Le test `tests/test_notes_version.py` passe chaque page au même contrôle. Quand le fichier `VERSION` n'a plus le suffixe `-dev`, il exige la page de cette version.

## Les sections, dans cet ordre

| Section | Contenu |
| --- | --- |
| Titre `# NovaCompte X.Y.Z` | Puis une ou deux phrases : ce que la version apporte, et pour qui. Une capture si un écran change. |
| `## Ce qui change` | Trois à cinq points, les plus utiles en tête. Chacun : un titre court en gras, puis une phrase sur ce que l'utilisateur peut faire maintenant. |
| `## Corrections` | Facultative. Ce qui ne marchait pas, vu par l'utilisateur. |
| `## Avant de mettre à jour` | La sauvegarde, puis ce qui change pour l'utilisateur. Si rien : « Rien à faire ». |
| `## Quel fichier télécharger` | Le tableau des fichiers et de leur usage. |
| `## Problèmes connus` | Ce qui ne marche pas encore, ou reste en beta. Court et honnête. |
| `## Vérifier vos fichiers` | Comment comparer une empreinte, puis la marque `<!-- empreintes -->`. |

La dernière ligne renvoie au journal complet.

La première version publique présente le logiciel au lieu de dire ce qui change : ses sections s'appellent `## Ce que fait NovaCompte` et `## Avant d'installer`.

## Règles d'écriture

- Le point de vue de l'utilisateur : « vous pouvez maintenant... », jamais la façon dont le code a changé.
- Phrases courtes, voix active, une idée par phrase. Une puce fait 60 mots au plus.
- Les noms de l'interface, tels qu'ils s'affichent : « Tableau de bord », « États », « Options > Sauvegarde et restauration ».
- Une action demandée à l'utilisateur vient avant la mise à jour, dans « Avant de mettre à jour ». Un correctif de sécurité s'y annonce aussi, avec ce qu'il faut faire.

Le script refuse :

- les numéros du suivi (`I-` ou `C-` suivi de trois chiffres), les empreintes de commit, les lots du plan, les liens vers les documents de travail ;
- les mots de développeur (backend, frontend, endpoint, refactor, commit, branche, merge, backlog) et les anciens noms (« Summary », « New Money ») ;
- les noms techniques écrits avec des tirets bas, comme un nom d'outil ou de dossier interne ;
- les emoji et le tiret cadratin ;
- une image sans texte de remplacement parlant (20 caractères au moins) ;
- un lien relatif, ou un lien vers le dépôt qui ne vise pas le repère de la version, ou qui vise un fichier absent.

## Images et liens

Une page Releases ne suit pas les liens relatifs. Les liens visent le repère de la version, pour montrer ce que cette version contenait :

- image : `https://raw.githubusercontent.com/novacompte/novacompte/vX.Y.Z/site/captures/<fichier>.png` ;
- page : `https://github.com/novacompte/novacompte/blob/vX.Y.Z/docs/<fichier>.md`.

Ces adresses ne répondent qu'une fois le dépôt public et le repère poussé. Le script vérifie déjà que le fichier visé existe dans le dépôt.
