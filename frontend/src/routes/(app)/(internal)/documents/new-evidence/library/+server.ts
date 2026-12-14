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

/** The draft's saved library (?draft=): the page polls it for the File Search
 * status of files being indexed. */
export const GET: RequestHandler = async ({ url, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const draft = url.searchParams.get('draft') ?? '';
	if (!UUID_RE.test(draft)) {
		return Response.json({ error: 'A draft id is required.' }, { status: 400 });
	}
	const res = await fetch(`${BASE_API_URL}/document-containers/drafts/${draft}/library/`);
	const data = await res.json().catch(() => ({ sources: [] }));
	// Only the index status: the page polls this while files are indexed, and
	// already has each item's text.
	const sources = (Array.isArray(data?.sources) ? data.sources : []).map(
		(s: { key?: string; file?: string | null; file_status?: string | null }) => ({
			key: s.key,
			file: s.file ?? null,
			file_status: s.file_status ?? null
		})
	);
	return Response.json({ sources }, { status: res.status });
};
