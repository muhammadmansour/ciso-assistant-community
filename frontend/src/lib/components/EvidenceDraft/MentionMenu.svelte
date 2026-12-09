<script lang="ts">
	import { m } from '$paraglide/messages';
	import { safeTranslate } from '$lib/utils/i18n';
	import type { LibraryItem, LibraryKind } from '$lib/utils/evidenceDraft';

	/**
	 * The menu that opens on "@" in the brief: Muhkam's modules first, then the
	 * items of one module, with what is linked to the page's requirements and
	 * controls listed (and ticked) first. Typing after "@" opens a module whose
	 * name matches, or searches every module at once.
	 */
	interface Linked {
		id: string;
		name: string;
		meta?: string;
	}
	interface Props {
		/** Text typed after "@". */
		query: string;
		requirements: (Linked & { ref_id?: string })[];
		appliedControls: Linked[];
		/** Keys already in the library. */
		taken: Set<string>;
		onAdd: (items: LibraryItem[]) => void;
		onClose: () => void;
	}

	let { query, requirements, appliedControls, taken, onAdd, onClose }: Props = $props();

	interface Module {
		key: string;
		kind: LibraryKind;
		urlModel: string;
		label: () => string;
		hint?: () => string;
		search: () => string;
		others: () => string;
		/** Words that open this module when typed after "@". */
		aliases: string[];
		href: (id: string) => string;
		params?: Record<string, string>;
		/** List filters that give the items linked to the page. */
		linkedFilters?: () => string[];
		linkedFixed?: () => Linked[];
		/** Text the drafting page gets for an item. */
		text?: (row: any) => string;
	}

	const byControl = () =>
		appliedControls.map((c) => `applied_controls=${encodeURIComponent(c.id)}`);

	const MODULES: Module[] = [
		{
			key: 'requirements',
			kind: 'requirement',
			urlModel: 'requirement-assessments',
			label: m.evdMentionFrameworks,
			search: m.evdMentionSearchRequirements,
			others: m.evdMentionOtherRequirements,
			aliases: ['framework', 'requirement', 'إطار', 'متطلب'],
			href: (id) => `/requirement-assessments/${id}`,
			params: { requirement__assessable: 'true' },
			linkedFixed: () =>
				requirements.map((r) => ({
					id: r.id,
					name: [r.ref_id, r.name].filter(Boolean).join(' ')
				}))
		},
		{
			key: 'controls',
			kind: 'applied-control',
			urlModel: 'applied-controls',
			label: m.evdMentionControls,
			search: m.evdSearchControls,
			others: m.evdMentionOtherControls,
			aliases: ['control', 'ضابط', 'ضوابط'],
			href: (id) => `/applied-controls/${id}`,
			linkedFixed: () => appliedControls
		},
		{
			key: 'risks',
			kind: 'risk-scenarios',
			urlModel: 'risk-scenarios',
			label: m.evdMentionRisks,
			search: m.evdMentionSearchRisks,
			others: m.evdMentionOtherRisks,
			aliases: ['risk', 'مخاطر', 'خطر'],
			href: (id) => `/risk-scenarios/${id}`,
			linkedFilters: byControl
		},
		{
			key: 'documents',
			kind: 'document',
			urlModel: 'document-containers',
			label: m.evdKindDocument,
			search: m.evdMentionSearchDocuments,
			others: m.evdMentionOtherDocuments,
			aliases: ['document', 'doc', 'مستند'],
			href: (id) => `/document-containers/${id}/document`,
			linkedFilters: byControl
		},
		{
			key: 'evidences',
			kind: 'evidence',
			urlModel: 'evidences',
			label: m.evdKindEvidence,
			search: m.evdMentionSearchEvidences,
			others: m.evdMentionOtherEvidences,
			aliases: ['evidence', 'دليل', 'أدلة'],
			href: (id) => `/evidences/${id}`,
			linkedFilters: () => [
				...requirements.map((r) => `requirement_assessments=${encodeURIComponent(r.id)}`),
				...byControl()
			]
		},
		{
			key: 'ai',
			kind: 'finding',
			urlModel: 'findings',
			label: m.evdMentionAi,
			hint: m.evdMentionAiHint,
			search: m.evdMentionSearchFindings,
			others: m.evdMentionOtherFindings,
			aliases: ['ai', 'analysis', 'gap', 'finding', 'تحليل', 'فجوة'],
			href: (id) => `/findings/${id}`,
			linkedFilters: byControl
		},
		{
			key: 'assets',
			kind: 'asset',
			urlModel: 'assets',
			label: m.evdMentionAssets,
			search: m.evdMentionSearchAssets,
			others: m.evdMentionOtherAssets,
			aliases: ['asset', 'أصل', 'أصول'],
			href: (id) => `/assets/${id}`,
			linkedFilters: byControl
		},
		{
			key: 'third-parties',
			kind: 'third-party',
			urlModel: 'entities',
			label: m.evdMentionThirdParties,
			search: m.evdMentionSearchThirdParties,
			others: m.evdMentionOtherThirdParties,
			aliases: ['third', 'vendor', 'supplier', 'entity', 'طرف', 'مورد'],
			href: (id) => `/entities/${id}`
		}
	];

	interface Row {
		key: string;
		id: string;
		name: string;
		meta: string;
		item: LibraryItem;
		moduleKey: string;
	}

	let moduleKey: string | null = $state(null);
	let active = $state(0);
	let search = $state('');
	let linked: Row[] = $state([]);
	let others: Row[] = $state([]);
	let everywhere: Row[] = $state([]);
	let loading = $state(false);
	let selected = $state(new Set<string>());
	let searchInput: HTMLInputElement | undefined = $state();
	let timer: ReturnType<typeof setTimeout> | undefined;
	let requestId = 0;

	const current = $derived(MODULES.find((x) => x.key === moduleKey));
	const typed = $derived(query.trim().toLowerCase());
	// "@control" opens Controls; other text searches every module.
	const aliasMatch = $derived(
		typed
			? MODULES.find(
					(x) =>
						x.aliases.some((a) => a.startsWith(typed) || typed.startsWith(a)) ||
						x.label().toLowerCase().startsWith(typed)
				)
			: undefined
	);

	function statusOf(row: any): string {
		const s = row.status ?? row.result ?? '';
		if (!s) return '';
		return typeof s === 'string' ? safeTranslate(s) : (s.str ?? s.name ?? '');
	}

	function toRow(mod: Module, row: any): Row {
		const name = row.name || row.str || row.ref_id || row.id;
		return {
			key: `${mod.kind}:${row.id}`,
			id: row.id,
			name,
			meta: row.meta ? safeTranslate(row.meta) : statusOf(row),
			moduleKey: mod.key,
			item: {
				key: `${mod.kind}:${row.id}`,
				kind: mod.kind,
				id: row.id,
				name,
				text: [statusOf(row), row.description ?? ''].filter(Boolean).join(' — '),
				href: mod.href(row.id)
			}
		};
	}

	async function list(mod: Module, extra: string, limit = 10): Promise<any[]> {
		const params = new URLSearchParams({ limit: String(limit), ...(mod.params ?? {}) });
		const res = await fetch(`/${mod.urlModel}?${params}${extra ? `&${extra}` : ''}`);
		if (!res.ok) return [];
		const body = await res.json();
		return Array.isArray(body) ? body : (body.results ?? []);
	}

	async function loadModule() {
		const mod = current;
		if (!mod) return;
		const id = ++requestId;
		loading = true;
		try {
			const q = search.trim() ? `search=${encodeURIComponent(search.trim())}` : '';
			const linkedRows = mod.linkedFixed
				? mod.linkedFixed().map((l) => toRow(mod, l))
				: (
						await Promise.all(
							(mod.linkedFilters?.() ?? []).map((f) =>
								list(mod, [f, q].filter(Boolean).join('&'), 20)
							)
						)
					)
						.flat()
						.map((r) => toRow(mod, r));
			const otherRows = (await list(mod, q, 15)).map((r) => toRow(mod, r));
			if (id !== requestId) return;
			const seen = new Set<string>();
			const filterText = search.trim().toLowerCase();
			linked = linkedRows.filter((r) => {
				if (seen.has(r.key)) return false;
				if (mod.linkedFixed && filterText && !r.name.toLowerCase().includes(filterText))
					return false;
				seen.add(r.key);
				return true;
			});
			others = otherRows.filter((r) => !seen.has(r.key));
			// Linked items start ticked, as in "pull these in".
			if (!selected.size) {
				selected = new Set(linked.filter((r) => !taken.has(r.key)).map((r) => r.key));
			}
		} finally {
			if (id === requestId) loading = false;
		}
	}

	async function searchEverywhere() {
		const id = ++requestId;
		loading = true;
		try {
			const q = `search=${encodeURIComponent(query.trim())}`;
			const groups = await Promise.all(
				MODULES.map(async (mod) => (await list(mod, q, 3)).map((r) => toRow(mod, r)))
			);
			if (id === requestId) everywhere = groups.flat();
		} finally {
			if (id === requestId) loading = false;
		}
	}

	function openModule(key: string) {
		moduleKey = key;
		search = '';
		selected = new Set();
		linked = [];
		others = [];
		loadModule();
		queueMicrotask(() => searchInput?.focus());
	}

	function back() {
		moduleKey = null;
		active = 0;
	}

	function toggle(key: string) {
		const next = new Set(selected);
		next.has(key) ? next.delete(key) : next.add(key);
		selected = next;
	}

	function addSelected() {
		const rows = [...linked, ...others].filter((r) => selected.has(r.key) && !taken.has(r.key));
		onAdd(rows.map((r) => r.item));
	}

	// Follow what is typed after "@" while the module list is showing.
	$effect(() => {
		if (moduleKey) return;
		const t = typed;
		active = 0;
		clearTimeout(timer);
		if (t && !aliasMatch) timer = setTimeout(searchEverywhere, 250);
		else everywhere = [];
	});
	// Opened once per typed word, so "back to modules" stays there.
	let openedFor = '';
	$effect(() => {
		if (!moduleKey && aliasMatch && typed.length >= 3 && typed !== openedFor) {
			openedFor = typed;
			openModule(aliasMatch.key);
		}
	});

	function scheduleModuleSearch() {
		clearTimeout(timer);
		timer = setTimeout(loadModule, 250);
	}

	/** Keys from the brief while the module list shows (focus stays there). */
	export function handleKey(e: KeyboardEvent): boolean {
		if (moduleKey) return false;
		const count = typed && !aliasMatch ? everywhere.length : MODULES.length;
		if (e.key === 'ArrowDown') active = (active + 1) % Math.max(count, 1);
		else if (e.key === 'ArrowUp') active = (active - 1 + count) % Math.max(count, 1);
		else if (e.key === 'Enter' || e.key === 'Tab') {
			if (typed && !aliasMatch) {
				const row = everywhere[active];
				if (row) onAdd([row.item]);
			} else openModule(MODULES[active].key);
		} else if (e.key === 'Escape') onClose();
		else return false;
		e.preventDefault();
		return true;
	}
