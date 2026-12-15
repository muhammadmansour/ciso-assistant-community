import { BASE_API_URL } from '$lib/utils/constants';

import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';
import { scopeFileSuffix, scopeQuery } from '$lib/utils/exportScope';
export const GET: RequestHandler = async ({ fetch, params, url }) => {
	const URLModel = 'compliance-assessments';
	const endpoint = `${BASE_API_URL}/${URLModel}/${params.id}/xlsx/`;

	const res = await fetch(`${endpoint}${scopeQuery(url)}`);
	if (!res.ok) {
		error(400, 'Error fetching the Excel file');
	}

	const fileName = `audit-${params.id}${scopeFileSuffix(url)}.xlsx`;

	return new Response(await res.blob(), {
		headers: {
			'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
			'Content-Disposition': `attachment; filename="${fileName}"`
		}
	});
};
