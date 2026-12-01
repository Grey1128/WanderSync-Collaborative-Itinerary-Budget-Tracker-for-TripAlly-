class DomainError(Exception):
    """A business rule was violated."""


class NotFound(DomainError):
    pass


class Forbidden(DomainError):
    pass


class FXUnavailable(DomainError):
    """No live or cached rate exists for the requested pair."""
