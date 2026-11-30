# ECOM Control Tower — основные команды (см. CLAUDE.md)
SHELL := /bin/bash
BACKEND := backend
FRONTEND := frontend
UV := uv --directory $(BACKEND)
COMPOSE := docker compose -f deploy/docker-compose.yml
COMPOSE_DEV := docker compose -f deploy/docker-compose.dev.yml
WORKBOOK ?= tests/fixtures/source/ECOM_Monitor_2026-11-26.xlsx
SOURCES_BOOK ?= tests/fixtures/source/ECOM_sources_PQ_2026-11-26.xlsx
# тесты с PostgreSQL: схема ecom в этой базе пересоздаётся (make dev поднимает базу ecom_test)
TEST_DATABASE_URL ?= postgresql+psycopg://ecom:ecom_dev@localhost:5432/ecom_test
export TEST_DATABASE_URL

.PHONY: help install dev db test test-backend test-frontend e2e lint fixtures samples build up down check

help:
	@echo "make install   — зависимости бэкенда (uv) и фронтенда (npm)"
	@echo "make dev       — postgres + backend (reload) + vite, CONNECTORS_MODE=fixtures"
	@echo "make test      — pytest (включая сверку с Excel) + vitest"
	@echo "make lint      — ruff, mypy, eslint, tsc"
	@echo "make e2e       — Playwright: сквозные сценарии интерфейса (база E2E_DATABASE_URL пересоздаётся)"
	@echo "make db        — поднять только PostgreSQL для разработки и тестов"
	@echo "make fixtures  — пересобрать parquet-фикстуры из $(WORKBOOK)"
	@echo "make samples   — пересобрать папку-образец источников из $(SOURCES_BOOK)"
	@echo "make build     — продакшн-образ"
	@echo "make up        — поднять продакшн (deploy/docker-compose.yml)"
	@echo "make check     — lint + test (то же, что CI)"

install:
	$(UV) sync --frozen
	cd $(FRONTEND) && npm ci --no-audit --no-fund

dev:
	$(COMPOSE_DEV) up

db:
	$(COMPOSE_DEV) up -d db

test: test-backend test-frontend

test-backend:
	$(UV) run pytest

test-frontend:
	cd $(FRONTEND) && npm test

E2E_DATABASE_URL ?= postgresql+psycopg://ecom:ecom_dev@localhost:5432/ecom_e2e
e2e:
	cd $(FRONTEND) && E2E_DATABASE_URL=$(E2E_DATABASE_URL) npm run e2e

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy app scripts tests
	cd $(FRONTEND) && npm run lint

fixtures:
	$(UV) run python scripts/extract_fixtures.py $(WORKBOOK)

samples:
	$(UV) run python scripts/build_source_samples.py $(SOURCES_BOOK)

build:
	$(COMPOSE) build

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

check: lint test
