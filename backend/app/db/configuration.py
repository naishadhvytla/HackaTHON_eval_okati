"""Settings that an administrator can change while the system runs (UC-13, DEC-35).

The environment gives the defaults. A change is a new row in ``config_changes`` with its reason, and
the latest row counts. The worker reads the settings for each job, so a change never touches a job
that is already running. Secrets, the models and the threshold of 5.00 marks are not here: they
cannot be changed this way.
"""

import logging
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import func, insert, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import benchmark_runs, config_changes
from app.domain.refusals import RefusedError, WrongInputError
from app.domain.roles import Role
from app.domain.settings import Setting
from app.evaluation.retry import MAX_ATTEMPTS
from app.verification.scoring import DEFAULT_GAP_LIMIT, check_gap_limit

logger = logging.getLogger("dual_lens.configuration")
_LOCK_KEY: Final = 0x636F6E666967  # "config"
_SHARE: Final = re.compile(r"[01](\.[0-9]{1,4})?")


@dataclass(frozen=True, slots=True)
class Configuration:
    auto_finalization_enabled: bool = False
    criterion_gap_limit: Decimal = DEFAULT_GAP_LIMIT
    spot_check_share: Decimal = Decimal("0.10")
    llm_max_attempts: int = MAX_ATTEMPTS

    def text(self, setting: Setting) -> str:
        return str(getattr(self, setting.value)).lower()


def parse(setting: Setting, value: str) -> bool | int | Decimal:
    """ValueError, with a message for the person, if the setting cannot have this value."""
    if setting is Setting.AUTO_FINALIZATION:
        if value not in {"true", "false"}:
            msg = "Enter true or false."
            raise ValueError(msg)
        return value == "true"
    if setting is Setting.MAX_ATTEMPTS:
        if value not in {str(number) for number in range(1, MAX_ATTEMPTS + 1)}:
            msg = f"Enter a number from 1 to {MAX_ATTEMPTS}."
            raise ValueError(msg)
        return int(value)
    if _SHARE.fullmatch(value) is None or Decimal(value) > 1:
        msg = "Enter a share from 0 to 1, such as 0.25."
        raise ValueError(msg)
    share = Decimal(value)
    if setting is Setting.GAP_LIMIT:
        check_gap_limit(share)
    elif share == 0:
        msg = "The spot check cannot be switched off. Enter a share above 0."
        raise ValueError(msg)
    return share


async def latest_changes(connection: AsyncConnection) -> Mapping[Setting, Any]:
    found = await connection.execute(
        select(config_changes)
        .ext(distinct_on(config_changes.c.key))
        .order_by(config_changes.c.key, config_changes.c.changed_at.desc())
    )
    return {Setting(row.key): row for row in found}


async def load_configuration(
    connection: AsyncConnection, defaults: Configuration, models: tuple[str, str]
) -> Configuration:
    """What counts now. Automatic finalization needs an accepted benchmark of exactly these models,
    wherever it was switched on, and also if the models have changed since.
    """
    changes = await latest_changes(connection)
    values: dict[str, Any] = {
        setting.value: parse(setting, row.new_value) for setting, row in changes.items()
    }
    present = replace(defaults, **values)
    if present.auto_finalization_enabled and not await is_benchmarked(connection, models):
        logger.warning("automatic finalization is off: no accepted benchmark of these models")
        return replace(present, auto_finalization_enabled=False)
    return present


async def is_benchmarked(connection: AsyncConnection, models: tuple[str, str]) -> bool:
    found = await connection.execute(
        select(benchmark_runs.c.id)
        .where(benchmark_runs.c.model_a == models[0], benchmark_runs.c.model_b == models[1])
        .where(benchmark_runs.c.accepted)
        .limit(1)
    )
    return found.first() is not None


async def change_setting(  # noqa: PLR0913 - which setting, to what, why, by whom and when
    connection: AsyncConnection,
    setting: Setting,
    value: str,
    *,
    justification: str,
    administrator_id: uuid.UUID,
    defaults: Configuration,
    models: tuple[str, str],
    now: datetime,
) -> None:
    try:
        wanted = parse(setting, value)
    except ValueError as exc:
        raise WrongInputError("value", str(exc)) from None
    await connection.execute(select(func.pg_advisory_xact_lock(_LOCK_KEY)))
    row = (await latest_changes(connection)).get(setting)
    old = defaults.text(setting) if row is None else row.new_value
    if wanted == parse(setting, old):
        msg = "The setting is the same already."
        raise RefusedError(msg)
    is_turned_on = setting is Setting.AUTO_FINALIZATION and wanted is True
    if is_turned_on and not await is_benchmarked(connection, models):
        msg = "This needs an accepted benchmark of the present models first."
        raise RefusedError(msg)
    await connection.execute(
        insert(config_changes).values(
            key=setting.value,
            old_value=old,
            new_value=value,
            justification=justification,
            changed_by=administrator_id,
        )
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(administrator_id),
        actor_role=Role.ADMINISTRATOR.value,
        action="setting.changed",
        entity_type="setting",
        entity_id=setting.value,
        details={"old": old, "new": value},
    )
