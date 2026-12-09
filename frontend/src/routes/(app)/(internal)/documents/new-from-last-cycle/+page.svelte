<script lang="ts">
	import { m } from '$paraglide/messages';
	import { getLocale, setLocale } from '$paraglide/runtime';
	import { safeTranslate } from '$lib/utils/i18n';
	import type { LibraryItem } from '$lib/utils/evidenceDraft';
	import LibraryPanel from '$lib/components/EvidenceDraft/LibraryPanel.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	type Take = 'both' | 'documents' | 'evidences';
	type CreateAs = 'drafts' | 'links';
	type Action = 'duplicate' | 'draft_new' | 'load_library' | 'skip';
	type Match = 'same_code' | 'no_source' | 'needs_look' | 'no_match';

	interface Scope {
		urn: string;
		ref_id: string;
		name: string;
		depth: number;
		total: number;
		with_evidence: number;
	}
	interface Item {
		kind: 'evidence' | 'document';
		id: string;
		name: string;
		status: string;
	}
	interface Row {
		destination_ra: string;
		destination_ref: string;
		destination_name: string;
		destination_has_evidence: boolean;
		source_ra: string | null;
		source_ref: string;
		items: Item[];
		held_back: number;
		match: Match;
		reasons: string[];
		action: Action;
		suggestion?: string;
	}
	interface RunResult {
		destination_ra: string;
		created: { kind: 'evidence' | 'document'; id: string; name: string }[];
	}

	const audits = data.audits;
	// Only same-site paths, so a crafted link cannot send the user elsewhere.
	const backHref = data.next.startsWith('/') && !data.next.startsWith('//') ? data.next : '';
	const auditById = (id: string) => audits.find((a) => a.id === id);

	// Defaults: this cycle is the latest audit still open; last cycle is another
	// audit of the same framework, preferably a finished one.
	function defaultDestination() {
		if (auditById(data.initialDestination)) return data.initialDestination;
		const open = audits.filter((a) => a.status !== 'done' && a.status !== 'deprecated');
		return (open[0] ?? audits[0])?.id ?? '';
	}
	function defaultSource(destination: string) {
		if (auditById(data.initialSource) && data.initialSource !== destination)
			return data.initialSource;
		const fw = auditById(destination)?.framework.id;
		const others = audits.filter((a) => a.id !== destination);
		return (
			others.find((a) => a.framework.id === fw && a.status === 'done') ??
			others.find((a) => a.framework.id === fw) ??
			others[0]
		)?.id ?? '';
	}

	let step = $state(1);
	let destination = $state(defaultDestination());
	let source = $state(defaultSource(defaultDestination()));
	let sourceScope = $state('');
	let destinationScope = $state('');
	let take: Take = $state('both');
	let approvedOnly = $state(true);
	let createAs: CreateAs = $state('drafts');

	let scopes: Record<string, Scope[]> = $state({});
	let rows: Row[] = $state([]);
	let sameFramework = $state(true);
	let helpDocs: LibraryItem[] = $state([]);
	let busy = $state(false);
	let error = $state('');
	let notice = $state('');
	let yearLabel = $state('');
	let results = $state<RunResult[] | null>(null);

	const sourceAudit = $derived(auditById(source));
	const destinationAudit = $derived(auditById(destination));
	const sameFrameworkPicked = $derived(
		!!sourceAudit && sourceAudit.framework.id === destinationAudit?.framework.id
	);

	async function loadScopes(id: string) {
		if (!id || scopes[id]) return;
		const res = await fetch(
			`/documents/new-from-last-cycle/api?compliance_assessment=${encodeURIComponent(id)}`
		);
		const body = res.ok ? await res.json() : { scopes: [] };
		scopes = { ...scopes, [id]: body.scopes ?? [] };
	}
	$effect(() => {
		loadScopes(source);
	});
	$effect(() => {
		loadScopes(destination);
	});

	// Keep the same section on both sides while the frameworks match.
	function pickSourceScope(urn: string) {
		sourceScope = urn;
		if (sameFrameworkPicked) destinationScope = urn;
	}

	function scopeSummary(id: string, urn: string) {
		const list = scopes[id];
		if (!list) return '';
		const pick = urn
			? list.filter((s) => s.urn === urn)
			: list.filter((s) => s.depth === 0);
		const total = pick.reduce((n, s) => n + s.total, 0);
		const withEvidence = pick.reduce((n, s) => n + s.with_evidence, 0);
		return m.cfScopeCount({ total, withEvidence });
	}

	function auditSummary(id: string) {
		const a = auditById(id);
		if (!a) return '';
		const status = a.status ? safeTranslate(a.status) : '';
		return [m.cfFramework({ name: a.framework.name }), status].filter(Boolean).join(' · ');
	}

	async function post(op: string, body: unknown) {
		const res = await fetch(`/documents/new-from-last-cycle/api?op=${op}`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify(body)
		});
		const json = await res.json().catch(() => ({}));
		if (!res.ok) throw new Error(json.error ?? json.detail ?? m.cfFailed());
		return json;
	}

	async function toMapping() {
		if (!source || !destination || source === destination) {
			error = m.cfPickTwo();
			return;
		}
		busy = true;
		error = '';
		notice = '';
		try {
			const plan = await post('plan', {
				source,
				destination,
				source_scope: sourceScope,
				destination_scope: destinationScope,
				take,
				approved_only: approvedOnly,
				...(data.focus ? { [data.focus.kind]: data.focus.id } : {})
			});
			rows = plan.rows;
			sameFramework = plan.same_framework;
			step = 2;
		} catch (e) {
			error = (e as Error).message;
		} finally {
			busy = false;
		}
	}

	async function recheck() {
		busy = true;
		error = '';
		notice = '';
		try {
			const { suggestions } = await post('recheck', {
				destination,
				rows: rows.map(({ suggestion, ...r }) => r),
				documents: helpDocs.map((d) => ({ name: d.name, text: d.text ?? '' }))
			});
			const byId = new Map<string, { action: Action; reason: string }>(
				suggestions.map((s: any) => [s.destination_ra, s])
			);
			let changed = 0;
			rows = rows.map((r) => {
				const s = byId.get(r.destination_ra);
				if (!s) return r;
				if (s.action !== r.action) changed++;
				return { ...r, action: s.action, suggestion: s.reason };
			});
			notice = m.cfRecheckDone({ count: changed });
		} catch (e) {
			error = (e as Error).message;
		} finally {
			busy = false;
		}
	}

	const counts = $derived.by(() => {
		const c = { duplicate: 0, draft_new: 0, load_library: 0, skip: 0, evidences: 0, documents: 0 };
		for (const r of rows) {
			c[r.action]++;
			if (r.action === 'duplicate') {
				for (const i of r.items) i.kind === 'evidence' ? c.evidences++ : c.documents++;
			}
		}
		return c;
	});
	const matchCounts = $derived.by(() => {
		const c: Record<Match, number> = { same_code: 0, no_source: 0, needs_look: 0, no_match: 0 };
		for (const r of rows) c[r.match]++;
		return c;
	});
	const toDraft = $derived(
		rows.filter((r) => r.action === 'draft_new' || r.action === 'load_library')
	);

	function toPlan() {
		const name = destinationAudit?.name ?? '';
		yearLabel = yearLabel || name.match(/\b(19|20)\d{2}\b/)?.[0] || String(new Date().getFullYear());
		error = '';
		notice = '';
		step = 3;
	}

	async function runMigration() {
		busy = true;
		error = '';
		try {
			const duplicate = rows
				.filter((r) => r.action === 'duplicate' && r.items.length)
				.map(({ suggestion, ...r }) => r);
			results = duplicate.length
				? (
						await post('run', {
							destination,
							rows: duplicate,
							create_as: createAs,
							year_label: yearLabel
						})
					).results
				: [];
		} catch (e) {
			error = (e as Error).message;
		} finally {
			busy = false;
		}
	}

	function draftHref(row: Row) {
		const params = new URLSearchParams({
			requirement_assessment: row.destination_ra,
			next: `/compliance-assessments/${destination}`
		});
		if (row.action === 'load_library' && row.source_ra)
			params.set('from_requirement_assessment', row.source_ra);
		return `/documents/new-evidence?${params}`;
	}

	const createdCount = $derived(
		(results ?? []).reduce((n, r) => n + r.created.length, 0)
	);

	const MATCH_STYLE: Record<Match, string> = {
		same_code: 'bg-[#DDF5E6] text-[#1C6B3C]',
		no_source: 'bg-[#FDEFC8] text-[#7A5A00]',
		needs_look: 'bg-[#FDEFC8] text-[#7A5A00]',
		no_match: 'bg-gray-100 text-gray-600'
	};
	const matchLabel: Record<Match, () => string> = {
		same_code: m.cfMatchSameCode,
		no_source: m.cfMatchNoSource,
		needs_look: m.cfMatchNeedsLook,
		no_match: m.cfMatchNoMatch
	};
	const actionLabel: Record<Action, () => string> = {
		duplicate: m.cfActionDuplicate,
		draft_new: m.cfActionDraftNew,
		load_library: m.cfActionLoadLibrary,
		skip: m.cfActionSkip
	};
	const reasonLabel: Record<string, () => string> = {
		weak_result: m.cfReasonWeak,
		text_changed: m.cfReasonText,
		not_approved: m.cfReasonNotApproved
	};
	const STEPS = [m.cfStep1, m.cfStep2, m.cfStep3];

	async function switchUiLanguage() {
		const next = getLocale() === 'ar' ? 'en' : 'ar';
		await fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			body: JSON.stringify({ lang: next })
		});
		setLocale(next);
	}
