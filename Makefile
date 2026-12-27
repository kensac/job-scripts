export PYTHONPATH := src

.PHONY: sync check web web-lint web-types web-test web-build api-client api-compat prose migrations-check lint fmt types coverage test test-par dev-api dev-worker dev-headers testdb-up testdb-down testdb-url corpus profile profile-check schema migrate migration e2e

sync:           ## install exactly the lockfile into .venv (then activate it)
	uv sync --frozen

# The same gates as .github/workflows/ci.yml. Where a gate is more than one
# command it is a target here that CI calls, so the two cannot drift apart.
check:          ## the static gates CI runs: lint, format, types, compile, prose, extension, web, API client (database gates run in CI only)
	$(MAKE) lint ARGS=
	$(MAKE) fmt ARGS=--check
	pyright
	PYTHONPATH=src lint-imports
	python -m compileall -q src
	$(MAKE) prose
	npm --prefix extension ci
	npm --prefix extension run typecheck
	npm --prefix extension run build
	npm --prefix extension test
	$(MAKE) web
	$(MAKE) api-client

API_CLIENT := packages/api-client
# Touched only once `npm ci` succeeds. The directory itself would not do: a
# failed install has already recreated it, newer than the lockfile, and the
# next run would skip the install and build on what it left.
API_CLIENT_INSTALLED := $(API_CLIENT)/node_modules/.installed

# The client's own install. npm links a `file:` dependency without installing
# what the linked package depends on, so a consumer (web/, extension/) builds
# against this directory's node_modules, and this target is what fills it.
$(API_CLIENT_INSTALLED): $(API_CLIENT)/package-lock.json
	npm --prefix $(API_CLIENT) ci
	@touch $@

# web/ compiles the typed API client, and `make api-client` holds that
# client's schema to openapi.json, so web/ typechecks against the client the
# committed contract generates: a response shape the server changed fails
# here rather than in a browser.
#
# The checks run side by side: in order they took 70 s of the CI job, each
# waiting on the one before while cores stood idle. Only the build waits, on
# the type check, because both write .next/types. Where make can keep each
# check's output together (4.0 on) it does; macOS ships 3.81, which cannot.
web: $(API_CLIENT_INSTALLED) ## the web app's gate: install, lint, types, tests, build
	npm --prefix web ci
	$(MAKE) --jobs $(if $(filter output-sync,$(.FEATURES)),--output-sync=target) web-lint web-test web-build

web-lint:
	npm --prefix web run lint

web-types:
	npm --prefix web run typecheck

web-test:
	npm --prefix web test

web-build: web-types
	npm --prefix web run build

# The client gate: its types and tests, and its generated schema equal to
# what the committed openapi.json generates. tests/test_openapi_current.py
# holds openapi.json to the routes, so the two together hold the client to
# the server.
api-client: $(API_CLIENT_INSTALLED) ## the typed API client: types, tests, and generated from openapi.json
	npm --prefix $(API_CLIENT) run check
	@dir=$$(mktemp -d) || exit 1; trap 'rm -rf "$$dir"' EXIT; \
	$(API_CLIENT)/node_modules/.bin/openapi-typescript openapi.json --output "$$dir/schema.ts" || exit 1; \
	cmp -s "$$dir/schema.ts" $(API_CLIENT)/src/schema.ts || { \
	  echo '$(API_CLIENT)/src/schema.ts is stale: run `make schema` and commit it.'; exit 1; }

prose:          ## fail on an em dash anywhere in the repository
	@if git grep -InF -e "—" -e "\\u2014" -- . ':!Makefile' ; then echo "em dash found: write a comma, a colon, or a new sentence"; exit 1; fi

# Applies every migration, then fails if the models describe a schema the
# migrations do not produce. Two heads from parallel branches fail the apply.
# Reads TEST_DATABASE_URL, else this checkout's test container, and refuses a
# database not named like a disposable one.
migrations-check: ## migrations apply and the models match them
	@url="$${TEST_DATABASE_URL:-$(TESTPG_URL)}"; \
	TEST_DATABASE_URL="$$url" python -m core.disposable_db --env TEST_DATABASE_URL || exit 1; \
	DATABASE_URL="$$url" python -m alembic upgrade head || exit 1; \
	DATABASE_URL="$$url" python -m alembic check || { \
	  echo 'The ORM models and the migrations disagree. Write the migration:'; \
	  echo '  make migration m="what changed"'; exit 1; }

# Every Python tree in the repository, so a maintainer tool is held to the
# same rules as the code it reads.
PY_TREES := src tests tools scripts

lint:           ## report lint findings (add ARGS=--fix to apply)
	ruff check $(PY_TREES) $(ARGS)

fmt:            ## format the codebase (ARGS=--check only reports)
	ruff format $(PY_TREES) $(ARGS)

types:          ## type-check what pyrightconfig.json lists: the live code, tests, tools/evaluation
	pyright

