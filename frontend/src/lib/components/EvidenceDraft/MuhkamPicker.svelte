<script lang="ts">
	import { onMount } from 'svelte';
	import { m } from '$paraglide/messages';
	import type { LibraryItem, LibraryKind } from '$lib/utils/evidenceDraft';
	import { kindLabel } from './libraryLabels';

	interface Props {
		/** Add the chosen items to the library. */
		onPick: (items: LibraryItem[]) => void;
		onClose: () => void;
		/** Keys already in the library, shown as such and not pickable. */
		taken?: Set<string>;
		/** The controls the document is for: their AI analysis results can be added. */
		controls?: { id: string; name: string }[];
	}

	let { onPick, onClose, taken = new Set(), controls = [] }: Props = $props();

	type Source = { urlModel: string; kind: LibraryKind; href: (id: string) => string };
	type Category = { key: string; label: () => string; search: () => string; sources: Source[] };

	const src = (urlModel: string, kind: LibraryKind, path = urlModel): Source => ({
		urlModel,
		kind,
		href: (id) => `/${path}/${id}`
	});

	// Each chip searches one or more Muhkam modules, through the user's own
	// permissions (the list endpoints only return what they can see).
	const CATEGORIES: Category[] = [
		{
			key: 'risks',
			label: m.evdPickRisks,
			search: m.evdPickSearchRisks,
			sources: [
				src('risk-scenarios', 'risk-scenarios'),
				src('risk-assessments', 'risk-assessment'),
				src('risk-matrices', 'risk-matrix')
			]
		},
		{
			key: 'controls',
			label: m.evdPickControls,
			search: m.evdPickSearchControls,
			sources: [src('applied-controls', 'applied-control')]
		},
		{
			key: 'documents',
			label: m.evdPickDocuments,
			search: m.evdPickSearchDocuments,
			sources: [
				{
					urlModel: 'document-containers',
					kind: 'document',
					href: (id) => `/document-containers/${id}/document`
				},
				src('policies', 'policy')
			]
		},
		{
			key: 'evidences',
			label: m.evdPickEvidences,
			search: m.evdPickSearchEvidences,
			sources: [src('evidences', 'evidence')]
		},
		{ key: 'ai', label: m.evdPickAiAnalyses, search: m.evdPickSearchAiAnalyses, sources: [] },
		{
			key: 'findings',
			label: m.evdPickFindings,
			search: m.evdPickSearchFindings,
			sources: [src('findings', 'finding')]
		},
		{
			key: 'exceptions',
			label: m.evdPickExceptions,
			search: m.evdPickSearchExceptions,
			sources: [src('security-exceptions', 'security-exception')]
		},
		{
			key: 'assets',
			label: m.evdPickAssets,
			search: m.evdPickSearchAssets,
			sources: [src('assets', 'asset')]
		},
		{
			key: 'third',
			label: m.evdPickThirdParties,
			search: m.evdPickSearchThirdParties,
			sources: [src('entities', 'third-party')]
		}
	];

	type Row = LibraryItem & { meta: string };

	let category = $state('risks');
	let query = $state('');
	let rows: Row[] = $state([]);
	let loading = $state(false);
	let failed = $state(false);
	// Chosen across chips and searches, in the order picked.
	let chosen: Row[] = $state([]);
	let input: HTMLInputElement | undefined = $state();
	let timer: ReturnType<typeof setTimeout> | undefined;
	let requestId = 0;

	const current = $derived(CATEGORIES.find((c) => c.key === category) ?? CATEGORIES[0]);
	const chosenKeys = $derived(new Set(chosen.map((r) => r.key)));

	/** A level, severity or status, however the API spells it. */
	function level(row: Record<string, any>): string {
		for (const field of ['current_level', 'residual_level', 'severity', 'risk_level', 'status']) {
			const v = row[field];
			if (v == null || v === '' || v === '--') continue;
			if (typeof v === 'string' || typeof v === 'number') return String(v);
			const text = v.name ?? v.str ?? v.label;
			if (text) return String(text);
		}
		return '';
	}

	function toRow(source: Source, row: Record<string, any>): Row {
		const name = String(row.name || row.str || row.ref_id || row.id);
		return {
			key: `${source.kind}:${row.id}`,
			kind: source.kind,
			id: String(row.id),
			name,
			text: String(row.description ?? ''),
			href: source.href(String(row.id)),
			meta: [kindLabel(source.kind), level(row)].filter(Boolean).join(' · ')
		};
	}

	async function fetchSource(source: Source, q: string): Promise<Row[]> {
		const params = new URLSearchParams({ limit: '10' });
		if (q) params.set('search', q);
		const res = await fetch(`/${source.urlModel}?${params}`);
		if (!res.ok) throw new Error(String(res.status));
		const data = await res.json();
		const list: Record<string, any>[] = Array.isArray(data) ? data : (data.results ?? []);
		return list.map((row) => toRow(source, row));
	}

	/** AI analysis results of the document's controls. */
	async function fetchAnalyses(q: string): Promise<Row[]> {
		const out: Row[] = [];
		for (const control of controls) {
			const res = await fetch(
				`/documents/new-evidence/ai-analyses?control=${encodeURIComponent(control.id)}`
			);
			if (!res.ok) continue;
			const list: Record<string, any>[] = await res.json();
			for (const a of list.filter((x) => x.status === 'completed')) {
				const overall = (a.result?.overallAssessment ?? {}) as Record<string, any>;
				const summary = String(overall.summary ?? a.result?.summary ?? '');
				const date = String(a.created_at ?? '').slice(0, 10);
				const name = `${control.name} — ${date}`;
				if (q && !`${name} ${summary}`.toLowerCase().includes(q.toLowerCase())) continue;
				out.push({
					key: `ai-analysis:${a.id}`,
					kind: 'ai-analysis',
					id: String(a.id),
					name,
					text: [summary, JSON.stringify(a.result ?? {})]
						.filter(Boolean)
						.join('\n\n')
						.slice(0, 6000),
					href: `/applied-controls/${control.id}`,
					meta: [kindLabel('ai-analysis'), a.score != null ? `${a.score}%` : a.compliance_status]
						.filter(Boolean)
						.join(' · ')
				});
			}
		}
		return out;
	}

	async function search() {
		const id = ++requestId;
		const q = query.trim();
		loading = true;
		failed = false;
		try {
			const lists =
				current.key === 'ai'
					? [await fetchAnalyses(q)]
					: await Promise.all(current.sources.map((s) => fetchSource(s, q).catch(() => null)));
			if (id !== requestId) return;
			failed = lists.every((l) => l === null);
			rows = lists.flatMap((l) => l ?? []);
		} finally {
			if (id === requestId) loading = false;
		}
	}

	function pickCategory(key: string) {
		if (key === category) return;
		category = key;
		rows = [];
		search();
		input?.focus();
	}

	function schedule() {
		clearTimeout(timer);
		timer = setTimeout(search, 250);
	}

	function toggle(row: Row) {
		if (taken.has(row.key)) return;
		chosen = chosenKeys.has(row.key) ? chosen.filter((r) => r.key !== row.key) : [...chosen, row];
	}

	function add() {
		if (!chosen.length) return;
		onPick(chosen.map(({ meta: _meta, ...item }) => item));
	}

	onMount(() => {
		input?.focus();
		search();
		return () => clearTimeout(timer);
	});
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div
	class="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
	onclick={(e) => e.target === e.currentTarget && onClose()}
