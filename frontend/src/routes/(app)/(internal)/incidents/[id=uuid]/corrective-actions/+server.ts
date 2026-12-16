import { BASE_API_URL } from '$lib/utils/constants';
import { json, type RequestHandler } from '@sveltejs/kit';

// Corrective actions (task occurrences) linked to an incident, and their review.

export const GET: RequestHandler = async ({ fetch, params }) => {
	const res = await fetch(`${BASE_API_URL}/incidents/${params.id}/corrective_actions/`);
	return json(await res.json().catch(() => ({})), { status: res.status });
};

export const POST: RequestHandler = async ({ fetch, request }) => {
	const { node_id, decision, comment } = await request.json();
	if (typeof node_id !== 'string' || !/^[0-9a-f-]{36}$/i.test(node_id)) {
		return json({ error: 'Invalid task' }, { status: 400 });
	}
	const res = await fetch(`${BASE_API_URL}/task-nodes/${node_id}/review/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ decision, comment })
	});
	return json(await res.json().catch(() => ({})), { status: res.status });
};
