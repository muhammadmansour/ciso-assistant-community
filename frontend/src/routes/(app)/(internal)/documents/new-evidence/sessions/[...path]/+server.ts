import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

// "", "<session>", "<session>/messages" or "<session>/messages/<message>".
const UUID = '[0-9a-fA-F-]{36}';
const ALLOWED = new RegExp(`^(${UUID}(/messages(/${UUID})?)?)?$`);

/** Pass the assistant session calls through to the API. */
const forward: RequestHandler = async ({ request, params, url, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const path = params.path ?? '';
	if (!ALLOWED.test(path)) error(404, 'Not found');

	const target = `${BASE_API_URL}/document-containers/assistant-sessions/${path ? `${path}/` : ''}${url.search}`;
	const res = await fetch(target, {
		method: request.method,
		headers: { 'Content-Type': 'application/json' },
		body: request.method === 'GET' ? undefined : await request.text()
	});
	const data = await res.json().catch(() => ({ error: 'The session could not be saved.' }));
	return Response.json(data, { status: res.status });
};

export const GET = forward;
export const POST = forward;
export const PATCH = forward;
