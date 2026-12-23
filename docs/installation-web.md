# Installer NovaCompte en version web

Cette procédure installe NovaCompte comme un site, sur une machine de la maison qui reste allumée (PC, mini PC, NAS). Vous l'ouvrez ensuite dans le navigateur de vos appareils : portable, poste fixe, tablette. C'est le même logiciel que la version Windows, livré sous Docker au lieu d'un installateur.

Vos données restent chez vous : elles sont chiffrées par votre mot de passe et ne quittent pas la machine.

## Contenu du paquet

| Fichier | Rôle |
| --- | --- |
| `INSTALLATION.md` | Cette procédure. |
| `compose.yaml` | La description du service pour Docker. Rien à y modifier. |
| `.env.example` | Les réglages facultatifs (port, nom du site, reverse proxy). |
| `app/` | Le programme et son `Dockerfile`. Rien à y modifier. |

## Ce qu'il faut

- Une machine avec **Docker** et **Docker Compose** (version 2) : Docker Desktop sous Windows ou macOS, Docker Engine sous Linux ou sur un NAS. Pour vérifier, dans un terminal :

```
docker compose version
```

- Un accès à internet le jour de l'installation : Docker télécharge Python et les bibliothèques pour construire le programme, ainsi que Java et trois bibliothèques de lecture des fichiers Microsoft Money (image Eclipse Temurin et Maven Central, contrôlées par empreinte). Ensuite, NovaCompte fonctionne sans internet (seuls les cours de bourse en ligne en ont besoin).
- Un processeur 64 bits, Intel ou AMD. Un processeur ARM 64 bits (Raspberry Pi 4 ou 5 avec un système 64 bits, Mac récent) est prévu mais n'a pas été essayé.

## Installer

1. Dézippez le paquet à l'endroit où il restera, par exemple `C:\Docker\NovaCompte-Web-<version>` ou `/opt/NovaCompte-Web-<version>`.
2. Ouvrez un terminal dans ce dossier (celui qui contient `compose.yaml`).
3. Construisez et démarrez NovaCompte. La première fois, comptez quelques minutes :

```
docker compose up -d --build
```

4. Attendez que le service soit prêt : la colonne STATUS doit indiquer `healthy`.

```
docker compose ps
```

5. Relevez le **jeton d'installation** dans le journal : cherchez la ligne « Jeton d'installation NovaCompte : ... ».

```
docker compose logs newmoney
```

