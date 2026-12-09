<script lang="ts" module>
	export type SelectionAction = 'continue' | 'rewrite' | 'ask';
	export const REWRITE_STYLES = [
		'clearer',
		'shorter',
		'longer',
		'formal',
		'plain',
		'grammar'
	] as const;
	export type RewriteStyle = (typeof REWRITE_STYLES)[number];
</script>

<script lang="ts">
	import { m } from '$paraglide/messages';
	import type { LibraryItem } from '$lib/utils/evidenceDraft';
	import { displayName, kindLabel } from './libraryLabels';

	interface Props {
		words: number;
		/** The document's library: the only context the AI gets. */
		library: LibraryItem[];
		/** Keys of the library items passed with this request. */
		chosen: string[];
		/** Items added to the library from this toolbar, marked "just added". */
		justAdded?: string[];
		busy?: boolean;
		error?: string;
		onChoose: (keys: string[]) => void;
		/** Pull something new from Muhkam: it joins the library first. */
		onAddFromMuhkam: () => void;
		onRun: (
			action: SelectionAction,
			options: { style?: RewriteStyle; instruction?: string }
		) => void;
		onComment: (text: string) => void;
	}

	let {
		words,
		library,
		chosen,
		justAdded = [],
		busy = false,
		error = '',
		onChoose,
		onAddFromMuhkam,
		onRun,
		onComment
	}: Props = $props();

	let instruction = $state('');
	let commenting = $state(false);
	let rewriteOpen = $state(false);
	let libraryOpen = $state(false);

	const STYLE_LABELS: Record<RewriteStyle, () => string> = {
		clearer: m.evdRewriteClearer,
		shorter: m.evdRewriteShorter,
		longer: m.evdRewriteLonger,
		formal: m.evdRewriteFormal,
		plain: m.evdRewritePlain,
		grammar: m.evdRewriteGrammar
	};

	const usable = $derived(library.filter((i) => i.status !== 'failed'));
	const chosenItems = $derived(usable.filter((i) => chosen.includes(i.key)));

	function submit() {
		const text = instruction.trim();
		if (!text || busy) return;
		if (commenting) {
			onComment(text);
			instruction = '';
			commenting = false;
		} else onRun('ask', { instruction: text });
	}

	function onInput(e: Event) {
		// "@" pulls from Muhkam: the item joins the library, then this request.
		const value = (e.target as HTMLInputElement).value;
		if (!commenting && value.endsWith('@')) {
			instruction = value.slice(0, -1);
			onAddFromMuhkam();
		}
	}

	const chip =
		'inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-2.5 py-1 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50';
</script>

<div
	class="rounded-xl border border-[#C9C3F5] bg-white p-3 text-sm shadow-[0_0_0_4px_#EEF0FD,0_12px_30px_rgba(15,23,42,0.16)]"
	dir="ltr"
	data-testid="selection-ask"
