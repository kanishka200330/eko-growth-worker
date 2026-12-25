"""Exceptions shared by the simulator (the 'outside world') and the worker."""


class ChannelError(Exception):
    """Base class for messaging/channel failures."""


class TransientChannelError(ChannelError):
    """Temporary failure (timeout, rate limit, 5xx). Safe to retry."""


class PermanentChannelError(ChannelError):
    """Will never succeed for this partner/channel (invalid number, not on WhatsApp)."""


class ChannelOutage(TransientChannelError):
    """Provider-wide outage. Retries will keep failing until it ends."""


class CircuitOpenError(ChannelError):
    """Raised by the worker's own circuit breaker: we stopped calling a failing channel."""


class LLMError(Exception):
    """Model call failed or returned output that did not pass validation."""


class StaleDataError(Exception):
    """The data feed is too incomplete to act on safely."""