</script>

<svelte:head><title>{m.evdCardLastCycleTitle()}</title></svelte:head>

{#snippet caret()}
	<i class="fa-solid fa-caret-down pointer-events-none absolute end-0 top-1/2 -translate-y-1/2 text-xs text-gray-700"></i>
{/snippet}

<div class="min-h-[calc(100vh-4.5rem)] bg-[#F4F5F9]" data-testid="last-cycle-workflow">
	<header class="flex items-center justify-between border-b border-gray-200 bg-white px-4 py-3">
		<nav class="text-sm">
			<a href="/documents" class="text-gray-500 hover:text-[#4F3BD8]">{m.documents()}</a>
			<span class="text-gray-400">›</span>
			<a href="/documents/new" class="text-gray-500 hover:text-[#4F3BD8]">{m.addDocumentContainer()}</a>
			<span class="text-gray-400">›</span>
			<span class="font-semibold text-gray-900">{m.evdCardLastCycleTitle()}</span>
		</nav>
		<div class="flex items-center gap-4">
			<span class="rounded-full bg-[#EEF0FF] px-2.5 py-0.5 text-xs text-[#3B2DB0]">{m.evdWorkflowTag()}</span>
			<button type="button" class="text-sm text-gray-700 hover:text-[#4F3BD8]" onclick={switchUiLanguage}>
				{getLocale() === 'ar' ? 'English' : 'العربية'}
			</button>
		</div>
	</header>

	<div class="mx-auto max-w-5xl px-4 py-6">
		<section class="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
			<!-- Stepper -->
			<ol class="flex items-center gap-3 text-sm">
				{#each STEPS as label, i}
					{@const n = i + 1}
					<li class="flex items-center gap-2 {n < STEPS.length ? 'flex-1' : ''}">
						<span
							class="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold {n < step
								? 'bg-green-600 text-white'
								: n === step
									? 'bg-[#4F3BD8] text-white'
									: 'bg-gray-200 text-gray-600'}"
						>
							{#if n < step}<i class="fa-solid fa-check"></i>{:else}{n}{/if}
						</span>
						<span class="whitespace-nowrap {n === step ? 'font-semibold text-gray-900' : 'text-gray-600'}">{label()}</span>
						{#if n < STEPS.length}
							<span class="h-0.5 flex-1 {n < step ? 'bg-green-600' : 'bg-gray-200'}"></span>
						{/if}
					</li>
				{/each}
			</ol>

			{#if error}
				<p class="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
			{/if}

			{#if step === 1}
				<h1 class="mt-6 text-lg font-bold text-gray-900">{m.cfWhereTitle()}</h1>
				<p class="mt-2 text-xs text-gray-600">{m.cfWhereHint()}</p>
				{#if data.focus}
					<p class="mt-3 inline-flex items-center gap-2 rounded-full bg-[#EEF0FF] px-3 py-1 text-xs text-[#3B2DB0]" data-testid="cf-focus">
						<i class="fa-solid fa-filter"></i>
						{data.focus.kind === 'applied_control'
							? m.cfFocusControl({ name: data.focus.name })
							: m.cfFocusRequirement({ name: data.focus.name })}
					</p>
				{/if}

				<div class="mt-4 grid grid-cols-1 items-center gap-3 md:grid-cols-[1fr_auto_1fr]">
					<!-- Source -->
					<div class="rounded-xl border border-gray-200 p-3">
						<h2 class="text-xs font-semibold tracking-wide text-gray-600 uppercase">{m.cfSourceHeading()}</h2>
						<label class="mt-3 block rounded-lg border border-gray-300 px-3 py-2">
							<span class="block text-xs text-gray-500">{m.cfAssessment()}</span>
							<span class="relative block">
								<select
									class="w-full appearance-none border-0 bg-transparent bg-none p-0 pe-5 font-semibold text-gray-900 focus:ring-0"
									bind:value={source}
									onchange={() => (sourceScope = '')}
									data-testid="cf-source"
								>
									{#each audits as a (a.id)}
										<option value={a.id} disabled={a.id === destination}>{a.name}</option>
									{/each}
								</select>
								{@render caret()}
							</span>
							<span class="block text-xs text-gray-500">{auditSummary(source)}</span>
						</label>
						<div class="mt-2 grid grid-cols-2 gap-2">
							<label class="block rounded-lg border border-gray-300 px-3 py-2">
								<span class="block text-xs text-gray-500">{m.cfScope()}</span>
								<span class="relative block">
									<select
										class="w-full appearance-none border-0 bg-transparent bg-none p-0 pe-5 font-semibold text-gray-900 focus:ring-0"
										value={sourceScope}
										onchange={(e) => pickSourceScope(e.currentTarget.value)}
									>
										<option value="">{m.cfWholeAudit()}</option>
										{#each scopes[source] ?? [] as s (s.urn)}
											<option value={s.urn}>{'  '.repeat(s.depth)}{s.ref_id} {s.name}</option>
										{/each}
									</select>
									{@render caret()}
								</span>
								<span class="block text-xs text-gray-500">{scopeSummary(source, sourceScope)}</span>
							</label>
							<label class="block rounded-lg border border-gray-300 px-3 py-2">
								<span class="block text-xs text-gray-500">{m.cfTake()}</span>
								<span class="relative block">
									<select
										class="w-full appearance-none border-0 bg-transparent bg-none p-0 pe-5 font-semibold text-gray-900 focus:ring-0"
										bind:value={take}
									>
										<option value="both">{m.cfTakeBoth()}</option>
										<option value="documents">{m.cfTakeDocuments()}</option>
										<option value="evidences">{m.cfTakeEvidences()}</option>
									</select>
									{@render caret()}
								</span>
								<span class="mt-0.5 flex items-center gap-1.5 text-xs text-gray-500">
									<input type="checkbox" class="checkbox h-3.5 w-3.5" bind:checked={approvedOnly} />
									{m.cfApprovedOnly()}
								</span>
							</label>
						</div>
					</div>

					<span class="hidden text-center text-gray-500 md:block rtl:rotate-180">→</span>

					<!-- Destination -->
					<div class="rounded-xl border border-gray-200 p-3">
						<h2 class="text-xs font-semibold tracking-wide text-gray-600 uppercase">{m.cfDestinationHeading()}</h2>
						<label class="mt-3 block rounded-lg border border-gray-300 px-3 py-2">
							<span class="block text-xs text-gray-500">{m.cfAssessment()}</span>
							<span class="relative block">
								<select
									class="w-full appearance-none border-0 bg-transparent bg-none p-0 pe-5 font-semibold text-gray-900 focus:ring-0"
									bind:value={destination}
									onchange={() => (destinationScope = '')}
									data-testid="cf-destination"
								>
									{#each audits as a (a.id)}
										<option value={a.id} disabled={a.id === source}>{a.name}</option>
									{/each}
								</select>
								{@render caret()}
							</span>
							<span class="block text-xs text-gray-500">{auditSummary(destination)}</span>
						</label>
						<div class="mt-2 grid grid-cols-2 gap-2">
							<label class="block rounded-lg border border-gray-300 px-3 py-2">
								<span class="block text-xs text-gray-500">{m.cfScope()}</span>
								<span class="relative block">
									<select
										class="w-full appearance-none border-0 bg-transparent bg-none p-0 pe-5 font-semibold text-gray-900 focus:ring-0"
										bind:value={destinationScope}
									>
										<option value="">{m.cfWholeAudit()}</option>
										{#each scopes[destination] ?? [] as s (s.urn)}
											<option value={s.urn}>{'  '.repeat(s.depth)}{s.ref_id} {s.name}</option>
										{/each}
									</select>
									{@render caret()}
								</span>
								<span class="block text-xs text-gray-500">{scopeSummary(destination, destinationScope)}</span>
							</label>
							<label class="block rounded-lg border border-gray-300 px-3 py-2">
								<span class="block text-xs text-gray-500">{m.cfCreateAs()}</span>
								<span class="relative block">
									<select
										class="w-full appearance-none border-0 bg-transparent bg-none p-0 pe-5 font-semibold text-gray-900 focus:ring-0"
										bind:value={createAs}
									>
										<option value="drafts">{m.cfCreateDrafts()}</option>
										<option value="links">{m.cfCreateLinks()}</option>
									</select>
									{@render caret()}
								</span>
								<span class="block text-xs text-gray-500">
									{createAs === 'drafts' ? m.cfCreateDraftsHint() : m.cfCreateLinksHint()}
								</span>
							</label>
						</div>
					</div>
				</div>

				<p class="mt-3 rounded-lg border border-[#C9CEF5] bg-[#EEF0FF] px-3 py-2 text-sm text-gray-800">
					{sameFrameworkPicked ? m.cfSameFramework() : m.cfDifferentFramework()}
				</p>

				<div class="mt-4 flex justify-end gap-2">
					<a href={backHref || '/documents/new'} class="btn border border-gray-300 bg-white">{m.cancel()}</a>
					<button
						type="button"
						class="btn bg-[#4F3BD8] font-semibold text-white hover:bg-[#3B2DB0]"
						disabled={busy || !source || !destination}
						onclick={toMapping}
						data-testid="cf-next-mapping"
					>
						{#if busy}<i class="fa-solid fa-spinner fa-spin me-1"></i>{/if}{m.cfNextMapping()}
					</button>
				</div>
			{:else if step === 2}
				<h1 class="mt-6 text-lg font-bold text-gray-900">{m.cfMappingTitle()}</h1>
				<p class="mt-2 text-xs text-gray-600">{m.cfMappingHint()}</p>

				<div class="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-[1fr_17rem]">
					<div class="min-w-0">
						<p class="mb-2 flex flex-wrap gap-1.5 text-xs">
							{#each Object.entries(matchCounts) as [key, n]}
								{#if n}
									<span class="rounded-full px-2 py-0.5 {MATCH_STYLE[key as Match]}">{matchLabel[key as Match]()} · {n}</span>
								{/if}
							{/each}
						</p>
						<div class="max-h-[60vh] overflow-y-auto">
							<table class="w-full text-sm">
								<thead class="sticky top-0 bg-white">
									<tr class="border-b border-gray-200 text-start text-gray-700">
										<th class="py-2 text-start font-semibold">{m.cfLastCycle()}</th>
										<th></th>
										<th class="py-2 text-start font-semibold">{m.cfThisCycle()}</th>
										<th class="py-2 text-start font-semibold">{m.cfMatch()}</th>
										<th class="py-2 text-start font-semibold">{m.cfWhatToDo()}</th>
									</tr>
								</thead>
								<tbody>
									{#each rows as row, i (row.destination_ra)}
										<tr class="border-b border-gray-100 align-top" data-testid="cf-row">
											<td class="py-2 pe-2">
												<span class="font-mono text-xs text-gray-900">{row.source_ref || '—'}</span>
												<span class="block text-xs text-gray-600">
													{#if row.items.length}
														{row.items.map((it) => it.name).join(', ')}
													{:else if row.held_back}
														{m.cfNothingApproved()}
													{:else}
														{m.cfNothingSubmitted()}
													{/if}
												</span>
											</td>
											<td class="py-2 text-[#B04A2D] rtl:rotate-180">→</td>
											<td class="py-2 pe-2">
												<span class="font-mono text-xs text-gray-900" title={row.destination_name}>{row.destination_ref}</span>
												{#if row.destination_has_evidence}
													<span class="block text-xs text-gray-500">{m.cfAlreadyHasEvidence()}</span>
												{/if}
											</td>
											<td class="py-2 pe-2">
												<span
													class="inline-block rounded-full px-2 py-0.5 text-xs whitespace-nowrap {MATCH_STYLE[row.match]}"
													title={row.reasons.map((r) => reasonLabel[r]?.() ?? r).join(' · ')}
												>{matchLabel[row.match]()}</span>
												{#each row.reasons as r}
													<span class="block text-[11px] text-gray-500">{reasonLabel[r]?.() ?? r}</span>
												{/each}
											</td>
											<td class="py-2">
												<span class="relative inline-block">
													<select
														class="appearance-none rounded-full border-0 bg-gray-100 bg-none py-0.5 ps-2 pe-6 text-xs text-gray-800 focus:ring-1 focus:ring-[#4F3BD8]"
														bind:value={rows[i].action}
													>
														{#each Object.entries(actionLabel) as [key, label]}
															<option
																value={key}
																disabled={key === 'duplicate' && !row.items.length}
															>{label()}</option>
														{/each}
													</select>
													<i class="fa-solid fa-caret-down pointer-events-none absolute end-2 top-1/2 -translate-y-1/2 text-[10px] text-gray-600"></i>
												</span>
												{#if row.suggestion}
													<span class="mt-1 block text-[11px] text-[#3B2DB0]">
														<i class="fa-solid fa-wand-magic-sparkles me-1"></i>{row.suggestion}
													</span>
												{/if}
											</td>
										</tr>
									{:else}
										<tr><td colspan="5" class="py-4 text-center text-sm text-gray-500">{m.cfNoRows()}</td></tr>
									{/each}
								</tbody>
							</table>
						</div>
						{#if matchCounts.needs_look}
							<p class="mt-2 text-xs text-gray-600">{m.cfNeedsLookNote()}</p>
						{/if}
						{#if !sameFramework}
							<p class="mt-1 text-xs text-gray-600">{m.cfDifferentFramework()}</p>
						{/if}
					</div>

					<aside class="h-fit rounded-xl border border-gray-200 p-3">
						<h2 class="mb-2 text-xs font-semibold tracking-wide text-gray-600 uppercase">{m.cfHelpDocs()}</h2>
						<LibraryPanel bind:items={helpDocs} />
						<button
							type="button"
							class="btn btn-sm mt-3 border border-gray-300 bg-white"
							disabled={busy || !data.aiAvailable || !helpDocs.length || !rows.length}
							title={!data.aiAvailable ? m.cfRecheckNeedsAi() : !helpDocs.length ? m.cfRecheckNeedsDocs() : ''}
							onclick={recheck}
							data-testid="cf-recheck"
						>
							<i class="fa-solid {busy ? 'fa-spinner fa-spin' : 'fa-wand-magic-sparkles'} me-1"></i>{m.cfRecheck()}
						</button>
						{#if !data.aiAvailable}
							<p class="mt-1 text-xs text-gray-500">{m.cfRecheckNeedsAi()}</p>
						{/if}
						{#if notice}
							<p class="mt-1 text-xs text-green-700">{notice}</p>
						{/if}
					</aside>
				</div>

				<div class="mt-4 flex justify-end gap-2">
					<button type="button" class="btn border border-gray-300 bg-white" onclick={() => (step = 1)}>{m.evdBack()}</button>
					<button
						type="button"
						class="btn bg-[#4F3BD8] font-semibold text-white hover:bg-[#3B2DB0]"
						disabled={!rows.length}
						onclick={toPlan}
						data-testid="cf-next-plan">{m.cfNextPlan()}</button
					>
				</div>
			{:else}
				<h1 class="mt-6 text-lg font-bold text-gray-900">
					{results ? m.cfDoneTitle() : m.cfPlanTitle()}
				</h1>

				{#if !results}
					<p class="mt-2 text-xs text-gray-600">{m.cfPlanHint()}</p>
					<ul class="mt-4 space-y-2 text-sm">
						<li class="rounded-xl border border-gray-200 p-3">
							<span class="font-semibold text-gray-900">{m.cfPlanDuplicate({ count: counts.duplicate })}</span>
							<span class="block text-xs text-gray-600">
								{createAs === 'drafts'
									? m.cfPlanDuplicateDrafts({ evidences: counts.evidences, documents: counts.documents, audit: destinationAudit?.name ?? '' })
									: m.cfPlanDuplicateLinks({ evidences: counts.evidences, documents: counts.documents, audit: destinationAudit?.name ?? '' })}
							</span>
						</li>
						<li class="rounded-xl border border-gray-200 p-3">
							<span class="font-semibold text-gray-900">{m.cfPlanLibrary({ count: counts.load_library })}</span>
							<span class="block text-xs text-gray-600">{m.cfPlanLibraryDetail()}</span>
						</li>
						<li class="rounded-xl border border-gray-200 p-3">
							<span class="font-semibold text-gray-900">{m.cfPlanDraft({ count: counts.draft_new })}</span>
							<span class="block text-xs text-gray-600">{m.cfPlanDraftDetail()}</span>
						</li>
						{#if counts.skip}
							<li class="rounded-xl border border-gray-200 p-3 text-gray-600">{m.cfPlanSkip({ count: counts.skip })}</li>
						{/if}
					</ul>
					{#if createAs === 'drafts' && counts.duplicate}
						<label class="mt-4 flex items-center gap-2 text-sm">
							<span class="text-gray-700">{m.cfNameSuffix()}</span>
							<input class="input h-8 w-28 text-sm" bind:value={yearLabel} maxlength="20" />
						</label>
					{/if}
					<div class="mt-4 flex justify-end gap-2">
						<button type="button" class="btn border border-gray-300 bg-white" onclick={() => (step = 2)}>{m.evdBack()}</button>
						<button
							type="button"
							class="btn bg-[#4F3BD8] font-semibold text-white hover:bg-[#3B2DB0]"
							disabled={busy}
							onclick={runMigration}
							data-testid="cf-run"
						>
							{#if busy}<i class="fa-solid fa-spinner fa-spin me-1"></i>{/if}{counts.duplicate ? m.cfRun() : m.cfContinue()}
						</button>
					</div>
				{:else}
					<p class="mt-2 text-sm text-gray-700">{m.cfDoneCreated({ count: createdCount })}</p>
					{#if createdCount}
						<ul class="mt-3 max-h-60 space-y-1 overflow-y-auto text-sm">
							{#each results ?? [] as r}
								{#each r.created as c}
									<li>
										<i class="fa-regular {c.kind === 'evidence' ? 'fa-file' : 'fa-file-lines'} me-1 text-gray-500"></i>
										<a
											class="text-[#4F3BD8] hover:underline"
											href={c.kind === 'evidence' ? `/evidences/${c.id}` : `/document-containers/${c.id}/document`}
										>{c.name}</a>
									</li>
								{/each}
							{/each}
						</ul>
					{/if}

					{#if toDraft.length}
						<h2 class="mt-5 text-sm font-semibold text-gray-900">{m.cfToDraft({ count: toDraft.length })}</h2>
						<ul class="mt-2 max-h-72 divide-y divide-gray-100 overflow-y-auto rounded-lg border border-gray-200 text-sm">
							{#each toDraft as row (row.destination_ra)}
								<li class="flex items-center justify-between gap-3 px-3 py-2">
									<span class="min-w-0">
										<span class="font-mono text-xs text-gray-900">{row.destination_ref}</span>
										<span class="ms-2 truncate text-xs text-gray-600">{row.destination_name}</span>
									</span>
									<a
										class="btn btn-sm shrink-0 bg-[#EAF1FF] text-[#1D53DA] hover:bg-[#DCE8FF]"
										href={draftHref(row)}
										data-testid="cf-open-draft"
									>
										<i class="fa-solid fa-wand-magic-sparkles me-1"></i>{actionLabel[row.action]()}
									</a>
								</li>
							{/each}
						</ul>
					{/if}

					<div class="mt-4 flex justify-end gap-2">
						{#if backHref}
							<a href={backHref} class="btn border border-gray-300 bg-white">{m.evdBack()}</a>
						{/if}
						<a href={`/compliance-assessments/${destination}`} class="btn bg-[#4F3BD8] font-semibold text-white hover:bg-[#3B2DB0]">
							{m.cfOpenAudit()}
						</a>
					</div>
				{/if}
			{/if}
		</section>
	</div>
</div>