>
	<div class="flex items-center gap-2">
		<span class="text-xs font-semibold uppercase tracking-wide text-gray-500"
			>{m.evdAskAiAbout()}</span
		>
		<span class="rounded-full bg-[#EEF0FD] px-2 py-0.5 text-xs font-semibold text-[#3A2DB0]"
			>{m.evdSelectionWords({ count: words })}</span
		>
		{#if busy}<i class="fa-solid fa-spinner fa-spin ms-auto text-[#4F3BD8]"></i>{/if}
	</div>

	<div class="mt-2 flex flex-wrap items-center gap-1.5">
		<button type="button" class={chip} disabled={busy} onclick={() => onRun('continue', {})}>
			<i class="fa-solid fa-arrow-right text-xs"></i>{m.evdContinue()}
		</button>
		<span class="relative">
			<button
				type="button"
				class={chip}
				disabled={busy}
				aria-expanded={rewriteOpen}
				onclick={() => {
					rewriteOpen = !rewriteOpen;
					libraryOpen = false;
				}}
			>
				<i class="fa-solid fa-rotate text-xs"></i>{m.evdRewrite()}<i
					class="fa-solid fa-caret-down text-xs"
				></i>
			</button>
			{#if rewriteOpen}
				<div
					class="absolute start-0 top-full z-10 mt-1 w-52 rounded-lg border border-gray-200 bg-white p-1 shadow-lg"
				>
					{#each REWRITE_STYLES as style}
						<button
							type="button"
							class="block w-full rounded-md px-2.5 py-1.5 text-start hover:bg-[#EEF0FD]"
							onclick={() => {
								rewriteOpen = false;
								onRun('rewrite', { style });
							}}>{STYLE_LABELS[style]()}</button
						>
					{/each}
				</div>
			{/if}
		</span>
		<button
			type="button"
			class="{chip} {commenting ? 'border-[#4F3BD8] text-[#3A2DB0]' : ''}"
			disabled={busy}
			aria-pressed={commenting}
			onclick={() => (commenting = !commenting)}
		>
			<i class="fa-regular fa-comment text-xs"></i>{m.evdComment()}
		</button>
	</div>

	<form
		class="mt-2.5 flex items-center gap-2"
		onsubmit={(e) => {
			e.preventDefault();
			submit();
		}}
	>
		<input
			class="min-w-0 flex-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm focus:border-[#4F3BD8] focus:ring-0"
			dir="auto"
			placeholder={commenting ? m.evdCommentPlaceholder() : m.evdAskPlaceholder()}
			bind:value={instruction}
			oninput={onInput}
			disabled={busy}
			data-testid="selection-instruction"
		/>
		<button
			type="submit"
			class="rounded-lg bg-[#4F3BD8] px-3.5 py-1.5 text-sm font-semibold text-white hover:bg-[#4331C4] disabled:opacity-50"
			disabled={busy || !instruction.trim()}>{commenting ? m.evdComment() : m.evdAsk()}</button
		>
	</form>

	{#if error}<p class="mt-2 text-xs text-red-600">{error}</p>{/if}

	{#if !commenting}
		<div class="mt-2.5 flex flex-wrap items-center gap-1.5 text-xs">
			<span class="text-gray-600">{m.evdFromTheLibrary()}</span>
			{#each chosenItems as item (item.key)}
				<span
					class="inline-flex items-center gap-1 rounded-md bg-[#EEF0FD] px-2 py-1 font-medium text-[#3A2DB0]"
				>
					<i class="fa-regular fa-file-lines"></i>{displayName(
						item
					)}{#if justAdded.includes(item.key)}<span class="font-normal">· {m.evdJustAdded()}</span
						>{/if}
					<button
						type="button"
						class="ms-0.5 text-[#3A2DB0]/70 hover:text-[#3A2DB0]"
						aria-label={m.remove()}
						onclick={() => onChoose(chosen.filter((k) => k !== item.key))}>×</button
					>
				</span>
			{/each}
		</div>
		<div class="relative mt-2">
			<button
				type="button"
				class="inline-flex items-center gap-1.5 rounded-md px-1.5 py-1 text-xs font-medium text-gray-800 hover:bg-gray-50"
				aria-expanded={libraryOpen}
				onclick={() => {
					libraryOpen = !libraryOpen;
					rewriteOpen = false;
				}}
			>
				<i class="fa-solid fa-book"></i>{m.evdFromLibrary()}
			</button>
			{#if libraryOpen}
				<div
					class="absolute start-0 top-full z-10 mt-1 max-h-60 w-80 overflow-y-auto rounded-lg border border-gray-200 bg-white p-1 shadow-lg"
				>
					{#each usable as item (item.key)}
						{@const on = chosen.includes(item.key)}
						<button
							type="button"
							class="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-start text-xs hover:bg-[#EEF0FD]"
							onclick={() =>
								onChoose(on ? chosen.filter((k) => k !== item.key) : [...chosen, item.key])}
						>
							<i class="fa-solid fa-check w-3 text-[#4F3BD8] {on ? '' : 'invisible'}"></i>
							<span class="min-w-0 flex-1 truncate">{displayName(item)}</span>
							<span class="shrink-0 text-gray-500">{kindLabel(item.kind)}</span>
						</button>
					{:else}
						<p class="px-2.5 py-1.5 text-xs text-gray-500">{m.evdNoLibraryItems()}</p>
					{/each}
					<button
						type="button"
						class="mt-1 flex w-full items-center gap-2 border-t border-gray-100 px-2.5 pb-1 pt-2 text-start text-xs font-medium text-[#3A2DB0] hover:underline"
						onclick={() => {
							libraryOpen = false;
							onAddFromMuhkam();
						}}><i class="fa-solid fa-plus w-3"></i>{m.evdAddFromMuhkamToLibrary()}</button
					>
				</div>
			{/if}
		</div>
	{/if}
</div>
