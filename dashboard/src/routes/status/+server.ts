import { json } from '@sveltejs/kit';
import type { Status } from '#lib/health.ts';
import { fetchHealth } from '#lib/server/backend.ts';

/** Polled by the page. Always 200: an unreachable backend is a result, not an error. */
export async function GET() {
	const status: Status = { health: await fetchHealth() };
	return json(status, { headers: { 'Cache-Control': 'no-store' } });
}
