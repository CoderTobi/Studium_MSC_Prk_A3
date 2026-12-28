import type { Health } from './health.ts';

/** Half of the backend's default Ollama timeout (30 s). */
export const MAX_AVERAGE_LATENCY_MS = 15_000;
export const MAX_ERROR_RATE = 0.2;

/** Alarm message per metric. A metric without an entry is fine or has no data yet. */
export interface Alarms {
	available?: string;
	averageLatency?: string;
	errorRate?: string;
}

export function findAlarms({ ai }: Health): Alarms {
	const alarms: Alarms = {};
	// Turned off on purpose is not a failure.
	if (ai.enabled && ai.available === false) {
		alarms.available = 'The AI suggestion service is not available.';
	}
	if (ai.latencyMs.average !== null && ai.latencyMs.average > MAX_AVERAGE_LATENCY_MS) {
		alarms.averageLatency = `The average AI latency is above ${MAX_AVERAGE_LATENCY_MS / 1000} s.`;
	}
	if (ai.errorRate !== null && ai.errorRate > MAX_ERROR_RATE) {
		alarms.errorRate = `More than ${MAX_ERROR_RATE * 100} % of the last AI calls failed.`;
	}
	return alarms;
}
