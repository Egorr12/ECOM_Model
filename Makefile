# ECOM Control Tower — основные команды (см. CLAUDE.md)
SHELL := /bin/bash
BACKEND := backend
FRONTEND := frontend
UV := uv --directory $(BACKEND)
COMPOSE := docker compose -f deploy/docker-compose.yml
COMPOSE_DEV := docker compose -f deploy/docker-compose.dev.yml
WORKBOOK ?= tests/fixtures/source/ECOM_Monitor_2026-11-26.xlsx

.PHONY: help install dev test test-backend test-frontend lint fixtures build up down check

help:
	@echo "make install   — зависимости бэкенда (uv) и фронтенда (npm)"
	@echo "make dev       — postgres + backend (reload) + vite, CONNECTORS_MODE=fixtures"
	@echo "make test      — pytest (включая сверку с Excel) + vitest"
	@echo "make lint      — ruff, mypy, eslint, tsc"
	@echo "make fixtures  — пересобрать parquet-фикстуры из $(WORKBOOK)"
	@echo "make build     — продакшн-образ"
	@echo "make up        — поднять продакшн (deploy/docker-compose.yml)"
	@echo "make check     — lint + test (то же, что CI)"

install:
	$(UV) sync --frozen
	cd $(FRONTEND) && npm ci --no-audit --no-fund

dev:
	$(COMPOSE_DEV) up

test: test-backend test-frontend

test-backend:
	$(UV) run pytest

test-frontend:
	cd $(FRONTEND) && npm test

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy app scripts tests
	cd $(FRONTEND) && npm run lint

fixtures:
	$(UV) run python scripts/extract_fixtures.py $(WORKBOOK)

build:
	$(COMPOSE) build

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

check: lint test
