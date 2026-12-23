"""Rebuild the NovaCompte database from a Microsoft Money extract (see tools/mny/README.md).

Usage (server stopped):
    python scripts/import_mny.py <extract_dir> --reset [--db data/newmoney.db]

--reset is mandatory: the current database is backed up to backups/, deleted, recreated empty,
then filled from the extract. The script ends with the balance of every account so it can be
compared with Money.

The new database is encrypted. The password is asked on the console (getpass, never as an
argument) and unwraps the database key from the key file next to the database
(data/newmoney.keys.json); the script refuses to run when that file does not exist, so start
NovaCompte once first to create the password.
"""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import database  # noqa: E402
from backend.security import keys  # noqa: E402
from backend.services.mny_import import read_extract  # noqa: E402
from backend.services.mny_rebuild import rebuild  # noqa: E402


def print_summary(summary: dict) -> None:
    """Print the import counters and the balance of every account."""
    if summary.get("backup"):
        print(f"Sauvegarde : {summary['backup']}")
    for name, value in summary.items():
        if name not in ("balances", "backup", "rows", "portfolio"):
            print(f"{name}: {value}")
    rows, portfolio = summary.get("rows"), summary.get("portfolio")
    if rows:
        print(f"Lignes : {rows['read']} lues = {rows['imported']} reprises + {rows['merged']} fusionnees + {rows['set_aside']} ecartees")
        for item in rows["reasons"]:
            print(f"  {item['reason']} : {item['count']}")
    if portfolio and portfolio["status"] == "absent":
        print("Titres : absents de ce fichier (ancienne extraction)")
    elif portfolio and portfolio["status"] == "included":
        print(f"Titres : {portfolio['instruments']} titres, {portfolio['operations']} mouvements, {portfolio['prices']} cours")
        for check in portfolio["checks"]:
            verdict = "OK" if check["ok"] else "ECART " + " ; ".join(check["differences"])
            print(f"  {check['account']} : {check['total']} (Money : {check['total_money']}) {verdict}")
        for issue in portfolio["issues"]:
            print(f"  A verifier : {issue['account']}, {issue['date'] or ''} {issue['security'] or ''} : {issue['message']}")
    print("\nSoldes :")
    for name, balance, closed in summary["balances"]:
        print(f"  {name:45} {balance:14,.2f}{'  (clos)' if closed else ''}")


def main() -> int:
    """Parse arguments, ask the password, rebuild the encrypted database and print the summary and balances.

    Returns 1 (nothing touched) when no data folder is chosen yet, the key file is missing or
    the password is wrong.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("extract_dir", type=Path, help="dossier des fichiers .jsonl produits par MnyExtract")
    parser.add_argument("--db", type=Path, default=database.DB_PATH, help="base a reconstruire")
    parser.add_argument("--reset", action="store_true", help="obligatoire : efface la base apres sauvegarde")
    args = parser.parse_args()
    if not args.reset:
        parser.error("--reset est obligatoire : la base actuelle sera sauvegardee puis remplacee.")
    if not (args.extract_dir / "TRN.jsonl").exists():
        parser.error(f"{args.extract_dir} ne contient pas TRN.jsonl")
    if args.db is None or database.BACKUPS_DIR is None:
        print(
            "Aucun dossier de données n'est choisi : lancez d'abord NovaCompte pour le choisir "
            "et créer votre mot de passe.",
            file=sys.stderr,
        )
        return 1

    keyfile = keys.keyfile_path(args.db.parent)
    if not keyfile.is_file():
        print("Fichier de clés introuvable. Lancez d'abord NovaCompte pour créer votre mot de passe.", file=sys.stderr)
        return 1
    try:
        key = keys.read_db_key(keyfile, getpass.getpass("Mot de passe NovaCompte : "))
    except (keys.WrongPasswordError, keys.KeyFileError) as exc:
        print(f"{exc}", file=sys.stderr)
        return 1

    print_summary(rebuild(read_extract(args.extract_dir), args.db, database.BACKUPS_DIR, key))
    return 0


if __name__ == "__main__":
    sys.exit(main())
