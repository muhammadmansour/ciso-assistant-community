<script lang="ts" module>
	import type { LibraryItem as Item } from '$lib/utils/evidenceDraft';
	import { recordText as textOf } from '$lib/utils/evidenceDraft';

	export type InsertFormat = 'table' | 'chart' | 'brief' | 'summary';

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
	import type { LibraryItem } from '$lib/utils/evidenceDraft';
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
		indexFile?: (
			file: File,
			onProgress?: (percent: number) => void
		) => Promise<{ text: string; pages: number }>;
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
					const { text, pages } = await indexFile(file, (percent) =>
						// Sent: the server is now extracting the text.
						patch(key, { progress: percent >= 100 ? undefined : percent })
					);
					patch(key, { text, pages, status: 'ready', progress: undefined });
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

	function usable(item: LibraryItem) {
		return !item.alwaysOn && (item.status ?? 'ready') === 'ready';
	}
</script>

<svelte:window
	onpointerdown={(e) => {
		if (menuKey && !(e.target as HTMLElement).closest('[data-insert-menu]')) menuKey = null;
	}}
/>

<div class="space-y-2" data-testid="library-panel">
	<div
		class="flex items-center justify-between gap-2 rounded-lg border border-dashed border-gray-300 px-3 py-2 text-xs"
	>
		<span class="text-gray-600">{m.evdAddFromMuhkam()}</span>
		<div class="flex gap-1">
			<button
				type="button"
				class="btn btn-sm border border-gray-300 bg-white"
				onclick={() => (picking = !picking)}
				data-testid="library-add">{m.add()}</button
			>
			<button
				type="button"
				class="btn btn-sm border border-gray-300 bg-white"
				onclick={() => fileInput?.click()}>{m.upload()}</button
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
	</div>

	<p class="text-xs text-gray-500">{m.evdLibraryIntro()}</p>

	{#each items as item (item.key)}
		<div
			class="relative rounded-lg border px-3 py-2 text-xs {item.key === highlightKey ||
			(item.linkedToControl && !highlightKey)
				? 'border-[#1D53DA]/40 bg-[#EAF1FF]'
				: 'border-gray-200 bg-white'}"
		>
			<div class="flex items-start justify-between gap-2">
				<div class="flex min-w-0 items-start gap-2">
					<i
						class="fa-regular {item.kind === 'upload'
							? 'fa-file-arrow-up'
							: 'fa-file'} mt-0.5 text-gray-700"
					></i>
					<div class="min-w-0">
						{#if item.href}
							<a
								href={item.href}
								target="_blank"
								rel="noopener"
								class="font-semibold text-gray-900 hover:underline">{displayName(item)}</a
							>
						{:else}
							<span class="font-semibold text-gray-900">{displayName(item)}</span>
						{/if}
						<p class="text-gray-500">
							{#if item.alwaysOn}
								{m.evdSpecialSource()} · {m.evdEvidenceGuidanceDesc()}
							{:else if item.kind === 'upload'}
								{#if item.status === 'indexing'}
									{m.evdKindUpload()} · {item.progress !== undefined
										? m.evdUploading({ percent: item.progress })
										: m.evdIndexing()}
								{:else if item.status === 'failed'}
									<span class="text-red-600">{item.error || m.evdIndexFailed()}</span>
								{:else}
									{m.evdKindUpload()} · {item.pages
										? m.evdIndexedPages({ count: item.pages })
										: m.evdIndexed()}
								{/if}
							{:else}
								{m.evdPointer()} · {kindLabel(item.kind)}{item.linkedToControl
									? ` · ${m.evdAlreadyLinked()}`
									: ''}
							{/if}
						</p>
						{#if item.status === 'indexing'}
							<div
								class="relative mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[#E6E8FB]"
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
						{#if onInsertAs && usable(item)}
							<button
								type="button"
								class="mt-1.5 inline-flex items-center gap-1 rounded-md bg-[#4F3BD8] px-2 py-1 text-[11px] font-medium text-white hover:bg-[#3f2fc0] disabled:opacity-60"
								disabled={inserting !== null}
								onclick={() => openMenu(item.key)}
								data-insert-menu
								data-testid="library-insert"
							>
								<i
									class="fa-solid {inserting === item.key
										? 'fa-spinner fa-spin'
										: 'fa-plus'} text-[10px]"
								></i>{inserting === item.key ? m.evdInserting() : m.evdInsert()}
								<i class="fa-solid fa-chevron-down text-[8px] opacity-70"></i>
							</button>
						{/if}
					</div>
				</div>
				{#if !item.alwaysOn}
					<button
						type="button"
						class="shrink-0 text-gray-500 hover:text-red-600"
						onclick={() => remove(item.key)}
						data-testid="library-remove"
					>
						<i class="fa-solid fa-xmark mr-1"></i>{m.remove()}
					</button>
				{/if}
			</div>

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
		</div>
	{/each}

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
