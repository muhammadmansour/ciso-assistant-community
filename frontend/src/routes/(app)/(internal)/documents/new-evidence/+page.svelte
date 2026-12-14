<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { settlePending, countPending } from '$lib/utils/suggestionMarkdown';
	import { afterNavigate, replaceState } from '$app/navigation';
	import { goto } from '$app/navigation';
	import { m } from '$paraglide/messages';
	import { getLocale } from '$paraglide/runtime';
	import MarkdownRenderer from '$lib/components/MarkdownRenderer.svelte';
	import BlockEditor from '$lib/components/BlockEditor/BlockEditor.svelte';
	import type { ReviewSection } from '$lib/components/BlockEditor/review';
	import AssistantPanel, {
		type SessionMessage,
		type SessionStep
	} from '$lib/components/EvidenceDraft/AssistantPanel.svelte';
	import ChipMenu from '$lib/components/EvidenceDraft/ChipMenu.svelte';
	import RequirementsMenu from '$lib/components/EvidenceDraft/RequirementsMenu.svelte';
	import LibraryPanel, {
		rememberUpload,
		type InsertFormat,
		asPending,
		loadRecordText
	} from '$lib/components/EvidenceDraft/LibraryPanel.svelte';
	import MuhkamPicker from '$lib/components/EvidenceDraft/MuhkamPicker.svelte';
	import SelectionAsk, {
		type RewriteStyle,
		type SelectionAction
	} from '$lib/components/EvidenceDraft/SelectionAsk.svelte';
	import type { SelectionInfo } from '$lib/components/BlockEditor/BlockEditor.svelte';
	import ReviewMenu from '$lib/components/EvidenceDraft/ReviewMenu.svelte';
	import SubmitReviewDialog from '$lib/components/EvidenceDraft/SubmitReviewDialog.svelte';
	import NewSessionDialog from '$lib/components/EvidenceDraft/NewSessionDialog.svelte';
	import VersionHistory, {
		type HistoryEntry
	} from '$lib/components/EvidenceDraft/VersionHistory.svelte';
	import VersionCompare from '$lib/components/EvidenceDraft/VersionCompare.svelte';
	import SideBySide from '$lib/components/EvidenceDraft/SideBySide.svelte';
	import {
		behindBlocks,
		joinBlocks,
		splitBlocks,
		translationRecord,
		type TranslationRecord
	} from '$lib/utils/languageVersions';
	import CommentsPanel from '$lib/components/EvidenceDraft/CommentsPanel.svelte';
	import {
		roleLabel,
		type Review,
		type ReviewComment,
		type ReviewerDecision
	} from '$lib/components/EvidenceDraft/reviewRoles';
	import MentionMenu from '$lib/components/EvidenceDraft/MentionMenu.svelte';
	import { displayName, kindLabel } from '$lib/components/EvidenceDraft/libraryLabels';
	import { DOCUMENT_TYPES, documentTypeLabel } from '$lib/utils/documentTypes';
	import { getSecureRedirect } from '$lib/utils/helpers';
	import {
		authoredText,
		buildTemplateDraft,
		checklistFromRequirements,
		coverage,
		outlineFromMarkdown,
		outlineNumbers,
		removeLibraryReferences,
		chartMarkdown,
		type ChecklistItem,
		type DraftLocale,
		type DraftRequirement,
		type IndexedUpload,
		type Length,
		type LibraryItem,
		type Tone,
		writtenSections
	} from '$lib/utils/evidenceDraft';
	import type { PageData } from './$types';
	import type { Blueprint } from './+page.server';

	let { data }: { data: PageData } = $props();

	type Languages = 'both' | 'ar' | 'en';
	type RibbonTab = 'file' | 'home' | 'insert' | 'ai' | 'view';

	const uiLocale = getLocale();
	const primaryLocale: DraftLocale = uiLocale === 'ar' ? 'ar' : 'en';
	const LOCALE_NAMES: Record<DraftLocale, () => string> = { ar: m.arabic, en: m.english };

	// --- Brief -------------------------------------------------------------
	// Grows when more of the audit's requirements are picked in the requirement chip.
	let requirements: DraftRequirement[] = $state([...data.requirements]);
	let selectedReqIds: string[] = $state(data.requirements.map((r) => r.id));
	const selectedReqs = $derived(requirements.filter((r) => selectedReqIds.includes(r.id)));
	// "What this document should cover": written by the AI when the page opens,
	// from each requirement's description, typical evidence, questions and
	// document template. Until it answers, or if it fails, the checklist is
	// built locally from the requirements.
	type CoverageStatus = 'off' | 'loading' | 'ai' | 'failed';
	// Starts as 'loading' when AI will be asked, so the page never flashes the
	// basic list first.
	// Stored checklists come with the page, in both languages: complete, they
	// show at once, in the language of the draft.
	function storedIn(locale: DraftLocale): ChecklistItem[] | null {
		const stored = data.storedChecklist?.[locale];
		return stored && !stored.missing.length && stored.items.length
			? stored.items.map((i) => ({
					text: String(i.text),
					refId: String(i.refId),
					source: i.source ? String(i.source) : undefined
				}))
			: null;
	}
	const openLocale: DraftLocale =
		((data.draftState ?? {}) as { activeLocale?: DraftLocale }).activeLocale ?? primaryLocale;
	const preloaded: ChecklistItem[] | null = storedIn(openLocale);
	let coverageStatus: CoverageStatus = $state(
		(data.blueprint?.panels.find((p) => p.kind === 'coverage_checklist')?.generator ?? 'ai') ===
			'ai' &&
			data.aiAvailable &&
			requirements.length
			? preloaded
				? 'ai'
				: 'loading'
			: 'off'
	);
	let aiChecklist: ChecklistItem[] | null = $state(preloaded);
	// The language the checklist was written in: it must be the draft's, since
	// coverage is found by matching its words in the draft.
	let checklistLocale: DraftLocale = $state(openLocale);
	// The language last asked for, so a failed request is not repeated in a loop.
	let checklistAsked: DraftLocale | '' = '';
	let coverageError = $state('');
	// True only while the AI writes a checklist no requirement has stored yet.
	let coverageWriting = $state(false);

	// Panel titles come from the config, in the page's language.
	function panelTitle(kind: string, fallback: string) {
		const panel = activeConfig?.panels.find((p) => p.kind === kind);
		return panel?.title[uiLocale] ?? panel?.title.en ?? fallback;
	}
	// The blueprint decides whether the checklist is written by AI.
	const coverageByAi =
		(data.blueprint?.panels.find((p) => p.kind === 'coverage_checklist')?.generator ?? 'ai') ===
		'ai';

	async function loadAiChecklist() {
		if (!coverageByAi || !data.aiAvailable || !selectedReqs.length) {
			console.info('[coverage] AI checklist skipped', {
				aiAvailable: data.aiAvailable,
				requirements: selectedReqs.length
			});
			return;
		}
		coverageStatus = 'loading';
		coverageError = '';
		const locale = activeLocale;
		checklistAsked = locale;
		// Stored in that language too: no need to ask.
		const stored = storedIn(locale);
		if (stored && stored.length >= (aiChecklist?.length ?? 0)) {
			aiChecklist = stored;
			checklistLocale = locale;
			coverageStatus = 'ai';
			return;
		}
		const ask = async (storedOnly: boolean) => {
			const res = await fetch('/documents/new-evidence/coverage', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					requirement_assessments: selectedReqs.map((r) => r.id),
					locale,
					stored_only: storedOnly
				})
			});
			return { res, body: await res.json().catch(() => ({})) };
		};
		try {
			// Stored checklists come back at once; the AI is asked (and said to
			// be writing) only for requirements that have none yet.
			let { res, body } = await ask(true);
			if (res.ok && (body.missing ?? []).length) {
				coverageWriting = true;
				({ res, body } = await ask(false));
			}
			const items: ChecklistItem[] = (body.items ?? []).map((i: any) => ({
				text: String(i.text),
				refId: String(i.refId),
				source: i.source ? String(i.source) : undefined
			}));
			if (!res.ok) throw new Error(body.error ?? body.message ?? `HTTP ${res.status}`);
			if (!items.length) throw new Error(m.evdCoverageEmpty());
			aiChecklist = items;
			checklistLocale = locale;
			coverageStatus = 'ai';
		} catch (e) {
			coverageError = (e as Error).message;
			console.warn('[coverage] AI checklist failed:', coverageError);
			coverageStatus = 'failed';
		} finally {
			coverageWriting = false;
		}
	}

	/** Done in the requirement chip: keep the picks and fetch their checklist
	 * (stored ones come back at once; new ones are written by the AI once). */
	function pickRequirements(chosen: DraftRequirement[]) {
		const known = new Set(requirements.map((r) => r.id));
		requirements = [...requirements, ...chosen.filter((r) => !known.has(r.id))];
		const before = selectedReqIds.join();
		selectedReqIds = chosen.map((r) => r.id);
		const covered = new Set((aiChecklist ?? []).map((i) => i.refId));
		if (before !== selectedReqIds.join() && chosen.some((r) => !covered.has(r.ref_id)))
			loadAiChecklist();
	}

	onMount(() => {
		// Already there when every requirement had its checklist stored, in the
		// language of the page; a draft in the other language needs its own.
		if (!preloaded || checklistLocale !== activeLocale) loadAiChecklist();
	});

	// --- Reopening a draft ---------------------------------------------------
	// The page as the author left it (saved as they write, see "Draft state"
	// below); empty for a new draft.
	interface DraftState {
		documentType?: string;
		templateRef?: string;
		languages?: Languages;
		tone?: Tone;
		length?: Length;
		customStyle?: string;
		writeFirst?: DraftLocale;
		name?: string;
		refId?: string;
		brief?: string;
		drafts?: Partial<Record<DraftLocale, string>>;
		activeLocale?: DraftLocale;
		showBrief?: boolean;
		review?: Partial<Record<DraftLocale, (ReviewSection | null)[] | null>>;
		/** Which version each one was last translated from, and that version's text then. */
		translations?: Partial<Record<DraftLocale, TranslationRecord>>;
		/** Autosave on or off (on unless turned off). */
		autosave?: boolean;
		/** The draft document made by the first save, and each language's draft revision. */
		containerId?: string | null;
		revisionIds?: Partial<Record<DraftLocale, string>>;
		/** Reviewer decisions the author reopened the draft for. */
		addressed?: string[];
	}
	const saved: DraftState = (data.draftState ?? {}) as DraftState;

	let documentType = $state(saved.documentType ?? 'procedure');
	let templateRef = $state(saved.templateRef ?? '');
	let languages: Languages = $state(saved.languages ?? 'both');
	let tone: Tone = $state(saved.tone ?? 'formal');
	let length: Length = $state(saved.length ?? 2);
	/** Tone or length in the author's own words. */
	let customStyle = $state(saved.customStyle ?? '');
	/** With both languages: the version written first; the other follows it. */
	let writeFirst: DraftLocale = $state(saved.writeFirst ?? primaryLocale);
	const TONES: { value: Tone; label: () => string; hint: () => string }[] = [
		{ value: 'formal', label: m.evdFormal, hint: m.evdFormalHint },
		{ value: 'plain', label: m.evdPlain, hint: m.evdPlainHint },
		{ value: 'regulatory', label: m.evdRegulatory, hint: m.evdRegulatoryHint }
	];
	const LENGTHS: { value: Length; label: () => string; hint?: () => string }[] = [
		{ value: 1, label: m.evdAboutOnePage },
		{ value: 2, label: () => m.evdAboutTwoPages() },
		{ value: 4, label: m.evdDetailed, hint: m.evdDetailedHint }
	];

	const subject = data.appliedControls[0]?.name ?? data.requirements[0]?.name ?? '';
	let name = $state(saved.name ?? subject);
	let refId = $state(saved.refId ?? '');
	let folderId = $state(data.folder?.id ?? '');
	let folderOptions: { id: string; name: string }[] = $state(
		data.folder ? [{ id: data.folder.id, name: data.folder.name }] : []
	);
	let showMore = $state(!data.folder);

	let brief = $state(
		saved.brief ??
			(subject
				? m.evdDefaultBrief({
						type: documentTypeLabel('procedure').toLowerCase(),
						subject,
						refs: data.requirements.map((r) => r.ref_id).join(', ') || '—'
					})
				: '')
	);

	let library: LibraryItem[] = $state([...data.library]);
	const sourceCount = $derived(library.filter((i) => !i.alwaysOn).length);

	// --- Session scope -------------------------------------------------------------
	// A document takes several sessions. Each sees the whole library (null) or
	// only the items chosen when it started, and may carry over a summary of
	// the session before it.
	let sessionTitle = $state(
		data.draftSession?.title ||
			m.evdSessionTitle({
				type: documentTypeLabel(saved.documentType ?? 'procedure').toLowerCase()
			})
	);
	let sessionScope: string[] | null = $state(data.draftSession?.scope ?? null);
	let sessionSummary = $state(data.draftSession?.summary ?? '');
	let carryFrom: string | null = null;
	let showNewSession = $state(false);
	const scopedLibrary = $derived(
		library.filter((i) => i.alwaysOn || !sessionScope || sessionScope.includes(i.key))
	);
	const scopedCount = $derived(scopedLibrary.filter((i) => !i.alwaysOn).length);

	// --- Draft id and library saving ---------------------------------------------
	// The draft's id is kept in the URL, so a reload (or another tab) finds the
	// same library and sessions. Every add and removal is saved shortly after.
	const draftId: string = data.draftId || crypto.randomUUID();
	// After the first navigation: before it, SvelteKit's router is not ready
	// and refuses to change the URL (so the id was lost on reload).
	afterNavigate(() => {
		const url = new URL(window.location.href);
		if (url.searchParams.get('draft') === draftId) return;
		url.searchParams.set('draft', draftId);
		try {
			replaceState(url, {});
		} catch {
			history.replaceState(history.state, '', url);
		}
	});

	// --- Draft state: saved shortly after each change ------------------------
	let savedState = '';
	let stateTimer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const state: DraftState = {
			documentType,
			templateRef,
			languages,
			tone,
			length,
			customStyle,
			writeFirst,
			name,
			refId,
			brief,
			drafts: { ...drafts },
			activeLocale,
			showBrief,
			review: { ...draftReview },
			translations: { ...translations },
			autosave,
			containerId,
			revisionIds: { ...revisionIds },
			addressed: [...addressed]
		};
		const json = JSON.stringify(state);
		if (!savedState) {
			savedState = json; // what the page opened with
			return;
		}
		clearTimeout(stateTimer);
		if (json === savedState || !folderId) return;
		stateTimer = setTimeout(async () => {
			try {
				const res = await fetch('/documents/new-evidence/state', {
					method: 'PUT',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ draft: draftId, folder: folderId, state })
				});
				if (res.ok) savedState = json;
			} catch {
				// Left unsaved; the next change retries.
			}
		}, 800);
		return () => clearTimeout(stateTimer);
	});

	/** The library as the draft keeps it (DocumentSource rows). Uploads still
	 * being indexed wait until they are ready; failed ones are not kept. */
	function librarySources() {
		return library
			.filter((item) => (item.status ?? 'ready') === 'ready')
			.map((item) => ({
				key: item.key,
				kind: item.kind,
				name: displayName(item),
				object_id: item.id ?? null,
				text: item.kind === 'upload' || item.kind === 'guidance' ? (item.text ?? '') : '',
				pages: item.pages ?? 0,
				status: 'ready',
				always_on: !!item.alwaysOn,
				file: item.file ?? null
			}));
	}

	/** The File Search index of each upload, as the server last reported it. */
	function applyFileStatus(
		sources: { key?: string; file?: string | null; file_status?: string | null }[]
	) {
		const byKey = new Map(sources.filter((s) => s.key).map((s) => [s.key, s]));
		let changed = false;
		const next = library.map((item) => {
			const s = byKey.get(item.key);
			if (!s?.file || item.kind !== 'upload') return item;
			const fileStatus = (s.file_status ?? undefined) as LibraryItem['fileStatus'];
			if (s.file === item.file && fileStatus === item.fileStatus) return item;
			changed = true;
			return { ...item, file: s.file, fileStatus };
		});
		if (changed) library = next;
	}

	// While a file is being indexed in File Search, ask for its status.
	const filesIndexing = $derived(
		library.some(
			(i) => i.kind === 'upload' && (i.fileStatus === 'pending' || i.fileStatus === 'uploading')
		)
	);
	$effect(() => {
		if (!filesIndexing) return;
		const timer = setInterval(async () => {
			try {
				const res = await fetch(
					`/documents/new-evidence/library?draft=${encodeURIComponent(draftId)}`
				);
				if (res.ok) applyFileStatus((await res.json())?.sources ?? []);
			} catch {
				// The next tick tries again.
			}
		}, 5000);
		return () => clearInterval(timer);
	});

	let savedLibrary = '';
	let libraryTimer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const sources = JSON.stringify(librarySources());
		if (!savedLibrary) {
			savedLibrary = sources; // what the page opened with
			return;
		}
		clearTimeout(libraryTimer);
		if (sources === savedLibrary || !folderId) return;
		libraryTimer = setTimeout(async () => {
			try {
				const res = await fetch('/documents/new-evidence/library', {
					method: 'PUT',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ draft: draftId, folder: folderId, sources: JSON.parse(sources) })
				});
				if (res.ok) {
					savedLibrary = sources;
					applyFileStatus((await res.json().catch(() => ({})))?.sources ?? []);
				} else notify(m.evdLibraryNotSaved(), 'error');
			} catch {
				notify(m.evdLibraryNotSaved(), 'error');
			}
		}, 600);
		return () => clearTimeout(libraryTimer);
	});
	// Offered in the notice: the evidence picked in 'Start from the existing
	// evidence' (?start_from=), else the first one already linked to the control.
	const existingEvidence = $derived(
		(data.startFrom && library.find((i) => i.key === `evidence:${data.startFrom}`)) ||
			library.find((i) => i.kind === 'evidence' && i.linkedToControl)
	);
	let startFromKey = $state('');
	let noticeDismissed = $state(false);
	const startFrom = $derived(library.find((i) => i.key === startFromKey));

	const selectedLocales = $derived<DraftLocale[]>(
		languages === 'both'
			? [writeFirst, writeFirst === 'ar' ? 'en' : 'ar']
			: [languages as DraftLocale]
	);
	const templates = $derived(
		((data.templates as Record<string, any[]>)[primaryLocale] ?? []).filter(
			(t) => t.document_type === documentType
		)
	);
	const templateTitle = $derived(templates.find((t) => t.id === templateRef)?.title);

	// The side section follows the picked template's type; without a template,
	// the evidence document's config (outline + AI checklist).
	const activeConfig = $derived.by((): Blueprint | null => {
		const type = templates.find((t) => t.id === templateRef)?.document_type;
		return (type && data.blueprints.find((b) => b.key === type)) || data.blueprint;
	});
	const checklistPanel = $derived(
		activeConfig?.panels.find((p) => p.kind === 'checklist' || p.kind === 'coverage_checklist')
	);
	const checklistByAi = $derived(checklistPanel?.kind === 'coverage_checklist');
	const checklist = $derived.by((): ChecklistItem[] => {
		// A template of another type: its predefined items.
		const fixed = activeConfig?.panels.find((p) => p.kind === 'checklist');
		if (fixed)
			return fixed.items.map((i) => ({ text: i.text[uiLocale] ?? i.text.en ?? '', refId: '' }));
		if (!aiChecklist) return checklistFromRequirements(selectedReqs);
		const refs = new Set(selectedReqs.map((r) => r.ref_id));
		return aiChecklist.filter((i) => refs.has(i.refId));
	});

	// --- Draft -------------------------------------------------------------
	let drafts: Record<DraftLocale, string> = $state({
		ar: saved.drafts?.ar ?? '',
		en: saved.drafts?.en ?? ''
	});
	let activeLocale: DraftLocale = $state(saved.activeLocale ?? primaryLocale);
	// Switching the draft's language: its checklist in that language.
	$effect(() => {
		if (
			aiChecklist &&
			activeLocale !== checklistLocale &&
			activeLocale !== checklistAsked &&
			coverageStatus !== 'loading'
		)
			untrack(() => loadAiChecklist());
	});

	// --- Language versions -----------------------------------------------------
	// Arabic and English are separate versions of one document. A version made by
	// Translate is "behind" once the version it came from has changed since.
	let translations: Partial<Record<DraftLocale, TranslationRecord>> = $state(
		saved.translations ?? {}
	);
	// The version made by translation (if any) and, per block of its source,
	// whether that block changed since.
	const behindSide: DraftLocale | null = $derived(
		(['ar', 'en'] as DraftLocale[]).find((l) => translations[l] && drafts[l].trim()) ?? null
	);
	const behindByBlock: boolean[] = $derived(
		behindSide ? behindBlocks(translations[behindSide], drafts[translations[behindSide]!.from]) : []
	);
	const behind = $derived({
		ar: behindSide === 'ar' && behindByBlock.some(Boolean),
		en: behindSide === 'en' && behindByBlock.some(Boolean)
	} as Record<DraftLocale, boolean>);
	let translatingBlock: number | null = $state(null);
	let showBrief = $state(saved.showBrief ?? true);

	// --- Draft under review ------------------------------------------------------
	// What "Write a draft" wrote stays marked (a suggestion) until accepted;
	// sections it left empty show "Nothing written here" until written.
	// One entry per level-2 section, in order; null once accepted.
	let draftReview: Record<DraftLocale, (ReviewSection | null)[] | null> = $state({
		ar: saved.review?.ar ?? null,
		en: saved.review?.en ?? null
	});
	const activeReview = $derived(draftReview[activeLocale]);
	const pendingSections = $derived(
		(activeReview ?? []).flatMap((s, i) => (s && !s.empty ? [i] : []))
	);
	const reviewTotals = $derived({
		drafted: (activeReview ?? []).filter((s) => !s?.empty).length,
		total: (activeReview ?? []).length
	});

	/** A section cites its sources only when the draft wrote real text under it:
	 * one with only "✎ add…" guidance (its sources held nothing usable) is left
	 * empty, to be given a source. */
	function reviewFor(sections: OutlineSection[], markdown: string): ReviewSection[] {
		const written = writtenSections(markdown);
		return sections.map((s, i) => {
			const used = !!s.sources.length && written[i] !== false;
			return { source: used ? s.sources.join(' · ') : '', empty: !used };
		});
	}

	function acceptSection(index: number) {
		const list = draftReview[activeLocale];
		if (!list?.[index]) return;
		draftReview = {
			...draftReview,
			[activeLocale]: list.map((s, i) => (i === index ? null : s))
		};
	}

	/** Reject a drafted section: its text goes, and it is left empty with a
	 * "✎" line saying what it should cover, ready for a source. */
	function rejectSection(index: number) {
		const list = draftReview[activeLocale];
		if (!list?.[index]) return;
		const h = outline.findIndex((x, i) => x.level === 2 && sectionNumber(i) === index);
		if (h < 0) return;
		if (!confirm(m.evdRejectSectionConfirm({ title: outline[h].text }))) return;
		const { lines, start, end } = sectionRange(h);
		const k = planIndex(h);
		const purpose = (k >= 0 ? proposed?.[k]?.purpose : '')?.trim() || outline[h].text;
		lines.splice(start + 1, end - start - 1, '', `✎ ${purpose}`, '');
		draftReview = {
			...draftReview,
			[activeLocale]: list.map((s, i) => (i === index ? { source: '', empty: true } : s))
		};
		writeSections(lines, m.evdHistSectionRejected({ title: outline[h].text }));
	}

	/** Accept every drafted section; empty ones keep their box until written. */
	function acceptAll() {
		const list = draftReview[activeLocale];
		if (!list) return;
		draftReview = { ...draftReview, [activeLocale]: list.map((s) => (s?.empty ? s : null)) };
	}

	/** Review one by one: go to the next section still marked. */
	function reviewNext() {
		const next = pendingSections[0];
		if (next === undefined) return;
		mode = 'edit';
		requestAnimationFrame(() => editor?.scrollToSection(next));
	}

	// --- "Add source" on an empty section ---------------------------------------
	// The same as an upload in the library: the file joins the library and its
	// text is extracted; then the section is written from it, as a suggestion
	// the author accepts or ignores.
	let sourceInput: HTMLInputElement | undefined = $state();
	let addingSourceFor: number | null = $state(null);
	let sourceBusy = $state(false);
	/** What the editor's loader says while a source is read or a section written. */
	let editorLoading: string | null = $state(null);
	$effect(() => {
		if (!sourceBusy) editorLoading = null;
	});

	function addSourceFor(index: number) {
		if (sourceBusy) return;
		if (!folderId || !data.aiAvailable) {
			showSide = true;
			sideTab = 'library';
			return;
		}
		addingSourceFor = index;
		sourceInput?.click();
	}

	async function sourcePicked(e: Event) {
		const input = e.target as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		const index = addingSourceFor;
		addingSourceFor = null;
		if (!file || index === null) return;
		sourceBusy = true;
		const key = `upload:${file.name}:${file.size}:${file.lastModified}`;
		rememberUpload(key, file);
		const patchItem = (changes: Partial<LibraryItem>) =>
			(library = library.map((i) => (i.key === key ? { ...i, ...changes } : i)));
		try {
			let item = library.find((i) => i.key === key);
			if (!item || item.status !== 'ready') {
				if (!item)
					library = [
						...library,
						{ key, kind: 'upload', name: file.name, text: '', status: 'indexing', progress: 0 }
					];
				else patchItem({ status: 'indexing', progress: 0, error: undefined });
				editorLoading = m.evdSourceReading({ name: file.name });
				try {
					const {
						text,
						pages,
						file: fileId,
						fileStatus
					} = await indexFile(file, (percent) =>
						patchItem({ progress: percent >= 100 ? undefined : percent })
					);
					patchItem({
						text,
						pages,
						file: fileId,
						fileStatus,
						status: 'ready',
						progress: undefined
					});
				} catch (err) {
					patchItem({ status: 'failed', progress: undefined, error: (err as Error).message });
					throw err;
				}
				item = library.find((i) => i.key === key);
			}
			if (!item) return;
			await writeSectionFrom(index, item);
		} catch (err) {
			notify((err as Error).message || m.error(), 'error');
		} finally {
			sourceBusy = false;
		}
	}

	/** Write the nth "## " section from one library item: its body is proposed
	 * in place of the guidance lines, to accept or ignore. */
	async function writeSectionFrom(index: number, item: LibraryItem) {
		let seen = -1;
		const h = outline.findIndex((x) => x.level === 2 && ++seen === index);
		if (h < 0) return;
		const title = outline[h].text;
		editorLoading = m.evdSourceWriting({ title });
		let text = item.text ?? '';
		if (!text && item.kind !== 'upload') {
			text = await loadRecordText(item);
			if (text) library = library.map((i) => (i.key === item.key ? { ...i, text } : i));
		}
		// The section's own text, without pending suggestions or guidance lines.
		const before = sectionRange(h);
		const current = settlePending(before.lines.slice(before.start + 1, before.end).join('\n'))
			.split('\n')
			.filter((line) => !/^[_*\s]*✎/.test(line))
			.join('\n')
			.trim();
		const body = await callAssist({
			mode: 'insert',
			format: 'section',
			locale: activeLocale,
			section: title,
			source: { key: item.key, kind: item.kind, name: displayName(item), text },
			context: { ...assistantContext(), draft: '', section_text: current }
		});
		const written = String(body.markdown ?? '').trim();
		if (!written) return notify(m.evdSourceNothing(), 'error');
		// The whole section is proposed anew (the draft may have changed while
		// waiting, so it is read again): each change shows as a suggestion.
		const { lines, start, end } = sectionRange(h);
		const next = [...lines.slice(0, start + 1), '', written, '', ...lines.slice(end)];
		const source = [displayName(item), body.citation].filter(Boolean).join(' · ');
		// The section is no longer empty: it shows its source.
		const list = draftReview[activeLocale];
		if (list) {
			const updated = [...list];
			updated[index] = { empty: false, source };
			draftReview = { ...draftReview, [activeLocale]: updated };
		}
		const k = planIndex(h);
		if (k >= 0 && proposed && !proposed[k].sources.includes(displayName(item)))
			proposed = proposed.map((s, i) =>
				i === k ? { ...s, sources: [...s.sources, displayName(item)] } : s
			);
		editDraftFromChat(next.join('\n'), false, [source]);
		noteChange(m.evdHistInserted({ name: displayName(item) }));
		notify(m.evdSourceWritten({ title }));
	}
	const planned = $derived(Object.values(drafts).some((d) => d.trim()));
	const activeDraft = $derived(drafts[activeLocale]);
	// The drafts without pending suggestions (as if ignored): what is saved,
	// exported, previewed, translated, checked and read by the assistant.
	const settledDrafts = $derived({ ar: settlePending(drafts.ar), en: settlePending(drafts.en) });
	const settledDraft = $derived(settledDrafts[activeLocale]);

	// --- Autosave and version history ------------------------------------------------
	// The Documents model: the first save makes the document (a draft, one
	// document per language) and every later save updates each language's draft
	// revision, which keeps an entry of its version history. The document stays
	// a draft until it is sent for review.
	let autosave = $state(saved.autosave ?? true);
	let containerId: string | null = $state(saved.containerId ?? null);
	let revisionIds: Partial<Record<DraftLocale, string>> = $state(saved.revisionIds ?? {});
	let saveState: 'idle' | 'saving' | 'error' = $state('idle');
	let lastSavedAt: Date | null = $state(null);
	// What the next history entry says (the last flow or decision since the last save).
	let changeSummary = '';
	// What was saved last; the page opens "saved" so opening a draft saves nothing.
	let lastSavedJson = JSON.stringify(settledDrafts);
	let saveTimer: ReturnType<typeof setTimeout> | undefined;
	let historyEntries: HistoryEntry[] = $state([]);
	let historyLoading = $state(false);
	let comparing: { entry: HistoryEntry; before: string } | null = $state(null);

	// The review workflow on each language's revision (Documents): submitted
	// drafts are read-only until a reviewer requests changes.
	type RevisionState = {
		status: string;
		reviewer: string;
		comments: string;
		updated_at: string;
	};
	let revisionState: Partial<Record<DraftLocale, RevisionState>> = $state({});
	let addressed: string[] = $state(saved.addressed ?? []);
	const docStatus = $derived.by(() => {
		const states = Object.values(revisionState).map((s) => s!.status);
		if (!states.length) return 'draft';
		for (const s of ['change_requested', 'draft', 'in_review', 'validated', 'published']) {
			if (states.includes(s)) return s;
		}
		return 'draft';
	});
	const locked = $derived(['in_review', 'validated', 'published'].includes(docStatus));
	const decisions: ReviewerDecision[] = $derived.by(() => {
		const byKey = new Map<string, ReviewerDecision>();
		for (const [locale, s] of Object.entries(revisionState) as [DraftLocale, RevisionState][]) {
			if (s.status !== 'change_requested' && s.status !== 'validated' && s.status !== 'published')
				continue;
			const status = s.status === 'change_requested' ? 'change_requested' : 'validated';
			const key = `${status}|${s.reviewer}|${s.comments}`;
			const id = `${revisionIds[locale]}:${s.updated_at}`;
			const found = byKey.get(key);
			if (found) found.locales.push(locale);
			else
				byKey.set(key, {
					id,
					reviewer: s.reviewer,
					status,
					comments: s.comments,
					when: s.updated_at,
					locales: [locale],
					addressed: addressed.includes(id)
				});
		}
		return [...byKey.values()];
	});

	async function loadRevisionState() {
		const ids = Object.entries(revisionIds).filter(([, id]) => !!id) as [DraftLocale, string][];
		const rows = await Promise.all(
			ids.map(async ([locale, id]) => {
				const res = await fetch(`/document-revisions/${id}`).catch(() => null);
				const r = res?.ok ? await res.json() : null;
				if (!r) return null;
				const who = r.reviewer
					? `${r.reviewer.first_name ?? ''} ${r.reviewer.last_name ?? ''}`.trim() ||
						r.reviewer.email
					: '';
				return [
					locale,
					{
						status: String(r.status ?? 'draft'),
						reviewer: who ?? '',
						comments: String(r.reviewer_comments ?? ''),
						updated_at: String(r.updated_at ?? '')
					}
				] as const;
			})
		);
		revisionState = Object.fromEntries(rows.filter((r) => r !== null));
	}
	onMount(() => {
		if (containerId) loadRevisionState();
	});

	// --- Submit for review ---------------------------------------------------------
	let submitOpen = $state(false);
	let submitReviewers: string[] | null = $state(null);
	let submitVersions: Record<string, number> = $state({});
	const draftLocalesInOrder = $derived(
		(['ar', 'en'] as DraftLocale[]).filter((l) => drafts[l].trim())
	);
	const submitVersionsText = $derived(
		draftLocalesInOrder
			.map((l) => {
				const id = revisionIds[l];
				const v = id ? submitVersions[id] : undefined;
				return v ? `${LOCALE_NAMES[l]()} v${v}` : LOCALE_NAMES[l]();
			})
			.join(' · ')
	);
	function writtenCounts() {
		const sections = proposed ?? [];
		const author = sections.filter((s) => s.origin === 'author').length;
		return { assistant: sections.length - author, author };
	}

	async function openSubmit() {
		if (!planned) return notify(m.evdNeedsDraft(), 'error');
		submitOpen = true;
		submitReviewers = containerId ? null : [];
		const params = new URLSearchParams();
		if (containerId) params.set('container', containerId);
		for (const id of Object.values(revisionIds)) if (id) params.append('revision', id);
		if (!params.size) return;
		const res = await fetch(`/documents/new-evidence/review?${params}`).catch(() => null);
		const data = res?.ok ? await res.json() : null;
		submitReviewers = data?.reviewers ?? [];
		submitVersions = data?.versions ?? {};
	}

	async function confirmSubmit() {
		await save(true);
		submitOpen = false;
	}

	let withdrawing = $state(false);
	async function withdrawReview() {
		const ids = (Object.entries(revisionState) as [DraftLocale, RevisionState][])
			.filter(([, s]) => s.status === 'in_review')
			.map(([l]) => revisionIds[l])
			.filter(Boolean);
		if (!ids.length) return;
		withdrawing = true;
		try {
			const res = await fetch('/documents/new-evidence/review', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ revisions: ids })
			});
			const data = await res.json().catch(() => ({}));
			if (!res.ok) return notify(String(data.error ?? m.error()), 'error');
			await loadRevisionState();
			notify(m.evdWithdrawn());
		} finally {
			withdrawing = false;
		}
	}

	/** "Reopen draft and address": the requested change goes to the assistant. */
	function addressDecision(decision: ReviewerDecision) {
		addressed = [...addressed, decision.id];
		mode = 'edit';
		askPrefill = m.evdAddressPrefix({
			reviewer: decision.reviewer || m.evdReviewer(),
			comment: decision.comments
		});
		sideTab = 'assistant';
		showSide = true;
	}

	function noteChange(label: string) {
		changeSummary = label;
	}
	const covered = $derived(
		planned ? coverage(settledDraft, checklist) : checklist.map(() => false)
	);
	const coveredCount = $derived(covered.filter(Boolean).length);
	const outline = $derived(outlineFromMarkdown(activeDraft));
	const outlineNums = $derived(outlineNumbers(outline));

	let ribbonTab: RibbonTab = $state('ai');
	let mode: 'edit' | 'preview' | 'side' = $state('edit');
	let reviews: Review[] = $state([]);
	let reviewRunning: string | null = $state(null);
	let focusReview: string | null = $state(null);
	let showOutline = $state(true);
	let showSide = $state(true);
	let sideTab: 'assistant' | 'library' | 'comments' | 'history' = $state('library');

	let busy = $state(false);
	let translating = $state(false);
	let toast: { kind: 'info' | 'error'; text: string } | null = $state(null);
	let toastTimer: ReturnType<typeof setTimeout> | undefined;
	let editor: ReturnType<typeof BlockEditor> | undefined = $state();
	let briefInput: HTMLTextAreaElement | undefined = $state();

	function notify(text: string, kind: 'info' | 'error' = 'info') {
		toast = { kind, text };
		clearTimeout(toastTimer);
		toastTimer = setTimeout(() => (toast = null), 5000);
	}

	// --- @ mentions in the brief --------------------------------------------
	let mentionAt = $state(-1);
	/** What is typed after "@", up to the caret. */
	let mentionQuery = $state('');
	let mentionMenu: { handleKey: (e: KeyboardEvent) => boolean } | undefined = $state();

	function onBriefInput() {
		// Read the textarea itself: the bound value can lag one keystroke behind.
		const text = briefInput?.value ?? brief;
		const pos = briefInput?.selectionStart ?? text.length;
		const match = text.slice(0, pos).match(/(^|[^\p{L}\p{N}_])@([^\s@]*)$/u);
		mentionAt = match ? pos - match[2].length - 1 : -1;
		mentionQuery = match ? match[2] : '';
	}

	function onBriefKeydown(e: KeyboardEvent) {
		if (mentionAt >= 0) mentionMenu?.handleKey(e);
	}

	/** Items picked in the @ menu go to the library and are named in the brief. */
	function addMentions(items: LibraryItem[]) {
		if (mentionAt >= 0) {
			const end = mentionAt + 1 + mentionQuery.length;
			const names = items.map((i) => `@${i.name}`).join(', ');
			brief = `${brief.slice(0, mentionAt)}${names ? names + ' ' : ''}${brief.slice(end)}`;
		}
		const keys = new Set(library.map((i) => i.key));
		library = [...library, ...items.filter((i) => !keys.has(i.key))];
		mentionAt = -1;
		mentionQuery = '';
		briefInput?.focus();
	}

	// --- Planning --------------------------------------------------------------
	async function templateContent(locale: DraftLocale): Promise<string> {
		if (!templateRef) return '';
		for (const lang of [locale, 'en']) {
			const res = await fetch(
				`/document-templates?ref_id=${encodeURIComponent(templateRef)}&locale=${lang}`
			);
			if (!res.ok) continue;
			const body = await res.json();
			const content = (body.results ?? body)[0]?.content;
			if (content) return content;
		}
		return '';
	}

	// --- Assistant session -----------------------------------------------------
	// Kept here (not in the panel) so it survives switching tabs, and so Plan it
	// and Write a draft can report their progress in it.
	let session: SessionMessage[] = $state(
		(data.draftSession?.messages ?? []).map((msg) => ({
			role: msg.role,
			content: msg.content,
			...(msg.steps?.length ? { steps: msg.steps } : {}),
			...(msg.edit ? { edit: msg.edit } : {}),
			...(msg.kind === 'error' ? { error: true } : {}),
			...(msg.sources?.length ? { sources: msg.sources } : {})
		}))
	);

	/** Start a task in the session: the request, then a reply with its first step. */
	function startTask(request: string, firstStep: string): number {
		session = [
			...session,
			{ role: 'user', content: request },
			{ role: 'assistant', content: '', steps: [{ text: firstStep, state: 'running' }] }
		];
		return session.length - 1;
	}

	// Saved as you go: a session is created with the first finished message,
	// then each finished message is appended (a task once its steps are done).
	// "New session" archives the saved one. Saving the document attaches every
	// session started here, and its library, to the document.
	// A reopened draft carries on in its saved session.
	let sessionId: string | null = data.draftSession?.id ?? null;
	const sessionIds: string[] = sessionId ? [sessionId] : [];
	let savedCount = data.draftSession?.messages.length ?? 0;
	let messageIds: string[] = (data.draftSession?.messages ?? []).map((msg) => msg.id);
	let sentUndone: boolean[] = (data.draftSession?.messages ?? []).map((msg) => !!msg.edit?.undone);
	let persisting = false;

	async function sessionApi(path: string, method: 'POST' | 'PATCH', body: unknown) {
		const res = await fetch(`/documents/new-evidence/sessions${path ? `/${path}` : ''}`, {
			method,
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify(body)
		});
		const data = await res.json().catch(() => ({}));
		if (!res.ok) throw new Error(data.error ?? m.error());
		return data;
	}

	/** The outline as the session keeps it. */
	const outlinePayload = () => (proposed ?? []).map(({ id, ...section }) => section);
	let savedOutline = JSON.stringify(data.draftSession?.outline ?? []);

	async function ensureSession(): Promise<string> {
		if (sessionId) return sessionId;
		const outline = outlinePayload();
		const created = await sessionApi('', 'POST', {
			folder: folderId,
			title: sessionTitle,
			locale: activeLocale,
			outline,
			workspace: draftId,
			scope: sessionScope,
			carry_from: carryFrom
		});
		carryFrom = null;
		sessionSummary = String(created.summary ?? '');
		sessionId = created.id as string;
		sessionIds.push(sessionId);
		savedOutline = JSON.stringify(outline);
		return sessionId;
	}

	// The outline belongs to the session: saved to it shortly after each change
	// (Plan it, a rename, a move, assigned sources).
	let outlineTimer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const outline = JSON.stringify(outlinePayload());
		clearTimeout(outlineTimer);
		if (!folderId || outline === savedOutline || (outline === '[]' && !sessionId)) return;
		outlineTimer = setTimeout(async () => {
			try {
				const id = await ensureSession();
				if (outline === savedOutline) return;
				await sessionApi(id, 'PATCH', { outline: JSON.parse(outline) });
				savedOutline = outline;
			} catch {
				// Left unsaved; the next change retries.
			}
		}, 800);
		return () => clearTimeout(outlineTimer);
	});

	/** "New session": the current one is archived (it stays with the document)
	 * and a new one starts with its own name and scope, created at once so a
	 * carried summary is there for its first question. */
	async function startNewSession(choice: {
		title: string;
		scope: string[] | null;
		carry: boolean;
	}) {
		showNewSession = false;
		const old = sessionId;
		sessionId = null;
		savedOutline = '[]';
		savedCount = 0;
		messageIds = [];
		sentUndone = [];
		session = [];
		sessionTitle = choice.title;
		sessionScope = choice.scope;
		sessionSummary = '';
		carryFrom = choice.carry ? old : null;
		if (old) await sessionApi(old, 'PATCH', { status: 'archived' }).catch(() => {});
		if (!folderId) return;
		try {
			await ensureSession();
		} catch {
			notify(m.evdSessionNotStarted(), 'error');
		}
	}

	async function persistSession() {
		if (persisting || !folderId) return;
		persisting = true;
		try {
			if (session.length < savedCount) {
				// "New session" cleared the conversation.
				const old = sessionId;
				sessionId = null;
				savedOutline = '[]';
				savedCount = 0;
				messageIds = [];
				sentUndone = [];
				if (old) await sessionApi(old, 'PATCH', { status: 'archived' });
			}
			let end = session.findIndex(
				(msg, i) => i >= savedCount && msg.steps?.some((s) => s.state === 'running')
			);
			if (end === -1) end = session.length;
			const batch = session.slice(savedCount, end);
			if (batch.length) await ensureSession();
			for (let i = 0; i < batch.length; i += 20) {
				const chunk = batch.slice(i, i + 20);
				const rows = await sessionApi(`${sessionId}/messages`, 'POST', {
					messages: chunk.map(({ role, content, steps, edit, error, sources }) => ({
						role,
						content,
						steps,
						edit,
						error,
						sources
					}))
				});
				messageIds.push(...rows.map((r: { id: string }) => r.id));
				sentUndone.push(...chunk.map((msg) => !!msg.edit?.undone));
				savedCount += chunk.length;
			}
			// Undo on an applied edit.
			for (let i = 0; i < savedCount; i++) {
				const undone = session[i]?.edit?.undone;
				if (undone === undefined || undone === sentUndone[i] || !messageIds[i]) continue;
				await sessionApi(`${sessionId}/messages/${messageIds[i]}`, 'PATCH', { undone });
				sentUndone[i] = undone;
			}
		} catch {
			// Left unsaved; the next change retries.
		} finally {
			persisting = false;
		}
		const pending =
			session.length < savedCount ||
			session.slice(savedCount).some((msg) => !msg.steps?.some((s) => s.state === 'running'));
		if (pending && sessionId) queueMicrotask(persistSession);
	}

	$effect(() => {
		// Any change to the conversation (a new message, a finished task, an undo).
		void session.map((msg) => [msg.steps?.length, msg.edit?.undone]);
		persistSession();
	});

	function updateTask(index: number, steps: SessionStep[], content = '', error = false) {
		session = session.map((msg, i) => (i === index ? { ...msg, steps, content, error } : msg));
	}

	// --- Outline proposed (Plan it, with AI) ---------------------------------
	// Where a section came from: the organisation's template, a requirement,
	// Muhkam's built-in outline when no template is picked, or the author.
	type Origin = 'template' | 'requirement' | 'default' | 'author';
	interface OutlineSection {
		id: number;
		title: string;
		purpose: string;
		origin: Origin;
		ref_ids: string[];
		sources: string[];
	}
	let sectionSeq = 0;
	let proposed: OutlineSection[] | null = $state(
		data.draftSession?.outline.length
			? data.draftSession.outline.map((s) => ({ ...s, id: ++sectionSeq }))
			: null
	);
	let sectionMenu: number | null = $state(null);
	let sourcesMenu = $state(false);
	let editingPurpose: number | null = $state(null);

	$effect(() => {
		if (sectionMenu === null) return;
		const close = (e: PointerEvent) => {
			if (!(e.target as HTMLElement).closest('[data-section-menu]')) {
				sectionMenu = null;
				sourcesMenu = false;
			}
		};
		window.addEventListener('pointerdown', close);
		return () => window.removeEventListener('pointerdown', close);
	});

	function renameSection(id: number) {
		sectionMenu = null;
		requestAnimationFrame(() => {
			const input = document.getElementById(`section-title-${id}`) as HTMLInputElement | null;
			input?.focus();
			input?.select();
		});
	}

	function editSectionPurpose(id: number) {
		sectionMenu = null;
		editingPurpose = id;
		requestAnimationFrame(() => document.getElementById(`section-purpose-${id}`)?.focus());
	}

	/** Assign sources: tick or untick a library item for a section. */
	function toggleSectionSource(id: number, name: string) {
		if (!proposed) return;
		proposed = proposed.map((s) =>
			s.id !== id
				? s
				: {
						...s,
						sources: s.sources.includes(name)
							? s.sources.filter((x) => x !== name)
							: [...s.sources, name]
					}
		);
	}
	let dragSection: number | null = $state(null);
	let writing = $state(false);
	const ORIGIN_LABELS: Record<Origin, () => string> = {
		template: m.evdOriginTemplate,
		requirement: m.evdOriginRequirement,
		default: m.evdOriginDefault,
		author: m.evdOriginAuthor
	};
	const ORIGIN_STYLES: Record<Origin, string> = {
		template: 'bg-[#EAF1FF] text-[#0064B0]',
		requirement: 'bg-[#F1EEFF] text-[#4F3BD8]',
		default: 'bg-gray-100 text-gray-700',
		author: 'bg-green-50 text-green-800'
	};

	/** The headings of a template's Markdown, each with the first line under it. */
	function templateSections(markdown: string): { title: string; description: string }[] {
		const out: { title: string; description: string }[] = [];
		let inFence = false;
		for (const raw of markdown.split(/\r?\n/)) {
			if (/^\s*```/.test(raw)) inFence = !inFence;
			if (inFence) continue;
			const heading = raw.match(/^#{2,4}\s+(.+?)\s*#*\s*$/);
			if (heading) out.push({ title: heading[1].replace(/^\d+[.)]\s*/, ''), description: '' });
			else if (out.length && raw.trim() && !out[out.length - 1].description)
				out[out.length - 1].description = raw.trim().replace(/^[-*>]\s*/, '');
		}
		return out;
	}

	/** Tone and length for the model, in English (it writes in the target language). */
	function styleForAi(): string {
		const toneText = {
			formal: 'Formal and precise.',
			plain: 'Plain, everyday words; short sentences.',
			regulatory: 'Regulatory register: mirror the wording of the requirements.'
		}[tone];
		const lengthText =
			length >= 4 ? 'Detailed: cover every point fully.' : `About ${length} page(s).`;
		return [toneText, lengthText, customStyle.trim()].filter(Boolean).join(' ');
	}

	async function callAssist(body: Record<string, unknown>) {
		const res = await fetch('/documents/new-evidence/assist', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ folder: folderId, ...body })
		});
		const data = await res.json().catch(() => ({}));
		if (!res.ok) throw new Error(data.error ?? data.message ?? m.error());
		return data;
	}

	async function plan() {
		if (!folderId) {
			showMore = true;
			return notify(m.evdNoDomain(), 'error');
		}
		if (!data.aiAvailable) return planLocally();
		if ((planned || proposed) && !confirm(m.evdReplanConfirm())) return;
		busy = true;
		const task = startTask(m.evdTaskPlan(), m.evdStepPlanning());
		try {
			const locale = selectedLocales[0];
			const body = await callAssist({
				mode: 'outline',
				locale,
				context: { ...assistantContext(), draft: '' },
				template_sections: templateSections(await templateContent(locale))
			});
			proposed = (body.sections ?? []).map((s: Omit<OutlineSection, 'id'>) => ({
				...s,
				// Template sections without a picked template are the built-in outline.
				origin: s.origin === 'template' && !templateRef ? 'default' : s.origin,
				id: ++sectionSeq
			}));
			drafts = { ar: '', en: '' };
			activeLocale = locale;
			showBrief = false;
			const sections = proposed ?? [];
			const unsourced = sections.filter((s) => !s.sources.length).length;
			updateTask(
				task,
				[
					{ text: m.evdStepProposed({ count: sections.length }), state: 'done' },
					...(unsourced
						? [{ text: m.evdStepUnsourced({ count: unsourced }), state: 'done' as const }]
						: [])
				],
				m.evdPlanDone()
			);
		} catch (e) {
			const message = (e as Error).message || m.error();
			updateTask(task, [{ text: m.evdStepPlanning(), state: 'failed' }], message, true);
			notify(message, 'error');
		} finally {
			busy = false;
		}
	}

	/** Write a draft: the AI writes the first language from the outline, then
	 * translates it when both languages are wanted. */
	async function writeDraft() {
		if (!proposed?.length) return;
		writing = true;
		showSide = true;
		sideTab = 'assistant';
		const sections = proposed;
		const task = startTask(m.evdTaskWrite(), m.evdStepWriting({ count: sections.length }));
		try {
			const [first, second] = selectedLocales;
			const words = length >= 4 ? 2000 : length * 500;
			const body = await callAssist({
				mode: 'draft',
				locale: first,
				context: { ...assistantContext(), draft: '' },
				sections: proposed.map(({ id, ...s }) => s),
				style: styleForAi(),
				words
			});
			const next: Record<DraftLocale, string> = { ar: '', en: '' };
			next[first] = body.content;
			const review = reviewFor(sections, body.content);
			draftReview = { ar: null, en: null, [first]: review };
			drafts = next;
			noteChange(m.evdHistFirstDraft());
			activeLocale = first;
			mode = 'edit';
			const steps: SessionStep[] = [
				{ text: m.evdStepWrote({ count: review.filter((r) => !r.empty).length }), state: 'done' },
				...sections.flatMap((s, i) =>
					!review[i].empty
						? []
						: [{ text: m.evdStepLeftEmpty({ number: i + 1 }), state: 'done' as const }]
				)
			];
			updateTask(task, steps);
			if (second) {
				translating = true;
				const language = LOCALE_NAMES[second]();
				updateTask(task, [
					...steps,
					{ text: m.evdStepTranslating({ language }), state: 'running' }
				]);
				try {
					const tr = await callAssist({
						mode: 'translate',
						content: body.content,
						target_locale: second
					});
					drafts = { ...drafts, [second]: tr.content };
					draftReview = { ...draftReview, [second]: review };
					steps.push({ text: m.evdStepTranslated({ language }), state: 'done' });
				} catch (e) {
					steps.push({ text: (e as Error).message || m.error(), state: 'failed' });
				} finally {
					translating = false;
				}
			}
			updateTask(task, steps, m.evdDraftDone({ language: LOCALE_NAMES[first]() }));
		} catch (e) {
			const message = (e as Error).message || m.error();
			updateTask(
				task,
				[{ text: m.evdStepWriting({ count: sections.length }), state: 'failed' }],
				message,
				true
			);
			notify(message, 'error');
		} finally {
			writing = false;
		}
	}

	function moveSection(from: number, to: number) {
		if (!proposed || to < 0 || to >= proposed.length || from === to) return;
		const next = [...proposed];
		const [item] = next.splice(from, 1);
		next.splice(to, 0, item);
		proposed = next;
	}

	function removeSection(index: number) {
		if (!proposed) return;
		proposed = proposed.filter((_, i) => i !== index);
		sectionMenu = null;
	}

	// --- Section menu in the draft (the outline panel, draft mode) -----------------
	// The same actions as the outline step, on the draft's own "## " sections:
	// the outline (its titles, purposes and sources) follows when it matches.
	let draftMenu: number | null = $state(null);
	// Opened from the outline panel, or from the ⋯ beside a heading in the editor
	// (then shown at that spot).
	let draftMenuIn: 'panel' | 'editor' = $state('panel');
	let draftMenuAt = $state({ x: 0, y: 0 });

	/** The ⋯ beside the nth "## " section in the editor. */
	function openEditorSectionMenu(section: number, at: { x: number; y: number }) {
		let seen = -1;
		const h = outline.findIndex((x) => x.level === 2 && ++seen === section);
		if (h < 0) return;
		draftSourcesMenu = false;
		draftMenuIn = 'editor';
		draftMenuAt = { x: Math.min(at.x, window.innerWidth - 272), y: at.y };
		draftMenu = h;
	}
	let draftSourcesMenu = $state(false);
	let renamingHeading: number | null = $state(null);
	let headingText = $state('');
	let coveringHeading: number | null = $state(null);
	let coversText = $state('');

	$effect(() => {
		if (draftMenu === null) return;
		const close = (e: PointerEvent) => {
			if (!(e.target as HTMLElement).closest('[data-draft-section-menu]')) {
				draftMenu = null;
				draftSourcesMenu = false;
			}
		};
		window.addEventListener('pointerdown', close);
		return () => window.removeEventListener('pointerdown', close);
	});

	/** The heading's section: its lines, from the heading to the next heading
	 * of the same level or higher. */
	function sectionRange(h: number) {
		const lines = activeDraft.split(/\r?\n/);
		const start = outline[h].line;
		let end = lines.length;
		for (let j = h + 1; j < outline.length; j++) {
			if (outline[j].level <= outline[h].level) {
				end = outline[j].line;
				break;
			}
		}
		return { lines, start, end };
	}

	/** The heading's place among the draft's "## " sections. */
	function sectionNumber(h: number) {
		return outline.slice(0, h + 1).filter((x) => x.level === 2).length - 1;
	}

	/** The matching outline section, when the outline still matches the draft. */
	function planIndex(h: number): number {
		if (!proposed?.length || !outline[h]) return -1;
		// By title first: the author may have added or removed sections in the
		// draft; then by place, while the counts still agree.
		const title = outline[h].text.trim().toLowerCase();
		const byTitle = proposed.findIndex((s) => s.title.trim().toLowerCase() === title);
		if (byTitle >= 0) return byTitle;
		const count = outline.filter((x) => x.level === 2).length;
		return proposed.length === count ? sectionNumber(h) : -1;
	}

	/** The heading's outline section, added to the outline when it has none
	 * (a section written straight into the draft). */
	function ensurePlanIndex(h: number): number {
		const k = planIndex(h);
		if (k >= 0) return k;
		const next = [...(proposed ?? [])];
		const at = Math.min(sectionNumber(h), next.length);
		next.splice(at, 0, {
			id: ++sectionSeq,
			title: outline[h].text,
			purpose: '',
			origin: 'author',
			ref_ids: [],
			sources: []
		});
		proposed = next;
		return at;
	}

	function writeSections(lines: string[], label: string) {
		drafts = { ...drafts, [activeLocale]: lines.join('\n') };
		noteChange(label);
	}

	/** Keep the "drafted / left empty" marks in step with the sections. */
	function spliceReview(at: number, remove: number, add: (ReviewSection | null)[] = []) {
		const list = draftReview[activeLocale];
		if (!list) return;
		const next = [...list];
		next.splice(at, remove, ...add);
		draftReview = { ...draftReview, [activeLocale]: next };
	}

	/** Rename in the document itself: the heading's text is selected to type over. */
	function startRenameHeading(h: number) {
		draftMenu = null;
		mode = 'edit';
		requestAnimationFrame(() => editor?.selectHeading(h));
	}

	function commitRenameHeading() {
		const h = renamingHeading;
		renamingHeading = null;
		const text = headingText.trim();
		if (h === null || !text || !outline[h] || text === outline[h].text) return;
		const { lines, start } = sectionRange(h);
		lines[start] = `${'#'.repeat(outline[h].level)} ${text}`;
		const k = planIndex(h);
		if (k >= 0 && proposed)
			proposed = proposed.map((s, i) => (i === k ? { ...s, title: text } : s));
		writeSections(lines, m.evdHistSectionRenamed());
	}

	/** Edited in a box at the menu, over the document. */
	function startCoversHeading(h: number) {
		draftMenu = null;
		coveringHeading = h;
		const k = planIndex(h);
		coversText = k >= 0 && proposed ? proposed[k].purpose : '';
		requestAnimationFrame(() => document.getElementById('draft-covers-box')?.focus());
	}

	/** What the section covers changes in the outline, and the assistant is
	 * asked to rewrite the section for it. */
	function commitCoversHeading() {
		const h = coveringHeading;
		coveringHeading = null;
		const text = coversText.trim();
		if (h === null || !text || !outline[h]) return;
		const k = planIndex(h);
		if (k >= 0 && proposed)
			proposed = proposed.map((s, i) => (i === k ? { ...s, purpose: text } : s));
		askPrefill = m.evdRewriteSectionPrefix({ title: outline[h].text, covers: text });
		sideTab = 'assistant';
		showSide = true;
	}

	function toggleHeadingSource(h: number, name: string) {
		const k = ensurePlanIndex(h);
		if (!proposed?.[k]) return;
		const adding = !proposed[k].sources.includes(name);
		toggleSectionSource(proposed[k].id, name);
		const item = library.find((i) => displayName(i) === name);
		if (adding && item && data.aiAvailable && !sourceBusy) {
			draftMenu = null;
			draftSourcesMenu = false;
			sourceBusy = true;
			writeSectionFrom(sectionNumber(h), item)
				.catch((err) => notify((err as Error).message || m.error(), 'error'))
				.finally(() => (sourceBusy = false));
			return;
		}
		const sources = proposed[k].sources;
		const number = sectionNumber(h);
		const entry = draftReview[activeLocale]?.[number];
		if (entry && !entry.empty) spliceReview(number, 1, [{ ...entry, source: sources.join(' · ') }]);
	}

	function addSectionBelowHeading(h: number) {
		draftMenu = null;
		const { lines, end } = sectionRange(h);
		const title = m.evdNewSection();
		const before = end > 0 && lines[end - 1].trim() ? [''] : [];
		lines.splice(end, 0, ...before, `## ${title}`, '', '');
		const k = planIndex(h);
		if (k >= 0) {
			addSection(k + 1);
			if (proposed) proposed = proposed.map((s, i) => (i === k + 1 ? { ...s, title } : s));
		}
		spliceReview(sectionNumber(h) + 1, 0, [null]);
		writeSections(lines, m.evdHistSectionAdded());
	}

	function removeHeadingSection(h: number) {
		draftMenu = null;
		if (!confirm(m.evdRemoveSectionConfirm({ title: outline[h].text }))) return;
		const { lines, start, end } = sectionRange(h);
		const k = planIndex(h);
		const number = sectionNumber(h);
		lines.splice(start, end - start);
		if (k >= 0) removeSection(k);
		spliceReview(number, 1);
		writeSections(lines, m.evdHistSectionRemoved());
	}

	/** From the left outline: open the outline step on that section. */
	function jumpToSection(id: number) {
		showBrief = false;
		requestAnimationFrame(() => {
			const el = document.getElementById(`outline-section-${id}`);
			el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
			el?.querySelector('input')?.focus();
		});
	}

	/** A blank section at `at` (the end by default). */
	function addSection(at = proposed?.length ?? 0) {
		const next = [...(proposed ?? [])];
		next.splice(at, 0, {
			id: ++sectionSeq,
			title: '',
			purpose: '',
			origin: 'author',
			ref_ids: [],
			sources: []
		});
		proposed = next;
	}

	/** Without AI: build the draft locally from the template and the config. */
	async function planLocally() {
		if (planned && !confirm(m.evdReplanConfirm())) return;
		busy = true;
		try {
			const next: Record<DraftLocale, string> = { ar: '', en: '' };
			for (const locale of selectedLocales) {
				next[locale] = buildTemplateDraft({
					locale,
					title: name,
					documentTypeLabel: documentTypeLabel(documentType),
					brief,
					requirements: selectedReqs,
					checklist,
					library,
					tone,
					length,
					customStyle,
					templateContent: await templateContent(locale),
					startFrom,
					sections: activeConfig?.sections
				});
			}
			drafts = next;
			activeLocale = selectedLocales[0];
			showBrief = false;
			mode = 'edit';
		} catch {
			notify(m.error(), 'error');
		} finally {
			busy = false;
		}
	}

	// --- Editing helpers -------------------------------------------------------
	function setDraft(value: string) {
		// A suggestion decided (accepted or ignored) is an entry of its own,
		// named after the flow that made it when there was one.
		if (countPending(value) < countPending(drafts[activeLocale]) && !changeSummary) {
			noteChange(m.evdHistSuggestionDecided());
		}
		drafts = { ...drafts, [activeLocale]: value };
	}

	/** The assistant edited the draft (from chat): show it, return what it replaced. */
	/** An edit from the chat: shown in the draft as suggestions (Accept /
	 * Edit / Ignore) for each block it adds, changes or removes. `restore`
	 * (the message's Undo) puts a draft back as it was. */
	function editDraftFromChat(markdown: string, restore = false, sources: string[] = []): string {
		const previous = activeDraft;
		mode = 'edit';
		if (restore) setDraft(markdown);
		else {
			// The editor may only now be mounting (from preview or review):
			// the edit waits for it, and never goes in without the boxes.
			const propose = (tries: number) => {
				if (editor) editor.proposeDraft(markdown, sources.join(' · '));
				else if (tries > 0) requestAnimationFrame(() => propose(tries - 1));
				else notify(m.evdEditNotShown(), 'error');
			};
			tick().then(() => propose(30));
		}
		return previous;
	}

	// The ribbon's Home and Insert buttons act on the block editor.
	const wrap = (mark: 'bold' | 'italic') => editor?.toggleMark(mark);
	const setBlock = (key: string) => editor?.setBlock(key);
	const insert = (text: string) => editor?.insertMarkdown(text);
	const insertTable = () => editor?.insertTable();

	/** An item removed from the library leaves the drafts and the outline too. */
	function forgetLibraryItem(item: LibraryItem) {
		let lines = 0;
		const next = { ...drafts };
		for (const locale of Object.keys(next) as DraftLocale[]) {
			const result = removeLibraryReferences(next[locale], item);
			next[locale] = result.markdown;
			lines += result.removed;
		}
		drafts = next;
		const names = [item.name, displayName(item)].filter((n) => n && n.length >= 3);
		if (proposed)
			proposed = proposed.map((s) => ({
				...s,
				sources: s.sources.filter((src) => !names.some((n) => src.includes(n) || n.includes(src)))
			}));
		if (startFromKey === item.key) startFromKey = '';
		if (lines) notify(m.evdLibraryRemovedFromDraft({ name: displayName(item), count: lines }));
	}

	// --- Library: upload indexing and "Insert as" ---------------------------
	let askPrefill = $state('');

	/** Upload and index a file. XMLHttpRequest, not fetch, so the upload's
	 * progress can be shown; 100 means sent and now being indexed. */
	function indexFile(file: File, onProgress?: (percent: number) => void): Promise<IndexedUpload> {
		const form = new FormData();
		form.set('folder', folderId);
		form.set('file', file);
		return new Promise((resolve, reject) => {
			const xhr = new XMLHttpRequest();
			xhr.open('POST', '/documents/new-evidence/index');
			xhr.responseType = 'json';
			xhr.upload.onprogress = (e) => {
				if (e.lengthComputable) onProgress?.(Math.round((e.loaded / e.total) * 100));
			};
			xhr.upload.onload = () => onProgress?.(100);
			xhr.onload = () => {
				const body = (xhr.response ?? {}) as Record<string, unknown>;
				if (xhr.status >= 200 && xhr.status < 300) {
					resolve({
						text: String(body.text ?? ''),
						pages: Number(body.pages ?? 0),
						file: body.file ? String(body.file) : undefined,
						fileStatus: (body.file_status as IndexedUpload['fileStatus']) ?? undefined
					});
				} else {
					reject(new Error(String(body.error ?? body.folder ?? m.evdIndexFailed())));
				}
			};
			xhr.onerror = () => reject(new Error(m.evdIndexFailed()));
			xhr.send(form);
		});
	}

	/** A library item as a table, chart, brief or summary, proposed in the
	 * cursor's section (a suggestion the author accepts, edits or ignores). */
	async function insertAs(item: LibraryItem, format: InsertFormat) {
		if (!editor) return;
		const section = editor.currentSection();
		try {
			const body = await callAssist({
				mode: 'insert',
				format,
				locale: activeLocale,
				section: section?.title ?? '',
				source: { key: item.key, kind: item.kind, name: displayName(item), text: item.text ?? '' },
				context: { ...assistantContext(), draft: '' }
			});
			let markdown = String(body.markdown ?? '');
			if (format === 'chart' && body.chart)
				markdown = [chartMarkdown(body.chart, activeLocale === 'ar'), markdown]
					.filter(Boolean)
					.join('\n\n');
			const source = [displayName(item), body.citation].filter(Boolean).join(' · ');
			editor.insertSuggestion(markdown, source);
			noteChange(m.evdHistInserted({ name: displayName(item) }));
		} catch (e) {
			notify((e as Error).message || m.error(), 'error');
		}
	}

	function askAbout(item: LibraryItem) {
		askPrefill = m.evdAskAboutPrefix({ name: displayName(item) });
		sideTab = 'assistant';
		showSide = true;
	}

	function libraryLink(item: LibraryItem): string {
		if (item.kind === 'document' && item.id) return `[${item.name}](document:${item.id})`;
		return item.href ? `[${displayName(item)}](${item.href})` : displayName(item);
	}

	/** From the left outline: the n-th heading of the draft. */
	function jumpTo(index: number) {
		mode = 'edit';
		requestAnimationFrame(() => editor?.scrollToHeading(index));
	}

	// --- AI ----------------------------------------------------------------------
	function checkRequirements() {
		if (!planned) return notify(m.evdNeedsDraft(), 'error');
		showOutline = true;
		notify(m.evdCoverageChecked({ covered: coveredCount, total: checklist.length }));
	}

	/** The language the text is written in (by its letters), or null when it has none. */
	function textLanguage(text: string): DraftLocale | null {
		const arabic = (text.match(/[\u0600-\u06FF]/g) ?? []).length;
		const latin = (text.match(/[A-Za-z]/g) ?? []).length;
		if (!arabic && !latin) return null;
		return arabic >= latin ? 'ar' : 'en';
	}

	/** Translate goes to the other language than the text is in: English to
	 * Arabic, Arabic to English. */
	function translateTargetFor(from: DraftLocale): DraftLocale {
		const lang = textLanguage(drafts[from]) ?? from;
		return lang === 'ar' ? 'en' : 'ar';
	}
	const translateTarget = $derived(translateTargetFor(activeLocale));

	async function translate(fromLocale?: DraftLocale) {
		if (!planned) return notify(m.evdNeedsDraft(), 'error');
		const from = fromLocale ?? activeLocale;
		const target: DraftLocale = translateTargetFor(from);
		const sourceText = settlePending(drafts[from]);
		if (!sourceText.trim()) return notify(m.evdNeedsDraft(), 'error');
		translating = true;
		try {
			const res = await fetch('/documents/new-evidence/assist', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					folder: folderId,
					mode: 'translate',
					content: sourceText,
					target_locale: target
				})
			});
			const body = await res.json().catch(() => ({}));
			if (!res.ok) return notify(body.error ?? m.error(), 'error');
			if (languages !== 'both') languages = 'both';
			// The translation is proposed in the other version: each change is
			// highlighted there to accept, edit or ignore. An empty version gets
			// it all as one addition.
			// Text in the wrong version (English in the Arabic one) is translated
			// in place: there is no other version to keep in step.
			if (target !== from) translations = { [target]: translationRecord(from, drafts[from]) };
			noteChange(m.evdHistTranslated({ to: LOCALE_NAMES[target](), from: LOCALE_NAMES[from]() }));
			activeLocale = target;
			editDraftFromChat(body.content, false, [
				m.evdTranslatedFrom({ language: LOCALE_NAMES[from]() })
			]);
			notify(m.evdTranslatedReview({ language: LOCALE_NAMES[target]() }));
		} catch {
			notify(m.error(), 'error');
		} finally {
			translating = false;
		}
	}

	/** Translate one block of the source into the version behind, as a suggestion there. */
	async function translateBlock(index: number) {
		const target = behindSide;
		const record = target ? translations[target] : undefined;
		if (!target || !record || translatingBlock !== null) return;
		const sourceBlock = splitBlocks(drafts[record.from])[index];
		if (!sourceBlock) return;
		translatingBlock = index;
		try {
			const res = await fetch('/documents/new-evidence/assist', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					folder: folderId,
					mode: 'translate',
					content: sourceBlock,
					target_locale: target
				})
			});
			const body = await res.json().catch(() => ({}));
			if (!res.ok) return notify(body.error ?? m.error(), 'error');
			const blocks = splitBlocks(drafts[target]);
			if (index < blocks.length) blocks[index] = String(body.content ?? '').trim();
			else blocks.push(String(body.content ?? '').trim());
			const fresh = translationRecord(record.from, drafts[record.from]);
			const kept = [...(record.blocks ?? fresh.blocks ?? [])];
			kept[index] = fresh.blocks![index];
			translations = { [target]: { ...record, blocks: kept, source: fresh.source } };
			activeLocale = target;
			editDraftFromChat(joinBlocks(blocks), false, [
				m.evdTranslatedFrom({ language: LOCALE_NAMES[record.from]() })
			]);
			notify(m.evdTranslatedReview({ language: LOCALE_NAMES[target]() }));
		} catch {
			notify(m.error(), 'error');
		} finally {
			translatingBlock = null;
		}
	}

	function assistantContext() {
		return {
			title: name,
			document_type: documentType,
			brief,
			requirements: selectedReqs.map((r) => ({
				ref_id: r.ref_id,
				name: r.name,
				description: r.description,
				typical_evidence: r.typical_evidence
			})),
			checklist: checklist.map((c) => c.text),
			library: scopedLibrary.map(
				(i) =>
					`${kindLabel(i.kind)}: ${displayName(i)}${i.text ? ` — ${i.text.slice(0, 4000)}` : ''}`
			),
			// For retrieval: the server finds each item's indexed text by its key
			// in this draft's saved library and sends its relevant passages.
			workspace: draftId,
			library_keys: scopedLibrary.map((i) => i.key),
			earlier_session: sessionSummary,
			// Before a draft, the outline is what the assistant works on.
			outline: proposed?.map((s) => ({ title: s.title, purpose: s.purpose })) ?? [],
			draft: settledDraft
		};
	}

	/** The assistant's changed outline: sections it kept (same title) keep
	 * their sources and requirements; new ones are the author's. */
	function applyOutlineFromChat(sections: { title: string; purpose: string }[]) {
		const before = proposed ?? [];
		const used = new Set<number>();
		const key = (s: string) => s.trim().toLowerCase();
		proposed = sections.map((s) => {
			const match = before.find((b) => !used.has(b.id) && key(b.title) === key(s.title));
			if (match) {
				used.add(match.id);
				return { ...match, purpose: s.purpose || match.purpose };
			}
			return {
				id: ++sectionSeq,
				title: s.title,
				purpose: s.purpose,
				origin: 'author' as const,
				ref_ids: [],
				sources: []
			};
		});
		showBrief = false;
		noteChange(m.evdHistOutlineChanged());
	}

	// --- Review as a reader ---------------------------------------------------------
	const openComments = $derived(reviews.reduce((n, r) => n + r.open, 0));

	async function loadReviews() {
		const res = await fetch(`/documents/new-evidence/reviews?draft=${draftId}`).catch(() => null);
		const data = res?.ok ? await res.json() : null;
		if (Array.isArray(data?.reviews)) reviews = data.reviews;
	}
	onMount(() => {
		loadReviews();
	});

	/** The AI reads the draft as this reader; its comments land in Comments. */
	// --- Ask AI about the selection ---------------------------------------------------
	// The same AI options as the AI tab, scoped to the selected text. Its only
	// context is library items: one pulled from Muhkam joins the library first.
	let selChosen: string[] = $state([]);
	let selJustAdded: string[] = $state([]);
	let selBusy = $state(false);
	let selError = $state('');
	let selPicking = $state(false);

	function libraryLine(i: LibraryItem) {
		return `${kindLabel(i.kind)}: ${displayName(i)}${i.text ? ` — ${i.text.slice(0, 4000)}` : ''}`;
	}

	/** Picked from Muhkam in the selection toolbar: into the library, then chosen. */
	function addFromSelection(picked: LibraryItem[]) {
		selPicking = false;
		const taken = new Set(library.map((i) => i.key));
		const fresh = asPending(picked, taken);
		library = [...library, ...fresh];
		for (const item of fresh) {
			if (item.status !== 'indexing') continue;
			loadRecordText(item).then((text) => {
				library = library.map((i) =>
					i.key === item.key ? { ...i, text: text || i.text, status: 'ready' } : i
				);
			});
		}
		selJustAdded = [...selJustAdded, ...fresh.map((i) => i.key)];
		selChosen = [...new Set([...selChosen, ...picked.map((i) => i.key)])];
		notify(m.evdAddedToLibrary({ count: fresh.length || picked.length }));
	}

	async function runSelection(
		info: SelectionInfo,
		action: SelectionAction,
		options: { style?: RewriteStyle; instruction?: string }
	) {
		if (selBusy) return;
		if (!folderId) return void (selError = m.evdNoDomain());
		selBusy = true;
		selError = '';
		const chosenItems = library.filter((i) => selChosen.includes(i.key));
		try {
			const res = await fetch('/documents/new-evidence/assist', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					mode: 'selection',
					folder: folderId,
					selection: info.text,
					action,
					style: options.style ?? '',
					instruction: options.instruction ?? '',
					context: {
						title: name,
						library: chosenItems.map(libraryLine),
						workspace: draftId,
						library_keys: chosenItems.map((i) => i.key)
					}
				})
			});
			const body = await res.json().catch(() => ({}));
			if (!res.ok) {
				selError = body.error || m.error();
				return;
			}
			const full = editor?.withSelection(
				info.from,
				info.to,
				String(body.markdown ?? ''),
				action === 'continue' ? 'after' : 'replace'
			);
			if (!full) {
				selError = m.evdSelectionChanged();
				return;
			}
			// A suggestion to accept, edit or ignore, like every AI change.
			editDraftFromChat(full, false, chosenItems.map(displayName));
			noteChange(
				action === 'continue'
					? m.evdHistContinued()
					: action === 'rewrite'
						? m.evdHistRewritten()
						: m.evdHistAsked()
			);
			info.close();
		} catch {
			selError = m.error();
		} finally {
			selBusy = false;
		}
	}

	async function commentOnSelection(info: SelectionInfo, text: string) {
		if (!folderId) return notify(m.evdNoDomain(), 'error');
		selBusy = true;
		selError = '';
		try {
			const res = await fetch('/documents/new-evidence/reviews', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					draft: draftId,
					folder: folderId,
					locale: activeLocale,
					comment: { quote: info.text.slice(0, 500), text }
				})
			});
			const data = await res.json().catch(() => ({}));
			if (!res.ok) {
				selError = data.error || m.error();
				return;
			}
			reviews = [data as Review, ...reviews];
			notify(m.evdCommentAdded());
			info.close();
		} catch {
			selError = m.error();
		} finally {
			selBusy = false;
		}
	}

	async function runReview(role: string) {
		if (reviewRunning || !folderId) return;
		reviewRunning = role;
		focusReview = null;
		sideTab = 'comments';
		showSide = true;
		try {
			const res = await fetch('/documents/new-evidence/reviews', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					draft: draftId,
					folder: folderId,
					role,
					locale: activeLocale,
					context: assistantContext()
				})
			});
			const data = await res.json().catch(() => ({}));
			if (!res.ok) return notify(data.error || m.evdReviewFailed(), 'error');
			reviews = [data as Review, ...reviews];
			focusReview = data.id;
			notify(m.evdReviewDone({ role: roleLabel(role), count: (data as Review).comments.length }));
		} catch {
			notify(m.evdReviewFailed(), 'error');
		} finally {
			reviewRunning = null;
		}
	}

	async function toggleComment(review: Review, comment: ReviewComment) {
		const status = comment.status === 'open' ? 'closed' : 'open';
		const res = await fetch('/documents/new-evidence/reviews', {
			method: 'PATCH',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ draft: draftId, review: review.id, comment: comment.id, status })
		}).catch(() => null);
		const data = res?.ok ? ((await res.json()) as Review) : null;
		if (!data) return notify(m.evdCommentNotChanged(), 'error');
		reviews = reviews.map((r) => (r.id === data.id ? data : r));
	}

	function showQuote(quote: string) {
		if (mode !== 'edit') mode = 'edit';
		tick().then(() => {
			if (!editor?.findText(quote)) notify(m.evdQuoteNotFound(), 'error');
		});
	}

	// --- File --------------------------------------------------------------------
	/** Save the drafts into the document (made on the first save). The
	 * document's context (requirements, checklist, library, sessions) goes with
	 * the first save and with Save / Submit. */
	async function saveDocument(opts: { submit?: boolean; withContext?: boolean } = {}) {
		const json = JSON.stringify(settledDrafts);
		const summary = changeSummary || m.evdHistEdited();
		const res = await fetch('/documents/new-evidence/save', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify(documentBody(!!opts.submit, opts.withContext || !containerId, summary))
		});
		const body = await res.json().catch(() => ({}));
		if (res.status === 409 && body.error === 'name_taken') {
			nameTaken = { name: body.name, existing: body.existing ?? null };
			return { ok: false as const, body: { error: m.evdNameTaken({ name: body.name }) } };
		}
		if (!res.ok) return { ok: false as const, body };
		nameTaken = null;
		if (body.adopted) notify(m.evdSavedAsNewVersion({ name }));
		containerId = body.id;
		revisionIds = { ...revisionIds, ...(body.revisions ?? {}) };
		lastSavedJson = json;
		lastSavedAt = new Date();
		if (changeSummary === summary) changeSummary = '';
		if (sideTab === 'history') loadHistory();
		if (opts.submit || docStatus !== 'draft') loadRevisionState();
		return { ok: true as const, body };
	}

	// The title is already a document in this domain: no autosave until renamed.
	let nameTaken = $state<{ name: string; existing: string | null } | null>(null);
	const nameBlocked = $derived(!containerId && !!nameTaken && nameTaken.name === name);

	function renameForClash() {
		const stem = name.replace(/\s*\(\d+\)$/, '');
		let n = 2;
		while (`${stem} (${n})` === nameTaken?.name) n++;
		name = `${stem} (${n})`;
		nameTaken = null;
	}

	async function autosaveNow() {
		if (saveState === 'saving' || !planned || !folderId || nameBlocked) return;
		if (JSON.stringify(settledDrafts) === lastSavedJson) return;
		saveState = 'saving';
		const result = await saveDocument().catch(() => ({ ok: false as const, body: {} }));
		saveState = result.ok ? 'idle' : 'error';
	}

	$effect(() => {
		const json = JSON.stringify(settledDrafts);
		clearTimeout(saveTimer);
		if (!autosave || locked || nameBlocked || !planned || !folderId || json === lastSavedJson)
			return;
		saveTimer = setTimeout(autosaveNow, 2500);
		return () => clearTimeout(saveTimer);
	});

	async function loadHistory() {
		const ids = Object.entries(revisionIds).filter(([, id]) => !!id) as [DraftLocale, string][];
		if (!ids.length) return;
		historyLoading = true;
		try {
			const lists = await Promise.all(
				ids.map(async ([locale, revision]) => {
					const res = await fetch(`/documents/new-evidence/history?revision=${revision}`);
					const rows: any[] = res.ok ? await res.json() : [];
					const oldestFirst = [...rows].sort((a, b) => a.created_at.localeCompare(b.created_at));
					return oldestFirst.map(
						(row, i): HistoryEntry => ({
							id: row.id,
							revision,
							locale,
							version: i + 1,
							summary: row.summary ?? '',
							editor: row.editor
								? `${row.editor.first_name ?? ''} ${row.editor.last_name ?? ''}`.trim() ||
									row.editor.email
								: '',
							created_at: row.created_at,
							current: i === oldestFirst.length - 1
						})
					);
				})
			);
			historyEntries = lists.flat().sort((a, b) => b.created_at.localeCompare(a.created_at));
		} finally {
			historyLoading = false;
		}
	}

	async function snapshot(entry: HistoryEntry): Promise<string | null> {
		const res = await fetch(
			`/documents/new-evidence/history?revision=${entry.revision}&edit=${entry.id}`
		);
		if (!res.ok) {
			notify(m.error(), 'error');
			return null;
		}
		return String((await res.json()).content ?? '');
	}

	async function compareVersion(entry: HistoryEntry) {
		const before = await snapshot(entry);
		if (before !== null) comparing = { entry, before };
	}

	/** Put a version back: it becomes the draft, and the next save records it. */
	async function restoreVersion(entry: HistoryEntry, content?: string) {
		const text = content ?? (await snapshot(entry));
		if (text === null) return;
		comparing = null;
		mode = 'edit';
		drafts = { ...drafts, [entry.locale]: text };
		activeLocale = entry.locale;
		noteChange(m.evdHistRestored({ version: entry.version }));
		notify(m.evdVersionRestored({ version: entry.version }));
	}

	function openHistory() {
		sideTab = 'history';
		showSide = true;
		loadHistory();
	}

	function documentBody(submit: boolean, withContext: boolean, summary: string) {
		return {
			container: containerId ?? undefined,
			summary,
			name,
			ref_id: refId,
			document_type: documentType,
			folder: folderId,
			applied_controls: data.appliedControls.map((c) => c.id),
			locales: [activeLocale, ...selectedLocales.filter((l) => l !== activeLocale)],
			drafts: settledDrafts,
			submit,
			// Kept with the document: what it was made for and its checklist.
			context: withContext
				? {
						blueprint: activeConfig?.key ?? 'evidence',
						requirement_assessments: selectedReqs.map((r) => r.id),
						applied_controls: data.appliedControls.map((c) => c.id),
						coverage_items: checklist.map((c, i) => ({
							refId: c.refId,
							text: c.text,
							source: c.source,
							status: covered[i] ? 'covered' : 'open',
							generated_by: checklistByAi && aiChecklist ? 'ai' : 'rules'
						})),
						sources: librarySources(),
						assistant_sessions: sessionIds,
						workspace: draftId
					}
				: undefined
		};
	}

	async function save(submit: boolean) {
		if (!planned) return notify(m.evdNeedsDraft(), 'error');
		busy = true;
		clearTimeout(saveTimer);
		try {
			const { ok, body } = await saveDocument({ submit, withContext: true });
			if (!ok) {
				const detail = body.error ?? body.folder ?? body.__all__ ?? Object.values(body)[0];
				return notify(String(detail ?? m.error()), 'error');
			}
			// The drafting page stays the document's home: it shows the review status.
			if (submit && !body.submitted) notify(m.evdSavedNotSubmitted(), 'error');
			else notify(submit ? m.evdSubmittedForReview() : m.evdDraftSavedHere());
		} catch {
			notify(m.error(), 'error');
		} finally {
			busy = false;
		}
	}

	/** Export PDF: the draft (as saved: pending suggestions left out) rendered
	 * on the server as a styled PDF, right to left in Arabic and left to right
	 * in English, and downloaded straight away. */
	let exportingPdf = $state(false);
	async function exportPdf() {
		if (!planned || !settledDraft.trim()) return notify(m.evdNeedsDraft(), 'error');
		exportingPdf = true;
		try {
			const res = await fetch('/documents/new-evidence/pdf', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					folder: folderId,
					title: name,
					locale: activeLocale,
					markdown: settledDraft
				})
			});
			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				return notify(data.error ?? m.error(), 'error');
			}
			const blob = await res.blob();
			const a = document.createElement('a');
			a.href = URL.createObjectURL(blob);
			a.download = `${(name || 'evidence-document').trim().replace(/[\\/:*?"<>|]+/g, '-')}.${activeLocale}.pdf`;
			document.body.appendChild(a);
			a.click();
			a.remove();
			setTimeout(() => URL.revokeObjectURL(a.href), 1000);
		} catch {
			notify(m.error(), 'error');
		} finally {
			exportingPdf = false;
		}
	}

	function leave() {
		goto(getSecureRedirect(data.next) || '/documents');
	}

	function discard() {
		if (planned && !confirm(m.evdDiscardConfirm())) return;
		leave();
	}

	async function loadFolders() {
		if (folderOptions.length > 1) return;
		const res = await fetch('/folders?content_type=DO&content_type=GL&limit=200');
		if (!res.ok) return;
		const body = await res.json();
		folderOptions = (body.results ?? body).map((f: any) => ({ id: f.id, name: f.str ?? f.name }));
	}

	$effect(() => {
		if (showMore) loadFolders();
	});

	const ribbonTabs: { key: RibbonTab; label: () => string }[] = [
		{ key: 'file', label: m.evdFile },
		{ key: 'home', label: m.evdHome },
		{ key: 'insert', label: m.evdInsert },
		{ key: 'ai', label: m.evdAi },
		{ key: 'view', label: m.evdView }
	];
	// The page fills the window below the app's header, so the side panel (and
	// the assistant's message box) never needs the window to scroll.
	let pageEl: HTMLDivElement | undefined = $state();
	let pageHeight = $state('calc(100vh - 4.5rem)');
	function fitHeight() {
		if (!pageEl) return;
		const top = pageEl.getBoundingClientRect().top + window.scrollY;
		const parent = pageEl.parentElement;
		const below = parent ? parseFloat(getComputedStyle(parent).paddingBottom) || 0 : 0;
		pageHeight = `${Math.max(480, window.innerHeight - top - below)}px`;
	}
	onMount(() => {
		fitHeight();
		window.addEventListener('resize', fitHeight);
		return () => window.removeEventListener('resize', fitHeight);
	});

	const ribbonBtn =
		'inline-flex items-center gap-1.5 rounded px-2 py-1 text-xs text-gray-700 hover:bg-gray-100 disabled:opacity-40 disabled:hover:bg-transparent';
