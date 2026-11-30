"""Командная строка: python -m app.cli <команда>."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from app.config import get_settings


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


def create_user(args: argparse.Namespace) -> int:
    import getpass

    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.audit import audit
    from app.auth import hash_password
    from app.db import models as m
    from app.db.session import get_engine

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Пароль: ")
        if password != getpass.getpass("Ещё раз: "):
            print("Пароли не совпадают", file=sys.stderr)
            return 1
    try:
        ph = hash_password(password)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    engine = get_engine()
    with Session(engine) as s:
        u = s.scalar(select(m.AppUser).where(m.AppUser.login == args.login))
        created = u is None
        if u is None:
            u = m.AppUser(login=args.login, name=args.name, role=args.role, password_hash=ph, active=True)
            s.add(u)
        else:
            u.role, u.password_hash, u.active = args.role, ph, True
            if args.name:
                u.name = args.name
        s.commit()
        uid = u.id
    with engine.begin() as conn:
        audit(conn, "cli", "user_create" if created else "user_update", "app_user", uid,
              after={"login": args.login, "role": args.role})  # fmt: skip
    print(f"Пользователь {args.login} {'создан' if created else 'обновлён'}: роль {args.role}")
    return 0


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

    usr = sub.add_parser("create-user", help="создать пользователя или сменить ему роль и пароль")
    usr.add_argument("--login", required=True)
    usr.add_argument("--role", choices=["viewer", "planner", "admin"], required=True)
    usr.add_argument("--name")
    usr.add_argument(
        "--password-stdin", action="store_true", help="прочитать пароль из stdin (иначе — запрос в терминале)"
    )
    usr.set_defaults(func=create_user)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    func: Callable[[argparse.Namespace], int] = args.func
    return func(args)


if __name__ == "__main__":
    raise SystemExit(main())
