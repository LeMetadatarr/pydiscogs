"""The errors of this package. Errors of ``requests`` are raised as they are."""


class DiscogsError(Exception):
    """Base class of the errors that this package defines."""


class UnreadableReply(DiscogsError):
    """The reply does not hold the fields that Discogs always sends."""
