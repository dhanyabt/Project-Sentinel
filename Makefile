COMPOSE_FILE := infra/docker-compose.yml

.PHONY: help up down restart logs ps build test lint seed demo clean

help:
	@echo "Sentra AI Targets:"
	@echo "  make up       - Build and start the full stack with docker compose"
	@echo "  make down     - Stop and remove containers"
	@echo "  make logs     - Tail logs from core Sentra services"
	@echo "  make build    - Build all Docker images"
	@echo "  make test     - Run unit & integration tests across services"
	@echo "  make lint     - Run Python and TypeScript checks"
	@echo "  make seed     - Seed initial runbooks, RCA docs, and deployment records"
	@echo "  make demo     - Run end-to-end fault injection + drift demo script"

up:
	docker compose -f $(COMPOSE_FILE) --env-file .env up -d --build

down:
	docker compose -f $(COMPOSE_FILE) down

restart:
	docker compose -f $(COMPOSE_FILE) restart

logs:
	docker compose -f $(COMPOSE_FILE) logs -f demo-app ml-worker backend dashboard

ps:
	docker compose -f $(COMPOSE_FILE) ps

build:
	docker compose -f $(COMPOSE_FILE) build

seed:
	python scripts/seed_data.py

demo:
	python scripts/demo.py

test:
	pytest demo-app/tests -v
	pytest ml-worker/tests -v
	pytest backend/tests -v

lint:
	ruff check demo-app ml-worker backend scripts
	cd dashboard && npm run build

clean:
	docker compose -f $(COMPOSE_FILE) down -v --remove-orphans
