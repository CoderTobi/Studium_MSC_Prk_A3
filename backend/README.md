# Backend

FastAPI backend of the AI supported shopping list. It implements
[`api/openapi.yaml`](../api/openapi.yaml) and stores the items in Firestore following
[`database.md`](../database.md).

**Current state**

| Part | State |
|---|---|
| Items API + Firestore | done |
| Error format, request IDs, CORS, rate limiting, body size limit | done |
| `POST /recommendations` + Ollama | done: prompt validation, injection check, Ollama call, response parsing, rate limit |
| Firebase token verification | done, can be turned off for testing (`AUTH_DISABLED=false`) |

## Setup

```bash
cd backend
uv sync                      # creates .venv from uv.lock
cp .env.example .env         # then adjust
```

Recommendations need [Ollama](https://ollama.com) on the host OS (not in Docker)
with the configured model pulled:

```bash
ollama pull llama3.2         # or whatever OLLAMA_MODEL is set to
```

From inside a container, Ollama is reached via `host.docker.internal`. On a Linux host,
Ollama listens on `127.0.0.1` only by default, so start it with `OLLAMA_HOST=0.0.0.0`
to make it reachable from containers.

Firestore access needs a service account key:
Firebase console → Project settings → Service accounts → *Generate new private key*.
Save it as `backend/secrets/firebase-service-account.json`. The `secrets/` folder is
gitignored, never commit the key.

No schema setup is needed in Firestore. The `users/{uid}` document and its `items`
subcollection are created with the first item, and no composite indexes are required.

## Run

```bash
uv run --env-file .env uvicorn shopping_list.main:create_app --factory --reload --port 8000
```

Then try it out. Without a Firebase ID token this only works in debug mode
(`AUTH_DISABLED=true` in `.env`), where everything without a token belongs to
`debug-user`:

```bash
curl localhost:8000/api/v1/health
curl -X POST localhost:8000/api/v1/items -H 'Content-Type: application/json' -d '{"name":"Milk"}'
curl localhost:8000/api/v1/items
curl -X POST localhost:8000/api/v1/recommendations -H 'Content-Type: application/json' \
  -d '{"prompt":"Spaghetti bolognese for four people"}'
```

To act as another user in debug mode, send any JWT-shaped token whose payload has a
`sub` claim. The signature isn't checked:

```bash
TOKEN="e30.$(printf '{"sub":"alice"}' | base64 | tr '+/' '-_' | tr -d '=').x"
curl localhost:8000/api/v1/items -H "Authorization: Bearer $TOKEN"
```

## Health and metrics

`GET /api/v1/health` needs no token and always answers `200` while the backend is running,
even if Ollama is down, because Docker and Cloud Run use it as health probe.

| Field | Meaning |
|---|---|
| `uptimeSeconds` | Seconds since the backend started |
| `ai.enabled` | `false` if the AI is turned off with `AI_DISABLED=true`. The frontend shows the AI card only if this is `true` |
| `ai.available` | Ollama is reachable and has the model `OLLAMA_MODEL`. Checked at most every 10 s without running the model; `null` if there is no result yet, `false` without a check if the AI is disabled |
| `ai.latencyMs` | Duration of the last AI call and average of the last 100, including timeouts but not calls that Ollama refused or answered with an HTTP error |
| `ai.tokens` | Prompt, output and total tokens of all AI calls since the backend started |
| `ai.errorRate` | Share of the last 100 AI calls that failed (0 to 1) |

Latency and error rate are `null` until the first AI call. The metrics are kept in memory
and reset when the backend restarts.

## Authentication

With `AUTH_DISABLED=false` (the default) every endpoint except `/health` needs the
signed-in user's Firebase ID token as `Authorization: Bearer <token>`. The frontend
gets it from the Firebase JS SDK (`user.getIdToken()`). `auth.FirebaseTokenAuthenticator`
runs the checks that Firebase documents for
[verifying ID tokens](https://firebase.google.com/docs/auth/admin/verify-id-tokens):

* RS256 signature by one of Google's public keys (fetched from `www.googleapis.com` and
  cached as long as its `Cache-Control` header allows)
* `exp` in the future, `iat` and `auth_time` in the past (10 s clock skew allowed)
* `aud` is the project ID and `iss` is `https://securetoken.google.com/<project ID>`
* `sub` is a valid uid, and it becomes the user's identity

The project ID is `GOOGLE_CLOUD_PROJECT`, or the project of the service account key if
that is unset. If neither is available, the backend refuses to start. Every failed check
gives `401 UNAUTHENTICATED` and logs a short reason, never the token itself. If Google's
keys can't be fetched and none are cached, requests fail with `500 INTERNAL_ERROR`
instead of a misleading 401.

The checks use `google-auth`, which the Firestore client already depends on, so no new
packages are needed. The Firebase Admin SDK would pull in many more. Revoked tokens are
not detected, because that would need an extra call to Firebase on every request. A
revoked token stays valid until it expires (at most one hour).

## Tests and linting

```bash
uv run pytest --cov                                    # fails below 80 % coverage
uv run ruff check . && uv run ruff format --check .
uvx bandit -r src
```

The same checks run in the GitHub Actions pipeline
([`.github/workflows/backend.yml`](../.github/workflows/backend.yml)) on every PR into
`develop`/`main`, on pushes to them and on release tags (`v1.2.3` on `main`): linting and formatting, unit
tests with coverage (test report as check run, coverage in the job summary) and a security
check (Bandit, gitleaks, pip-audit). If all of them pass, the **build** job builds the
Docker image and smoke-tests it (`/health` answers, requests without token get 401). 

The API tests use an in-memory repository. The Firestore integration tests in
`tests/test_firestore_repository.py` only run when `FIRESTORE_EMULATOR_HOST` points to a
running Firestore emulator; otherwise they are skipped.

## Evaluating a test suite

[`evaluation/evaluate_suite.py`](evaluation/evaluate_suite.py) measures the unit tests
that are currently in `tests/`, to compare test suites with each other:

```bash
uv run python evaluation/evaluate_suite.py --label A                  # about 3 min on 16 cores
uv run python evaluation/evaluate_suite.py --label A --skip-mutation  # only the fast metrics
```

To measure another suite, replace the content of `tests/` and use another label. The full
run saves `evaluation/results/suite-<label>.json`. Needs Linux or macOS (the dev container
works).

| Metric | Definition |
|---|---|
| Number of tests | Test cases collected by pytest, every parameter set counts |
| Failed tests | `failed` (test failed) and `errors` (setup or teardown failed). Test modules that can't be imported are counted separately, their tests are unknown |
| Line / branch coverage | Measured separately; the total of `pytest --cov` mixes both |
| Mutation score | (killed + timeout) / all mutants. Mutants in code that no test reaches count as not detected |

The mutation score comes from [mutmut](https://mutmut.readthedocs.io): it makes small
changes to the source code (mutants) and checks whether a test fails.

- Compare only results with the same `src_hash`, i.e. measured on the same source code.
- `repository.py` is excluded from coverage and mutation, because it needs the Firestore
  emulator. Its tests are always skipped here.
- mutmut only works if all tests pass, so failed tests are left out of the mutation run.
- mutmut doesn't mutate code outside of functions (e.g. constants) and functions with a
  decorator, such as the endpoints in `routers/`.
- `--keep-workdir` keeps the temporary copy. Run `mutmut browse` in it (with this `.venv`)
  to see which mutants survived.
- 100 % is not reachable: some mutants don't change the behaviour. The ones that survive our
  suite are listed and explained in
  [`evaluation/surviving-mutants.md`](evaluation/surviving-mutants.md).

## Release
On pushes to `develop`/`main` and on release tags (not on PRs) it is published to GHCR as
`ghcr.io/codertobi/shopping-list-backend`, tagged with the branch name and `sha-<commit>`.
A release tag `v1.2.3` also gives `1.2.3`, `1.2`, `1` and `latest`. The tag must point to
a commit on `main`, otherwise the build fails.

```bash
git tag v1.0.0 && git push origin v1.0.0                  # release the current main
docker pull ghcr.io/codertobi/shopping-list-backend:latest   # newest release
docker pull ghcr.io/codertobi/shopping-list-backend:develop  # current develop
```

### Deployment Job
A release tag then triggers the **deployment** job to Cloud Run (service definition in
[`deploy/cloud-run.yaml`](deploy/cloud-run.yaml)). It waits for manual approval in the
`production` environment. Since we run no Ollama in the cloud, it is a **dry run**: it
checks the image, renders and validates the manifest (`deploy/validate_manifest.py`) and
writes the commands it would run to the job summary. The repository variable
`AI_DISABLED=true` deploys with the [AI kill switch](#ai-kill-switch) on. Setting the repository variable
`DEPLOY_DRY_RUN=false` (plus the `GCP_*` variables and the secrets
`GCP_WORKLOAD_IDENTITY_PROVIDER` and `GCP_DEPLOY_SERVICE_ACCOUNT`) would deploy for real.

## Regression Test
The **regression test** of the AI answers is a separate workflow
([`.github/workflows/backend-regression.yml`](../.github/workflows/backend-regression.yml)),
started manually under *Actions → Backend regression test → Run workflow* with an image
tag. It runs `test/eval_recommendations.py` against that image and keeps the report and
the raw results (90 days). Also a dry run: the backend talks to `test/fake_ollama.py`,
which returns canned answers, so only the injection cases measure something real.


## Docker

```bash
docker build -t shopping-list-backend backend/
docker run --rm -p 8000:8000 --env-file backend/.env \
  --add-host=host.docker.internal:host-gateway \
  -v "$PWD/backend/secrets:/app/secrets:ro" shopping-list-backend
```

`--add-host` makes `host.docker.internal` (the default `OLLAMA_URL` in `.env.example`)
resolve to the host on plain Linux Docker; Docker Desktop provides it already.

The container runs as an unprivileged user (uid 10001), so the key file must be readable
by it (for example `chmod 644`, or mount it with matching ownership).

## Configuration

All options are environment variables. See [`.env.example`](.env.example) for the
full list with defaults. The most important ones:

| Variable | Default | Meaning |
|---|---|---|
| `AUTH_DISABLED` | `false` | `true` = debug mode for testing, tokens are not verified |
| `GOOGLE_APPLICATION_CREDENTIALS` | (none) | Path to the service account key file |
| `GOOGLE_CLOUD_PROJECT` | from the key | Firebase/GCP project ID, also used for token verification |
| `FIRESTORE_DATABASE` | `(default)` | Firestore database name |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173` | Comma-separated frontend origins |
| `ITEM_LIMIT` | `200` | Max items per user |
| `RATE_LIMIT_GENERAL_PER_MINUTE` / `RATE_LIMIT_AI_PER_MINUTE` | `60` / `10` | Per-user rate limits |
| `AI_DISABLED` | `false` | `true` = [kill switch](#ai-kill-switch), no AI recommendations |
| `OLLAMA_URL` | `http://localhost:11434` | Base URL of the Ollama server |
| `OLLAMA_MODEL` | `llama3.2` | Model used for recommendations |
| `OLLAMA_TIMEOUT_SECONDS` | `30` | Server-side timeout per model call |
| `OLLAMA_MAX_OUTPUT_TOKENS` | `2048` | Max generated tokens per model call, including the thinking of thinking models |
| `OLLAMA_THINK` | (model default) | `false` turns thinking off for thinking models, `true` forces it |

## Code structure

```
src/shopping_list/
├── main.py              create_app(): wiring, middleware order, routers
├── config.py            Settings from environment variables
├── errors.py            ErrorCode, ApiError, uniform JSON error responses
├── middleware.py        request ID, CORS, 500 guard, body size limit
├── auth.py              Authorization header → uid (Firebase ID token or debug mode)
├── rate_limit.py        in-memory per-uid rate limiter (general + ai buckets)
├── models.py            request/response schemas from openapi.yaml
├── dependencies.py      JSON body parsing, repository/service providers
├── repository.py        ItemRepository protocol + Firestore implementation
├── recommendations.py   recommendation pipeline, model output parsing and validation
├── prompt_guard.py      prompt injection check (PROMPT_REJECTED)
├── ollama.py            Ollama chat API client (system prompt, JSON schema, timeouts)
├── logging_setup.py     log format with request ID (no prompts/bodies logged)
├── request_context.py   request ID context variable
└── routers/             health, items, recommendations
```

Every request passes through these layers in order:

1. middleware (request ID, CORS, body size)
2. authentication (`get_current_uid`)
3. rate limit
4. body validation (`json_body`)
5. handler
6. repository or service

Expected errors are raised as `ApiError(ErrorCode.X)` anywhere in that chain.

## AI recommendations

`POST /recommendations` runs this pipeline (`recommendations.RecommendationService`):

1. **Prompt validation**: trimmed, length limited (`PROMPT_EMPTY`, `PROMPT_TOO_LONG`).
2. **Injection check** (`prompt_guard.py`, `PROMPT_REJECTED`): rule-based, English and
   German. Rejects instructions aimed at the model ("ignore the previous
   instructions", "you are now ..."), questions about its configuration, chat template
   tokens, fake conversation turns, bidi/control characters, invisible characters that
   can carry hidden text (e.g. Unicode tag characters) and more than 10 lines.
   Text is normalized first (NFKC, zero-width characters removed), so look-alike or
   invisible characters can't hide a keyword. Only the rule name is logged.
3. **Ollama call** (`ollama.py`): `POST /api/chat` with a fixed system prompt, the user
   prompt wrapped in `<meal_request>` tags as data, a JSON schema as `format`
   (structured output) and a cap on generated tokens. No answer within
   `OLLAMA_TIMEOUT_SECONDS` → `AI_TIMEOUT`; unreachable server, unknown model or HTTP
   error → `AI_UNAVAILABLE`.
4. **Response parsing** (`parse_recommendations`): the model output must be
   `{"items": [...]}` (else `AI_INVALID_RESPONSE`). Of each entry only `name` is kept.
   Names are normalized and must pass an allowlist: at most 60 characters, letters,
   digits, spaces and `-'&,.()/%+` only, no URLs or domains. Invalid entries and
   duplicates are dropped, at most 20 recommendations are returned. The raw model
   output is never sent to the client or logged.

Each model call logs the model and its token usage, for example
`Ollama call: model=llama3.2 prompt_tokens=212 output_tokens=58 total_tokens=270 duration_ms=1843`.

### AI kill switch

`AI_DISABLED=true` turns the recommendations off. Restart the backend after changing it
(with Compose: `docker compose up -d backend`). Then:

- `POST /recommendations` answers `503 AI_DISABLED`, after authentication and rate limiting.
- Ollama is never contacted, not even for the availability check.
- `GET /health` reports `ai.enabled: false`, so the frontend hides the AI card and the
  dashboard shows "Disabled" without an alarm.
- The item endpoints don't change. Items that came from AI recommendations stay as they are.
