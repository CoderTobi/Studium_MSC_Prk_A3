# Monitoring dashboard

Small SvelteKit app for system admins. It shows the metrics of the backend's
`GET /api/v1/health` and an alarm if one of them is bad.

```
Browser ──every 15 s──> dashboard server (/status) ──> backend (/api/v1/health)
```

It has no login, so anyone who can reach its port can see it. It only shows what the
backend's public health endpoint exposes anyway.

## Run

```bash
cd dashboard
npm install
cp .env.example .env
npm run dev                  # http://localhost:5174
```

With Docker Compose it runs at http://localhost:3001 (`DASHBOARD_PORT`).

## Configuration

| Variable      | Example                 | Meaning                                                                                 |
| ------------- | ----------------------- | --------------------------------------------------------------------------------------- |
| `BACKEND_URL` | `http://localhost:8000` | Backend base URL **as seen from the dashboard's server**, not the browser, no `/api/v1` |

## Alarms

| Metric                                 | Alarm when                                       |
| -------------------------------------- | ------------------------------------------------ |
| Backend                                | not reachable within 5 s, or an invalid response |
| AI suggestion service                  | not available                                    |
| Average AI latency (last 100 AI calls) | above 15 s                                       |
| AI error rate (last 100 AI calls)      | above 20 %                                       |

The thresholds are in [`src/lib/alarms.ts`](src/lib/alarms.ts). The last latency, tokens
and uptime are only informative.

- The error rate recovers as new AI calls succeed, not over time. With few calls, a single
  failure can raise the alarm.
- If the AI is turned off on purpose (`AI_DISABLED=true` in the backend), the AI suggestion
  service is shown as "Disabled" and raises no alarm.
- Alarms are only shown on the page. There are no notifications.

## Checks

```bash
npm run check && npm run lint && npm test && npm run build
```

The build needs a `BACKEND_URL` (any valid URL), for example from `.env`.
