# Extraction d'un fichier Microsoft Money (.mny)

Un fichier `.mny` est une base Access chiffrée au format MSISAM. Python ne sait pas l'ouvrir ; la bibliothèque Java Jackcess, avec son module Jackcess-Encrypt, le lit. `MnyExtract.java` ouvre le fichier en lecture seule et écrit un fichier JSON Lines par table utile (`ACCT`, `XACCT`, `CAT`, `PAY`, `TRN`, `TRN_SPLIT`, `TRN_XFER`, `CRNC`, `SEC`, et pour les titres `SP`, `TRN_INV`, `LOT`, `SEC_SPLIT` ; une table absente du fichier est passée, sauf `ACCT` et `TRN`). Deux modes servent des usages différents :

- **mode flux** (`MnyExtract <fichier.mny> --stream`) : celui de l'application. Le mot de passe est la première ligne de l'entrée standard (jamais sur une ligne de commande), les tables sortent sur la sortie standard (une ligne `#TABLE <nom>`, puis un objet JSON par ligne), rien n'est écrit sur le disque. `backend/services/mny_extract.py` le lance depuis l'onglet Import ;
- **mode dossier** (`MnyExtract <fichier.mny> <dossier>`) : écrit un fichier `.jsonl` par table dans un dossier. C'est l'outil de développement : `extract.ps1`, puis `scripts/import_mny.py`.

## Environnement

Le dossier `tools/mny/.runtime/` (ignoré par git) contient :

- `jdk/` : Eclipse Temurin JDK 21.0.13+9 pour Windows x64, archive zip de github.com/adoptium/temurin21-binaries (SHA-256 `a4dbaa05fca4bd89d84584e58c459bd732efebb1722af80ab13c6516832004f9`). Un JDK et non un JRE : le lancement direct d'un fichier `.java` demande le compilateur.
- `lib/` : depuis Maven Central, `com.healthmarketscience.jackcess:jackcess:5.0.4`, `com.healthmarketscience.jackcess:jackcess-encrypt:5.0.2` et `org.bouncycastle:bcprov-jdk18on:1.86` (empreintes SHA-1 vérifiées avec les fichiers `.sha1` de Maven Central).

## Mode dossier : outils de développement

1. Fermer Money.
2. Extraire (le mot de passe Money est demandé, jamais écrit sur disque) :

   ```powershell
   .\tools\mny\extract.ps1 -MnyFile "C:\chemin\money.mny"
   ```

   Le fichier est copié dans `data/mny_extract/`, la copie est lue puis supprimée.
3. Arrêter le serveur NovaCompte, puis reconstruire la base (l'ancienne est sauvegardée dans `backups/`) :

   ```powershell
   .venv\Scripts\python.exe scripts\import_mny.py data\mny_extract --reset
   ```

4. Comparer les soldes affichés en fin de script avec ceux de Money.

Les fichiers `.jsonl` contiennent les données en clair : les supprimer quand la base est validée.

## Java embarqué dans l'application installée

Il n'y a plus d'outil à part : chaque construction de `packaging/build.ps1` (zip comme installateur) embarque le Java de la reprise dans le dossier `money\` de l'application, et les textes de licence dans `licenses\` :

```
money\MnyExtract.jar     (MnyExtract.java précompilé)
money\jre\               (Java réduit par jlink aux modules utiles)
money\lib\*.jar          (Jackcess, Jackcess-Encrypt, Bouncy Castle)
licenses\                (textes des licences, NOTICE.txt, Temurin-NOTICE.txt)
```

`find_runtime()` (`backend/services/mny_extract.py`) cherche ce dossier `money\` à la racine de l'application, après la variable d'environnement `NEWMONEY_MNY_RUNTIME` ; sans lui, elle prend `tools/mny/.runtime/` (le dépôt de développement).

La construction part du JDK de `tools/mny/.runtime/` (ou de l'option `-MoneyRuntime`, même disposition `jdk\` + `lib\`) : `Add-MoneyRuntime` compile `MnyExtract.java` du commit construit en `money\MnyExtract.jar`, puis `jlink` produit `money\jre\` avec les modules relevés par `jdeps --print-module-deps` (`java.base`, `java.naming`, `java.scripting`, `java.sql`, `java.xml`), plus `jdk.charsets` et `jdk.localedata` (anglais et français) : environ 37 Mo au lieu de 330 pour le JDK. Rien n'est téléchargé. Sans JDK complet ni les trois bibliothèques, la construction échoue dès le départ (« JDK incomplet »). Les tests de bout en bout du lecteur (`tests/test_mny_stream_java.py`) lisent la variable `NEWMONEY_MNY_RUNTIME` et sont ignorés quand elle n'est pas définie.
