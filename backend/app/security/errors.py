"""Internal authentication failures; HTTP status/envelope mapping is a separate contract."""


class AuthenticationError(Exception):
    """Base class for safe, token-free authentication failures."""


class MissingAccessToken(AuthenticationError):
    def __init__(self):
        super().__init__("An access token is required.")


class InvalidAccessToken(AuthenticationError):
    def __init__(self):
        super().__init__("The access token is invalid.")


class AuthenticationUnavailable(AuthenticationError):
    def __init__(self):
        super().__init__("Authentication keys are temporarily unavailable.")
