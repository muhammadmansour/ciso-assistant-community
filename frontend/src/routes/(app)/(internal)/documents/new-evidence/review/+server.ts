import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type Named = string | { id?: string; str?: string; email?: string } | null;
const label = (r: Named) => (typeof r === 'string' ? r : (r?.str ?? r?.email ?? ''));

/** What the "Submit for review" dialog shows: GET ?container=<id>&revision=<id>…
 * returns {reviewers: names, versions: {revision id: version number}}. */
export const GET: RequestHandler = async ({ url, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const container = url.searchParams.get('container') ?? '';
	const revisionIds = url.searchParams.getAll('revision').filter((id) => UUID_RE.test(id));
	let reviewers: string[] = [];
	if (UUID_RE.test(container)) {
		const res = await fetch(`${BASE_API_URL}/document-containers/${container}/`);
		const data = res.ok ? await res.json().catch(() => null) : null;
		reviewers = ((data?.reviewers ?? []) as Named[]).map(label).filter(Boolean);
	}
	const versions: Record<string, number> = {};
	await Promise.all(
		revisionIds.map(async (id) => {
			const res = await fetch(`${BASE_API_URL}/document-revisions/${id}/`);
			const data = res.ok ? await res.json().catch(() => null) : null;
			if (typeof data?.version_number === 'number') versions[id] = data.version_number;
		})
	);
	return Response.json({ reviewers, versions });
};

/** Withdraw from review: POST {revisions: [id]} takes each in-review revision
 * back to draft (the author only). */
export const POST: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const body = await request.json().catch(() => null);
	const ids: string[] = (body?.revisions ?? []).filter((id: unknown) => UUID_RE.test(String(id)));
	if (!ids.length) return Response.json({ error: 'No revision to withdraw.' }, { status: 400 });
	for (const id of ids) {
		const res = await fetch(`${BASE_API_URL}/document-revisions/${id}/withdraw/`, {
			method: 'POST'
		});
		if (!res.ok) {
			const data = await res.json().catch(() => ({ error: 'Could not withdraw.' }));
			return Response.json(data, { status: res.status });
		}
	}
	return Response.json({ withdrawn: ids.length });
};