coverage:       ## measure test coverage (never gated, see docs/agents)
	PYTHONPATH=src pytest -q tests --cov=src --cov-report=term-missing:skip-covered

test:           ## run the test suite
	npm --prefix extension run build
	npm --prefix extension test
	pytest -q tests

test-par:       ## run the python suite across cores (one database per worker)
	pytest -q -n auto tests

# A breaking change to the contract against API_BASE (docs/api-versioning.md).
# Needs oasdiff on PATH or named by OASDIFF. CI runs it on pull requests,
# where the changelog:breaking-change label lets a deliberate one through.
# The default base is where this branch left main, not main's tip: main may
# since have gained what this branch lacks, which would read as a removal.
OASDIFF ?= oasdiff
API_BASE ?= $(shell git merge-base HEAD origin/main 2>/dev/null)
api-compat:     ## fail on a breaking change to openapi.json against API_BASE (needs oasdiff)
	@test -n "$(API_BASE)" || { echo 'No merge base with origin/main: name one with API_BASE=<revision>.'; exit 2; }
	python -m tools.api_compat --base $(API_BASE) --oasdiff $(OASDIFF) $(ARGS)

# Written through a temporary file, so a failed export leaves the committed
# openapi.json in place rather than an empty one. CI's auto-fix runs this.
schema: $(API_CLIENT_INSTALLED) ## regenerate openapi.json and the API client from it (commit both)
	@out=$$(mktemp) || exit 1; \
	python -m api.export_schema > "$$out" || { rm -f "$$out"; exit 1; }; \
	mv "$$out" openapi.json
	npm --prefix $(API_CLIENT) run generate

migrate:        ## apply migrations to the dev database (production migrates itself on start)
	@$(DEV_DB_GUARD)
	DATABASE_URL="$$JOBTRACKER_DEV_DATABASE_URL" python -m alembic upgrade head

# One test container PER CHECKOUT. A single shared name and port is not a
# nuisance, it is a correctness problem: `docker run --rm --name X` from a
# second worktree replaces the first one's database while its suite is still
# running, and the tests fail as "server closed the connection unexpectedly"
# or as a TRUNCATE against tables that no longer exist. That reads as a flaky
# test rather than as a environment being pulled out from underneath it, and
# four parallel checkouts each diagnosed it separately before anyone noticed
# the common cause - one of them watching a 717-row table become a database
# that did not exist.
#
# Derived from the checkout path rather than a hand-set suffix, so it is stable
# across runs in one worktree, distinct between worktrees, and needs nobody to
# remember to set anything. The port is derived the same way; a collision binds
# loudly instead of silently sharing.
# The NAME carries the checkout's directory so `docker ps` says whose it is -
# four sessions each debugged this separately partly because the containers
# were indistinguishable. Two worktrees with the same basename would collide,
# and that fails loudly on the docker run rather than silently sharing.
TESTPG_NAME := jobtracker-testdb-$(notdir $(CURDIR))
# The PORT is hashed from the full path, because the name alone does not fix
# anything: a second container with a unique name still cannot bind a port the
# first one holds, which is what pushed sessions into hand-picking numbers and
# left one with no published port at all. A 1000-wide range keeps collisions
# unlikely, and a collision binds loudly instead of sharing quietly.
TESTPG_PORT := $(shell echo $$((55000 + 0x$(shell pwd | shasum | cut -c1-6) % 1000)))
TESTPG_URL := postgresql://postgres:test@127.0.0.1:$(TESTPG_PORT)/jobtracker_test

# Local commands reach this checkout's throwaway database and nothing else.
# The application reads DATABASE_URL from its environment only, never from
# .env, and these targets set it from JOBTRACKER_DEV_DATABASE_URL, which
# defaults to the test database above. Production's DSN is
# PRODUCTION_DATABASE_URL in .env, read only by the targets that say
# production: profile and profile-check.
dev-api dev-worker migrate: export JOBTRACKER_DEV_DATABASE_URL := $(or $(JOBTRACKER_DEV_DATABASE_URL),$(TESTPG_URL))
# Refuses any database not named like a disposable one (*_test, *_dev, ...).
DEV_DB_GUARD = python -m core.disposable_db --env JOBTRACKER_DEV_DATABASE_URL --allow-dev

# Idempotent: already up on this checkout's port is nothing to do. A container
# with this name on another port is another checkout's, and the run fails on
# the name rather than sharing it.
testdb-up:      ## docker postgres WITH pgvector for THIS checkout's test suite
	@docker port $(TESTPG_NAME) 5432/tcp 2>/dev/null | grep -q ':$(TESTPG_PORT)$$' || \
	docker run -d --rm --name $(TESTPG_NAME) -p $(TESTPG_PORT):5432 \
	  -e POSTGRES_PASSWORD=test -e POSTGRES_DB=jobtracker_test \
	  pgvector/pgvector:pg18-trixie >/dev/null
	@until docker exec $(TESTPG_NAME) pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; do sleep 1; done
	@echo 'export TEST_DATABASE_URL=$(TESTPG_URL)'

