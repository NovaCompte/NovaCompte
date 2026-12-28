# NovaCompte X.Y.Z

Une ou deux phrases : ce que cette version apporte, et pour qui.

![Ce que montre la capture, en une phrase](https://raw.githubusercontent.com/novacompte/novacompte/vX.Y.Z/site/captures/tableau-de-bord.png)

## Ce qui change

- **Titre court** : ce que vous pouvez faire maintenant, en une phrase.
- **Titre court** : une phrase.

## Corrections

- Ce qui ne marchait pas, dit du point de vue de l'utilisateur.

## Avant de mettre à jour

- Faites une sauvegarde : Options > Sauvegarde et restauration.
- Ce qui change pour vous, ou : rien à faire, votre base est mise à niveau au premier lancement.

## Quel fichier télécharger

| Vous voulez | Fichier |
| --- | --- |
| Installer NovaCompte sur un PC Windows (conseillé) | `NovaCompte-Setup-X.Y.Z.exe` |
| Le lancer depuis un dossier, sans l'installer | `NovaCompte-X.Y.Z.zip` |
| L'installer sur un serveur ou un NAS chez vous, avec Docker | Rien ici : suivez la [procédure Docker](https://github.com/novacompte/novacompte/blob/vX.Y.Z/docs/installation-web.md) |
| La même chose, en construisant le programme vous-même | `NovaCompte-Web-X.Y.Z.zip` |

Pour mettre à jour, lancez le nouvel installateur par-dessus l'ancien : vos comptes et vos réglages restent en place.

## Problèmes connus

- Ce qui ne marche pas encore, ou reste en beta.

## Vérifier vos fichiers

Chaque fichier a son empreinte SHA-256, un code calculé à partir de son contenu. Une empreinte différente veut dire un fichier abîmé ou modifié : ne l'ouvrez pas. Pour la calculer, dans PowerShell : `Get-FileHash .\NovaCompte-Setup-X.Y.Z.exe` (majuscules et minuscules comptent pareil).

<!-- empreintes -->

Tout le détail, version par version : [journal des versions](https://github.com/novacompte/novacompte/blob/vX.Y.Z/docs/changelog.md).
