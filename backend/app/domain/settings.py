"""The settings that an administrator can change while the system runs (UC-13, DEC-35)."""

from enum import StrEnum


class Setting(StrEnum):
    """Each value is the name of a field of ``app.db.configuration.Configuration``."""

    AUTO_FINALIZATION = "auto_finalization_enabled"
    GAP_LIMIT = "criterion_gap_limit"
    SPOT_CHECK_SHARE = "spot_check_share"
    MAX_ATTEMPTS = "llm_max_attempts"
