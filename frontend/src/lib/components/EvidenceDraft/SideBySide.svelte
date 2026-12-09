<script lang="ts">
	import { m } from '$paraglide/messages';
	import MarkdownRenderer from '$lib/components/MarkdownRenderer.svelte';
	import { splitBlocks } from '$lib/utils/languageVersions';

	type Locale = 'ar' | 'en';

	interface Props {
		drafts: Record<Locale, string>;
		labels: Record<Locale, string>;
		/** The version made by translation, whose blocks can be behind. */
		behindSide?: Locale | null;
		/** For each block of the other version: changed since it was translated. */
		behind?: boolean[];
		translating?: boolean;
		/** Block index being translated on its own. */
		translatingBlock?: number | null;
		onTranslate: () => void;
		/** e.g. "Translate to Arabic". */
		translateLabel?: string;
		onTranslateBlock: (index: number) => void;
	}

	let {
		drafts,
		labels,
		behindSide = null,
		behind = [],
		translating = false,
		translatingBlock = null,
		onTranslate,
		onTranslateBlock,
		translateLabel = ''
	}: Props = $props();

	const ORDER: Locale[] = ['ar', 'en'];
	const blocks = $derived({ ar: splitBlocks(drafts.ar), en: splitBlocks(drafts.en) });
	const rows = $derived(Math.max(blocks.ar.length, blocks.en.length));
	const sourceSide = $derived(behindSide === 'ar' ? 'en' : behindSide === 'en' ? 'ar' : null);
</script>

<div class="space-y-4" data-testid="side-by-side">
	<div
		class="flex items-center justify-between gap-3 rounded-xl border border-[#D9DCF7] bg-[#F3F4FE] px-4 py-3 text-sm"
	>
		<p class="text-gray-800">
			<span class="font-semibold">{m.evdSideBySide()}.</span>
			{m.evdSideBySideHint()}
		</p>
		<button
			type="button"
			class="shrink-0 rounded-lg bg-[#4F3BD8] px-3 py-1.5 text-sm font-semibold text-white hover:bg-[#4331C4] disabled:opacity-60"
			disabled={translating}
			onclick={onTranslate}
		>
			{#if translating}<i class="fa-solid fa-spinner fa-spin me-1"></i>{/if}{translateLabel ||
				m.evdTranslate()}
		</button>
	</div>

	<div class="grid grid-cols-2 gap-x-6 gap-y-3">
		{#each ORDER as locale}
			<p class="text-xs font-semibold tracking-wide text-gray-500 uppercase">{labels[locale]}</p>
		{/each}
		{#each { length: rows } as _, i}
			{#each ORDER as locale}
				{@const block = blocks[locale][i] ?? ''}
				{@const isBehind =
					locale === behindSide && !!behind[i] && !!blocks[sourceSide ?? locale][i]}
				<div dir={locale === 'ar' ? 'rtl' : 'ltr'} class="min-w-0" data-testid="sbs-{locale}-{i}">
					{#if block}
						<div class="prose prose-sm max-w-none"><MarkdownRenderer content={block} /></div>
					{:else if !isBehind}
						<p class="text-xs text-gray-400 italic">{m.evdNoMatchingBlock()}</p>
					{/if}
					{#if isBehind && sourceSide}
						<div
							class="mt-2 flex items-center justify-between gap-3 rounded-lg border border-dashed border-amber-400 bg-amber-50 px-3 py-2 text-sm text-gray-800"
							data-testid="sbs-behind"
						>
							<span>{m.evdBehindBlock({ language: labels[sourceSide] })}</span>
							<button
								type="button"
								class="shrink-0 rounded-md border border-gray-300 bg-white px-2.5 py-1 text-xs font-medium hover:bg-gray-50 disabled:opacity-60"
								disabled={translating || translatingBlock !== null}
								onclick={() => onTranslateBlock(i)}
							>
								{#if translatingBlock === i}<i class="fa-solid fa-spinner fa-spin me-1"
									></i>{/if}{m.evdTranslateBlock()}
							</button>
						</div>
					{/if}
				</div>
			{/each}
		{/each}
	</div>
</div>
