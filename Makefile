# Finsight local commands (Docker via Colima).
API=apps/api
WEB=apps/web
ENV=set -a && . ./.env && set +a && export PYTHONPATH=$(CURDIR)/$(API)/src

db:            ## start Postgres
	docker compose up -d db

migrate: db    ## apply migrations + seed
	$(ENV) && cd $(API) && .venv/bin/alembic upgrade head && .venv/bin/finsight seed

password:      ## set or change the Finsight password (signs out all sessions)
	$(ENV) && cd $(API) && .venv/bin/finsight set-password

api:           ## run the API on :8000
	$(ENV) && cd $(API) && .venv/bin/uvicorn finsight.main:app --reload --host 127.0.0.1 --port 8000

web:           ## run the web app on :3000
	cd $(WEB) && pnpm dev

test: db       ## backend tests (scenarios S1-S8, security) + type check
	cd $(API) && .venv/bin/pytest -q -p no:warnings && .venv/bin/ruff check src tests
	cd $(WEB) && npx tsc --noEmit

verify:        ## G2 gate: every local check (tests, properties, scans, UAT, coverage) with evidence kept
	scripts/verify.sh

check:         ## read-only ledger invariant audit on the dev database
	$(ENV) && cd $(API) && .venv/bin/finsight check

up:            ## full stack in Docker (web, api, db)
	docker compose up -d --build

.PHONY: db migrate password api web test verify check up

samples-inspect: ## real samples: structure dump for parser authoring (redacted; local only)
	cd $(API) && PYTHONPATH=src .venv/bin/finsight samples inspect

samples-truth:   ## real samples: draft ground truth for FILE=data/samples/... (owner verifies it)
	cd $(API) && PYTHONPATH=src .venv/bin/finsight samples truth "$(abspath $(FILE))"

samples-check:   ## real samples: validate parsers on owner documents; counts-only report as evidence
	cd $(API) && PYTHONPATH=src .venv/bin/finsight samples check --out "$(CURDIR)/docs/qa/evidence/phase-2/real-samples.txt"

worker:        ## run the document-extraction worker (needed for uploads when not using make up)
	$(ENV) && cd $(API) && .venv/bin/finsight worker

dev-prepare:   ## back up, migrate and seed YOUR dev database (asks first; never resets data)
	scripts/dev-prepare.sh
