"""What the emails say. They name no score and no person: those are shown after signing in."""

from collections.abc import Mapping
from typing import Final

from app.notifications.mail import UnsendableError

_END: Final = "\n\n{site}\n\nThis message was sent automatically by Dual Lens.\n"
TEMPLATES: Final[Mapping[str, tuple[str, str]]] = {
    "results_released": (
        "Results are out: {hackathon}",
        "The results of {hackathon} have been released. Sign in to see yours and the feedback:",
    ),
    "result_corrected": (
        "Your result has changed: {hackathon}",
        "Your result of {hackathon} has been corrected. Sign in to see it:",
    ),
    "review_assigned": (
        "A submission to review: {hackathon}",
        "A submission of {hackathon} has been assigned to you. Sign in to review it:",
    ),
}


def render(template: str, payload: Mapping[str, str], *, site: str) -> tuple[str, str]:
    """The subject and the text. ``site`` is the address of our web page."""
    if template not in TEMPLATES or "hackathon" not in payload:
        msg = "there is no such email, or it names no hackathon"
        raise UnsendableError(msg)
    subject, text = TEMPLATES[template]
    name = " ".join(payload["hackathon"].split())  # on one line, as a subject has to be
    return subject.format(hackathon=name), (text + _END).format(hackathon=name, site=site)
