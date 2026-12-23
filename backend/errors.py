class AppError(Exception):
    """An expected failure whose message (Vietnamese) is safe to show to the user."""

    status = 400

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.message = message
        if status:
            self.status = status


class UpstreamError(AppError):
    """eBay or AliExpress rejected the request; it definitely had no effect."""

    status = 502

    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


class UpstreamUnknown(UpstreamError):
    """Timeout / 5xx: the request may or may not have taken effect."""
