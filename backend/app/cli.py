"""Командная строка: python -m app.cli <команда>.

Этап 0: каркас команд. Реальная логика появляется на этапах, указанных в справке.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from app.config import get_settings

NOT_READY_EXIT = 2


def _not_ready(stage: int) -> Callable[[argparse.Namespace], int]:
    def run(_: argparse.Namespace) -> int:
        print(f"Команда ещё не реализована: появится на этапе {stage}.", file=sys.stderr)
        return NOT_READY_EXIT

    return run


def check_connections(_: argparse.Namespace) -> int:
    """Этап 0: показывает, что задано в конфигурации. Соединения проверяются с этапов 2–3."""
    s = get_settings()
    items = {
        "БД приложения (DATABASE_URL)": bool(s.database_url),
        "КХД green_cos_db (DWH_URL)": s.dwh_url is not None,
        "Ozon (OZON_CLIENT_ID + OZON_API_KEY)": s.ozon_client_id is not None and s.ozon_api_key is not None,
        "ЯМ (YM_API_KEY + YM_BUSINESS_ID + YM_CAMPAIGN_ID)": (
            s.ym_api_key is not None and bool(s.ym_business_id) and bool(s.ym_campaign_id)
        ),
        "Папка выгрузок МП (DIR_MP_EXPORTS)": s.dir_mp_exports is not None,
        "Папка выгрузок 1С (DIR_1C_EXPORTS)": s.dir_1c_exports is not None,
        "Папка остатков ФФ (DIR_FF_EXPORTS)": s.dir_ff_exports is not None,
        "Справочник SKU (FILE_SKU_REF)": s.file_sku_ref is not None,
    }
    print(f"Режим коннекторов: {s.connectors_mode.value}")
    for name, ok in items.items():
        print(f"  {'задано ' if ok else 'НЕ ЗАДАНО'}  {name}")
    print("Проверка самих соединений появится на этапах 2–3.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="ECOM Control Tower")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("check-connections", help="КХД, API, папки — каждое OK/ошибка").set_defaults(
        func=check_connections
    )

    imp = sub.add_parser("import-excel", help="справочники, параметры и план из ECOM_Монитор.xlsx (этап 2)")
    imp.add_argument("path")
    imp.set_defaults(func=_not_ready(2))

    ref = sub.add_parser("refresh", help="запустить обновление снапшота (этап 2)")
    ref.add_argument("--wait", action="store_true")
    ref.add_argument("--recalc-only", action="store_true")
    ref.set_defaults(func=_not_ready(2))

    usr = sub.add_parser("create-user", help="создать пользователя (этап 4)")
    usr.add_argument("--login", required=True)
    usr.add_argument("--role", choices=["viewer", "planner", "admin"], required=True)
    usr.set_defaults(func=_not_ready(4))
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    func: Callable[[argparse.Namespace], int] = args.func
    return func(args)


if __name__ == "__main__":
    raise SystemExit(main())
