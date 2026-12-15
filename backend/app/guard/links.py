"""Links in the evidence (DEC-83).

A link stays, because nobody could otherwise judge whether a reference is relevant. These parts go:
- a login, search terms and anything after ``#``, which can hold a token or a name. A short ID
  stays, because without it ``youtube.com/watch?v=...`` points nowhere;
- the whole link, if it leads to a person's profile or to the team's own college;
- any known name, team or account inside it, and any key, which ``redaction`` replaces by a label.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final
from urllib.parse import parse_qsl, unquote, urlsplit

MAX_PATH_CHARS: Final = 200
_MAX_DECODINGS: Final = 10
_ID_NAMES: Final = frozenset({"arnumber", "doi", "id", "v"})
_ID: Final = re.compile(r"[\w./:-]{1,64}", re.ASCII)
# A long run of mixed letters and digits opens something: a webhook, a token, a shared document.
KEY: Final = r"(?<![A-Za-z0-9])(?=[A-Za-z]*\d)(?=[a-z0-9]*[A-Z])(?=[A-Z0-9]*[a-z])[A-Za-z0-9]{20,}"
_PROFILE_SITES: Final = frozenset(
    {
        "about.me",
        "behance.net",
        "bsky.app",
        "facebook.com",
        "fb.com",
        "instagram.com",
        "linkedin.com",
        "linktr.ee",
        "orcid.org",
        "t.me",
        "threads.net",
        "twitter.com",
        "wa.me",
        "x.com",
    }
)
# On these sites, github.com/someone and leetcode.com/u/someone are somebody's page.
_ACCOUNT_SITES: Final = frozenset(
    {
        "bitbucket.org",
        "dev.to",
        "devpost.com",
        "gist.github.com",
        "github.com",
        "gitlab.com",
        "hackerrank.com",
        "kaggle.com",
        "leetcode.com",
        "researchgate.net",
        "stackoverflow.com",
    }
)
_PROFILE_FOLDERS: Final = frozenset({"profile", "u", "users"})
_MAIL_SERVICES: Final = frozenset(
    {
        "aol.com",
        "gmail.com",
        "googlemail.com",
        "hotmail.com",
        "icloud.com",
        "live.com",
        "mail.com",
        "msn.com",
        "outlook.com",
        "proton.me",
        "protonmail.com",
        "rediffmail.com",
        "yahoo.com",
        "yahoo.co.in",
        "yahoo.co.uk",
        "yahoo.in",
        "ymail.com",
        "zoho.com",
        "zohomail.in",
    }
)
# In ``hilltop.ac.in`` the last two parts name no one, so the third belongs to the site too.
_SECOND_LEVELS: Final = frozenset({"ac", "co", "edu", "gov", "net", "org", "res"})


@dataclass(frozen=True, slots=True)
class Link:
    """The parts as they were written. ``start`` is ``https://``, ``http://`` or nothing."""

    start: str
    host: str
    port: str
    path: str
    query: str

    @property
    def text(self) -> str:
        return f"{self.start}{self.host}{self.port}{self.path}{self.query}"

    def is_on(self, sites: Iterable[str]) -> bool:
        return _belongs_to(_site_name(self.host), sites)


def decoded(text: str) -> str:
    """``%20`` becomes a space, also when it was encoded more than once (``%2520``)."""
    for _ in range(_MAX_DECODINGS):
        text = unquote(text)
    return text


def read_link(url: str) -> Link | None:
    """Keep the site, the path and a short ID. None if the address makes no sense."""
    url = url.replace("\\", "/")  # as browsers do
    start, mark, _ = url.partition("://")
    try:
        parts = urlsplit(url if mark else f"https://{url}")
        port = parts.port
    except ValueError:
        return None
    host = parts.netloc.rpartition("@")[2].partition(":")[0]
    if not host:
        return None
    ids = [
        f"{name}={value}"
        for name, value in parse_qsl(parts.query)
        if name in _ID_NAMES and _ID.fullmatch(value)
    ]
    return Link(
        start=f"{start}://" if mark else "",
        host=host,
        port=f":{port}" if port else "",
        path=parts.path[:MAX_PATH_CHARS],
        query=f"?{'&'.join(ids)}" if ids else "",
    )


def leads_to_a_person(address: str) -> bool:
    """Whether a decoded address is a profile, or holds one, as addresses of web archives do."""
    parts = [part for part in address.split("/") if part.strip(".") and not part.startswith(";")]
    return any(_is_profile(_site_name(part), parts[i + 1 :]) for i, part in enumerate(parts))


def _is_profile(site: str, path: list[str]) -> bool:
    if _belongs_to(site, _PROFILE_SITES):
        return True
    if site in _ACCOUNT_SITES and len(path) > 1:
        return path[0] in _PROFILE_FOLDERS
    return len(path) == 1 and (site in _ACCOUNT_SITES or path[0].startswith("@"))


def _site_name(host: str) -> str:
    without_login = host.rpartition("@")[2]
    return without_login.partition(":")[0].casefold().removeprefix("www.").rstrip(".")


def _belongs_to(name: str, sites: Iterable[str]) -> bool:
    return any(name == site or name.endswith(f".{site}") for site in sites)


def _mail_site(host: str) -> str | None:
    """``student.hilltop.edu`` belongs to ``hilltop.edu``, ``cse.hilltop.ac.in`` to its college.

    None for a host that names no one, such as ``ac.in``, which every college in India shares.
    """
    parts = host.rstrip(".").split(".")
    is_national = len(parts) > 1 and len(parts[-1]) == 2 and parts[-2] in _SECOND_LEVELS  # noqa: PLR2004
    size = 3 if is_national else 2
    return ".".join(parts[-size:]) if len(parts) >= size and all(parts) else None


def college_sites(emails: Iterable[str]) -> tuple[str, ...]:
    """The sites of the members' own addresses, such as ``hilltop.edu``, without mail services."""
    hosts = (email.rpartition("@")[2].strip().casefold() for email in emails if "@" in email)
    sites = {site for host in hosts if (site := _mail_site(host)) is not None}
    return tuple(sorted(sites - _MAIL_SERVICES))
