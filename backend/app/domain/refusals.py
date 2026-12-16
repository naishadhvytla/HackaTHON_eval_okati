"""Why something is not done. The API shows the message to the person (SRS 6.3)."""


class RefusedError(ValueError):
    """It does not fit the present situation, such as after the deadline. The API answers 409.

    ``fields`` names those that are to blame, so that the web page can mark them.
    """

    def __init__(self, message: str, *, fields: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.fields = fields


class WrongInputError(ValueError):
    """One field does not fit what is stored, such as a score above the maximum. The API answers
    422.
    """

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


class NoAccessError(LookupError):
    """It does not exist, or it belongs to someone else. The API answers 403 for both (TC-02).

    Telling them apart would show a stranger which IDs exist.
    """
