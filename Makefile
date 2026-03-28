.PHONY: setup run run-dev migrate lint audit test db-up db-down

setup:
	@echo "Setting up Jarvis development environment..."
	python3.13 -m venv .venv
	. .venv/bin/activate && pip install -e ".[dev]"
	cp -n .env.example .env 2>/dev/null || true
	@echo ""
	@echo "Setup complete. Edit .env with your API keys:"
	@echo "  ANTHROPIC_API_KEY, OPENAI_API_KEY, DAILY_API_KEY, GITHUB_TOKEN, APP_SECRET"
	@echo ""
	@echo "For local PostgreSQL: make db-up"

run:
	. .venv/bin/activate && python -m server.main

run-dev:
	. .venv/bin/activate && LOG_LEVEL=debug python -m server.main

migrate:
	. .venv/bin/activate && python -m server.db.migrate

lint:
	. .venv/bin/activate && ruff check .

audit:
	. .venv/bin/activate && pip-audit

test:
	. .venv/bin/activate && pytest

db-up:
	docker run -d --name jarvis-pg \
		-e POSTGRES_DB=jarvis \
		-e POSTGRES_PASSWORD=localdev \
		-p 5432:5432 \
		postgres:16
	@echo "DATABASE_URL=postgresql://postgres:localdev@localhost:5432/jarvis"

db-down:
	docker stop jarvis-pg && docker rm jarvis-pg
