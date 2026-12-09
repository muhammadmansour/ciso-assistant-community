import { redirect } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { PageServerLoad } from './$types';

export interface AuditOption {
	id: string;
	name: string;
	version: string;
	status: string | null;
	framework: { id: string; name: string };
	folder: string;
	updatedAt: string;
}

export const load: PageServerLoad = async ({ fetch, locals, url }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) redirect(302, '/');

	const [auditsRes, assistRes] = await Promise.all([
		fetch(`${BASE_API_URL}/compliance-assessments/?limit=500`),
		fetch(`${BASE_API_URL}/document-containers/assist/`)
	]);
	const body = auditsRes.ok ? await auditsRes.json() : { results: [] };
	const audits: AuditOption[] = (body.results ?? body ?? []).map((a: any) => ({
		id: a.id,
		name: a.name ?? a.str ?? a.id,
		version: a.version ?? '',
		status: a.status ?? null,
		framework: { id: a.framework?.id ?? '', name: a.framework?.str ?? a.framework?.name ?? '' },
		folder: a.folder?.str ?? '',
		updatedAt: a.updated_at ?? a.created_at ?? ''
	}));
	const assist = assistRes.ok ? await assistRes.json() : { available: false };

	// Started from one control or one requirement: only its requirements are
	// carried, and this cycle defaults to the audit it belongs to.
	let focus: { kind: 'applied_control' | 'requirement_assessment'; id: string; name: string } | null =
		null;
	let focusAudit = '';
	const controlId = url.searchParams.get('applied_control');
	const raId = url.searchParams.get('requirement_assessment');
	const getJson = async (path: string) => {
		const res = await fetch(`${BASE_API_URL}${path}`);
		return res.ok ? res.json() : null;
	};
	const idOf = (x: any) => (typeof x === 'string' ? x : x?.id);
	if (controlId) {
		const ac = await getJson(`/applied-controls/${encodeURIComponent(controlId)}/`);
		if (ac) {
			focus = { kind: 'applied_control', id: ac.id, name: ac.name ?? '' };
			const firstRa = idOf((ac.requirement_assessments ?? [])[0]);
			const ra = firstRa ? await getJson(`/requirement-assessments/${firstRa}/`) : null;
			focusAudit = idOf(ra?.compliance_assessment) ?? '';
		}
	} else if (raId) {
		const ra = await getJson(`/requirement-assessments/${encodeURIComponent(raId)}/`);
		if (ra) {
			focus = { kind: 'requirement_assessment', id: ra.id, name: ra.name ?? ra.str ?? '' };
			focusAudit = idOf(ra.compliance_assessment) ?? '';
		}
	}

	return {
		audits,
		aiAvailable: !!assist.available,
		focus,
		initialSource: url.searchParams.get('source') ?? '',
		initialDestination: url.searchParams.get('destination') || focusAudit,
		next: url.searchParams.get('next') ?? ''
	};
};
