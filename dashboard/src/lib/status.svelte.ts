import { isStatus, type Health } from './health.ts';

export const POLL_INTERVAL_MS = 15_000;
/** Longer than the server's own timeout for the backend. */
const TIMEOUT_MS = 10_000;

/** `dashboard-down`: this dashboard's own server doesn't answer, the backend may be fine. */
export type Connection = 'loading' | 'ok' | 'backend-down' | 'dashboard-down';

/** Polls `GET /status`. After a failure the last known values are kept. */
export class StatusMonitor {
	connection = $state<Connection>('loading');
	health = $state.raw<Health | null>(null);
	/** When `health` was received. */
	updatedAt = $state.raw<Date | null>(null);

	/** Starts polling and returns a function that stops it. */
	start(): () => void {
		const controller = new AbortController();
		let timer: ReturnType<typeof setTimeout> | undefined;

		// The next poll is scheduled after the response, so requests never overlap.
		const poll = async () => {
			await this.#refresh(controller.signal);
			if (!controller.signal.aborted) timer = setTimeout(poll, POLL_INTERVAL_MS);
		};
		void poll();

		return () => {
			controller.abort();
			clearTimeout(timer);
		};
	}

	async #refresh(stopped: AbortSignal): Promise<void> {
		try {
			const response = await fetch('/status', {
				signal: AbortSignal.any([stopped, AbortSignal.timeout(TIMEOUT_MS)])
			});
			const status: unknown = await response.json();
			if (!response.ok || !isStatus(status)) throw new Error('Unexpected response');
			if (status.health) {
				this.health = status.health;
				this.updatedAt = new Date();
			}
			this.connection = status.health ? 'ok' : 'backend-down';
		} catch {
			if (!stopped.aborted) this.connection = 'dashboard-down';
		}
	}
}
