# Sécurité

## Signaler une faille

Ne décrivez pas une faille dans un message public. Utilisez le formulaire privé de GitHub : onglet **Security** du dépôt, puis **Report a vulnerability**.

Indiquez la version (Options, À propos), ce que vous avez fait, ce qui s'est passé et ce que cela permettrait à quelqu'un de malveillant. **Ne joignez jamais votre base, votre fichier de clés, une sauvegarde ou un vrai relevé** : un exemple inventé suffit.

NovaCompte est tenu par une seule personne, sur son temps libre. Vous aurez une réponse dès que possible, sans délai garanti. Une faille qui expose des comptes passe avant tout le reste.

## Versions suivies

Seule la dernière version publiée reçoit des corrections.

## Ce que le logiciel protège, et ce qu'il ne protège pas

- La base et les sauvegardes sont chiffrées (SQLCipher). Sans votre mot de passe ni votre clé de secours, leur contenu reste illisible.
- L'application n'écoute que sur votre ordinateur, sauf si vous l'ouvrez vous-même au réseau ou si vous l'installez sur un serveur. Dans ce cas, placez-la derrière un accès HTTPS.
- Elle ne protège pas contre un programme malveillant déjà présent sur l'ordinateur pendant que vos comptes sont ouverts.
- Aucun professionnel n'a fait d'audit de sécurité.
