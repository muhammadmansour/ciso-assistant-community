<script lang="ts" module>
	export interface HistoryEntry {
		/** The DocumentEdit id. */
		id: string;
		/** The draft revision it belongs to. */
		revision: string;
		locale: 'ar' | 'en';
		/** Numbered per language, oldest first. */
		version: number;
		summary: string;
		editor: string;
		created_at: string;
		/** The newest entry of its language. */
		current: boolean;
	}
</script>

<script lang="ts">
	import { m } from '$paraglide/messages';
	import { reviewWhen } from './reviewRoles';

	interface Props {
		entries: HistoryEntry[];
		autosave: boolean;
		/** The document exists (history starts with the first save). */
		started: boolean;
		loading?: boolean;
		locale: string;
		onToggleAutosave: (on: boolean) => void;
		onCompare: (entry: HistoryEntry) => void;
		onRestore: (entry: HistoryEntry) => void;
		onSaveNow?: () => void;
	}

	let {
		entries,
		autosave,
		started,
		loading = false,
		locale,
		onToggleAutosave,
		onCompare,
		onRestore,
		onSaveNow
	}: Props = $props();

	const LANG: Record<string, string> = { ar: 'AR', en: 'EN' };
</script>

<div class="space-y-2.5 text-sm" data-testid="version-history">
	<div class="flex items-center justify-between gap-2">
		<h2 class="font-semibold text-gray-900">{m.evdVersionHistory()}</h2>
		<label class="flex items-center gap-2 text-sm text-gray-800">
			{m.evdAutosave()}
			<input
				type="checkbox"
				class="peer sr-only"
				checked={autosave}
				onchange={(e) => onToggleAutosave((e.target as HTMLInputElement).checked)}
				data-testid="autosave-toggle"
			/>
			<span
				class="relative h-6 w-11 shrink-0 rounded-full bg-gray-300 transition peer-checked:bg-[#4F3BD8] after:absolute after:start-0.5 after:top-0.5 after:h-5 after:w-5 after:rounded-full after:bg-white after:transition peer-checked:after:translate-x-5 rtl:peer-checked:after:-translate-x-5"
				aria-hidden="true"
			></span>
		</label>
	</div>

	{#if !autosave && onSaveNow}
		<button
			type="button"
			class="w-full rounded-lg border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-800 hover:bg-gray-50"
			onclick={onSaveNow}><i class="fa-solid fa-floppy-disk me-1"></i>{m.evdSaveNow()}</button
		>
	{/if}

	{#if loading && !entries.length}
		<p class="text-xs text-gray-500"><i class="fa-solid fa-spinner fa-spin"></i></p>
	{:else if !entries.length}
		<p
			class="rounded-xl border border-dashed border-gray-300 p-4 text-center text-xs text-gray-500"
		>
			{started ? m.evdNoVersionsYet() : m.evdHistoryStartsAtSave()}
		</p>
	{/if}

	{#each entries as entry (entry.id)}
		<article
			class="rounded-xl border p-3 {entry.current
				? 'border-[#C9C3F5] bg-[#F3F4FE]'
				: 'border-gray-200 bg-white'}"
			data-testid="history-entry"
		>
			<div class="flex items-start justify-between gap-2">
				<p class="min-w-0 font-medium text-gray-900">
					v{entry.version} · <span dir="auto">{entry.summary || m.evdHistEdited()}</span>
				</p>
				{#if entry.current}
					<span class="shrink-0 text-xs font-semibold text-[#3A2DB0]">{m.evdCurrent()}</span>
				{:else}
					<span class="flex shrink-0 gap-1 text-xs text-gray-600">
						<button
							type="button"
							class="hover:text-[#3A2DB0] hover:underline"
							onclick={() => onCompare(entry)}>{m.evdCompare()}</button
						>
						<span aria-hidden="true">·</span>
						<button
							type="button"
							class="hover:text-[#3A2DB0] hover:underline"
							onclick={() => onRestore(entry)}>{m.evdRestore()}</button
						>
					</span>
				{/if}
			</div>
			<p class="mt-0.5 text-xs text-gray-600">
				{reviewWhen(entry.created_at, locale)} · {entry.editor || m.evdSomeone()} · {LANG[
					entry.locale
				]}
			</p>
		</article>
	{/each}

	<p class="text-xs text-gray-600">{m.evdHistoryNote()}</p>
</div>
