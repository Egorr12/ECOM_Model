"""Журнал действий (ТЗ, «Аудит»): входы, обновления, изменения настроек и справочников (до/после),
решения, утверждения, выгрузки, снятие блокировок качества. Пароли и ключи сюда не пишутся."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Connection, insert

from app.db import models as m


def audit(
    conn: Connection,
    user: str | None,
    action: str,
    entity: str | None = None,
    entity_id: Any = None,
    before: Any = None,
    after: Any = None,
) -> None:
    conn.execute(
        insert(m.AuditLog).values(
            user=user,
            action=action,
            entity=entity,
            entity_id=None if entity_id is None else str(entity_id),
            before=_json_safe(before),
            after=_json_safe(after),
        )
    )


def _json_safe(v: Any) -> Any:
    """Даты и прочее — в строки, чтобы значение легло в jsonb."""
    return None if v is None else json.loads(json.dumps(v, default=str, ensure_ascii=False))