</script>

<div
	class="w-[26rem] rounded-xl border border-gray-200 bg-white text-sm shadow-lg"
	role="dialog"
	tabindex="-1"
	data-testid="mention-menu"
	onkeydown={(e) => e.key === 'Escape' && onClose()}
>
	{#if !current}
		{#if typed && !aliasMatch}
			<p class="px-4 pt-3 text-xs font-semibold uppercase tracking-wide text-gray-500">
				{m.evdMentionEverywhere({ query: query.trim() })}
			</p>
			<ul class="max-h-80 overflow-y-auto p-2">
				{#if loading && !everywhere.length}
					<li class="px-3 py-2 text-gray-500"><i class="fa-solid fa-spinner fa-spin"></i></li>
				{:else if !everywhere.length}
					<li class="px-3 py-2 text-gray-500">{m.evdNoResults()}</li>
				{/if}
				{#each everywhere as row, i (row.key)}
					<li>
						<button
							type="button"
							class="flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-start {i ===
							active
								? 'bg-[#EEF0FF]'
								: 'hover:bg-gray-50'}"
							disabled={taken.has(row.key)}
							onclick={() => onAdd([row.item])}
						>
							<span class="truncate text-gray-900">{row.name}</span>
							<span class="shrink-0 text-xs text-gray-500">
								{taken.has(row.key)
									? m.evdMentionInLibrary()
									: MODULES.find((x) => x.key === row.moduleKey)?.label()}
							</span>
						</button>
					</li>
				{/each}
			</ul>
		{:else}
			<p class="px-4 pt-3 text-xs font-semibold uppercase tracking-wide text-gray-500">
				{m.evdMentionPull()}
			</p>
			<ul class="p-2" role="listbox">
				{#each MODULES as mod, i (mod.key)}
					<li>
						<button
							type="button"
							role="option"
							aria-selected={i === active}
							class="flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-start {i ===
							active
								? 'bg-[#EEF0FF] text-[#3B2DB0]'
								: 'text-gray-800 hover:bg-gray-50'}"
							onmouseenter={() => (active = i)}
							onclick={() => openModule(mod.key)}
							data-testid="mention-module-{mod.key}"
						>
							<span class="ps-6">{mod.label()}</span>
							<span class="text-xs text-gray-500">
								{mod.hint?.() ?? ''}<i
									class="fa-solid fa-chevron-right ms-1 text-[10px] rtl:rotate-180"
								></i>
							</span>
						</button>
					</li>
				{/each}
			</ul>
		{/if}
		<p class="border-t border-gray-100 px-4 py-2.5 text-xs text-gray-500">
			{m.evdMentionKeepTyping()}
		</p>
	{:else}
		<div class="px-4 pt-3">
			<p class="text-xs text-gray-600">
				{current.label()}
				<button type="button" class="ms-1 text-gray-500 hover:text-[#4F3BD8]" onclick={back}>
					<i class="fa-solid fa-chevron-left text-[10px] rtl:rotate-180"></i>
					{m.evdMentionBack()}
				</button>
			</p>
			<input
				bind:this={searchInput}
				bind:value={search}
				oninput={scheduleModuleSearch}
				onkeydown={(e) => {
					if (e.key === 'Escape') onClose();
					if (e.key === 'Backspace' && !search) back();
				}}
				type="search"
				class="input mt-2 h-9 w-full text-sm"
				placeholder={current.search()}
				data-testid="mention-search"
			/>
		</div>
		<div class="max-h-72 overflow-y-auto px-2 py-2">
			{#if loading && !linked.length && !others.length}
				<p class="px-3 py-2 text-gray-500"><i class="fa-solid fa-spinner fa-spin"></i></p>
			{/if}
			{#snippet rowList(rows: Row[])}
				<ul>
					{#each rows as row (row.key)}
						{@const inLibrary = taken.has(row.key)}
						{@const on = inLibrary || selected.has(row.key)}
						<li>
							<button
								type="button"
								class="flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-start {on
									? 'bg-[#EEF0FF]'
									: 'hover:bg-gray-50'}"
								disabled={inLibrary}
								onclick={() => toggle(row.key)}
								data-testid="mention-row"
							>
								<span class="flex min-w-0 items-center gap-2">
									<i class="fa-solid fa-check w-3 text-xs {on ? 'text-[#3B2DB0]' : 'invisible'}"
									></i>
									<span class="truncate {on ? 'font-medium text-[#3B2DB0]' : 'text-gray-800'}"
										>{row.name}</span
									>
								</span>
								<span class="shrink-0 text-xs text-gray-500">
									{inLibrary ? m.evdMentionInLibrary() : row.meta}
								</span>
							</button>
						</li>
					{/each}
				</ul>
			{/snippet}
			{#if linked.length}
				<p class="px-3 pb-1 pt-1 text-xs font-semibold uppercase tracking-wide text-gray-500">
					{m.evdMentionLinked()}
				</p>
				{@render rowList(linked)}
			{/if}
			{#if others.length}
				<p class="px-3 pb-1 pt-3 text-xs font-semibold uppercase tracking-wide text-gray-500">
					{current.others()}
				</p>
				{@render rowList(others)}
			{/if}
			{#if !loading && !linked.length && !others.length}
				<p class="px-3 py-2 text-gray-500">{m.evdNoResults()}</p>
			{/if}
		</div>
		<div class="border-t border-gray-100 px-4 py-3">
			<p class="text-xs text-gray-600">{m.evdMentionPointerNote()}</p>
			<div class="mt-2 flex items-center justify-between">
				<span class="rounded-full bg-[#EEF0FF] px-2.5 py-0.5 text-xs text-[#3B2DB0]">
					{m.evdMentionSelected({ count: selected.size })}
				</span>
				<button
					type="button"
					class="btn btn-sm bg-[#4F3BD8] font-semibold text-white hover:bg-[#3B2DB0]"
					disabled={!selected.size}
					onclick={addSelected}
					data-testid="mention-add"
				>
					{m.evdMentionAdd()}
				</button>
			</div>
		</div>
	{/if}
</div>
