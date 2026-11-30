"""Командная строка: python -m app.cli <команда>."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from app.config import get_settings

NOT_READY_EXIT = 2


def _not_ready(stage: int) -> Callable[[argparse.Namespace], int]:
    def run(_: argparse.Namespace) -> int:
        print(f"Команда ещё не реализована: появится на этапе {stage}.", file=sys.stderr)
        return NOT_READY_EXIT

    return run


def check_connections(_: argparse.Namespace) -> int:
    """БД приложения, папки и файлы источников; API и КХД — с этапа 3."""
    from sqlalchemy import text

    from app.connectors.registry import source_path
    from app.pipeline.config import source_config

    s = get_settings()
    ok = True
    print(f"Режим коннекторов: {s.connectors_mode.value}")
    values: dict[str, object] = {}
    if s.database_url:
        try:
            from app.db.session import get_engine
            from app.db.store import read_settings

            with get_engine().connect() as conn:
                conn.execute(text("select 1"))
                values = read_settings(conn)
            print("  OK      БД приложения")
        except Exception as e:
            ok = False
            print(f"  ОШИБКА  БД приложения: {e.__class__.__name__}: {e}")
    else:
        ok = False
        print("  ОШИБКА  БД приложения: DATABASE_URL не задан")
    cfg = source_config(s, values)
    for spec in cfg.enabled():
        if spec.group != "file" or spec.code in cfg.db_variants:
            continue
        try:
            path = source_path(spec, cfg)
            state = "OK     " if path.is_file() else "НЕТ    "
            ok &= path.is_file()
            print(f"  {state} {spec.title}: {path}")
        except Exception as e:
            ok = False
            print(f"  ОШИБКА  {spec.title}: {e}")
    if cfg.fixtures_mode:
        print("  —       API Ozon / ЯМ и КХД: режим fixtures, живые подключения не проверяются")
    elif cfg.live is not None:
        for name, good, msg in check_live(cfg.live):
            ok &= good
            print(f"  {'OK     ' if good else 'ОШИБКА '} {name}: {msg}")
    return 0 if ok else 1


def check_live(ctx: Any) -> list[tuple[str, bool, str]]:
    """Короткий запрос к каждому живому источнику: Ozon, ЯМ, КХД. Ошибки — текстом, без ключей."""
    from app.connectors import ozon_api, ym_api

    checks: list[tuple[str, Callable[[], str]]] = [
        ("API Ozon", lambda: _with(ctx.ozon(), ozon_api.ping)),
        ("API Яндекс Маркета", lambda: _with(ctx.ym(), lambda c: ym_api.ping(c, ctx.campaign()))),
        ("КХД green_cos_db", lambda: ctx.dwh().ping()),
    ]
    out = []
    for name, fn in checks:
        try:
            out.append((name, True, fn()))
        except Exception as e:
            out.append((name, False, str(e)))
    return out


def _with(client: Any, fn: Callable[[Any], str]) -> str:
    with client as c:
        return fn(c)


def import_excel(args: argparse.Namespace) -> int:
    from app.db.session import get_engine
    from app.importer import import_excel as do_import

    with get_engine().begin() as conn:
        summary = do_import(conn, Path(args.path), user=args.user)
    print(f"Параметров: {len(summary.settings)}")
    for name, n in summary.refs.items():
        print(f"Справочник {name}: {n} строк")
    print(f"План: версия {summary.plan_version_id}, строк {summary.plan_rows}, месяцы {', '.join(summary.plan_months)}")
    for w in summary.warnings:
        print(f"Предупреждение: {w}")
    return 0


def refresh(args: argparse.Namespace) -> int:
    from app.db.session import get_engine
    from app.db.store import read_settings
    from app.pipeline.config import source_config
    from app.pipeline.refresh import RefreshBusyError, RefreshOptions
    from app.pipeline.refresh import refresh as do_refresh

    engine = get_engine()
    with engine.connect() as conn:
        cfg = source_config(get_settings(), read_settings(conn))
    opts = RefreshOptions(
        trigger="recalc" if args.recalc_only else "manual",
        sources=args.sources.split(",") if args.sources else None,
        recalc_only=args.recalc_only,
        user=args.user,
    )
    try:
        sid = do_refresh(engine, cfg, opts)
    except RefreshBusyError as e:
        print(str(e), file=sys.stderr)
        return 3
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db import models as m

    with Session(engine) as session:
        snap = session.get_one(m.Snapshot, sid)
        loads = session.scalars(
            select(m.SourceLoad).where(m.SourceLoad.snapshot_id == sid).order_by(m.SourceLoad.id)
        ).all()
    print(f"Снапшот {sid}: {snap.status}")
    for ld in loads:
        copied = f" (из снапшота {ld.copied_from_snapshot_id})" if ld.copied_from_snapshot_id else ""
        print(f"  {ld.source_code:14} {ld.status:8} строк {ld.rows:6}{copied} {ld.error_text or ''}")
    if snap.error_text:
        print(f"Ошибка: {snap.error_text}", file=sys.stderr)
    return 0 if snap.status in ("ok", "partial") else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="ECOM Control Tower")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("check-connections", help="БД, папки и файлы источников — каждое OK/ошибка").set_defaults(
        func=check_connections
    )

    imp = sub.add_parser("import-excel", help="параметры, справочники и план из ECOM_Монитор.xlsx")
    imp.add_argument("path")
    imp.add_argument("--user", default="cli")
    imp.set_defaults(func=import_excel)

    ref = sub.add_parser("refresh", help="обновить снапшот (синхронно)")
    ref.add_argument("--wait", action="store_true", help="для совместимости с ТЗ: обновление всегда синхронное")
    ref.add_argument("--recalc-only", action="store_true", help="пересчёт на данных прошлого снапшота")
    ref.add_argument("--sources", help="коды источников через запятую (по умолчанию — все)")
    ref.add_argument("--user", default="cli")
    ref.set_defaults(func=refresh)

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
