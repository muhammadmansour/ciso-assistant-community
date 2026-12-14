<script lang="ts" module>
	import type { LibraryItem as Item } from '$lib/utils/evidenceDraft';
	import { recordText as textOf } from '$lib/utils/evidenceDraft';

	/** Files uploaded in this visit, to show them (a PDF in the viewer): the
	 * library keeps only their text across visits. */
	const uploadedFiles = new Map<string, string>();
	export function rememberUpload(key: string, file: File) {
		if (uploadedFiles.has(key)) return;
		uploadedFiles.set(key, URL.createObjectURL(file));
	}
	export function uploadedFileUrl(key: string): string | undefined {
		return uploadedFiles.get(key);
	}
	export function isPdf(name: string) {
		return /\.pdf$/i.test(name);
	}

	export type InsertFormat = 'table' | 'chart' | 'brief' | 'summary' | 'section';

	/** Where each kind of platform record is read, to fill a library item. */
	export const RECORD_ROUTES: Partial<Record<Item['kind'], string>> = {
		'risk-scenarios': 'risk-scenarios',
		'risk-assessment': 'risk-assessments',
		'risk-matrix': 'risk-matrices',
		'applied-control': 'applied-controls',
		document: 'document-containers',
		policy: 'policies',
		evidence: 'evidences',
		finding: 'findings',
		'security-exception': 'security-exceptions',
		asset: 'assets',
		'third-party': 'entities'
	};

	/** Picked items join the library marked "indexing" while their whole record
	 * loads (the same as Add in the library panel). */
	export function asPending(picked: Item[], taken: Set<string>): Item[] {
		return picked
			.filter((i) => !taken.has(i.key))
			.map((i) => ({
				...i,
				status: RECORD_ROUTES[i.kind] && i.id ? ('indexing' as const) : ('ready' as const)
			}));
	}

	/** The whole record's text for a picked item ('' when it has none). */
	export async function loadRecordText(item: Item): Promise<string> {
		const route = RECORD_ROUTES[item.kind];
		if (!route || !item.id) return '';
		try {
			const res = await fetch(`/${route}/${item.id}`);
			const record = res.ok ? await res.json() : null;
			return record && typeof record === 'object' ? textOf(record) : '';
		} catch {
			return '';
		}
	}
</script>

