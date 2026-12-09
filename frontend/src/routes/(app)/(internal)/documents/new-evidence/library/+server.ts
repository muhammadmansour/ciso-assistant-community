import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Save the draft's library: {draft, folder, sources}. */
export const PUT: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const body = await request.json().catch(() => null);
	if (!body || !UUID_RE.test(String(body.draft ?? ''))) {
		return Response.json({ error: 'A draft id is required.' }, { status: 400 });
	}
	const res = await fetch(`${BASE_API_URL}/document-containers/drafts/${body.draft}/library/`, {
		method: 'PUT',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ folder: body.folder, sources: body.sources })
	});
	const data = await res.json().catch(() => ({ error: 'The library could not be saved.' }));
	return Response.json(data, { status: res.status });
};
