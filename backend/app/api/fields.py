"""What people type in: kinds of text, shared by several endpoints (SEC-06)."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, StringConstraints

from app.guard.cleaning import clean


class Form(BaseModel):
    """An unknown field is refused. With a typing mistake in a name, the real field would stay empty
    and wipe what was stored, because saving replaces everything.
    """

    model_config = ConfigDict(extra="forbid")


def tidy(value: str) -> str:
    """One line without characters that do not show."""
    return " ".join(clean(value).text.split())


def _needs_text(value: str) -> str:
    if not tidy(value):
        msg = "Please enter some text."
        raise ValueError(msg)
    return value


def _storable(value: str) -> str:
    """Nothing is cleaned here: the scan for injections must see what was really sent."""
    if "\x00" in value:
        msg = "The text contains a character that cannot be stored."
        raise ValueError(msg)
    return value


def _none_if_empty(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


Line = Annotated[
    str, StringConstraints(max_length=200), AfterValidator(_needs_text), AfterValidator(tidy)
]
Paragraphs = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=10_000), AfterValidator(_storable)
]
NEEDS_TEXT = AfterValidator(_needs_text)
NONE_IF_EMPTY = BeforeValidator(_none_if_empty)
