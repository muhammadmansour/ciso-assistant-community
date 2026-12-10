import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

/** Export PDF: the API renders the draft as a styled PDF; pass the file on. */
export const POST: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');

	const res = await fetch(`${BASE_API_URL}/document-containers/draft-pdf/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: await request.text()
	});
	if (!res.ok) {
		const data = await res.json().catch(() => ({ error: 'PDF export failed.' }));
		return Response.json(data, { status: res.status });
	}
	return new Response(res.body, {
		status: 200,
		headers: {
			'Content-Type': 'application/pdf',
			'Content-Disposition': res.headers.get('Content-Disposition') ?? 'attachment'
		}
	});
};
