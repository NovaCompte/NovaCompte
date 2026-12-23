"""Give back the original file of an encrypted statement copy of the imports folder.

Usage: python scripts/decrypt_import.py <copy.enc> <output file>
The recovery key of the base is asked at the prompt (never on the command line).
"""

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.security import keys
from backend.services import import_archive


def main(arguments: list[str]) -> int:
    """Decrypt arguments[0] into arguments[1]; return the exit code (an existing output is never overwritten)."""
    if len(arguments) != 2:
        print("Usage : python scripts/decrypt_import.py <copie.enc> <fichier de sortie>")
        return 2
    source, target = Path(arguments[0]), Path(arguments[1])
    try:
        key = keys.parse_recovery_key(getpass.getpass("Clé de secours : "))
        data = import_archive.decrypt(source.read_bytes(), key)
        with open(target, "xb") as handle:
            handle.write(data)
    except (ValueError, OSError) as exc:
        print(f"Échec : {exc}")
        return 1
    print(f"Fichier écrit : {target}. Il est en clair : supprimez-le après usage.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
