.DEFAULT_GOAL := help
# the container writes ./data and ./state as whoever runs make
export BEA_UID ?= $(shell id -u)
export BEA_GID ?= $(shell id -g)
.PHONY: help install setup update docker docker-state docker-up docker-update docker-down run web node lock clean test lint bench migrate model doctor

help: ## show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

install: ## create the venv and install python deps
	uv sync

setup: install ## interactive first-run setup: writes .env and config.json
	uv run bea --setup

update: ## pull the new version, keeping your prompts, config and memory
	uv run bea --update

doctor: ## check this machine: keys, voice, ears, body, and what to fix
	uv run bea --doctor

docker-state:
	@mkdir -p data state
	@# an install from before state/ keeps its settings and keys
	@test -f state/config.json || cp $$(test -f config.json && echo config.json || echo config.example.json) state/config.json
	@test -f state/.env || { test -f .env && cp .env state/.env || touch state/.env; }
	@chmod 600 state/.env

docker: docker-state ## build the image and run the setup wizard inside it
	docker compose build
	docker compose run --rm setup

docker-up: docker-state ## start the dashboard in docker on http://127.0.0.1:8000
	docker compose up -d
	@echo '  dashboard: http://127.0.0.1:8000'
	@echo '  first run: the setup code is in `docker compose logs bea`'

docker-update: ## pull the new version and restart her on it, keeping your prompts, settings and memory
	@# the ids above are a guess for a first start: she keeps the ones she is running with
	@$(if $(filter file,$(origin BEA_UID)),env -u BEA_UID -u BEA_GID) ./tools/docker-update.sh

docker-down: ## stop the container
	docker compose down

migrate: ## one-shot: move the old json/chroma stores into data/bea.db
	# chromadb is only ever needed to read an old store, so it is fetched for
	# this command instead of living in the lockfile with its 28 dependencies
	uv run --with chromadb python tools/migrate_to_sqlite.py --dry-run
	@echo "--- re-run without --dry-run to apply ---"

run: ## start the engine in CLI mode
	uv run bea

web: node ## build the javascript and start the web dashboard
	uv run bea --web

node: ## install the dashboard and the discord bot (needs node 22.12+)
	uv run bea --install-node

test: ## run the test suite
	uv run pytest -q

lint: ## static checks
	uv run ruff check src tests

bench: ## measure this machine: retrieval, memory, startup, models
	uv run python tools/bench.py

model: ## download the free 3d model and its idle motion into data/ (--all: the whole catalog)
	uv run python tools/fetch_model.py

lock: ## refresh uv.lock after changing dependencies
	uv lock

clean: ## remove the virtual environment and build artifacts
	rm -rf .venv src/web/frontend/dist