e2e:            ## the compose install end to end: build this checkout's image, run e2e/run.sh
	docker build -f deploy/Dockerfile -t job-scripts-e2e:local .
	docker build -f web/Dockerfile -t job-scripts-e2e-web:local .
	e2e/run.sh

testdb-down:    ## stop this checkout's test database
	docker stop $(TESTPG_NAME) >/dev/null 2>&1 || true

testdb-url:     ## print this checkout's TEST_DATABASE_URL
	@echo 'export TEST_DATABASE_URL=$(TESTPG_URL)' 

# Autogenerate connects to a database to diff the models against it, and bare
# `alembic revision --autogenerate` reads whatever DATABASE_URL the shell
# holds. When .env held production under that name, this was a read of
# production, and the next command in that shell was `alembic upgrade`, which
# is not a read. Generate against the throwaway copy, always.
migration:      ## generate a migration from the models (m="what changed")
	@test -n "$(m)" || { echo 'usage: make migration m="what changed"'; exit 1; }
	DATABASE_URL='$(TESTPG_URL)' alembic upgrade head
	DATABASE_URL='$(TESTPG_URL)' alembic revision --autogenerate -m "$(m)"

# --- dev API ------------------------------------------------------------
# A real API over the generated corpus, so the frontend builds against
# production's measured shapes with no production data or credential:
#
#   make testdb-up && eval "$(make testdb-url)"
#   make corpus
#   make dev-api
#
# The corpus holds five users with overlapping boards, so a screen can be
# checked for showing the right person's rows.
DEV_API_PORT ?= 8000

dev-api:        ## run the API against the dev database (migrates it on start)
	@$(DEV_DB_GUARD)
	DATABASE_URL="$$JOBTRACKER_DEV_DATABASE_URL" JOBTRACKER_SERVICE_TOKEN=dev-token \
	  uvicorn api.app:app --port $(DEV_API_PORT) --reload

dev-worker:     ## run a worker against the dev database
	@$(DEV_DB_GUARD)
	DATABASE_URL="$$JOBTRACKER_DEV_DATABASE_URL" python -m api.worker

dev-headers:    ## print the identity headers a dev client must send
	@echo '# API on http://127.0.0.1:$(DEV_API_PORT). Send:'
	@echo '#   X-Service-Token: dev-token'
	@echo '#   X-User-Sub: <the sub of a user in the corpus>'
	@echo '#   X-User-Email: <their email>'
	@echo '#   X-User-Groups: <a group in JOBTRACKER_ADMIN_GROUPS (default jobtracker-admins)>'
	@echo '# Any authenticated request PROVISIONS a user row if the sub is new,'
	@echo '# so use a sub that already exists in the corpus unless you mean to.'

# --- the generated corpus ------------------------------------------------
# A catalog shaped like production and containing none of it, so the whole
# suite runs on a pull request with no production credential anywhere. The
# shapes are measured, not invented: `make profile` reads production and
# rewrites tests/production_profile.json, and `make profile-check` fails when
# production grows a shape the generator cannot produce. Both are maintainer
# tooling: they read the project's own production database, which only its
# maintainers can reach. Running or deploying an instance never needs them.
#
# The suite builds this on demand, so there is normally nothing to run here.
# It is a target because a dev API over generated data needs no secret at all.

# One line of python, not a backslash-continued block: make passes the
# continuation lines' leading TAB to the shell, and /bin/sh hands it to python
# as an unexpected indent.
corpus:         ## fill TEST_DATABASE_URL with the generated corpus
	@test -n "$$TEST_DATABASE_URL" || { \
	  echo 'TEST_DATABASE_URL is not set. Start a database and export it:'; \
	  echo '  make testdb-up && eval "$$(make testdb-url)"'; exit 1; }
	@test -n "$$APP_ENCRYPTION_KEY" || { \
	  echo 'APP_ENCRYPTION_KEY is not set. The corpus writes REAL ciphertext for'; \
	  echo 'user_oauth_tokens and user_settings, so the paths that decrypt a token'; \
	  echo 'are exercised rather than mocked - which means the API you point at'; \
	  echo 'this database afterwards must hold the same key. Generate one and keep'; \
	  echo 'it for both:'; \
	  echo '  export APP_ENCRYPTION_KEY=$$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")'; \
	  exit 1; }
	@DATABASE_URL="$$TEST_DATABASE_URL" JOBTRACKER_SERVICE_TOKEN=corpus python -c "import tests.corpus as c; [print(f'  {k}: {v}') for k, v in sorted(c.build().items())]"

profile:        ## maintainers only: re-measure the project's production into tests/production_profile.json
	python scripts/measure_profile.py

profile-check:  ## maintainers only: fail if the project's production holds a shape the corpus cannot produce
	python scripts/measure_profile.py --check
