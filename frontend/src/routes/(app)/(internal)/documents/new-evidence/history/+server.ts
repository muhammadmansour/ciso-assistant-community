import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** A draft revision's version history (the Documents edit history):
 * ?revision=<id> lists its entries, ?revision=<id>&edit=<id> returns one
 * entry's content. */
export const GET: RequestHandler = async ({ url, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const revision = url.searchParams.get('revision') ?? '';
	const edit = url.searchParams.get('edit');
	if (!UUID_RE.test(revision) || (edit && !UUID_RE.test(edit))) {
		return Response.json({ error: 'A revision id is required.' }, { status: 400 });
	}
	const path = edit ? `edit-snapshot/${edit}/` : 'edit-history/';
	const res = await fetch(`${BASE_API_URL}/document-revisions/${revision}/${path}`);
	const data = await res.json().catch(() => (edit ? {} : []));
	return Response.json(data, { status: res.status });
};