>
	<div
		class="flex max-h-[85vh] w-full max-w-xl flex-col rounded-2xl bg-white p-5 shadow-xl"
		role="dialog"
		aria-modal="true"
		aria-labelledby="muhkam-picker-title"
		tabindex="-1"
		onkeydown={(e) => e.key === 'Escape' && onClose()}
		data-testid="muhkam-picker"
	>
		<h2 id="muhkam-picker-title" class="text-lg font-semibold text-gray-900">{m.evdPickTitle()}</h2>

		<div class="mt-3 flex flex-wrap gap-1.5" role="tablist">
			{#each CATEGORIES as c (c.key)}
				{#if c.key !== 'ai' || controls.length}
					<button
						type="button"
						role="tab"
						aria-selected={category === c.key}
						class="rounded-full px-3 py-1 text-xs font-medium {category === c.key
							? 'bg-[#E6E8FB] text-[#3A2DB0]'
							: 'bg-gray-100 text-gray-700 hover:bg-gray-200'}"
						onclick={() => pickCategory(c.key)}>{c.label()}</button
					>
				{/if}
			{/each}
		</div>

		<input
			bind:this={input}
			bind:value={query}
			oninput={schedule}
			class="mt-3 h-10 w-full rounded-lg border border-gray-300 px-3 text-sm placeholder:text-gray-400 focus:border-[#4F3BD8] focus:ring-0"
			type="search"
			placeholder={current.search()}
			data-testid="muhkam-picker-search"
		/>

		<ul class="mt-3 min-h-40 flex-1 overflow-y-auto" aria-busy={loading}>
			{#if loading && !rows.length}
				<li class="px-3 py-2 text-sm text-gray-500"><i class="fa-solid fa-spinner fa-spin"></i></li>
			{:else if failed}
				<li class="px-3 py-2 text-sm text-red-600">{m.evdPickFailed()}</li>
			{:else if !rows.length}
				<li class="px-3 py-2 text-sm text-gray-500">{m.evdNoResults()}</li>
			{/if}
			{#each rows as row (row.key)}
				{@const inLibrary = taken.has(row.key)}
				{@const on = chosenKeys.has(row.key)}
				<li>
					<button
						type="button"
						class="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-start text-sm {on
							? 'bg-[#EEF0FD]'
							: 'hover:bg-gray-50'} disabled:cursor-default"
						disabled={inLibrary}
						aria-pressed={on}
						onclick={() => toggle(row)}
					>
						<span class="w-4 shrink-0 text-[#4F3BD8]">
							{#if on}<i class="fa-solid fa-check"></i>{/if}
						</span>
						<span class="min-w-0 flex-1 truncate {inLibrary ? 'text-gray-500' : 'text-gray-900'}"
							>{row.name}</span
						>
						<span class="shrink-0 text-xs text-gray-500">
							{inLibrary ? m.evdPickAlready() : row.meta}
						</span>
					</button>
				</li>
			{/each}
		</ul>

		<p class="mt-3 text-xs text-gray-500">{m.evdPickNote()}</p>

		<div class="mt-4 flex items-center justify-between gap-2">
			<span
				class="rounded-full bg-[#E6E8FB] px-2.5 py-1 text-xs font-medium text-[#3A2DB0]"
				class:invisible={!chosen.length}
			>
				{m.evdPickSelected({ count: chosen.length })}
			</span>
			<div class="flex gap-2">
				<button
					type="button"
					class="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50"
					onclick={onClose}>{m.cancel()}</button
				>
				<button
					type="button"
					class="rounded-lg bg-[#4F3BD8] px-4 py-2 text-sm font-semibold text-white hover:bg-[#4331C4] disabled:opacity-50"
					disabled={!chosen.length}
					onclick={add}
					data-testid="muhkam-picker-add"
				>
					{chosen.length === 1 ? m.evdPickAddOne() : m.evdPickAdd({ count: chosen.length })}
				</button>
			</div>
		</div>
	</div>
</div>
