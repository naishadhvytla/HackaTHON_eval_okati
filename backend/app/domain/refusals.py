"""Why something is not done. The API shows both messages to the person (SRS 6.3)."""


class RefusedError(ValueError):
    """It does not fit the present situation, such as after the deadline. The API answers 409.

    ``fields`` names those that are to blame, so that the web page can mark them.
    """

    def __init__(self, message: str, *, fields: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.fields = fields


class NoAccessError(LookupError):
    """It does not exist, or it belongs to someone else. The API answers 403 for both (TC-02).

    Telling them apart would show a stranger which IDs exist.
    """