</script>

{#snippet draftSectionItems(h: number, k: number)}
	<button
		type="button"
		class="block w-full rounded-lg px-4 py-2 text-start hover:bg-[#EEF1FF]"
		role="menuitem"
		onclick={() => startRenameHeading(h)}>{m.evdRenameSection()}</button
	>
	<button
		type="button"
		class="block w-full rounded-lg px-4 py-2 text-start hover:bg-[#EEF1FF]"
		role="menuitem"
		onclick={() => startCoversHeading(h)}>{m.evdChangeSectionCovers()}</button
	>
	<div class="my-1 border-t border-gray-100"></div>
	<button
		type="button"
		class="block w-full rounded-lg px-4 py-2 text-start hover:bg-[#EEF1FF]"
		role="menuitem"
		onclick={() => addSectionBelowHeading(h)}>{m.evdAddSectionBelow()}</button
	>
	<button
		type="button"
		class="block w-full rounded-lg px-4 py-2 text-start hover:bg-red-50 hover:text-red-700"
		role="menuitem"
		onclick={() => removeHeadingSection(h)}>{m.evdRemoveSection()}</button
	>
{/snippet}

{#snippet selectionTools(info: SelectionInfo)}
	<SelectionAsk
		words={info.words}
		{library}
		chosen={selChosen}
		justAdded={selJustAdded}
		busy={selBusy}
		error={selError}
		onChoose={(keys) => (selChosen = keys)}
		onAddFromMuhkam={() => (selPicking = true)}
		onRun={(action, options) => runSelection(info, action, options)}
		onComment={(text) => commentOnSelection(info, text)}
	/>
{/snippet}

<svelte:head><title>{m.evdNewEvidenceDocument()}</title></svelte:head>

<div
	bind:this={pageEl}
	class="flex flex-col bg-white"
	style="height: {pageHeight}"
	data-testid="new-evidence-page"
>
	<!-- Header -->
	<header class="flex items-center justify-between gap-4 border-b border-gray-200 px-4 py-2">
		<nav class="min-w-0 truncate text-sm">
			<a href="/documents" class="text-gray-500 hover:text-[#004F8C]">{m.documents()}</a>
			<span class="text-gray-400">›</span>
			<span class="font-semibold text-gray-900">{name || m.evdNewEvidenceDocument()}</span>
		</nav>
		<div class="flex items-center gap-2">
			<div class="flex overflow-hidden rounded-md border border-gray-200 text-xs" role="tablist">
				{#each selectedLocales as locale}
					<button
						type="button"
						role="tab"
						aria-selected={activeLocale === locale}
						class="px-3 py-1 {activeLocale === locale
							? 'bg-[#0A1628] font-semibold text-white'
							: 'bg-white text-gray-700'}"
						onclick={() => (activeLocale = locale)}
					>
						{LOCALE_NAMES[locale]()}
						{#if !drafts[locale].trim()}
							<span class="ms-1 font-normal opacity-70">{m.evdNotStarted()}</span>
						{:else if behind[locale]}
							<span
								class="ms-1 font-normal opacity-80"
								title={m.evdBehindHint({
									language: LOCALE_NAMES[translations[locale]?.from ?? locale]()
								})}
								><span class="inline-block h-1.5 w-1.5 rounded-full bg-amber-500 align-middle"
								></span>
								{m.evdBehind()}</span
							>
						{/if}
					</button>
				{/each}
			</div>
			{#if !locked}
				<span
					class="rounded px-2 py-0.5 text-xs font-medium {docStatus === 'in_review'
						? 'bg-[#E6E8FB] text-[#3A2DB0]'
						: docStatus === 'change_requested'
							? 'bg-red-100 text-red-800'
							: docStatus === 'validated' || docStatus === 'published'
								? 'bg-green-100 text-green-800'
								: 'bg-amber-100 text-amber-800'}"
					data-testid="doc-status"
					>{docStatus === 'in_review'
						? m.evdStatusInReview()
						: docStatus === 'change_requested'
							? m.evdStatusChangesRequested()
							: docStatus === 'validated' || docStatus === 'published'
								? m.evdStatusApproved()
								: m.draft()}</span
				>
			{/if}
			{#if docStatus === 'in_review'}
				<!-- Submitted: a state, not an action; Withdraw takes it back (CISO's review step). -->
				<span
					class="inline-flex items-stretch overflow-hidden rounded-lg border border-[#C9CEF5] bg-[#F3F4FE] text-xs font-semibold text-[#3A2DB0]"
					data-testid="submitted-state"
				>
					<span class="inline-flex items-center gap-1.5 px-3 py-1.5">
						<i class="fa-solid fa-paper-plane"></i>{m.evdSubmitted()}
						<span class="font-normal text-[#5B52C9]">· {m.evdAwaitingReview()}</span>
					</span>
					<button
						type="button"
						class="border-s border-[#C9CEF5] bg-white px-3 font-semibold text-gray-700 hover:bg-gray-50 hover:text-gray-900 disabled:opacity-50"
						disabled={withdrawing}
						onclick={withdrawReview}
						data-testid="withdraw-review-header"
						>{#if withdrawing}<i class="fa-solid fa-spinner fa-spin"
							></i>{:else}{m.evdWithdraw()}{/if}</button
					>
				</span>
			{:else if docStatus === 'validated' || docStatus === 'published'}
				<span
					class="inline-flex items-center gap-1.5 rounded-lg border border-green-200 bg-green-50 px-3 py-1.5 text-xs font-semibold text-green-800"
					data-testid="approved-state"
				>
					<i class="fa-solid fa-circle-check"></i>{docStatus === 'published'
						? m.evdStatusPublished()
						: m.evdStatusApproved()}
				</span>
			{:else}
				<button
					type="button"
					class="inline-flex items-center gap-1.5 rounded-lg bg-amber-400 px-3.5 py-1.5 text-xs font-semibold text-amber-950 shadow-sm transition hover:bg-amber-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:bg-gray-100 disabled:text-gray-400 disabled:shadow-none"
					disabled={!planned || busy}
					title={planned ? '' : m.evdNeedsDraft()}
					onclick={openSubmit}
					data-testid="submit-for-review"
				>
					{#if busy}<i class="fa-solid fa-spinner fa-spin"></i>{:else}<i
							class="fa-solid fa-paper-plane"
						></i>{/if}{docStatus === 'change_requested' ? m.evdResubmit() : m.submitForReview()}
				</button>
			{/if}
		</div>
	</header>

	<div class="flex min-h-0 flex-1">
		<!-- Outline -->
		{#if showOutline}
			<aside
				class="w-60 shrink-0 overflow-y-auto border-e border-gray-200 p-4 text-xs"
				data-testid="outline"
			>
				<h3 class="font-semibold uppercase tracking-wide text-gray-900">
					{panelTitle('outline', m.evdOutline())}
				</h3>
				{#if outline.length}
					<ul class="mt-2 space-y-1">
						{#each outline as heading, h}
							{@const menuable = heading.level === 2 && mode === 'edit' && !locked}
							{@const k = menuable ? planIndex(h) : -1}
							<li
								class="group/heading"
								style="padding-inline-start: {(heading.level - 1) * 0.75}rem"
							>
								<div class="flex items-start gap-1">
									{#if renamingHeading === h}
										<input
											id="draft-heading-{h}"
											class="input h-7 min-w-0 flex-1 px-2 text-xs"
											bind:value={headingText}
											onblur={commitRenameHeading}
											onkeydown={(e) => {
												if (e.key === 'Enter') commitRenameHeading();
												if (e.key === 'Escape') renamingHeading = null;
											}}
										/>
									{:else}
										<button
											type="button"
											class="flex min-w-0 flex-1 gap-1.5 text-start text-gray-700 hover:text-[#004F8C]"
											onclick={() => jumpTo(h)}
											>{#if outlineNums[h]}<span class="shrink-0 tabular-nums text-gray-400"
													>{outlineNums[h]}.</span
												>{/if}<span>{heading.text}</span></button
										>
									{/if}
									{#if menuable}
										<div class="relative shrink-0" data-draft-section-menu>
											<button
												type="button"
												class="rounded px-1 text-gray-400 hover:bg-gray-100 hover:text-gray-800 {draftMenu ===
												h
													? 'text-gray-800 ring-2 ring-[#4F3BD8]'
													: 'opacity-0 focus:opacity-100 group-hover/heading:opacity-100'}"
												aria-label={m.more()}
												aria-haspopup="menu"
												aria-expanded={draftMenu === h}
												data-testid="draft-section-menu"
												onclick={(ev) => {
													const r = ev.currentTarget.getBoundingClientRect();
													draftMenuAt = {
														x: Math.min(r.left, window.innerWidth - 336),
														y: r.bottom + 4
													};
													draftSourcesMenu = false;
													draftMenuIn = 'panel';
													draftMenu = draftMenu === h ? null : h;
												}}><i class="fa-solid fa-ellipsis"></i></button
											>
											{#if draftMenu === h && draftMenuIn === 'panel'}
												<div
													class="absolute start-0 top-7 z-30 w-64 rounded-xl border border-gray-200 bg-white p-1.5 text-sm text-gray-900 shadow-xl"
													role="menu"
												>
													{@render draftSectionItems(h, k)}
												</div>
											{/if}
										</div>
									{/if}
								</div>
							</li>
						{/each}
					</ul>
				{:else if proposed?.length}
					<ol class="mt-2 space-y-1" data-testid="outline-proposed-list">
						{#each proposed as section, i (section.id)}
							<li class="flex items-start gap-1.5">
								<span class="w-4 shrink-0 text-gray-400">{i + 1}.</span>
								<button
									type="button"
									class="min-w-0 flex-1 text-start text-gray-700 hover:text-[#004F8C]"
									onclick={() => jumpToSection(section.id)}
									>{section.title || m.evdSectionTitle()}</button
								>
								{#if !section.sources.length}
									<span
										class="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400"
										title={m.evdNoSource()}
									></span>
								{/if}
							</li>
						{/each}
					</ol>
				{:else}
					<p class="mt-2 text-gray-400">—</p>
				{/if}

				<h3
					class="mt-6 flex items-center gap-2 font-semibold uppercase tracking-wide text-gray-900"
				>
					{checklistPanel
						? panelTitle(checklistPanel.kind, m.evdShouldCover())
						: m.evdShouldCover()}
					{#if false && checklistByAi && coverageStatus === 'ai'}<!-- the "AI" tag: hidden for now -->
						<span
							class="rounded bg-[#EEF0FF] px-1.5 py-0.5 text-[10px] font-medium normal-case tracking-normal text-[#3B2DB0]"
							title={m.evdCoverageByAiHint()}
							data-testid="coverage-ai-tag"
							><i class="fa-solid fa-wand-magic-sparkles me-1"></i>{m.evdCoverageByAi()}</span
						>
					{/if}
				</h3>
				{#if checklistByAi && coverageStatus === 'failed'}
					<p class="mt-2 text-gray-500" data-testid="coverage-failed">
						{m.evdCoverageFailed()}
						{#if coverageError}<span class="block text-[11px] text-gray-400">{coverageError}</span
							>{/if}
						<button type="button" class="text-[#4F3BD8] underline" onclick={loadAiChecklist}
							>{m.evdCoverageRetry()}</button
						>
					</p>
				{/if}
				{#if checklistByAi && selectedReqs.length}
					<p class="mt-2">
						<span class="rounded bg-gray-100 px-1.5 py-0.5 font-mono text-[11px] text-gray-700"
							>{selectedReqs[0].ref_id}{selectedReqs.length > 1
								? ` +${selectedReqs.length - 1}`
								: ''}</span
						>
					</p>
				{/if}
				{#if checklistByAi && coverageStatus === 'loading'}
					<div class="mt-3" data-testid="coverage-loading" aria-busy="true">
						<p class="text-[#3B2DB0]">
							<i class="fa-solid fa-spinner fa-spin me-1"></i>{coverageWriting
								? m.evdCoverageWriting()
								: m.evdCoverageLoading()}
						</p>
						<ul class="mt-3 space-y-3" aria-hidden="true">
							{#each [90, 75, 85, 60, 70] as width}
								<li class="flex items-center gap-2">
									<span class="h-3.5 w-3.5 shrink-0 animate-pulse rounded-full bg-gray-200"></span>
									<span class="h-3 animate-pulse rounded bg-gray-200" style="width: {width}%"
									></span>
								</li>
							{/each}
						</ul>
					</div>
				{:else if checklist.length}
					<ul class="mt-3 space-y-2" data-testid="coverage-list">
						{#each checklist as item, i}
							<li class="flex items-start gap-2 text-gray-700">
								<i
									class="mt-0.5 {covered[i]
										? 'fa-solid fa-circle-check text-green-600'
										: 'fa-regular fa-circle text-gray-400'}"
								></i>
								<span>{item.text}</span>
							</li>
						{/each}
					</ul>
					<p class="mt-3 text-gray-500">
						{m.evdCoveredSoFar({ covered: coveredCount, total: checklist.length })}
					</p>
				{:else}
					<p class="mt-2 text-gray-500">{m.evdNoCoveragePoints()}</p>
				{/if}
			</aside>
		{/if}

		<!-- Ribbon + page -->
		<main class="flex min-w-0 flex-1 flex-col">
			<div class="border-b border-gray-200 px-3">
				<div class="flex gap-1 text-xs" role="tablist">
					{#each ribbonTabs as tab}
						<button
							type="button"
							role="tab"
							aria-selected={ribbonTab === tab.key}
							class="border-b-2 px-2 py-1.5 {ribbonTab === tab.key
								? 'border-[#0077CC] font-semibold text-gray-900'
								: 'border-transparent text-gray-600 hover:text-gray-900'}"
							onclick={() => (ribbonTab = tab.key)}>{tab.label()}</button
						>
					{/each}
				</div>
				<div class="flex flex-wrap items-center gap-1 py-1.5" data-testid="ribbon-{ribbonTab}">
					{#if ribbonTab === 'file'}
						<button
							type="button"
							class={ribbonBtn}
							disabled={!planned || busy}
							onclick={() => save(false)}
							><i class="fa-solid fa-floppy-disk"></i>{m.evdSaveDraft()}</button
						>
						<button
							type="button"
							class="{ribbonBtn} {sideTab === 'history' ? 'bg-[#EEF0FD] text-[#3A2DB0]' : ''}"
							onclick={openHistory}
							data-testid="version-history-open"
							><i class="fa-solid fa-clock-rotate-left"></i>{m.evdVersionHistory()}</button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={!planned || exportingPdf}
							onclick={exportPdf}
							data-testid="export-pdf"
							><i class="fa-solid {exportingPdf ? 'fa-spinner fa-spin' : 'fa-file-pdf'}"
							></i>{m.evdExportPdf()}</button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={(!planned && !proposed) || showBrief}
							onclick={() => (showBrief = true)}
							><i class="fa-solid fa-pen-to-square"></i>{m.evdBackToBrief()}</button
						>
						<button type="button" class={ribbonBtn} onclick={discard}
							><i class="fa-solid fa-trash-can"></i>{m.evdDiscard()}</button
						>
					{:else if ribbonTab === 'home'}
						{@const off = !planned || mode !== 'edit'}
						<button
							type="button"
							class={ribbonBtn}
							disabled={off}
							title={m.evdBold()}
							onclick={() => wrap('bold')}><i class="fa-solid fa-bold"></i></button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={off}
							title={m.evdItalic()}
							onclick={() => wrap('italic')}><i class="fa-solid fa-italic"></i></button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={off}
							onclick={() => setBlock('heading2')}
							><i class="fa-solid fa-heading"></i>{m.evdHeading()}</button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={off}
							onclick={() => setBlock('heading3')}>{m.evdSubheading()}</button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={off}
							title={m.evdBulletList()}
							onclick={() => setBlock('bulletList')}><i class="fa-solid fa-list-ul"></i></button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={off}
							title={m.evdNumberedList()}
							onclick={() => setBlock('numberedList')}><i class="fa-solid fa-list-ol"></i></button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={off}
							title={m.evdQuote()}
							onclick={() => setBlock('quote')}><i class="fa-solid fa-quote-left"></i></button
						>
					{:else if ribbonTab === 'insert'}
						{@const off = !planned || mode !== 'edit'}
						<button type="button" class={ribbonBtn} disabled={off} onclick={insertTable}
							><i class="fa-solid fa-table"></i>{m.evdTable()}</button
						>
						{#if !off}
							<ChipMenu label={m.evdRequirementReference()} icon="fa-list-check">
								{#snippet children(close)}
									{#each requirements as req}
										<button
											type="button"
											class="block w-full rounded px-2 py-1.5 text-start hover:bg-[#EAF1FF]"
											onclick={() => {
												insert(`**${req.ref_id}** ${req.name}`);
												close();
											}}><span class="font-mono">{req.ref_id}</span> {req.name}</button
										>
									{:else}
										<p class="px-2 py-1.5 text-gray-500">{m.evdNoResults()}</p>
									{/each}
								{/snippet}
							</ChipMenu>
							<ChipMenu label={m.evdLibraryReference()} icon="fa-book">
								{#snippet children(close)}
									{#each library.filter((i) => !i.alwaysOn) as item (item.key)}
										<button
											type="button"
											class="block w-full truncate rounded px-2 py-1.5 text-start hover:bg-[#EAF1FF]"
											onclick={() => {
												insert(libraryLink(item));
												close();
											}}>{displayName(item)}</button
										>
									{:else}
										<p class="px-2 py-1.5 text-gray-500">{m.evdNoResults()}</p>
									{/each}
								{/snippet}
							</ChipMenu>
						{/if}
					{:else if ribbonTab === 'ai'}
						<button type="button" class={ribbonBtn} disabled={!planned} onclick={checkRequirements}
							><i class="fa-regular fa-clipboard"></i>{m.evdCheckAgainstRequirements()}</button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={!planned || !data.aiAvailable || translating}
							title={data.aiAvailable ? '' : m.evdAiNotConfigured()}
							onclick={() => translate()}
							data-testid="translate"
						>
							<i class="fa-solid {translating ? 'fa-spinner fa-spin' : 'fa-rotate'}"
							></i>{translating
								? m.evdTranslating()
								: m.evdTranslateTo({ language: LOCALE_NAMES[translateTarget]() })}
						</button>
						{#if planned}
							<ChipMenu label={m.evdReviewAs()} icon="fa-eye" panelClass="p-0" testid="review-as">
								{#snippet children(close)}
									<ReviewMenu
										{reviews}
										locale={uiLocale}
										running={reviewRunning}
										onAsk={(role) => {
											close();
											runReview(role);
										}}
										onOpenReview={(id) => {
											close();
											focusReview = id;
											sideTab = 'comments';
											showSide = true;
										}}
									/>
								{/snippet}
							</ChipMenu>
						{:else}
							<button type="button" class={ribbonBtn} disabled
								><i class="fa-solid fa-eye"></i>{m.evdReviewAs()}<i
									class="fa-solid fa-caret-down text-[10px]"
								></i></button
							>
						{/if}
					{:else if ribbonTab === 'view'}
						<button type="button" class={ribbonBtn} onclick={() => (showOutline = !showOutline)}
							><i class="fa-solid {showOutline ? 'fa-square-check' : 'fa-square'}"
							></i>{m.evdOutlinePanel()}</button
						>
						<button type="button" class={ribbonBtn} onclick={() => (showSide = !showSide)}
							><i class="fa-solid {showSide ? 'fa-square-check' : 'fa-square'}"
							></i>{m.evdSidePanel()}</button
						>
						<button
							type="button"
							class={ribbonBtn}
							disabled={!planned}
							onclick={() => {
								mode = mode === 'edit' ? 'preview' : 'edit';
							}}
							><i class="fa-solid {mode === 'edit' ? 'fa-eye' : 'fa-pen'}"></i>{mode === 'edit'
								? m.evdPreview()
								: m.edit()}</button
						>
						<button
							type="button"
							class="{ribbonBtn} {mode === 'side' ? 'bg-[#EEF0FD] text-[#3A2DB0]' : ''}"
							disabled={!planned}
							aria-pressed={mode === 'side'}
							onclick={() => (mode = mode === 'side' ? 'edit' : 'side')}
							data-testid="side-by-side-toggle"
							><i class="fa-solid fa-table-columns"></i>{m.evdSideBySide()}</button
						>
					{/if}
					{#if planned}
						<span
							class="ms-auto shrink-0 text-xs text-gray-500"
							data-testid="save-status"
							aria-live="polite"
						>
							{#if locked}{m.evdReadOnly()}{:else if saveState === 'saving'}{m.evdSaving()}{:else if saveState === 'error'}<span
									class="text-red-600">{m.evdNotSaved()}</span
								>{:else if !autosave}{m.evdAutosaveOff()}{:else if lastSavedAt}{m.evdAutosavedAt({
									time: lastSavedAt.toLocaleTimeString(uiLocale, {
										hour: '2-digit',
										minute: '2-digit',
										hour12: false
									})
								})}{:else}{m.evdAutosaveOn()}{/if}
						</span>
					{/if}
				</div>
			</div>

			<div class="relative flex-1 overflow-y-auto bg-gray-100 p-6">
				{#if toast}
					<div
						class="sticky top-0 z-10 mx-auto mb-3 max-w-5xl rounded-lg px-4 py-2 text-sm shadow {toast.kind ===
						'error'
							? 'bg-red-50 text-red-800'
							: 'bg-[#EAF1FF] text-[#0A1628]'}"
						role="status"
					>
						{toast.text}
					</div>
				{/if}

				<div class="mx-auto max-w-5xl rounded-lg bg-white p-6 shadow-sm">
					{#if showBrief}
						<!-- Prompt card -->
						<section
							class="rounded-xl border border-[#0077CC]/40 p-4 shadow-sm"
							data-testid="prompt-card"
						>
							<h2 class="font-semibold text-gray-900">{m.evdWhatDoYouNeed()}</h2>
							<div class="relative">
								<textarea
									bind:this={briefInput}
									bind:value={brief}
									oninput={onBriefInput}
									onkeydown={onBriefKeydown}
									onclick={onBriefInput}
									rows="4"
									class="mt-2 w-full resize-none border-0 p-0 text-gray-800 focus:ring-0"
									data-testid="brief"
								></textarea>
								{#if mentionAt >= 0}
									<div class="absolute start-0 top-full z-20">
										<MentionMenu
											bind:this={mentionMenu}
											query={mentionQuery}
											requirements={selectedReqs}
											appliedControls={data.appliedControls.map((c) => ({
												id: c.id,
												name: c.name,
												meta: c.status ?? ''
											}))}
											taken={new Set(library.map((i) => i.key))}
											onAdd={addMentions}
											onClose={() => {
												mentionAt = -1;
												briefInput?.focus();
											}}
										/>
									</div>
								{/if}
							</div>
							<p class="text-xs text-gray-500">{m.evdBriefHint()}</p>

							{#if startFrom}
								<p
									class="mt-2 inline-flex items-center gap-2 rounded bg-[#EAF1FF] px-2 py-1 text-xs text-[#0064B0]"
								>
									{m.evdStartingFrom({ name: startFrom.name })}
									<button type="button" aria-label={m.remove()} onclick={() => (startFromKey = '')}
										><i class="fa-solid fa-xmark"></i></button
									>
								</p>
							{/if}

							<div class="mt-3 flex flex-wrap items-center gap-2">
								{#if requirements.length}
									<ChipMenu
										accent
										icon="fa-shield-halved"
										testid="chip-requirements"
										label={selectedReqs.length
											? `${selectedReqs[0].ref_id}${selectedReqs.length > 1 ? ` +${selectedReqs.length - 1}` : ''}`
											: m.evdRequirements()}
										panelClass=""
									>
										{#snippet children(close)}
											<RequirementsMenu
												audit={data.audit}
												known={requirements}
												selectedIds={selectedReqIds}
												startedId={data.requirements[0]?.id}
												onDone={(chosen) => {
													pickRequirements(chosen);
													close();
												}}
											/>
										{/snippet}
									</ChipMenu>
								{/if}

								<ChipMenu
									icon="fa-table-columns"
									testid="chip-template"
									label={m.evdTemplateChip({
										name: templateTitle ?? documentTypeLabel(documentType)
									})}
								>
									{#snippet children(close)}
										<p
											class="px-2 pt-1 text-xs font-semibold uppercase tracking-wide text-gray-500"
										>
											{m.evdTemplatesFor({
												type: documentTypeLabel(documentType),
												language: LOCALE_NAMES[primaryLocale]()
											})}
										</p>
										{#each templates as template}
											<button
												type="button"
												class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-start hover:bg-[#EAF1FF] {templateRef ===
												template.id
													? 'bg-[#EEF0FF] font-medium text-[#3B2DB0]'
													: ''}"
												onclick={() => {
													templateRef = template.id;
													close();
												}}
											>
												<i
													class="fa-solid fa-check w-4 text-[#0064B0] {templateRef === template.id
														? ''
														: 'invisible'}"
												></i>
												<span class="min-w-0 flex-1 truncate">{template.title}</span>
												<span class="shrink-0 text-xs font-normal text-gray-500"
													>{template.builtin
														? m.evdTemplateBuiltIn()
														: m.evdTemplateYourOrg()}</span
												>
											</button>
										{/each}
										<button
											type="button"
											class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-start hover:bg-[#EAF1FF] {!templateRef
												? 'bg-[#EEF0FF] font-medium text-[#3B2DB0]'
												: ''}"
											onclick={() => {
												templateRef = '';
												close();
											}}
											data-testid="template-none"
										>
											<i
												class="fa-solid fa-check w-4 text-[#0064B0] {templateRef
													? 'invisible'
													: ''}"
											></i>{m.evdNoTemplate()}
										</button>
										<p
											class="mt-1 border-t border-gray-100 px-2 pt-2 text-xs font-semibold uppercase tracking-wide text-gray-500"
										>
											{m.evdOtherDocumentTypes()}
										</p>
										{#each DOCUMENT_TYPES.filter((type) => type.key !== documentType) as type}
											{@const count = (
												(data.templates as Record<string, any[]>)[primaryLocale] ?? []
											).filter((tpl) => tpl.document_type === type.key).length}
											<button
												type="button"
												class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-start hover:bg-[#EAF1FF]"
												onclick={() => {
													documentType = type.key;
													templateRef = '';
												}}
											>
												<i class="fa-solid {type.icon} w-4 text-gray-500"></i>
												<span class="flex-1">{type.label()}</span>
												<span class="text-xs text-gray-500">{m.evdTemplateCount({ count })}</span>
											</button>
										{/each}
										<div class="mt-1 border-t border-gray-100 px-2 pt-2">
											<a
												href="/document-templates"
												class="inline-flex rounded-lg px-2 py-1 text-sm text-gray-700 hover:bg-gray-50"
												data-testid="manage-templates">{m.evdManageTemplates()}</a
											>
										</div>
									{/snippet}
								</ChipMenu>

								<ChipMenu
									testid="chip-languages"
									label={languages === 'both' ? m.evdBothLanguages() : LOCALE_NAMES[languages]()}
									caret={false}
									panelClass="w-[23rem] p-2 text-sm"
								>
									{#snippet children()}
										<p
											class="px-3 pb-1 pt-2 text-xs font-semibold uppercase tracking-wide text-gray-500"
										>
											{m.evdVersionsToCreate()}
										</p>
										{#each [['ar', m.evdArabicOnly(), ''], ['en', m.evdEnglishOnly(), ''], ['both', m.evdBothLanguages(), m.evdTwoLinkedVersions()]] as [value, label, hint]}
											{@const on = languages === value}
											<button
												type="button"
												class="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-start {on
													? 'bg-[#EEF0FF] font-medium text-[#3B2DB0]'
													: 'text-gray-800 hover:bg-gray-50'}"
												onclick={() => (languages = value as Languages)}
												data-testid="languages-{value}"
											>
												<i class="fa-solid fa-check w-3 text-xs {on ? '' : 'invisible'}"></i>{label}
												{#if hint}<span class="ms-auto text-xs font-normal text-gray-500"
														>{hint}</span
													>{/if}
											</button>
										{/each}
										{#if languages === 'both'}
											<div class="mt-2 border-t border-gray-100 px-3 pt-3">
												<p class="text-xs font-semibold uppercase tracking-wide text-gray-500">
													{m.evdWriteFirstIn()}
												</p>
												<div
													class="mt-2 inline-flex overflow-hidden rounded-lg border border-gray-200"
												>
													{#each [['ar', m.arabic()], ['en', m.english()]] as [value, label]}
														<button
															type="button"
															class="px-4 py-1.5 {writeFirst === value
																? 'bg-[#0A1628] text-white'
																: 'bg-white text-gray-800 hover:bg-gray-50'}"
															onclick={() => (writeFirst = value as DraftLocale)}
															data-testid="write-first-{value}">{label}</button
														>
													{/each}
												</div>
												<p class="mt-2 pb-1 text-xs text-gray-600">{m.evdWriteFirstNote()}</p>
											</div>
										{/if}
									{/snippet}
								</ChipMenu>

								<ChipMenu
									testid="chip-tone"
									label="{TONES.find((t) => t.value === tone)?.label()} · {length >= 4
										? m.evdDetailed().toLowerCase()
										: m.evdAboutPages({ n: length })}"
									caret={false}
									panelClass="w-[31rem] p-2 text-sm"
								>
									{#snippet children()}
										<p
											class="px-3 pb-1 pt-2 text-xs font-semibold uppercase tracking-wide text-gray-500"
										>
											{m.evdTone()}
										</p>
										{#each TONES as t}
											{@const on = tone === t.value}
											<button
												type="button"
												class="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-start {on
													? 'bg-[#EEF0FF] font-medium text-[#3B2DB0]'
													: 'text-gray-800 hover:bg-gray-50'}"
												onclick={() => (tone = t.value)}
												data-testid="tone-{t.value}"
											>
												<i class="fa-solid fa-check w-3 text-xs {on ? '' : 'invisible'}"
												></i>{t.label()}
												<span class="ms-auto text-xs font-normal text-gray-500">{t.hint()}</span>
											</button>
										{/each}
										<p
											class="mt-2 border-t border-gray-100 px-3 pb-1 pt-3 text-xs font-semibold uppercase tracking-wide text-gray-500"
										>
											{m.evdLength()}
										</p>
										{#each LENGTHS as l}
											{@const on = length === l.value}
											<button
												type="button"
												class="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-start {on
													? 'bg-[#EEF0FF] font-medium text-[#3B2DB0]'
													: 'text-gray-800 hover:bg-gray-50'}"
												onclick={() => (length = l.value)}
												data-testid="length-{l.value}"
											>
												<i class="fa-solid fa-check w-3 text-xs {on ? '' : 'invisible'}"
												></i>{l.label()}
												{#if l.hint}<span class="ms-auto text-xs font-normal text-gray-500"
														>{l.hint()}</span
													>{/if}
											</button>
										{/each}
										<p
											class="mt-2 border-t border-gray-100 px-3 pb-1 pt-3 text-xs font-semibold uppercase tracking-wide text-gray-500"
										>
											{m.evdCustomStyle()}
										</p>
										<div class="px-3 pb-2">
											<input
												bind:value={customStyle}
												type="text"
												class="input h-10 w-full text-sm"
												placeholder={m.evdCustomStylePlaceholder()}
												data-testid="custom-style"
											/>
										</div>
									{/snippet}
								</ChipMenu>
							</div>

							<div class="mt-2 flex flex-wrap items-center gap-2">
								<button
									type="button"
									class="inline-flex items-center gap-1.5 rounded-full border border-gray-200 bg-gray-50 px-3 py-1 text-xs text-gray-700 hover:bg-gray-100"
									onclick={() => {
										showSide = true;
										sideTab = 'library';
									}}
									data-testid="chip-library"
								>
									<i class="fa-solid fa-book text-[10px]"></i>{m.evdItemsFromMuhkam({
										count: sourceCount
									})}
								</button>
								<button
									type="button"
									class="inline-flex items-center gap-1 px-2 py-1 text-xs text-gray-700 hover:text-gray-900"
									onclick={() => (showMore = !showMore)}
									aria-expanded={showMore}
								>
									<i class="fa-solid fa-ellipsis"></i>{m.more()}
								</button>
								<button
									type="button"
									class="btn ms-auto bg-[#4F3BD8] text-white hover:bg-[#3f2fc0] disabled:opacity-50"
									disabled={busy}
									onclick={plan}
									data-testid="plan-it"
								>
									<i
										class="fa-solid {busy ? 'fa-spinner fa-spin' : 'fa-wand-magic-sparkles'} mr-1.5"
									></i>{m.evdPlanIt()}
								</button>
							</div>

							{#if showMore}
								<div
									class="mt-3 grid grid-cols-1 gap-3 border-t border-gray-100 pt-3 text-xs sm:grid-cols-3"
								>
									<label class="space-y-1">
										<span class="font-semibold text-gray-600">{m.name()}</span>
										<input class="input h-8 text-xs" bind:value={name} data-testid="doc-name" />
									</label>
									<label class="space-y-1">
										<span class="font-semibold text-gray-600">{m.refId()}</span>
										<input class="input h-8 text-xs" bind:value={refId} />
									</label>
									<label class="space-y-1">
										<span class="font-semibold text-gray-600">{m.domain()}</span>
										<select
											class="select h-8 py-0 text-xs"
											bind:value={folderId}
											data-testid="doc-domain"
										>
											<option value="" disabled>—</option>
											{#each folderOptions as folder}
												<option value={folder.id}>{folder.name}</option>
											{/each}
										</select>
									</label>
								</div>
							{/if}
						</section>

						{#if existingEvidence && !noticeDismissed && !startFrom}
							<aside
								class="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#0077CC]/20 bg-[#EAF1FF] px-4 py-3 text-xs text-[#0A1628]"
								data-testid="existing-evidence-notice"
							>
								<p>
									<span class="font-semibold">{m.evdExistingEvidence()}</span>
									{existingEvidence.name}. {m.evdExistingEvidenceInLibrary()}
								</p>
								<div class="flex gap-2">
									<button
										type="button"
										class="btn btn-sm border border-gray-300 bg-white"
										onclick={() => (startFromKey = existingEvidence.key)}
										>{m.evdStartFromIt()}</button
									>
									<button type="button" class="btn btn-sm" onclick={() => (noticeDismissed = true)}
										>{m.evdKeepAsSource()}</button
									>
								</div>
							</aside>
						{/if}
					{/if}

					{#if proposed && !planned && !showBrief}
						<section class="space-y-3" data-testid="outline-proposed">
							<div
								class="flex items-center gap-3 rounded-xl border border-[#D9DEFF] bg-[#EEF1FF] px-4 py-2.5 text-sm text-[#0A1628]"
							>
								<p class="flex-1">
									<span class="font-semibold">{m.evdOutlineProposed()}.</span>
									{m.evdOutlineNothingWritten()}
								</p>
								<button
									type="button"
									class="inline-flex items-center gap-1.5 rounded-lg bg-[#4F3BD8] px-3 py-1.5 text-sm font-medium text-white hover:bg-[#3f2fc0] disabled:opacity-50"
									disabled={writing || !proposed.some((s) => s.title.trim())}
									onclick={writeDraft}
									data-testid="write-draft"
								>
									<i
										class="fa-solid {writing
											? 'fa-spinner fa-spin'
											: 'fa-wand-magic-sparkles'} text-xs"
									></i>{writing ? m.evdWritingDraft() : m.evdWriteDraft()}
								</button>
							</div>

							<ol class="space-y-2" dir={activeLocale === 'ar' ? 'rtl' : 'ltr'}>
								{#each proposed as section, i (section.id)}
									{@const noSource = !section.sources.length}
									<li
										id="outline-section-{section.id}"
										class="flex items-center gap-3 rounded-xl border px-4 py-3 {noSource
											? 'border-dashed border-amber-400 bg-amber-50/70'
											: 'border-gray-200 bg-white'} {dragSection === i ? 'opacity-50' : ''}"
										ondragover={(e) => {
											e.preventDefault();
											if (dragSection !== null && dragSection !== i) {
												moveSection(dragSection, i);
												dragSection = i;
											}
										}}
										ondrop={(e) => e.preventDefault()}
									>
										<button
											type="button"
											class="cursor-grab text-gray-300 hover:text-gray-500"
											draggable="true"
											aria-label={m.evdDragSection()}
											title={m.evdDragSection()}
											ondragstart={(e) => {
												dragSection = i;
												e.dataTransfer?.setData('text/plain', String(i));
											}}
											ondragend={() => (dragSection = null)}
										>
											<i class="fa-solid fa-grip-vertical text-xs"></i>
										</button>
										<span
											class="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#EEF1FF] text-xs font-semibold text-[#0A1628]"
											>{i + 1}</span
										>
										<div class="min-w-0 flex-1">
											<div class="flex flex-wrap items-center gap-2">
												<input
													class="min-w-0 border-0 bg-transparent p-0 text-sm font-semibold text-[#0A1628] focus:ring-0"
													style="field-sizing: content; max-width: 100%"
													id="section-title-{section.id}"
													bind:value={section.title}
													placeholder={m.evdSectionTitle()}
												/>
												<span
													class="rounded-full px-2.5 py-0.5 text-xs {ORIGIN_STYLES[section.origin]}"
													>{ORIGIN_LABELS[section.origin]()}</span
												>
												{#each section.ref_ids as ref}
													<span class="font-mono text-[11px] text-gray-400">{ref}</span>
												{/each}
											</div>
											{#if editingPurpose === section.id}
												<textarea
													id="section-purpose-{section.id}"
													class="mt-1 w-full resize-none rounded-md border border-gray-300 px-2 py-1 text-xs text-gray-700 focus:border-[#4F3BD8] focus:ring-0"
													rows="2"
													bind:value={section.purpose}
													placeholder={m.evdSectionCoversPlaceholder()}
													onblur={() => (editingPurpose = null)}
													onkeydown={(e) => {
														if (e.key === 'Enter' && !e.shiftKey) {
															e.preventDefault();
															editingPurpose = null;
														}
													}}
												></textarea>
											{:else if section.purpose}
												<p class="mt-0.5 text-xs text-gray-600">{section.purpose}</p>
											{/if}
											<p class="mt-0.5 text-xs text-gray-500">
												{noSource ? m.evdNoSource() : section.sources.join(' · ')}
											</p>
										</div>
										<div class="relative" data-section-menu>
											<button
												type="button"
												class="rounded-lg px-1.5 py-0.5 text-gray-500 hover:bg-gray-100 hover:text-gray-800 {sectionMenu ===
												section.id
													? 'ring-2 ring-[#4F3BD8]'
													: ''}"
												aria-label={m.more()}
												aria-haspopup="menu"
												aria-expanded={sectionMenu === section.id}
												onclick={() => {
													sourcesMenu = false;
													sectionMenu = sectionMenu === section.id ? null : section.id;
												}}
											>
												<i class="fa-solid fa-ellipsis"></i>
											</button>
											{#if sectionMenu === section.id}
												<div
													class="absolute end-0 top-9 z-30 w-72 rounded-xl border border-gray-200 bg-white p-1.5 text-sm text-gray-900 shadow-xl"
													role="menu"
												>
													<button
														type="button"
														class="block w-full rounded-lg px-4 py-2 text-start hover:bg-[#EEF1FF]"
														role="menuitem"
														onclick={() => renameSection(section.id)}>{m.evdRenameSection()}</button
													>
													<button
														type="button"
														class="block w-full rounded-lg px-4 py-2 text-start hover:bg-[#EEF1FF]"
														role="menuitem"
														onclick={() => editSectionPurpose(section.id)}
														>{m.evdChangeSectionCovers()}</button
													>
													<div class="relative">
														<button
															type="button"
															class="flex w-full items-center justify-between rounded-lg px-4 py-2 text-start hover:bg-[#EEF1FF] {sourcesMenu
																? 'bg-[#EEF1FF]'
																: ''}"
															role="menuitem"
															aria-haspopup="menu"
															aria-expanded={sourcesMenu}
															onclick={() => (sourcesMenu = !sourcesMenu)}
														>
															<span>{m.evdAssignSources()}</span>
															<i
																class="fa-solid fa-chevron-right text-[10px] text-gray-400 rtl:rotate-180"
															></i>
														</button>
														{#if sourcesMenu}
															<div
																class="absolute end-full top-0 z-40 me-1 max-h-80 w-72 overflow-y-auto rounded-xl border border-gray-200 bg-white p-1.5 text-xs shadow-xl"
																role="menu"
															>
																{#each library.filter((it) => !it.alwaysOn && (it.status ?? 'ready') === 'ready') as item (item.key)}
																	{@const name = displayName(item)}
																	<label
																		class="flex cursor-pointer items-start gap-2 rounded-lg px-3 py-2 hover:bg-[#EEF1FF]"
																	>
																		<input
																			type="checkbox"
																			class="checkbox mt-0.5"
																			checked={section.sources.includes(name)}
																			onchange={() => toggleSectionSource(section.id, name)}
																		/>
																		<span class="min-w-0">
																			<span class="block font-medium text-gray-900">{name}</span>
																			<span class="block text-gray-500">{kindLabel(item.kind)}</span
																			>
																		</span>
																	</label>
																{:else}
																	<p class="px-3 py-2 text-gray-500">{m.evdNoLibraryItems()}</p>
																{/each}
															</div>
														{/if}
													</div>
													<div class="my-1 border-t border-gray-100"></div>
													<button
														type="button"
														class="block w-full rounded-lg px-4 py-2 text-start hover:bg-[#EEF1FF]"
														role="menuitem"
														onclick={() => {
															addSection(i + 1);
															sectionMenu = null;
														}}>{m.evdAddSectionBelow()}</button
													>
													<button
														type="button"
														class="block w-full rounded-lg px-4 py-2 text-start hover:bg-red-50 hover:text-red-700"
														role="menuitem"
														onclick={() => removeSection(i)}>{m.evdRemoveSection()}</button
													>
												</div>
											{/if}
										</div>
									</li>
								{/each}
							</ol>
							<p class="text-xs text-gray-500">{m.evdOutlineOrigins()}</p>
						</section>
					{:else if planned && !showBrief}
						{#if mode === 'side'}
							<SideBySide
								{drafts}
								labels={{ ar: LOCALE_NAMES.ar(), en: LOCALE_NAMES.en() }}
								{behindSide}
								behind={behindByBlock}
								{translating}
								{translatingBlock}
								translateLabel={m.evdTranslateTo({
									language:
										LOCALE_NAMES[
											translateTargetFor(
												behindSide ? (translations[behindSide]?.from ?? activeLocale) : activeLocale
											)
										]()
								})}
								onTranslate={() =>
									translate(behindSide ? translations[behindSide]?.from : activeLocale)}
								onTranslateBlock={translateBlock}
							/>
						{:else}
							<div dir={activeLocale === 'ar' ? 'rtl' : 'ltr'}>
								{#if mode === 'preview'}
									<div class="prose max-w-none" data-testid="draft-preview">
										<MarkdownRenderer content={settledDraft} />
									</div>
								{:else}
									{#if pendingSections.length}
										<div
											class="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-[#D9DEFB] bg-[#F3F5FF] px-4 py-3 text-sm text-[#1F2937]"
											dir={uiLocale === 'ar' ? 'rtl' : 'ltr'}
											data-testid="draft-review-banner"
										>
											<p class="min-w-0 flex-1">
												<span class="font-semibold">{m.evdReviewDrafted(reviewTotals)}</span>
												{m.evdReviewMarked()}
											</p>
											<button
												type="button"
												class="rounded-lg bg-[#4F3BD8] px-3.5 py-1.5 font-medium text-white hover:bg-[#4331C4]"
												onclick={acceptAll}>{m.evdAcceptAll()}</button
											>
											<button
												type="button"
												class="rounded-lg border border-gray-300 bg-white px-3.5 py-1.5 font-medium text-gray-900 hover:bg-gray-50"
												onclick={reviewNext}>{m.evdReviewOneByOne()}</button
											>
										</div>
									{/if}
									{#if docStatus === 'in_review'}
										<div
											class="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-gray-900"
											dir={uiLocale === 'ar' ? 'rtl' : 'ltr'}
											data-testid="in-review-banner"
										>
											<p class="min-w-0 flex-1">
												<b>{m.evdStatusInReview()}.</b>
												{submitReviewers?.length
													? m.evdInReviewSentTo({ count: submitReviewers.length })
													: m.evdInReviewSent()}
												{m.evdInReviewLocked()}
											</p>
											<button
												type="button"
												class="rounded-lg border border-gray-300 bg-white px-3.5 py-1.5 font-medium hover:bg-gray-50 disabled:opacity-50"
												disabled={withdrawing}
												onclick={withdrawReview}
												data-testid="withdraw-review">{m.evdWithdraw()}</button
											>
										</div>
									{/if}
									{#if nameBlocked && nameTaken}
										<div
											class="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-gray-900"
											dir={uiLocale === 'ar' ? 'rtl' : 'ltr'}
											data-testid="name-taken-banner"
										>
											<i class="fa-solid fa-triangle-exclamation text-amber-600"></i>
											<p class="min-w-0 flex-1">{m.evdNameTaken({ name: nameTaken.name })}</p>
											{#if nameTaken.existing}
												<a
													href="/document-containers/{nameTaken.existing}"
													target="_blank"
													rel="noopener"
													class="rounded-lg border border-gray-300 bg-white px-3.5 py-1.5 font-medium hover:bg-gray-50"
													>{m.evdOpenExisting()}</a
												>
											{/if}
											<button
												type="button"
												class="rounded-lg bg-[#4F3BD8] px-3.5 py-1.5 font-medium text-white hover:bg-[#4331C4]"
												onclick={renameForClash}>{m.evdRenameThisOne()}</button
											>
										</div>
									{/if}
									<div
										class="relative -mx-6"
										data-testid="draft-editor"
										aria-busy={!!editorLoading}
									>
										{#if editorLoading}
											<div
												class="absolute inset-0 z-30 flex items-start justify-center bg-white/70 pt-24 backdrop-blur-[1px]"
												data-testid="editor-loader"
											>
												<div
													class="sticky top-24 flex items-center gap-3 rounded-xl border border-[#D9DCF7] bg-white px-4 py-3 shadow-lg"
													role="status"
												>
													<span
														class="h-5 w-5 animate-spin rounded-full border-2 border-[#4F3BD8]/25 border-t-[#4F3BD8]"
														aria-hidden="true"
													></span>
													<span class="text-sm font-medium text-gray-800">{editorLoading}</span>
												</div>
											</div>
										{/if}
										<input
											bind:this={sourceInput}
											type="file"
											accept=".pdf,.docx,.txt,.md,.markdown,.csv,.json,.xml,.yaml,.yml"
											class="hidden"
											onchange={sourcePicked}
										/>
										<BlockEditor
											bind:this={editor}
											editable={!locked}
											value={activeDraft}
											onchange={setDraft}
											dir={activeLocale === 'ar' ? 'rtl' : 'ltr'}
											minHeight="60vh"
											review={activeReview}
											onAcceptSection={acceptSection}
											onRejectSection={rejectSection}
											onAddSource={addSourceFor}
											addingSource={sourceBusy}
											selectionTools={data.aiAvailable ? selectionTools : undefined}
											onSectionMenu={locked ? undefined : openEditorSectionMenu}
										/>
									</div>
								{/if}
							</div>
						{/if}
					{:else if (planned || proposed) && showBrief}
						<button
							type="button"
							class="mt-4 text-xs text-[#0064B0] hover:underline"
							onclick={() => (showBrief = false)}>{m.evdBackToEditing()}</button
						>
					{/if}
				</div>
			</div>
		</main>

		{#if coveringHeading !== null && outline[coveringHeading]}
			<div
				class="fixed z-50 w-80 rounded-xl border border-gray-200 bg-white p-3 shadow-xl"
				style="left: {draftMenuAt.x}px; top: {draftMenuAt.y}px"
				data-draft-section-menu
				data-testid="draft-covers"
			>
				<p class="text-xs font-semibold text-gray-900">{m.evdChangeSectionCovers()}</p>
				<p class="mt-0.5 truncate text-xs text-gray-500">{outline[coveringHeading].text}</p>
				<textarea
					id="draft-covers-box"
					class="textarea mt-2 w-full p-2 text-sm"
					rows="3"
					bind:value={coversText}
					onkeydown={(e) => {
						if (e.key === 'Enter' && !e.shiftKey) {
							e.preventDefault();
							commitCoversHeading();
						}
						if (e.key === 'Escape') coveringHeading = null;
					}}
				></textarea>
				<div class="mt-2 flex justify-end gap-2">
					<button
						type="button"
						class="rounded-lg px-3 py-1.5 text-xs font-semibold text-gray-700 hover:bg-gray-100"
						onclick={() => (coveringHeading = null)}>{m.cancel()}</button
					>
					<button
						type="button"
						class="rounded-lg bg-[#4F3BD8] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#4331C4] disabled:opacity-50"
						disabled={!coversText.trim()}
						onclick={commitCoversHeading}>{m.save()}</button
					>
				</div>
			</div>
		{/if}

		{#if draftMenu !== null && draftMenuIn === 'editor' && outline[draftMenu]}
			{@const h = draftMenu}
			{@const k = planIndex(h)}
			<div
				class="fixed z-50 w-64 rounded-xl border border-gray-200 bg-white p-1.5 text-sm text-gray-900 shadow-xl"
				style="left: {draftMenuAt.x}px; top: {draftMenuAt.y}px"
				role="menu"
				data-draft-section-menu
			>
				{@render draftSectionItems(h, k)}
			</div>
		{/if}

		{#if submitOpen}
			<SubmitReviewDialog
				reviewers={submitReviewers}
				versions={submitVersionsText}
				inSync={!behind.ar && !behind.en}
				requirementRefs={selectedReqs.map((r) => r.ref_id).filter(Boolean)}
				controls={data.appliedControls.map((c) => c.name)}
				sources={scopedLibrary.length}
				checklist={{ covered: coveredCount, total: checklist.length }}
				written={writtenCounts()}
				{busy}
				onCancel={() => (submitOpen = false)}
				onSubmit={confirmSubmit}
			>
				{#snippet reviewAs()}
					<ChipMenu label={m.evdReviewAs()} icon="fa-eye" panelClass="p-0">
						{#snippet children(close)}
							<ReviewMenu
								{reviews}
								locale={uiLocale}
								running={reviewRunning}
								onAsk={(role) => {
									close();
									submitOpen = false;
									runReview(role);
								}}
								onOpenReview={(id) => {
									close();
									submitOpen = false;
									focusReview = id;
									sideTab = 'comments';
									showSide = true;
								}}
							/>
						{/snippet}
					</ChipMenu>
				{/snippet}
			</SubmitReviewDialog>
		{/if}

		{#if selPicking}
			<MuhkamPicker
				taken={new Set(library.map((i) => i.key))}
				controls={data.appliedControls}
				onPick={addFromSelection}
				onClose={() => (selPicking = false)}
			/>
		{/if}

		{#if comparing}
			<VersionCompare
				title={`v${comparing.entry.version} · ${comparing.entry.summary || m.evdHistEdited()}`}
				before={comparing.before}
				after={settledDrafts[comparing.entry.locale]}
				rtl={comparing.entry.locale === 'ar'}
				onRestore={() => comparing && restoreVersion(comparing.entry, comparing.before)}
				onClose={() => (comparing = null)}
			/>
		{/if}
		{#if showNewSession}
			<NewSessionDialog
				items={library.filter((i) => !i.alwaysOn)}
				currentTitle={session.length ? sessionTitle : ''}
				onStart={startNewSession}
				onClose={() => (showNewSession = false)}
			/>
		{/if}
		<!-- Side panel -->
		{#if showSide}
			<aside class="flex w-[400px] shrink-0 flex-col border-s border-gray-200 xl:w-[440px]">
				<div class="grid grid-cols-3 border-b border-gray-200 text-sm" role="tablist">
					<button
						type="button"
						role="tab"
						aria-selected={sideTab === 'assistant'}
						class="flex items-center justify-center gap-1.5 border-b-2 py-2 {sideTab === 'assistant'
							? 'border-[#0077CC] font-semibold'
							: 'border-transparent text-gray-600'}"
						onclick={() => (sideTab = 'assistant')}
						><i class="fa-solid fa-wand-magic-sparkles text-xs"></i>{m.evdAssistant()}</button
					>
					<button
						type="button"
						role="tab"
						aria-selected={sideTab === 'library'}
						class="flex items-center justify-center gap-1.5 border-b-2 py-2 {sideTab === 'library'
							? 'border-[#0077CC] font-semibold'
							: 'border-transparent text-gray-600'}"
						onclick={() => (sideTab = 'library')}
						><i class="fa-solid fa-book text-xs"></i>{m.library()}
						<span class="rounded-full bg-gray-100 px-1.5 text-xs">{sourceCount}</span></button
					>
					<button
						type="button"
						role="tab"
						aria-selected={sideTab === 'comments'}
						class="flex items-center justify-center gap-1.5 border-b-2 py-2 {sideTab === 'comments'
							? 'border-[#0077CC] font-semibold'
							: 'border-transparent text-gray-600'}"
						onclick={() => (sideTab = 'comments')}
						data-testid="comments-tab"
						><i class="fa-regular fa-comment text-xs"></i>{m.evdComments()}
						{#if openComments}<span class="rounded-full bg-[#E6E8FB] px-1.5 text-xs text-[#3A2DB0]"
								>{openComments}</span
							>{/if}</button
					>
				</div>
				<div class="min-h-0 flex-1 overflow-y-auto p-3">
					{#if sideTab === 'history'}
						<VersionHistory
							entries={historyEntries}
							{autosave}
							started={!!containerId}
							loading={historyLoading}
							locale={uiLocale}
							onToggleAutosave={(on) => (autosave = on)}
							onCompare={compareVersion}
							onRestore={(entry) => restoreVersion(entry)}
							onSaveNow={() => autosaveNow()}
						/>
					{:else if sideTab === 'comments'}
						<CommentsPanel
							{reviews}
							{decisions}
							onAddress={addressDecision}
							locale={uiLocale}
							{focusReview}
							running={reviewRunning}
							onToggle={toggleComment}
							onShow={showQuote}
						/>
					{:else if sideTab === 'library'}
						<LibraryPanel
							bind:items={library}
							controls={data.appliedControls}
							onRemove={forgetLibraryItem}
							indexFile={folderId ? indexFile : undefined}
							currentSection={() => editor?.currentSection() ?? null}
							onInsertAs={planned && !showBrief && mode === 'edit' && data.aiAvailable
								? insertAs
								: undefined}
							onAsk={data.aiAvailable ? askAbout : undefined}
							highlightKey={startFromKey || (!noticeDismissed ? (existingEvidence?.key ?? '') : '')}
						/>
					{:else}
						<AssistantPanel
							aiAvailable={data.aiAvailable}
							folder={folderId}
							getContext={assistantContext}
							bind:prefill={askPrefill}
							bind:messages={session}
							onEditDraft={planned && !showBrief ? editDraftFromChat : undefined}
							onEditOutline={!planned ? applyOutlineFromChat : undefined}
							title={sessionTitle}
							libraryCount={scopedCount}
							scoped={!!sessionScope}
							hasSummary={!!sessionSummary.trim()}
							onNewSession={() => (showNewSession = true)}
							hasGuidance={library.some((i) => i.kind === 'guidance' && !!i.text?.trim())}
							onOpenLibrary={() => (sideTab = 'library')}
							onInsert={planned && !showBrief
								? (text, sources) => editor?.insertSuggestion(text, sources.join(' · '))
								: undefined}
						/>
					{/if}
				</div>
			</aside>
		{/if}
	</div>
</div>
