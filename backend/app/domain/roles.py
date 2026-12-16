"""The four roles (SRS 2, DEC-30). A person can hold several."""

from enum import StrEnum


class Role(StrEnum):
    STUDENT = "STUDENT"
    ORGANIZER = "ORGANIZER"
    JUDGE = "JUDGE"
    ADMINISTRATOR = "ADMINISTRATOR"
