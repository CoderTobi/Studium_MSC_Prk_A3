/** Environment variables, read and validated when the server starts. See `.env.example`. */
import { defineEnvVars } from '@sveltejs/kit/env';

/** Checks the URL and removes trailing slashes, so that paths can simply be appended. */
function parseBackendUrl(value: string | undefined): string {
	const raw = value?.trim() ?? '';
	const url = URL.canParse(raw) ? new URL(raw) : null;
	if (!url || !['http:', 'https:'].includes(url.protocol) || url.search || url.hash) {
		throw new Error('BACKEND_URL must be an http(s) URL, for example http://localhost:8000');
	}
	return url.href.replace(/\/+$/, '');
}

export const variables = defineEnvVars({
	BACKEND_URL: {
		description: 'Base URL of the backend without /api/v1, as seen from this server',
		schema: parseBackendUrl
	}
});
