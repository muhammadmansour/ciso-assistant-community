import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

/** Pass a library upload (multipart) to the API to be indexed. */
export const POST: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');

	const form = await request.formData();
	form.set('mode', 'index');
	const res = await fetch(`${BASE_API_URL}/document-containers/assist/`, {
		method: 'POST',
		body: form
	});
	const data = await res.json().catch(() => ({ error: 'The file could not be indexed.' }));
	return Response.json(data, { status: res.status });
};
