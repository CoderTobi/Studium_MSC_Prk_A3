import { describe, expect, it } from 'vitest';
import { findAlarms, MAX_AVERAGE_LATENCY_MS, MAX_ERROR_RATE } from './alarms.ts';
import { isHealth, type Health } from './health.ts';

function health(ai: Partial<Health['ai']> = {}): Health {
	return {
		uptimeSeconds: 60,
		ai: {
			enabled: true,
			available: true,
			latencyMs: { last: 1000, average: MAX_AVERAGE_LATENCY_MS },
			tokens: { prompt: 10, output: 5, total: 15 },
			errorRate: MAX_ERROR_RATE,
			...ai
		}
	};
}

describe('findAlarms', () => {
	it('raises no alarm up to the thresholds or without data', () => {
		expect(findAlarms(health())).toEqual({});
		const noData = { available: null, latencyMs: { last: null, average: null }, errorRate: null };
		expect(findAlarms(health(noData))).toEqual({});
	});

	it('raises no alarm if the AI is disabled on purpose', () => {
		expect(findAlarms(health({ enabled: false, available: false }))).toEqual({});
	});

	it('raises an alarm for every bad metric', () => {
		const bad = health({
			available: false,
			latencyMs: { last: 1000, average: MAX_AVERAGE_LATENCY_MS + 1 },
			errorRate: MAX_ERROR_RATE + 0.01
		});
		expect(Object.keys(findAlarms(bad))).toEqual(['available', 'averageLatency', 'errorRate']);
	});
});

it('isHealth rejects anything that does not match the API contract', () => {
	expect(isHealth(health())).toBe(true);
	expect(isHealth({ status: 'ok' })).toBe(false);
	expect(isHealth({ ...health(), ai: { ...health().ai, enabled: undefined } })).toBe(false);
	expect(isHealth({ ...health(), ai: { ...health().ai, errorRate: 'high' } })).toBe(false);
});
