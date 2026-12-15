import { BASE_API_URL } from '$lib/utils/constants';

import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';
import { scopeFileSuffix, scopeQuery } from '$lib/utils/exportScope';
export const GET: RequestHandler = async ({ fetch, params, url }) => {
	const URLModel = 'compliance-assessments';
	const endpoint = `${BASE_API_URL}/${URLModel}/${params.id}/compliance_assessment_csv/`;

	const res = await fetch(`${endpoint}${scopeQuery(url)}`);
	if (!res.ok) {
		error(400, 'Error fetching the CSV file');
	}

	const fileName = `audit-${params.id}${scopeFileSuffix(url)}-${new Date().toISOString()}.csv`;

	return new Response(await res.blob(), {
		headers: {
			'Content-Type': 'text/csv',
			'Content-Disposition': `attachment; filename="${fileName}"`
		}
	});
};
