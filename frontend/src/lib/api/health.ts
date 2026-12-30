import type { ApiClient } from './client';
import { expectShape, isAiStatus } from './validate';

/** Short, because the page waits for this answer before it is shown. */
export const HEALTH_TIMEOUT_MS = 3_000;

/** The part of `GET /health` the UI needs. */
export interface HealthApi {
	/**
	 * Whether the backend offers AI recommendations (kill switch). Never rejects: if the
	 * backend doesn't confirm that the AI is enabled, the answer is `false`.
	 */
	isAiEnabled(): Promise<boolean>;
}

export function createHealthApi(client: ApiClient): HealthApi {
	return {
		async isAiEnabled() {
			try {
				const data = await client.request('GET', '/health', { timeoutMs: HEALTH_TIMEOUT_MS });
				return expectShape(data, isAiStatus).ai.enabled;
			} catch {
				return false;
			}
		}
	};
}