<script lang="ts">
	import { m } from '$paraglide/messages';
	import type { IndexedUpload, LibraryItem } from '$lib/utils/evidenceDraft';
	import MuhkamPicker from './MuhkamPicker.svelte';
	import { displayName, kindLabel } from './libraryLabels';

	interface Props {
		items: LibraryItem[];
		/** The controls the document is for (their AI analysis results can be added). */
		controls?: { id: string; name: string }[];
		/** The evidence the draft starts from, highlighted in the list. */
		highlightKey?: string;
		/** Called after an item is removed, so the page can take it out of the draft. */
		onRemove?: (item: LibraryItem) => void;
		/** Extracts an upload's text on the server; without it only text files are read. */
		indexFile?: (file: File, onProgress?: (percent: number) => void) => Promise<IndexedUpload>;
		/** "Insert into section N as": the section the draft's cursor is in, if any. */
		currentSection?: () => { number: number; title: string } | null;
		/** Present once there is a draft to insert into. */
		onInsertAs?: (item: LibraryItem, format: InsertFormat) => Promise<void>;
		onAsk?: (item: LibraryItem) => void;
	}

	let {
		items = $bindable(),
		controls = [],
		highlightKey = '',
		onRemove,
		indexFile,
		currentSection,
		onInsertAs,
		onAsk
	}: Props = $props();

	const MAX_UPLOAD_TEXT = 20000;
	const TEXT_TYPES = /^(text\/|application\/(json|xml|csv))/;
	const TEXT_EXTENSIONS = /\.(md|markdown|txt|csv|json|xml|ya?ml)$/i;

	const FORMATS: { key: InsertFormat; label: () => string; hint?: () => string }[] = [
		{ key: 'table', label: m.evdInsertTable, hint: m.evdInsertTableHint },
		{ key: 'chart', label: m.evdInsertChart },
		{ key: 'brief', label: m.evdInsertBrief, hint: m.evdInsertBriefHint },
		{ key: 'summary', label: m.evdInsertSummary, hint: m.evdInsertSummaryHint }
	];

	let picking = $state(false);
	let viewing = $state<{ name: string; url: string; pages?: number } | null>(null);

	function openViewer(item: LibraryItem) {
		const url = uploadedFileUrl(item.key);
		if (url) viewing = { name: item.name, url, pages: item.pages };
	}
	let fileInput: HTMLInputElement | undefined = $state();
	let menuKey: string | null = $state(null);
	let menuSection: { number: number; title: string } | null = $state(null);
	let inserting: string | null = $state(null);
	const taken = $derived(new Set(items.map((i) => i.key)));

	function remove(key: string) {
		const item = items.find((i) => i.key === key);
		items = items.filter((i) => i.key !== key);
		if (item) onRemove?.(item);
	}

	// Where each kind's single record is read (with the user's own permissions).

	/** Picked items join the library only (never the document), then each is
	 * filled with its whole record so the assistant can draft from it. */
	function add(picked: LibraryItem[]) {
		const fresh = asPending(picked, taken);
		picking = false;
		if (!fresh.length) return;
		items = [...items, ...fresh];
		for (const item of fresh) {
			if (item.status !== 'indexing') continue;
			loadRecordText(item).then((text) =>
				patch(item.key, { text: text || item.text, status: 'ready' })
			);
		}
	}

	function patch(key: string, changes: Partial<LibraryItem>) {
		items = items.map((i) => (i.key === key ? { ...i, ...changes } : i));
	}

	/** Uploads join the library at once, all of them, and are indexed two at
	 * a time before they can be used. */
	async function upload(e: Event) {
		const picked = Array.from((e.target as HTMLInputElement).files ?? []);
		if (fileInput) fileInput.value = '';
		const queue: { file: File; key: string }[] = [];
		for (const file of picked) {
			const key = `upload:${file.name}:${file.size}:${file.lastModified}`;
			if (taken.has(key) || queue.some((q) => q.key === key)) continue;
			queue.push({ file, key });
		}
		if (!queue.length) return;
		for (const { file, key } of queue) rememberUpload(key, file);
		items = [
			...items,
			...queue.map(({ file, key }) => ({
				key,
				kind: 'upload' as const,
				name: file.name,
				text: '',
				status: 'indexing' as const,
				progress: 0
			}))
		];
		const worker = async () => {
			for (let next = queue.shift(); next; next = queue.shift())
				await indexOne(next.file, next.key);
		};
		await Promise.all([worker(), worker()]);
	}

	async function indexOne(file: File, key: string) {
		{
			const readable = TEXT_TYPES.test(file.type) || TEXT_EXTENSIONS.test(file.name);
			try {
				if (readable && !indexFile) {
					patch(key, { text: (await file.text()).slice(0, MAX_UPLOAD_TEXT), status: 'ready' });
				} else if (indexFile) {
					const {
						text,
						pages,
						file: fileId,
						fileStatus
					} = await indexFile(file, (percent) =>
						// Sent: the server is now extracting the text.
						patch(key, { progress: percent >= 100 ? undefined : percent })
					);
					patch(key, {
						text,
						pages,
						file: fileId,
						fileStatus,
						status: 'ready',
						progress: undefined
					});
				} else {
					patch(key, { status: 'failed', error: m.evdIndexUnsupported() });
				}
			} catch (err) {
				patch(key, { status: 'failed', error: (err as Error).message || m.error() });
			}
		}
	}

	function openMenu(key: string) {
		if (menuKey === key) {
			menuKey = null;
			return;
		}
		menuSection = currentSection?.() ?? null;
		menuKey = key;
	}

	async function insertAs(item: LibraryItem, format: InsertFormat) {
		menuKey = null;
		if (!onInsertAs) return;
		inserting = item.key;
		try {
			await onInsertAs(item, format);
		} finally {
			inserting = null;
		}
	}

	/** An icon and a tint per kind of source. */
	function kindLook(item: LibraryItem): { icon: string; tile: string } {
		const k = String(item.kind ?? '');
		if (item.alwaysOn)
			return { icon: 'fa-wand-magic-sparkles', tile: 'bg-[#F1EEFF] text-[#4F3BD8]' };
		if (k === 'upload') return { icon: 'fa-file-arrow-up', tile: 'bg-sky-50 text-sky-700' };
		if (k.includes('evidence'))
			return { icon: 'fa-paperclip', tile: 'bg-emerald-50 text-emerald-700' };
		if (k.includes('matri'))
			return { icon: 'fa-table-cells', tile: 'bg-orange-50 text-orange-700' };
		if (k.includes('risk'))
			return { icon: 'fa-triangle-exclamation', tile: 'bg-amber-50 text-amber-700' };
		if (k.includes('control'))
			return { icon: 'fa-shield-halved', tile: 'bg-indigo-50 text-indigo-700' };
		if (k.includes('requirement') || k.includes('compliance'))
			return { icon: 'fa-list-check', tile: 'bg-teal-50 text-teal-700' };
		return { icon: 'fa-file-lines', tile: 'bg-slate-100 text-slate-700' };
	}

	/** The items listed: the always-on evidence guidance is still given to the
	 * AI but not shown. */
	const listed = $derived(items.filter((i) => !i.alwaysOn));

	function usable(item: LibraryItem) {
		return !item.alwaysOn && (item.status ?? 'ready') === 'ready';
	}
