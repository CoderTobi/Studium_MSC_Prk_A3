# Surviving mutants

68 of the 1770 mutants survive the unit tests. All of them are *equivalent*: the changed code
behaves the same for every caller, so no test can fail without asserting something that the
API doesn't promise. They can be ignored, and the best possible mutation score is therefore
96.16 % (1702/1770).

The numbers are the ones mutmut gives the mutants of a function (`mutmut show <name>`). They
are valid for `src_hash` `1ad348ba2a2d72e1` in the result file and can shift when `src/` changes. A
survivor that is not listed here is a gap in the tests.

The mutants are not excluded with `# pragma: no mutate`, because that would change
`src/` and make the results incomparable with other suites.

## Upper/lower case of HTTP header names (39)

Header names are case-insensitive (RFC 9110, section 5.1). Starlette also writes and looks
them up in lower case, and `urllib` brings them into one form (`Content-type`). Only the CORS
lists in `create_app` reach the browser in the changed case, and browsers ignore it there too.

| Function | Mutants |
|---|---|
| `auth.fetch_firebase_certs` | 7, 8 |
| `auth.get_current_uid` | 5 |
| `dependencies.json_body` | 5 |
| `errors.error_response` | 28, 29, 34, 35 |
| `errors._handle_http_exception` | 11, 12 |
| `main.create_app` | 78, 79, 81, 82, 84, 85, 87, 88, 90, 91, 93, 94, 96, 97, 99, 100 |
| `middleware.RequestContextMiddleware.__call__` | 38, 39, 45, 46, 50, 51, 55, 56 |
| `middleware.BodySizeLimitMiddleware.__call__` | 16 |
| `ollama.OllamaClient._json_request` | 11, 12, 16, 17 |

## `None` instead of `False` (6)

The value is only used as a condition, where both mean "no".

| Function | Mutants | Value |
|---|---|---|
| `ai_metrics.AvailabilityMonitor.__init__` | 6 | `_running` |
| `ai_metrics.AvailabilityMonitor._run` | 12 | `_running` |
| `logging_setup.configure_logging` | 4, 10 | `propagate`, default of `getattr` |
| `main.create_app` | 11 | `redirect_slashes` |
| `middleware.ErrorGuardMiddleware.__call__` | 12 | `response_started` |

## The same value is used anyway (12)

| Function | Mutants | Why nothing changes |
|---|---|---|
| `config._get_http_url` | 5 | Without the default, `or default` supplies it |
| `config.Settings.from_env` | 11, 81, 154 | Same: `or "INFO"` / `or defaults.…` supplies it |
| `config.Settings.from_env` | 17, 18 | `or "INFO"` is never reached, because `_get_str` already returns the default |
| `logging_setup.configure_logging` | 18 | `StreamHandler(None)` uses `sys.stderr` |
| `main.create_app` | 16, 17 | Without `openapi_url`, FastAPI serves no docs, whatever `docs_url` and `redoc_url` are |
| `main.create_app` | 69 | 600 is also Starlette's default for `max_age` |
| `ollama.OllamaClient._json_request` | 4, 8 | `urllib` uses `POST` for every request with a body |

## The difference has no effect (11)

| Function | Mutants | Why nothing changes |
|---|---|---|
| `auth.fetch_firebase_certs` | 27 | The default `"XXXX"` for a missing `Cache-Control` contains no `max-age` either |
| `auth.PublicKeyCache.__init__` | 5, 7 | The first `get` fetches the keys because they are expired *or* unknown. Each mutant turns off one of the two, and the fetch sets both values |
| `dependencies._is_json` | 8, 11 | Only the part before the first `;` is used, so further splits don't matter |
| `middleware.ErrorGuardMiddleware.__call__` | 33 | A `JSONResponse` never uses `receive` |
| `middleware.BodySizeLimitMiddleware.__call__` | 23 | Same |
| `prompt_guard.find_violation` | 13 | Adds `X` to the allowed control characters, but `X` is not a control character |
| `prompt_guard.find_violation` | 21 | Replaces flags with `XXXX` instead of nothing. The text is only searched for invisible characters |
| `recommendations.normalize_recommendation_name` | 28 | Adds `X` to the allowed Unicode categories, but no category starts with `X` |
| `recommendations._load_json` | 11 | `start == end` is only possible if neither brace was found (-1), which `0 <= start` excludes |
