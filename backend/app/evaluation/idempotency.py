"""The idempotency key of an evaluation job (DEC-38, NFR-04, TC-08).

There is one job per (submission, package hash, rubric version, prompt version). A repeated
trigger or a retried job maps to the same key, so the database's unique constraint stops a
duplicate. Each part is prefixed with its length before hashing, so two different sets of parts
can never join into the same string.
"""

import hashlib


def job_key(
    *, submission_id: str, package_hash: str, rubric_version: str, prompt_version: str
) -> str:
    parts = (submission_id, package_hash, rubric_version, prompt_version)
    if any(not part.strip() for part in parts):
        msg = "job key parts cannot be blank"
        raise ValueError(msg)
    framed = "".join(f"{len(part)}:{part};" for part in parts)
    return "job:" + hashlib.sha256(framed.encode("utf-8")).hexdigest()
