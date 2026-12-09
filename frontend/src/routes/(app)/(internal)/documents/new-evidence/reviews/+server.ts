import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const base = (draft: string) => `${BASE_API_URL}/document-containers/drafts/${draft}/reviews/`;

/** The draft's reviews: ?draft=<id>. */
export const GET: RequestHandler = async ({ url, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const draft = url.searchParams.get('draft') ?? '';
	if (!UUID_RE.test(draft)) return Response.json({ reviews: [] });
	const res = await fetch(base(draft));
	const data = await res.json().catch(() => ({ reviews: [] }));
	return Response.json(data, { status: res.status });
};

/** Run a review: {draft, folder, role, locale, context}. */
export const POST: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const body = await request.json().catch(() => null);
	if (!body || !UUID_RE.test(String(body.draft ?? ''))) {
		return Response.json({ error: 'A draft id is required.' }, { status: 400 });
	}
	const res = await fetch(base(body.draft), {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({
			folder: body.folder,
			role: body.role,
			locale: body.locale,
			context: body.context,
			// The author's own comment on a passage (no AI call).
			comment: body.comment
		})
	});
	const data = await res.json().catch(() => ({ error: 'The review failed.' }));
	return Response.json(data, { status: res.status });
};

/** Close or reopen a comment: {draft, review, comment, status}. */
export const PATCH: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const body = await request.json().catch(() => null);
	if (
		!body ||
		!UUID_RE.test(String(body.draft ?? '')) ||
		!UUID_RE.test(String(body.review ?? ''))
	) {
		return Response.json({ error: 'A draft and a review id are required.' }, { status: 400 });
	}
	const res = await fetch(`${base(body.draft)}${body.review}/`, {
		method: 'PATCH',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ comment: body.comment, status: body.status })
	});
	const data = await res.json().catch(() => ({ error: 'The comment could not be changed.' }));
	return Response.json(data, { status: res.status });
};
