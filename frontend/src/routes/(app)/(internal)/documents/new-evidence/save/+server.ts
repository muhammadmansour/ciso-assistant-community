import { error } from '@sveltejs/kit';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

interface SaveBody {
	name?: string;
	ref_id?: string;
	document_type?: string;
	folder?: string;
	applied_controls?: string[];
	/** Locales in order; the first becomes the default locale. */
	locales?: string[];
	drafts?: Record<string, string>;
	submit?: boolean;
	/** Blueprint, requirements and checklist, saved as the document's draft context. */
	context?: Record<string, unknown>;
	/** The document made by an earlier save (autosave): it is updated, not made again. */
	container?: string;
	/** What changed, kept with the version history entry of each draft it changes. */
	summary?: string;
}

interface ManagedDoc {
	id: string;
	locale: string;
	/** An id, or the revision itself where a list nests it ({id, str}). */
	current_revision: string | { id: string } | null;
}

/** The document's draft version to write to: the one already open, or a new
 * one cloned from the current version. */
async function draftRevision(fetch: typeof globalThis.fetch, documentId: string): Promise<string> {
	for (const status of ['draft', 'change_requested']) {
		const res = await fetch(
			`${BASE_API_URL}/document-revisions/?document=${documentId}&status=${status}&limit=1`
		);
		const data = res.ok ? await res.json().catch(() => null) : null;
		const rows = Array.isArray(data) ? data : (data?.results ?? []);
		if (rows[0]?.id) return rows[0].id;
	}
	const res = await fetch(`${BASE_API_URL}/managed-documents/${documentId}/create-new-draft/`, {
		method: 'POST'
	});
	const made = res.ok ? await res.json().catch(() => null) : null;
	return made?.id ?? '';
}

function revisionId(doc: ManagedDoc): string {
	const rev = doc.current_revision;
	return typeof rev === 'string' ? rev : (rev?.id ?? '');
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const json = (body: unknown, status = 200) => Response.json(body, { status });

async function failure(res: Response, fallback: string) {
	const data = await res.json().catch(() => null);
	return json(data ?? { error: fallback }, res.status);
}

/** Create the document (a container, one document per locale holding its
 * draft) on the first save, and update each draft on the next ones: every
 * change to a draft is an entry of that language's version history. With
 * `submit`, every draft is sent for review; until then the document stays a
 * draft. A first save that fails half-way deletes what it made. */
export const POST: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');

	const body = (await request.json().catch(() => null)) as SaveBody | null;
	if (!body?.folder) return json({ folder: 'Required.' }, 400);
	const locales = (body.locales ?? []).filter((l) => (body.drafts?.[l] ?? '').trim());
	if (!locales.length) return json({ error: 'There is no draft to save.' }, 400);
	if (body.container && !UUID_RE.test(body.container)) return json({ container: 'Invalid.' }, 400);

	let containerId = body.container ?? '';
	let created = !containerId;
	// Saved into a document that already had this title (a new version of it).
	let adopted = false;
	if (created) {
		const containerRes = await fetch(`${BASE_API_URL}/document-containers/`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				name: body.name ?? '',
				document_type: body.document_type ?? 'procedure',
				folder: body.folder,
				applied_controls: body.applied_controls ?? [],
				...(body.ref_id ? { ref_id: body.ref_id } : {})
			})
		});
		if (!containerRes.ok) {
			const data = await containerRes.json().catch(() => null);
			// The name is taken in this domain: the draft is a new version of that
			// document, so its drafts are saved into it (its version history).
			if (data?.name) {
				const name = body.name ?? '';
				const found = await fetch(
					`${BASE_API_URL}/document-containers/?folder=${encodeURIComponent(body.folder)}&search=${encodeURIComponent(name)}&limit=20`
				);
				const list = found.ok ? await found.json().catch(() => null) : null;
				const rows: { id: string; name: string }[] = Array.isArray(list)
					? list
					: (list?.results ?? []);
				const existing = rows.find((r) => r.name === name);
				if (!existing) return json({ error: 'name_taken', name, existing: null }, 409);
				containerId = existing.id;
				created = false;
				adopted = true;
			} else {
				return json(data ?? { error: 'Could not create the document.' }, containerRes.status);
			}
		} else {
			containerId = (await containerRes.json()).id;
		}
	}

	const rollback = async (res: Response, fallback: string) => {
		if (created)
			await fetch(`${BASE_API_URL}/document-containers/${containerId}/`, { method: 'DELETE' });
		return failure(res, fallback);
	};

	// The documents already made, one per locale.
	const existing: Record<string, ManagedDoc> = {};
	if (!created) {
		const res = await fetch(`${BASE_API_URL}/managed-documents/?container=${containerId}&limit=50`);
		if (!res.ok) return failure(res, 'Could not read the document.');
		const data = await res.json();
		for (const doc of (Array.isArray(data) ? data : (data.results ?? [])) as ManagedDoc[]) {
			existing[doc.locale] = doc;
		}
	}

	const revisions: Record<string, string> = {};
	for (const locale of locales) {
		let doc = existing[locale];
		if (!doc) {
			const docRes = await fetch(`${BASE_API_URL}/managed-documents/`, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ container: containerId, locale, name: body.name ?? '' })
			});
			if (!docRes.ok) return rollback(docRes, `Could not create the ${locale} document.`);
			doc = await docRes.json();
		}
		let revision = revisionId(doc);
		if (!revision) continue;
		const patch = (id: string) =>
			fetch(`${BASE_API_URL}/document-revisions/${id}/`, {
				method: 'PATCH',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					content: body.drafts![locale],
					change_summary: (body.summary ?? '').slice(0, 500)
				})
			});
		let revRes = await patch(revision);
		if (revRes.status === 400) {
			// The current version was sent for review or published, so it is
			// locked: the draft becomes the document's next version (the open
			// draft version if there is one, else a new one).
			const err = await revRes
				.clone()
				.json()
				.catch(() => null);
			if (String(err?.__all__ ?? '').includes('locked')) {
				const next = await draftRevision(fetch, doc.id);
				if (next) {
					revision = next;
					revRes = await patch(revision);
				}
			}
		}
		if (!revRes.ok) return rollback(revRes, `Could not save the ${locale} draft.`);
		revisions[locale] = revision;
	}

	// The document is complete by now; a failure here is reported, not rolled back.
	let contextSaved = true;
	if (body.context) {
		const ctxRes = await fetch(
			`${BASE_API_URL}/document-containers/${containerId}/draft-context/`,
			{
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify(body.context)
			}
		);
		contextSaved = ctxRes.ok;
	}

	if (body.submit) {
		for (const id of Object.values(revisions)) {
			const res = await fetch(`${BASE_API_URL}/document-revisions/${id}/submit-for-review/`, {
				method: 'POST'
			});
			// The document is saved by now; report the review step on its own.
			if (!res.ok)
				return json({ id: containerId, revisions, submitted: false, contextSaved, adopted }, 200);
		}
	}

	// Sent for review: the document becomes evidence for its controls and
	// requirements (one evidence record, kept up to date on later versions).
	let evidence: {
		evidence: string | null;
		applied_controls: string[];
		requirement_assessments: string[];
	} | null = null;
	if (body.submit) {
		const res = await fetch(`${BASE_API_URL}/document-containers/${containerId}/link-evidence/`, {
			method: 'POST'
		});
		evidence = res.ok ? await res.json().catch(() => null) : null;
	}

	return json({
		id: containerId,
		revisions,
		submitted: !!body.submit,
		contextSaved,
		adopted,
		evidence
	});
};
