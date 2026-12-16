"""The idempotency key of an evaluation job (DEC-38, NFR-04, TC-08).

It records what a job was started for: the submission, the rubric version and the prompt version.
The package is frozen later, by the worker. What stops a second job is the stricter rule of one job
per submission (DEC-73). Each part is prefixed with its length before hashing, so two different
sets of parts can never join into the same string.
"""

import hashlib


def job_key(*, submission_id: str, rubric_version: str, prompt_version: str) -> str:
    parts = (submission_id, rubric_version, prompt_version)
    if any(not part.strip() for part in parts):
        msg = "job key parts cannot be blank"
        raise ValueError(msg)
    framed = "".join(f"{len(part)}:{part};" for part in parts)
    return "job:" + hashlib.sha256(framed.encode("utf-8")).hexdigest()
