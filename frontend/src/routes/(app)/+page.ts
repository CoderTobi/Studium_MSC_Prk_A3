import { api } from '#lib/services.ts';

/**
 * Asks before the page is shown whether the backend offers AI recommendations, so the AI
 * card never appears just to vanish again.
 */
export async function load({ parent }) {
	await parent(); // session and route guard first
	return { aiEnabled: await api.health.isAiEnabled() };
}
