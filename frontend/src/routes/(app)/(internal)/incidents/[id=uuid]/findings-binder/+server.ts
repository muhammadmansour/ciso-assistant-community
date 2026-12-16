import { BASE_API_URL } from '$lib/utils/constants';
import type { RequestHandler } from './$types';

// `incidents/[id]` is a static route tree, so the generic proxy never sees
// this path: it needs its own handler.
export const POST: RequestHandler = async ({ fetch, params }) => {
	const res = await fetch(`${BASE_API_URL}/incidents/${params.id}/findings-binder/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: '{}'
	});
	return new Response(await res.text(), {
		status: res.status,
		headers: { 'Content-Type': 'application/json' }
	});
};
