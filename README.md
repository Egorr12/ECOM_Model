# ECOM Control Tower

Веб-приложение мониторинга запасов ECOM: заменяет ежедневную работу в `ECOM_Монитор.xlsx`
(остатки, поставки, DOS, потребность, очереди FBS и пополнения, баланс ЦС).

- ТЗ: [`docs/SPEC.md`](docs/SPEC.md); эталонная логика: [`docs/ECOM_Monitor_PowerQuery.m`](docs/ECOM_Monitor_PowerQuery.m)
- Правила разработки: [`CLAUDE.md`](CLAUDE.md); отчёты по этапам: [`docs/reports/`](docs/reports/)
- Открытые вопросы: [`docs/open_questions.md`](docs/open_questions.md)

## Быстрый старт (разработка)

```bash
make install   # uv sync + npm ci
make test      # pytest + vitest
make lint      # ruff, mypy, eslint, tsc
make dev       # docker compose: postgres + backend + vite (CONNECTORS_MODE=fixtures)
make e2e       # Playwright: вход → Пульт → FBS → утверждение (база ecom_e2e пересоздаётся)
```

Первый вход в dev-окружении:

```bash
docker compose -f deploy/docker-compose.dev.yml exec backend uv run python -m app.cli import-excel tests/fixtures/source/ECOM_Monitor_2026-11-26.xlsx
docker compose -f deploy/docker-compose.dev.yml exec backend uv run python -m app.cli create-user --login admin --role admin
docker compose -f deploy/docker-compose.dev.yml exec backend uv run python -m app.cli refresh
```

Бэкенд: http://localhost:8080/api/docs, фронтенд (dev): http://localhost:5173.

## Развёртывание

См. раздел «Развёртывание и подключения» ТЗ. Кратко (Linux + Docker):

```bash
cp deploy/.env.example deploy/.env && chmod 600 deploy/.env   # заполнить секреты
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml exec app python -m app.cli check-connections
```