</script>

<svelte:window
	onpointerdown={(e) => {
		if (menuKey && !(e.target as HTMLElement).closest('[data-insert-menu]')) menuKey = null;
	}}
/>

<div class="space-y-3" data-testid="library-panel">
	<div class="flex items-center gap-2">
		<button
			type="button"
			class="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs font-semibold text-gray-800 shadow-sm transition hover:border-[#4F3BD8]/40 hover:bg-[#F5F4FF] hover:text-[#3A2DB0]"
			onclick={() => (picking = !picking)}
			data-testid="library-add"
			><i class="fa-solid fa-plus text-[11px] text-[#4F3BD8]"
			></i>{m.evdAddFromMuhkamShort()}</button
		>
		<button
			type="button"
			class="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs font-semibold text-gray-800 shadow-sm transition hover:border-[#4F3BD8]/40 hover:bg-[#F5F4FF] hover:text-[#3A2DB0]"
			onclick={() => fileInput?.click()}
			><i class="fa-solid fa-arrow-up-from-bracket text-[11px] text-[#4F3BD8]"
			></i>{m.upload()}</button
		>
		<input
			bind:this={fileInput}
			type="file"
			multiple
			accept=".pdf,.docx,.txt,.md,.markdown,.csv,.json,.xml,.yaml,.yml"
			class="hidden"
			onchange={upload}
		/>
	</div>

	<p class="text-[11px] leading-relaxed text-gray-500">{m.evdLibraryIntro()}</p>

	<div
		class="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wide text-gray-500"
	>
		<span>{m.evdLibrarySources({ count: listed.length })}</span>
	</div>

	<ul class="space-y-1.5">
		{#each listed as item (item.key)}
			{@const look = kindLook(item)}
			{@const focused = item.key === highlightKey}
			<li
				class="group relative rounded-xl border bg-white px-2.5 py-2 text-xs transition {focused
					? 'border-[#4F3BD8]/50 ring-2 ring-[#4F3BD8]/15'
					: 'border-gray-200 hover:border-gray-300 hover:shadow-sm'}"
			>
				<div class="flex items-center gap-2.5">
					<span
						class="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-[13px] {look.tile}"
						aria-hidden="true"><i class="fa-solid {look.icon}"></i></span
					>
					<div class="min-w-0 flex-1">
						{#if item.href}
							<a
								href={item.href}
								target="_blank"
								rel="noopener"
								class="line-clamp-2 font-semibold leading-snug text-gray-900 hover:text-[#3A2DB0] hover:underline"
								title={displayName(item)}>{displayName(item)}</a
							>
						{:else if item.kind === 'upload' && isPdf(item.name) && uploadedFileUrl(item.key)}
							<button
								type="button"
								class="line-clamp-2 text-start font-semibold leading-snug text-gray-900 hover:text-[#3A2DB0] hover:underline"
								title={m.evdOpenPdf()}
								onclick={() => openViewer(item)}
								data-testid="library-open-pdf">{displayName(item)}</button
							>
						{:else}
							<span
								class="line-clamp-2 font-semibold leading-snug text-gray-900"
								title={displayName(item)}>{displayName(item)}</span
							>
						{/if}
						<p
							class="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[11px] text-gray-500"
						>
							{#if item.alwaysOn}
								<span>{m.evdSpecialSource()}</span>
							{:else if item.kind === 'upload'}
								{#if item.status === 'indexing'}
									<span class="text-[#3A2DB0]"
										>{item.progress !== undefined
											? m.evdUploading({ percent: item.progress })
											: m.evdIndexing()}</span
									>
								{:else if item.status === 'failed'}
									<span class="text-red-600">{item.error || m.evdIndexFailed()}</span>
								{:else}
									<span
										>{m.evdKindUpload()} · {item.pages
											? m.evdIndexedPages({ count: item.pages })
											: m.evdIndexed()}</span
									>
									{#if item.fileStatus === 'pending' || item.fileStatus === 'uploading'}
										<span
											class="inline-flex items-center gap-1 text-[#3A2DB0]"
											data-testid="library-search-indexing"
											><i class="fa-solid fa-spinner fa-spin text-[9px]"
											></i>{m.evdSearchIndexing()}</span
										>
									{:else if item.fileStatus === 'indexed'}
										<span
											class="inline-flex items-center gap-1 rounded-full bg-[#E8F7EE] px-1.5 py-px text-[10px] font-medium text-[#1B7F45]"
											data-testid="library-search-indexed"
											><i class="fa-solid fa-magnifying-glass text-[8px]"
											></i>{m.evdSearchIndexed()}</span
										>
									{:else if item.fileStatus === 'failed'}
										<span class="text-amber-700" data-testid="library-search-failed"
											>{m.evdSearchFailed()}</span
										>
									{/if}
								{/if}
							{:else}
								<span>{kindLabel(item.kind)}</span>
							{/if}
							{#if item.linkedToControl}
								<span
									class="inline-flex items-center gap-1 rounded-full bg-[#EAF1FF] px-1.5 py-px text-[10px] font-medium text-[#1D53DA]"
									><i class="fa-solid fa-link text-[8px]"></i>{m.evdAlreadyLinked()}</span
								>
							{/if}
						</p>
					</div>
					{#if onInsertAs && usable(item)}
						<button
							type="button"
							class="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[#4F3BD8]/25 bg-[#F5F4FF] px-2 py-1 text-[11px] font-semibold text-[#3A2DB0] transition hover:border-[#4F3BD8] hover:bg-[#4F3BD8] hover:text-white disabled:opacity-60 {menuKey ===
							item.key
								? 'border-[#4F3BD8] bg-[#4F3BD8] text-white'
								: ''}"
							disabled={inserting !== null}
							onclick={() => openMenu(item.key)}
							aria-haspopup="menu"
							aria-expanded={menuKey === item.key}
							data-insert-menu
							data-testid="library-insert"
						>
							<i
								class="fa-solid {inserting === item.key
									? 'fa-spinner fa-spin'
									: 'fa-plus'} text-[9px]"
							></i>{inserting === item.key ? m.evdInserting() : m.evdInsert()}
						</button>
					{/if}
					{#if !item.alwaysOn}
						<button
							type="button"
							class="grid h-6 w-6 shrink-0 place-items-center rounded-md text-gray-400 opacity-0 transition hover:bg-red-50 hover:text-red-600 focus:opacity-100 group-hover:opacity-100"
							title={m.remove()}
							aria-label={m.remove()}
							onclick={() => remove(item.key)}
							data-testid="library-remove"
						>
							<i class="fa-solid fa-xmark"></i>
						</button>
					{/if}
				</div>
				{#if item.status !== 'indexing' && (item.fileStatus === 'pending' || item.fileStatus === 'uploading')}
					<div
						class="relative mt-2 h-1 w-full overflow-hidden rounded-full bg-[#E6E8FB]"
						role="progressbar"
						aria-label={m.evdSearchIndexing()}
					>
						<div class="lib-indeterminate absolute inset-y-0 w-1/3 rounded-full bg-[#4F3BD8]"></div>
					</div>
				{/if}
				{#if item.status === 'indexing'}
					<div
						class="relative mt-2 h-1 w-full overflow-hidden rounded-full bg-[#E6E8FB]"
						role="progressbar"
						aria-label={item.progress !== undefined
							? m.evdUploading({ percent: item.progress })
							: m.evdIndexing()}
						aria-valuemin="0"
						aria-valuemax="100"
						aria-valuenow={item.progress}
					>
						{#if item.progress !== undefined}
							<div
								class="h-full rounded-full bg-[#4F3BD8] transition-[width] duration-200"
								style="width: {Math.max(4, item.progress)}%"
							></div>
						{:else}
							<div
								class="lib-indeterminate absolute inset-y-0 w-1/3 rounded-full bg-[#4F3BD8]"
							></div>
						{/if}
					</div>
				{/if}

				{#if menuKey === item.key}
					<div
						class="absolute end-2 top-full z-30 mt-1 w-72 rounded-xl border border-gray-200 bg-white p-1.5 shadow-xl"
						role="menu"
						data-insert-menu
					>
						<p
							class="px-2.5 pb-1.5 pt-1 text-[11px] font-semibold uppercase tracking-wide text-gray-500"
						>
							{menuSection
								? m.evdInsertIntoSection({ number: menuSection.number })
								: m.evdInsertAtCursor()}
						</p>
						{#each FORMATS as format (format.key)}
							<button
								type="button"
								class="flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-2 text-start text-sm text-gray-900 hover:bg-[#EEF1FF]"
								role="menuitem"
								onclick={() => insertAs(item, format.key)}
							>
								<span>{format.label()}</span>
								{#if format.hint}<span class="text-xs text-gray-500">{format.hint()}</span>{/if}
							</button>
						{/each}
						{#if onAsk}
							<div class="my-1 border-t border-gray-100"></div>
							<button
								type="button"
								class="w-full rounded-lg px-2.5 py-2 text-start text-sm text-gray-900 hover:bg-[#EEF1FF]"
								role="menuitem"
								onclick={() => {
									menuKey = null;
									onAsk(item);
								}}>{m.evdAskAboutFile()}</button
							>
						{/if}
					</div>
				{/if}
			</li>
		{:else}
			<li
				class="rounded-xl border border-dashed border-gray-200 px-3 py-6 text-center text-xs text-gray-500"
			>
				{m.evdNoLibraryItems()}
			</li>
		{/each}
	</ul>

	{#if viewing}
		<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
		<div
			class="fixed inset-0 z-[80] flex items-center justify-center bg-gray-900/60 p-4 backdrop-blur-sm"
			onclick={(e) => {
				if (e.target === e.currentTarget) viewing = null;
			}}
		>
			<div
				class="flex h-full max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl"
				role="dialog"
				aria-modal="true"
				aria-label={viewing.name}
				data-testid="pdf-viewer"
			>
				<div class="flex items-center gap-3 border-b border-gray-200 px-4 py-2.5">
					<span class="grid h-8 w-8 place-items-center rounded-lg bg-red-50 text-red-600"
						><i class="fa-solid fa-file-pdf"></i></span
					>
					<div class="min-w-0 flex-1">
						<p class="truncate text-sm font-semibold text-gray-900">{viewing.name}</p>
						{#if viewing.pages}<p class="text-xs text-gray-500">
								{m.evdIndexedPages({ count: viewing.pages })}
							</p>{/if}
					</div>
					<a
						href={viewing.url}
						target="_blank"
						rel="noopener"
						class="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-gray-700 hover:bg-gray-100"
						><i class="fa-solid fa-arrow-up-right-from-square me-1"></i>{m.evdOpenInNewTab()}</a
					>
					<button
						type="button"
						class="grid h-8 w-8 place-items-center rounded-lg text-gray-500 hover:bg-gray-100 hover:text-gray-900"
						aria-label={m.close()}
						onclick={() => (viewing = null)}><i class="fa-solid fa-xmark"></i></button
					>
				</div>
				<iframe src={viewing.url} title={viewing.name} class="min-h-0 flex-1 bg-gray-100"></iframe>
			</div>
		</div>
	{/if}

	{#if picking}
		<MuhkamPicker {taken} {controls} onPick={add} onClose={() => (picking = false)} />
	{/if}
</div>

<style>
	.lib-indeterminate {
		animation: lib-slide 1.2s ease-in-out infinite;
	}
	@keyframes lib-slide {
		from {
			inset-inline-start: -33%;
		}
		to {
			inset-inline-start: 100%;
		}
	}
</style>
