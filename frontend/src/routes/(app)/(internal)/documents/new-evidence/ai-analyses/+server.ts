import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The AI analysis results of one applied control, for the library picker
 * (read with the user's own permissions on that control). */
export const GET: RequestHandler = async ({ url, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const control = url.searchParams.get('control') ?? '';
	if (!UUID.test(control)) error(400, 'control must be an id');
	const res = await fetch(`${BASE_API_URL}/applied-controls/${control}/ai-analyses/`);
	const data = await res.json().catch(() => []);
	return Response.json(res.ok && Array.isArray(data) ? data : [], { status: res.ok ? 200 : res.status });
};
