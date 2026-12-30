import { BACKEND_URL } from '$app/env/private';
import { isHealth, type Health } from '#lib/health.ts';

const TIMEOUT_MS = 5000;

/** The backend's metrics, or `null` if it can't be reached or sends something invalid. */
export async function fetchHealth(): Promise<Health | null> {
	try {
		const response = await fetch(`${BACKEND_URL}/api/v1/health`, {
			signal: AbortSignal.timeout(TIMEOUT_MS)
		});
		if (!response.ok) throw new Error(`HTTP status ${response.status}`);
		const data: unknown = await response.json();
		if (!isHealth(data)) throw new Error('unexpected response format');
		return data;
	} catch (error) {
		// For network errors, `fetch` only puts the reason (e.g. ECONNREFUSED) in `cause`.
		const reason = error instanceof Error && error.cause ? error.cause : error;
		console.warn('Could not get the health of the backend:', String(reason));
		return null;
	}
}
