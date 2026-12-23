"""Domain errors. main.py turns them into JSON responses with their status_code;
the MCP layer shows message_fr to Claude.
"""

class ServiceError(Exception):
    """Base class for domain errors raised by the services layer."""

    status_code: int = 400

    def __init__(self, message: str, message_fr: str | None = None) -> None:
        super().__init__(message)
        # `message` is what REST returns; `message_fr` is shown to Claude through MCP.
        self.message = message
        self.message_fr = message_fr


class NotFoundError(ServiceError):
    """The requested object does not exist (HTTP 404)."""
    status_code = 404


class ConflictError(ServiceError):
    """The change conflicts with existing data (HTTP 409)."""
    status_code = 409


class ValidationError(ServiceError):
    """The input is invalid for a business rule (HTTP 422)."""
    status_code = 422


NEWER_DATABASE_MESSAGE = (
    "Cette base vient d'une version plus récente de NovaCompte : mettez NovaCompte à jour pour l'ouvrir. "
    "Rien n'a été modifié."
)


class NewerDatabaseError(ConflictError):
    """A database was written by a newer NovaCompte than this one (HTTP 409); it must not be opened."""

    def __init__(self) -> None:
        """Carry the one message shown wherever such a database is met."""
        super().__init__(NEWER_DATABASE_MESSAGE, NEWER_DATABASE_MESSAGE)


UPDATE_BACKUP_MESSAGE = (
    "NovaCompte doit mettre votre base à jour, mais la sauvegarde à faire avant n'a pas pu être écrite. "
    "Libérez de la place sur le disque ou vérifiez le dossier des sauvegardes, puis recommencez. "
    "Rien n'a été modifié."
)


class UpdateBackupError(ServiceError):
    """The copy to make before a schema update could not be written (HTTP 507); the base was not touched."""

    status_code = 507

    def __init__(self) -> None:
        """Carry the one message shown whichever way the database is opened."""
        super().__init__(UPDATE_BACKUP_MESSAGE, UPDATE_BACKUP_MESSAGE)
