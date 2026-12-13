"""Canonical JSON and SHA-256 hashes for packages and rubrics (FR-06(a), FR-03).

Canonical JSON uses sorted keys and compact separators, is encoded as UTF-8, and writes
Decimals as their exact text, so "15" and "15.0" hash differently. The same inputs always give
the same bytes, and therefore the same hash.
"""

import hashlib
import json

from pydantic import BaseModel

from app.package.models import FrozenPackage
from app.verification.models import Rubric

_HASH_PREFIX = "sha256:"


def canonical_json(model: BaseModel) -> bytes:
    data = model.model_dump(mode="json")
    text = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return text.encode("utf-8")


def sha256_digest(data: bytes) -> str:
    return _HASH_PREFIX + hashlib.sha256(data).hexdigest()


def package_hash(package: FrozenPackage) -> str:
    """Covers the content, the rubric (with its version) and the prompt version."""
    return sha256_digest(canonical_json(package))


def rubric_fingerprint(rubric: Rubric) -> str:
    """The SHA-256 fingerprint stored when a rubric version is approved (FR-03)."""
    return sha256_digest(canonical_json(rubric))
