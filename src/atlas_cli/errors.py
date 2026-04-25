class AtlasError(Exception):
    pass


class AuthError(AtlasError):
    """No valid session — the user needs to log in via Chrome."""


class NotFoundError(AtlasError):
    """Atlas returned 404 for the requested resource."""
