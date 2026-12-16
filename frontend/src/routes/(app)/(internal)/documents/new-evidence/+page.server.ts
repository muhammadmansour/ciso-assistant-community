import { redirect } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { BlueprintSectionDef, DraftRequirement, LibraryItem } from '$lib/utils/evidenceDraft';

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Where a library record opens, for items restored from a saved draft. */
const RECORD_PATHS: Partial<Record<LibraryItem['kind'], string>> = {
	evidence: 'evidences',
	'risk-matrix': 'risk-matrices',
	'applied-control': 'applied-controls',
	policy: 'policies',
	framework: 'frameworks',
	requirement: 'requirement-nodes',
	finding: 'findings',
	asset: 'assets',
	'third-party': 'entities',
	'risk-assessment': 'risk-assessments',
	'security-exception': 'security-exceptions'
};

/** An assistant session as the API returns it (assistant_sessions.session_payload). */
export interface SavedSession {
	id: string;
	title?: string;
	/** The library keys this session builds on; null for the whole library. */
	scope?: string[] | null;
	/** What an earlier session established, carried into this one. */
	summary?: string;
	outline: {
		title: string;
		purpose: string;
		origin: 'template' | 'requirement' | 'default' | 'author';
		ref_ids: string[];
		sources: string[];
	}[];
	messages: {
		id: string;
		role: 'user' | 'assistant';
		kind: 'chat' | 'task' | 'edit' | 'error';
		content: string;
		steps?: { text: string; state: 'running' | 'done' | 'failed' }[];
		edit?: { previous: string; undone: boolean };
		sources?: string[];
	}[];
}

interface StoredSource {
	key: string;
	kind: LibraryItem['kind'];
	name: string;
	object_id: string | null;
	text: string;
	pages: number;
	status: 'indexing' | 'ready' | 'failed';
	always_on: boolean;
	file?: string | null;
	file_status?: LibraryItem['fileStatus'] | null;
}

/** The draft's saved library, in its order: items the page also offers keep
 * their fresh details (links, guidance text); the rest come from what was saved.
 * The guidance item is always there. */
function restoreLibrary(defaults: LibraryItem[], stored: StoredSource[]): LibraryItem[] {
	const byKey = new Map(defaults.map((i) => [i.key, i]));
	const out: LibraryItem[] = [];
	const seen = new Set<string>();
	for (const s of stored) {
		const key = s.key || `${s.kind}:${s.object_id ?? s.name}`;
		if (seen.has(key)) continue;
		seen.add(key);
		const fresh = byKey.get(key);
		if (fresh) {
			out.push(fresh);
			continue;
		}
		const path = s.object_id ? RECORD_PATHS[s.kind] : undefined;
		out.push({
			key,
			kind: s.kind,
			id: s.object_id ?? undefined,
			name: s.name,
			text: s.text || undefined,
			pages: s.pages || undefined,
			status: s.status,
			alwaysOn: s.always_on || undefined,
			file: s.file ?? undefined,
			fileStatus: s.file_status ?? undefined,
			href:
				s.kind === 'document' && s.object_id
					? `/document-containers/${s.object_id}/document`
					: path
						? `/${path}/${s.object_id}`
						: undefined
		});
	}
	for (const item of defaults) if (item.alwaysOn && !seen.has(item.key)) out.push(item);
	return out;
}

/** doc_management.blueprints.serialize: a drafting config. */
export interface Blueprint {
	key: string;
	document_type: string;
	sections: BlueprintSectionDef[];
	panels: {
		kind: string;
		generator: 'none' | 'rules' | 'ai';
		prompt_key: string;
		title: Record<string, string>;
		/** A `checklist` panel's predefined items. */
		items: { text: Record<string, string> }[];
	}[];
}
import type { PageServerLoad } from './$types';

type Fetch = typeof fetch;

/** Linked objects pulled in when the page starts from one side only. */
const MAX_DERIVED = 5;

async function getJson<T>(fetch: Fetch, path: string): Promise<T | null> {
	const res = await fetch(`${BASE_API_URL}${path}`);
	if (!res.ok) return null;
	return (await res.json()) as T;
}

