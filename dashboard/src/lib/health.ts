/** The backend's metrics: `HealthResponse` in `api/openapi.yaml`. */
export interface Health {
	uptimeSeconds: number;
	ai: {
		/** `false` if the AI is turned off on purpose (`AI_DISABLED` in the backend). */
		enabled: boolean;
		/** `null` if the backend has not checked it yet, `false` if the AI is disabled. */
		available: boolean | null;
		/** `null` before the first AI call. */
		latencyMs: { last: number | null; average: number | null };
		tokens: { prompt: number; output: number; total: number };
		/** Share of the last 100 AI calls that failed (0 to 1), `null` before the first one. */
		errorRate: number | null;
	};
}

/** Response of this server's `GET /status`. */
export interface Status {
	/** `null` if the backend can't be reached or sent something invalid. */
	health: Health | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === 'object' && value !== null;
}

const isNumber = (value: unknown) => typeof value === 'number';
const isNumberOrNull = (value: unknown) => value === null || isNumber(value);

export function isHealth(value: unknown): value is Health {
	if (!isRecord(value) || !isNumber(value.uptimeSeconds) || !isRecord(value.ai)) return false;
	const { enabled, available, latencyMs, tokens, errorRate } = value.ai;
	return (
		typeof enabled === 'boolean' &&
		(available === null || typeof available === 'boolean') &&
		isRecord(latencyMs) &&
		isNumberOrNull(latencyMs.last) &&
		isNumberOrNull(latencyMs.average) &&
		isRecord(tokens) &&
		isNumber(tokens.prompt) &&
		isNumber(tokens.output) &&
		isNumber(tokens.total) &&
		isNumberOrNull(errorRate)
	);
}

export function isStatus(value: unknown): value is Status {
	return isRecord(value) && (value.health === null || isHealth(value.health));
}
