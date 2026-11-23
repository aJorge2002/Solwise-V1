"""CRM errors. Routes answer NotFound and Forbidden with 404, show Invalid's message, and say Queued is waiting."""

from __future__ import annotations


class NotFound(Exception):
    """Missing, or not the caller's: the two read the same."""


class Forbidden(Exception):
    """The caller can see it but may not do this. Routes answer 404 as well."""


class Invalid(Exception):
    """A request that cannot be done as asked; the message is shown to the person."""

    def __init__(self, message: str, *, existing_id: int | None = None) -> None:
        super().__init__(message)
        self.existing_id = existing_id


class Queued(Exception):
    """An agent's request is waiting for a member's approval."""

    def __init__(self, approval_id: int) -> None:
        super().__init__(f"Waiting for approval #{approval_id}")
        self.approval_id = approval_id
