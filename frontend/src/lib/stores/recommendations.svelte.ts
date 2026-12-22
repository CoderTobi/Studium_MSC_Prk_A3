import { SvelteSet } from 'svelte/reactivity';
import { toApiError, type ApiError, type RecommendationsApi } from '#lib/api/index.ts';

export type RecommendationsState = 'idle' | 'loading' | 'error';

/** Adds the given names to the shopping list. Resolves to `null` on success, else the error. */
export type AddToList = (names: string[]) => Promise<ApiError | null>;

/**
 * Asks the backend for items that match a meal and adds all of them to the list
 * right away.
 *
 * Every `request()` runs to the end, also when another one is still running.
 */
export class RecommendationsStore {
	#state = $state<RecommendationsState>('idle');
	#requestError = $state<ApiError | null>(null);
	#lastAdded = $state<number | null>(null);
	readonly #running = new SvelteSet<AbortController>();
	readonly #api: RecommendationsApi;
	readonly #addToList: AddToList;

	constructor(api: RecommendationsApi, addToList: AddToList) {
		this.#api = api;
		this.#addToList = addToList;
	}

	get state() {
		return this.#state;
	}
	/** Error of the last `request()`. */
	get requestError() {
		return this.#requestError;
	}
	/** Number of items the last finished request added, `null` before the first one. */
	get lastAdded() {
		return this.#lastAdded;
	}

	/** Asks the backend for items and adds them to the list. */
	async request(prompt: string): Promise<void> {
		const controller = new AbortController();
		this.#running.add(controller);

		this.#state = 'loading';
		this.#requestError = null;
		try {
			const response = await this.#api.create(prompt.trim(), controller.signal);
			const names = response.recommendations.map(({ name }) => name);
			const error = await this.#addToList(names);
			if (error) throw error;
			this.#lastAdded = names.length;
			this.#state = 'idle';
		} catch (error) {
			if (controller.signal.aborted) return;
			this.#requestError = toApiError(error);
			this.#state = 'error';
		} finally {
			this.#running.delete(controller);
			if (this.#running.size > 0) this.#state = 'loading';
		}
	}

	/** Cancels all running requests. */
	cancel(): void {
		if (this.#running.size === 0) return;
		for (const controller of this.#running) controller.abort();
		this.#running.clear();
		this.#state = 'idle';
	}

	dismissRequestError(): void {
		this.#requestError = null;
		if (this.#state === 'error') this.#state = 'idle';
	}
}
