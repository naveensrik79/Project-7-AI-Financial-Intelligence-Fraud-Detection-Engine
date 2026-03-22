.PHONY: help install dev-backend dev-frontend dev test lint build seed seed-bulk migrate clean screenshots

PYTHON := python
NODE := node

help:
	@echo "FinShield AI — Development Commands"
	@echo ""
	@echo "  make install        Install all dependencies (backend + frontend)"
	@echo "  make dev            Start both backend and frontend in background"
	@echo "  make dev-backend    Start FastAPI backend (port 8000)"
	@echo "  make dev-frontend   Start Next.js frontend (port 3001)"
	@echo "  make test           Run all backend unit tests"
	@echo "  make lint           Lint frontend (ESLint)"
	@echo "  make build          Build frontend for production"
	@echo "  make migrate        Run Alembic database migrations"
	@echo "  make seed           Seed initial database data"
	@echo "  make seed-bulk      Inject 50k+ transactions into Supabase (bulk)"
	@echo "  make screenshots    Capture all dashboard screenshots via Playwright"
	@echo "  make clean          Remove build artifacts and caches"
	@echo ""

install:
	@echo "Installing backend dependencies..."
	cd backend && pip install -r requirements.txt
	@echo "Installing frontend dependencies..."
	cd frontend && npm install
	@echo "Done."

dev-backend:
	cd backend && uvicorn app.main:app --reload --port 8000 --log-level info

dev-frontend:
	cd frontend && npm run dev

dev:
	@echo "Starting FinShield AI development environment..."
	@echo "Backend:  http://localhost:8000"
	@echo "Frontend: http://localhost:3001"
	@echo "API Docs: http://localhost:8000/docs"
	@$(MAKE) -j2 dev-backend dev-frontend

test:
	cd backend && python -m pytest tests/unit/ -v --tb=short

test-all:
	cd backend && python -m pytest tests/ -v --tb=short

lint:
	cd frontend && npm run lint

build:
	cd frontend && npm run build

migrate:
	cd backend && python -m alembic upgrade head

seed:
	cd backend && python seed.py && python topup_seed.py

seed-bulk:
	@echo "Injecting bulk data into Supabase (50k+ transactions)..."
	cd backend && python scripts/seed_supabase_bulk.py
	@echo "Bulk seed complete."

screenshots:
	@echo "Capturing dashboard screenshots..."
	@command -v node >/dev/null 2>&1 || (echo "Node.js is required" && exit 1)
	node scripts/capture_screenshots.mjs
	@echo "Screenshots saved to docs/screenshots/"

health:
	@curl -s http://localhost:8000/health | python -m json.tool
	@curl -s http://localhost:8000/api/v1/health/detailed | python -m json.tool

clean:
	find backend -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find backend -name "*.pyc" -delete 2>/dev/null || true
	rm -rf frontend/.next frontend/node_modules/.cache 2>/dev/null || true
	@echo "Cleaned."

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down

docker-logs:
	docker compose logs -f