async function list<T>(fetch: Fetch, path: string): Promise<T[]> {
	const data = await getJson<{ results?: T[] } | T[]>(fetch, path);
	if (!data) return [];
	return Array.isArray(data) ? data : (data.results ?? []);
}

function parentOf(p: any): DraftRequirement['parent'] {
	return p?.id ? { id: p.id, ref_id: p.ref_id ?? '', name: p.name ?? p.str ?? '' } : null;
}

interface Related {
	id: string;
	str?: string;
	name?: string;
}

export const load: PageServerLoad = async ({ fetch, locals, url }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) redirect(302, '/');

	let raIds = url.searchParams.getAll('requirement_assessment');
	let acIds = url.searchParams.getAll('applied_control');

	const idOf = (x: string | Related) => (typeof x === 'string' ? x : x.id);
	const nameOf = (x: string | Related | undefined) =>
		!x || typeof x === 'string' ? '' : (x.str ?? x.name ?? '');
	const fetchAll = (path: string, ids: string[]) =>
		Promise.all(ids.map((id) => getJson<any>(fetch, `/${path}/${id}/`))).then((rows) =>
			rows.filter(Boolean)
		);

	let ras = await fetchAll('requirement-assessments', raIds);
	let acs = await fetchAll('applied-controls', acIds);

	// Started from one side only: fill in the other, so a requirement brings its
	// controls' library and a control brings the requirements it supports.
	// A requirement always brings the controls linked to it, besides any passed
	// in (the edit form may hold only unsaved picks, or be out of date).
	if (ras.length) {
		const linked = ras.flatMap((ra) => (ra.applied_controls ?? []).map(idOf));
		const missing = [...new Set(linked)]
			.filter((id) => !acIds.includes(id))
			.slice(0, Math.max(0, MAX_DERIVED - acs.length));
		if (missing.length) {
			acIds = [...acIds, ...missing];
			acs = [...acs, ...(await fetchAll('applied-controls', missing))];
		}
	} else if (acs.length && !ras.length) {
		raIds = [...new Set(acs.flatMap((ac) => (ac.requirement_assessments ?? []).map(idOf)))].slice(
			0,
			MAX_DERIVED
		);
		ras = await fetchAll('requirement-assessments', raIds);
	}

	const requirements: DraftRequirement[] = ras.map((ra) => ({
		id: ra.id,
		ref_id: ra.requirement?.ref_id ?? '',
		name: ra.requirement?.name ?? '',
		description: ra.requirement?.description ?? ra.description ?? '',
		typical_evidence: ra.requirement?.typical_evidence ?? '',
		parent: parentOf(ra.requirement?.parent_requirement),
		evidenceCount: (ra.evidences ?? []).length
	}));

	// Everything already linked to the controls is offered as a source.
	const perControl = await Promise.all(
		acs.map(async (ac) => {
			const q = `applied_controls=${encodeURIComponent(ac.id)}`;
			const [evidences, documents, scenarios] = await Promise.all([
				list<any>(fetch, `/evidences/?${q}`),
				list<any>(fetch, `/document-containers/?${q}`),
				list<any>(fetch, `/risk-scenarios/?${q}`)
			]);
			return { ac, evidences, documents, scenarios };
		})
	);

	const library: LibraryItem[] = [];
	const seen = new Set<string>();
	const add = (item: LibraryItem) => {
		if (seen.has(item.key)) return;
		seen.add(item.key);
		library.push(item);
	};

	// The controls themselves come first: a new control with nothing attached
	// yet is still a source (its description, status, owner and dates).
	const label = (x: unknown) =>
		!x ? '' : typeof x === 'string' ? x : ((x as Related).str ?? (x as Related).name ?? '');
	for (const ac of acs) {
		const owners = (ac.owner ?? []).map(label).filter(Boolean).join(', ');
		const facts = [
			ac.description,
			ac.status ? `Status: ${label(ac.status)}` : '',
			ac.category ? `Category: ${label(ac.category)}` : '',
			ac.csf_function ? `Function: ${label(ac.csf_function)}` : '',
			owners ? `Owner: ${owners}` : '',
			ac.start_date ? `Start date: ${ac.start_date}` : '',
			ac.eta ? `ETA: ${ac.eta}` : '',
			ac.expiry_date ? `Expiry date: ${ac.expiry_date}` : '',
			ac.reference_control ? `Reference control: ${label(ac.reference_control)}` : ''
		].filter(Boolean);
		add({
			key: `applied-control:${ac.id}`,
			kind: 'applied-control',
			id: ac.id,
			name: [ac.ref_id, ac.name].filter(Boolean).join(' ') || ac.id,
			text: facts.join('\n'),
			href: `/applied-controls/${ac.id}`,
			linkedToControl: true
		});
	}

	const scenarios = perControl.flatMap((p) => p.scenarios);
	if (scenarios.length) {
		add({
			key: 'risk-scenarios',
			kind: 'risk-scenarios',
			name: scenarios.length === 1 ? scenarios[0].name : 'Linked risk scenarios',
			count: scenarios.length,
			text: scenarios.map((s) => `${s.ref_id ? s.ref_id + ' ' : ''}${s.name}`).join('; '),
			href: scenarios.length === 1 ? `/risk-scenarios/${scenarios[0].id}` : undefined
		});
		const matrix: Related | undefined = scenarios.find((s) => s.risk_matrix)?.risk_matrix;
		if (matrix) {
			add({
				key: `risk-matrix:${matrix.id}`,
				kind: 'risk-matrix',
				id: matrix.id,
				name: matrix.str ?? matrix.name ?? '',
				href: `/risk-matrices/${matrix.id}`
			});
		}
	}
	for (const { documents } of perControl) {
		for (const d of documents) {
			add({
				key: `document:${d.id}`,
				kind: 'document',
				id: d.id,
				name: d.name || d.ref_id || d.id,
				text: d.description ?? '',
				href: `/document-containers/${d.id}/document`
			});
		}
	}
	for (const { evidences } of perControl) {
		for (const e of evidences) {
			add({
				key: `evidence:${e.id}`,
				kind: 'evidence',
				id: e.id,
				name: e.name,
				text: e.description ?? '',
				href: `/evidences/${e.id}`,
				linkedToControl: true
			});
		}
	}
	// Opened from "Draft requirement evidence from last cycle": last cycle's
	// evidence for the same requirement is offered as a source.
	const lastCycleId = url.searchParams.get('from_requirement_assessment');
	const lastCycle = lastCycleId
		? await getJson<any>(fetch, `/requirement-assessments/${lastCycleId}/`)
		: null;
	if (lastCycle) {
		const cycle = nameOf(lastCycle.compliance_assessment);
		const label = (name: string) => (cycle ? `${name} · ${cycle}` : name);
		const controlIds = (lastCycle.applied_controls ?? []).map(idOf).slice(0, MAX_DERIVED);
		const [evidences, ...documents] = await Promise.all([
			list<any>(fetch, `/evidences/?requirement_assessments=${encodeURIComponent(lastCycle.id)}`),
			...controlIds.map((id: string) =>
				list<any>(fetch, `/document-containers/?applied_controls=${encodeURIComponent(id)}`)
			)
		]);
		for (const e of evidences) {
			add({
				key: `evidence:${e.id}`,
				kind: 'evidence',
				id: e.id,
				name: label(e.name),
				text: e.description ?? '',
				href: `/evidences/${e.id}`
			});
		}
		for (const d of documents.flat()) {
			add({
				key: `document:${d.id}`,
				kind: 'document',
				id: d.id,
				name: label(d.name || d.ref_id || d.id),
				text: d.description ?? '',
				href: `/document-containers/${d.id}/document`
			});
		}
	}

	// "Start from the existing evidence": make sure that evidence is in the library.
	const startFrom = url.searchParams.get('start_from') ?? '';
	if (startFrom && !seen.has(`evidence:${startFrom}`)) {
		const e = await getJson<any>(fetch, `/evidences/${encodeURIComponent(startFrom)}/`);
		if (e) {
			add({
				key: `evidence:${e.id}`,
				kind: 'evidence',
				id: e.id,
				name: e.name,
				text: e.description ?? '',
				href: `/evidences/${e.id}`
			});
		}
	}

	const guidance = requirements
		.map((r) => r.typical_evidence?.trim())
		.filter(Boolean)
		.join('\n');
	add({
		key: 'guidance',
		kind: 'guidance',
		name: 'Evidence guidance',
		text: guidance,
		alwaysOn: true
	});

	const folder: Related | undefined = ras[0]?.folder ?? acs[0]?.folder;

	// The draft's id travels in the URL, so a reload finds the same library.
	const draftParam = url.searchParams.get('draft') ?? '';
	const draftId = UUID_RE.test(draftParam) ? draftParam : '';

	// The stored "What this document should cover" items come with the page,
	// so the checklist shows at once (the AI is asked later only for
	// requirements that have none stored).
	// Both languages: the checklist must be in the draft's language (its words
	// are matched in the draft), which may not be the page's.
	type StoredChecklist = {
		items: { refId: string; text: string; source?: string }[];
		missing: string[];
	} | null;
	const checklistIn = (locale: 'ar' | 'en'): Promise<StoredChecklist> =>
		requirements.length
			? fetch(`${BASE_API_URL}/document-containers/coverage/`, {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({
						requirement_assessments: requirements.map((r) => r.id),
						locale,
						stored_only: true
					})
				})
					.then((res) => (res.ok ? res.json() : null))
					.catch(() => null)
			: Promise.resolve(null);
	const storedChecklist = Promise.all([checklistIn('ar'), checklistIn('en')]).then(([ar, en]) => ({
		ar,
		en
	}));

	const [templatesEn, templatesAr, assist, blueprints, savedLibrary, savedDraft, checklist] =
		await Promise.all([
			getJson<any[]>(fetch, '/managed-documents/templates/?lang=en'),
			getJson<any[]>(fetch, '/managed-documents/templates/?lang=ar'),
			getJson<{ available: boolean }>(fetch, '/document-containers/assist/'),
			// Every drafting config: evidence, then one per document type.
			getJson<Blueprint[]>(fetch, '/document-containers/blueprints/'),
			draftId
				? getJson<{ library_saved: boolean; sources: StoredSource[] }>(
						fetch,
						`/document-containers/drafts/${draftId}/library/`
					)
				: Promise.resolve(null),
			draftId
				? getJson<{ state: Record<string, unknown>; session: SavedSession | null }>(
						fetch,
						`/document-containers/drafts/${draftId}/state/`
					)
				: Promise.resolve(null),
			storedChecklist
		]);

	return {
		requirements,
		// The audit of the first requirement: the requirements menu lists its others.
		audit: ras[0]?.compliance_assessment?.id
			? {
					id: ras[0].compliance_assessment.id as string,
					name: nameOf(ras[0].compliance_assessment)
				}
			: null,
		appliedControls: acs.map((ac) => ({
			id: ac.id,
			name: ac.name as string,
			status: (typeof ac.status === 'string' ? ac.status : (ac.status?.str ?? '')) as string
		})),
		library: savedLibrary?.library_saved ? restoreLibrary(library, savedLibrary.sources) : library,
		draftId,
		// The page as the author left it, and their active assistant session.
		draftState: savedDraft?.state ?? {},
		storedChecklist: checklist,
		draftSession: savedDraft?.session ?? null,
		folder: folder ? { id: folder.id, name: folder.str ?? folder.name ?? '' } : null,
		templates: { en: templatesEn ?? [], ar: templatesAr ?? [] },
		aiAvailable: assist?.available ?? false,
		// The evidence document's config; a picked template switches to its type's.
		blueprint: blueprints?.find((b) => b.key === 'evidence') ?? null,
		blueprints: blueprints ?? [],
		startFrom: seen.has(`evidence:${startFrom}`) ? startFrom : '',
		next: url.searchParams.get('next') ?? ''
	};
};