6. Ouvrez NovaCompte dans un navigateur : `http://localhost:8000` sur la machine elle-même, ou `http://<adresse IP de la machine>:8000` depuis un autre appareil (par exemple `http://192.168.1.50:8000`).
7. L'assistant du premier lancement demande le jeton, puis :
   - soit vous créez un mot de passe (12 caractères au moins), et NovaCompte affiche votre **clé de secours**, une seule fois. Imprimez-la ou enregistrez-la, et rangez-la hors de la machine : sans elle, un mot de passe oublié ne se retrouve pas ;
   - soit vous reprenez vos données de la version Windows avec « Restaurer un export complet » (voir [Reprendre les données de la version Windows](#reprendre-les-donnees-de-la-version-windows)).

Le jeton empêche un autre appareil du réseau de créer le mot de passe à votre place. Il ne sert qu'une fois. Si vous le perdez avant d'avoir créé le mot de passe, redémarrez le service (`docker compose restart`) : le journal en donne un nouveau.

## Utiliser NovaCompte depuis ses appareils

- Sur chaque appareil, ouvrez l'adresse du site et saisissez le mot de passe.
- Dans Edge, le menu Applications, « Installer ce site comme application » crée un raccourci qui s'ouvre dans sa propre fenêtre.
- Le verrouillage est commun à tous les appareils : verrouiller depuis la tablette verrouille aussi le portable. Après un redémarrage de la machine ou du service, NovaCompte reste verrouillé jusqu'à ce qu'un appareil saisisse le mot de passe.
- L'aide complète est dans l'application, onglet Aide. La section « Installer NovaCompte sur un serveur » du guide utilisateur détaille le mode serveur.

Deux précautions :

- **Restez sur le réseau de la maison.** Sans reverse proxy, le site répond en HTTP : le mot de passe circule en clair sur le réseau. C'est acceptable chez soi, pas sur internet. N'ouvrez jamais le port 8000 sur votre box. Pour un accès de l'extérieur, passez par un VPN ou par un reverse proxy HTTPS (section suivante).
- **Par l'adresse IP, pas par un nom.** L'adresse IP de la machine et `localhost` sont acceptés d'office. Pour utiliser un nom (par exemple `http://nas.local:8000`), déclarez-le dans `.env` (variable `NEWMONEY_ALLOWED_HOSTS`), sinon NovaCompte répond « Adresse non autorisée ».

Si un autre appareil n'obtient aucune réponse alors que `http://localhost:8000` fonctionne sur la machine, vérifiez le pare-feu de celle-ci (port 8000).

## Réglages facultatifs : le fichier .env

Sans fichier `.env`, NovaCompte utilise le port 8000 et n'accepte que l'adresse IP. Pour changer un réglage :

1. Copiez `.env.example` sous le nom `.env`, dans le même dossier.
2. Retirez le `#` devant la ligne voulue et adaptez la valeur.
3. Appliquez :

```
docker compose up -d
```

| Variable | Rôle |
| --- | --- |
| `NEWMONEY_PORT` | Port de la machine sur lequel NovaCompte répond (8000 par défaut). |
| `NEWMONEY_ALLOWED_HOSTS` | Noms acceptés dans l'adresse du site, séparés par des virgules. |
| `NEWMONEY_TRUSTED_PROXIES` | Adresse IP exacte du reverse proxy HTTPS. |

## Accès en HTTPS par un reverse proxy

Si vous avez déjà un reverse proxy (Nginx Proxy Manager, Caddy, Traefik...) avec un certificat, placez-le devant NovaCompte :

1. Dans le proxy, dirigez le nom du site (par exemple `money.exemple.fr`) vers `http://<adresse IP de la machine>:8000`. Le proxy doit transmettre les en-têtes `X-Forwarded-For` et `X-Forwarded-Proto`.
2. Dans `.env`, renseignez le nom du site et l'adresse IP exacte du proxy (sans `/24`) :

```
NEWMONEY_ALLOWED_HOSTS=money.exemple.fr
NEWMONEY_TRUSTED_PROXIES=192.168.1.10
```

3. Appliquez avec `docker compose up -d`.

Une fois l'adresse du proxy renseignée, lui seul peut parler à NovaCompte : l'accès direct par `http://<adresse IP>:8000` répond « Accès direct refusé ». Si le site répond cette erreur à travers le proxy, l'adresse déclarée n'est pas celle que voit NovaCompte : chaque ligne d'accès du journal (`docker compose logs newmoney`) commence par l'adresse qui a appelé, à recopier dans `NEWMONEY_TRUSTED_PROXIES`. N'y mettez jamais `127.0.0.1`.

## Reprendre les données de la version Windows

Une seule fois, par un export complet :

1. Dans la version Windows, onglet Options, carte « Export complet » : créez le fichier `NovaCompte-export-<date>.zip`. Puis fermez NovaCompte sur le PC.
2. Au premier lancement de la version web, saisissez le jeton, puis choisissez « Restaurer un export complet » : donnez le fichier et le mot de passe en cours au moment de l'export.
3. Comparez les soldes de quelques comptes avec ceux de la version Windows.
4. Renommez l'ancien dossier de données du PC (par exemple en ajoutant « - archive ») pour ne pas le rouvrir par habitude : deux bases qui évoluent chacune de leur côté ne se rejoignent plus. Ne le supprimez pas tout de suite.

Une base d'avant la version 2.0.0, non chiffrée, doit d'abord être convertie dans la version Windows.

## Sauvegarder

Les données ne sont pas dans le dossier du paquet : elles sont dans un volume Docker nommé `newmoney-data`, sur la même machine. NovaCompte y range aussi ses sauvegardes automatiques. Elles ne protègent donc pas d'une panne du disque.

- **Le plus simple** : de temps en temps, onglet Options, carte « Export complet ». Le navigateur télécharge un seul fichier, chiffré par votre mot de passe, à ranger sur un autre support.
- **Copie du volume**, service arrêté pour que la base soit complète :

```
docker compose stop
docker compose cp newmoney:/data ./copie-data
docker compose start
```

Le dossier `copie-data` contient la base et son fichier de clés, tous deux chiffrés.

## Mettre à jour

Une nouvelle version arrive sous la forme d'un nouveau paquet.

1. Par précaution, faites un export complet (voir ci-dessus) : une mise à niveau de la base par la nouvelle version ne se défait pas.
2. Dézippez le nouveau paquet à côté de l'ancien.
3. Si vous aviez un fichier `.env`, copiez-le dans le nouveau dossier.
4. Dans le nouveau dossier :

```
docker compose up -d --build
```

5. Rouvrez le site et saisissez le mot de passe. Vos données sont là : le volume `newmoney-data` porte le même nom quel que soit le dossier.
6. Supprimez l'ancien dossier quand tout va bien.

## Arrêter, relancer, désinstaller

| Action | Commande |
| --- | --- |
| Arrêter | `docker compose stop` |
| Relancer | `docker compose start` |
| Voir le journal | `docker compose logs newmoney` |
| Retirer le service en gardant les données | `docker compose down` |
| Tout supprimer, **données comprises** | `docker compose down -v` |

NovaCompte redémarre tout seul avec la machine. La dernière commande efface le volume `newmoney-data` : faites un export complet avant.

## En cas de problème

- **Le port 8000 est déjà pris** (erreur au démarrage) : choisissez-en un autre avec `NEWMONEY_PORT` dans `.env`, puis utilisez ce port dans l'adresse.
- **« Adresse non autorisée »** : le nom tapé dans le navigateur n'est pas dans `NEWMONEY_ALLOWED_HOSTS`. Utilisez l'adresse IP, ou déclarez le nom.
- **« Accès direct refusé »** : `NEWMONEY_TRUSTED_PROXIES` est renseigné et la demande ne vient pas de cette adresse (voir [Accès en HTTPS par un reverse proxy](#acces-en-https-par-un-reverse-proxy)).
- **Le service redémarre en boucle** : le journal donne la raison, en français, par exemple une valeur illisible dans `.env`.
- **La construction échoue pendant le téléchargement** : vérifiez l'accès à internet, puis relancez la même commande.
- **Le site demande le mot de passe après chaque redémarrage** : c'est voulu, la base est verrouillée tant que personne ne l'a ouverte.
- **Mot de passe oublié** : sur l'écran de verrouillage, « Mot de passe oublié ? » demande la clé de secours puis un nouveau mot de passe. Sans cette clé, les données ne peuvent pas être récupérées.
