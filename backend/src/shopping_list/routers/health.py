import time

from fastapi import APIRouter, Request

from shopping_list.ai_metrics import AIMetrics, AvailabilityMonitor
from shopping_list.models import AIHealth, AILatency, AITokenUsage, HealthResponse

router = APIRouter(tags=["System"])


def _round_ms(value: float | None) -> int | None:
    return None if value is None else round(value)


@router.get("/health", response_model=HealthResponse)
def get_health(request: Request) -> HealthResponse:
    """Liveness check plus metrics about the AI calls.

    Always succeeds while the backend is running, even if Ollama is down: Docker and
    Cloud Run use it as health probe and could restart a working backend otherwise.
    Public, so it must not contain prompts, user data or the configuration, except
    whether AI recommendations are enabled: the frontend hides the AI feature otherwise.
    """
    state = request.app.state
    metrics: AIMetrics = state.ai_metrics
    availability: AvailabilityMonitor = state.ai_availability

    enabled = not state.settings.ai_disabled
    snapshot = metrics.snapshot()
    error_rate = snapshot.error_rate
    return HealthResponse(
        uptime_seconds=int(time.monotonic() - state.started_at),
        ai=AIHealth(
            enabled=enabled,
            # The check contacts Ollama, which must not happen while the AI is disabled.
            available=availability.get() if enabled else False,
            latency_ms=AILatency(
                last=_round_ms(snapshot.last_latency_ms),
                average=_round_ms(snapshot.average_latency_ms),
            ),
            tokens=AITokenUsage(
                prompt=snapshot.prompt_tokens,
                output=snapshot.output_tokens,
                total=snapshot.prompt_tokens + snapshot.output_tokens,
            ),
            error_rate=None if error_rate is None else round(error_rate, 4),
        ),
    )
