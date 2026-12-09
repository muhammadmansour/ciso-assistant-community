import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

/** Pass the drafting assistant's chat and translate calls through to the API. */
export const POST: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');

	const res = await fetch(`${BASE_API_URL}/document-containers/assist/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: await request.text()
	});
	const data = await res.json().catch(() => ({ error: 'The AI service failed.' }));
	return Response.json(data, { status: res.status });
};
