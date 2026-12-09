import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

const BASE = `${BASE_API_URL}/document-containers/carry-forward`;
const POST_OPS = new Set(['plan', 'run', 'recheck']);

async function relay(res: Response) {
	const data = await res.json().catch(() => ({ error: 'The server did not answer.' }));
	return Response.json(data, { status: res.status });
}

/** Sections of an audit: GET ?compliance_assessment=<id> */
export const GET: RequestHandler = async ({ url, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const audit = url.searchParams.get('compliance_assessment') ?? '';
	return relay(
		await fetch(`${BASE}/scopes/?compliance_assessment=${encodeURIComponent(audit)}`)
	);
};

/** POST ?op=plan|run|recheck with the JSON body passed through. */
export const POST: RequestHandler = async ({ url, request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');
	const op = url.searchParams.get('op') ?? '';
	if (!POST_OPS.has(op)) error(400, 'Unknown operation');
	return relay(
		await fetch(`${BASE}/${op}/`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: await request.text()
		})
	);
};
