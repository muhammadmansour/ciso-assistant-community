<script lang="ts">
	import { m } from '$paraglide/messages';
	import { diffBlocks } from '$lib/components/BlockEditor/diff';

	interface Props {
		title: string;
		/** The version's text, and the current one. */
		before: string;
		after: string;
		rtl?: boolean;
		onRestore: () => void;
		onClose: () => void;
	}

	let { title, before, after, rtl = false, onRestore, onClose }: Props = $props();

	const paragraphs = (text: string) =>
		text
			.split(/\n{2,}/)
			.map((p) => p.trim())
			.filter(Boolean);

	// Paragraph by paragraph: what the version had that is gone now, and what was added since.
	const rows = $derived.by(() => {
		const a = paragraphs(before);
		const b = paragraphs(after);
		return diffBlocks(a, b).map((op) =>
			op.kind === 'same'
				? { kind: op.kind, text: b[op.b] }
				: op.kind === 'del'
					? { kind: op.kind, text: a[op.a] }
					: { kind: op.kind, text: b[op.b] }
		);
	});
	const changes = $derived(rows.filter((r) => r.kind !== 'same').length);
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div
	class="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
	onclick={(e) => e.target === e.currentTarget && onClose()}
>
	<div
		class="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-2xl bg-white p-5 shadow-xl"
		role="dialog"
		aria-modal="true"
		aria-labelledby="compare-title"
		tabindex="-1"
		onkeydown={(e) => e.key === 'Escape' && onClose()}
		data-testid="version-compare"
	>
		<div class="flex items-baseline justify-between gap-3">
			<h2 id="compare-title" class="text-lg font-semibold text-gray-900" dir="auto">{title}</h2>
			<span class="text-xs text-gray-500">{m.evdCompareChanges({ count: changes })}</span>
		</div>
		<div class="mt-2 flex gap-3 text-xs text-gray-600">
			<span
				><span class="me-1 inline-block h-2 w-2 rounded-sm bg-red-300"
				></span>{m.evdCompareOnlyThen()}</span
			>
			<span
				><span class="me-1 inline-block h-2 w-2 rounded-sm bg-green-300"
				></span>{m.evdCompareAddedSince()}</span
			>
		</div>
		<div class="mt-3 min-h-0 flex-1 space-y-2 overflow-y-auto text-sm" dir={rtl ? 'rtl' : 'ltr'}>
			{#each rows as row}
				<p
					class="whitespace-pre-wrap rounded-md px-3 py-1.5 {row.kind === 'del'
						? 'bg-red-50 text-red-900 line-through decoration-red-300'
						: row.kind === 'ins'
							? 'bg-green-50 text-green-900'
							: 'text-gray-700'}"
					data-kind={row.kind}
				>
					{row.text}
				</p>
			{/each}
		</div>
		<div class="mt-4 flex justify-end gap-2">
			<button
				type="button"
				class="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50"
				onclick={onClose}>{m.close()}</button
			>
			<button
				type="button"
				class="rounded-lg bg-[#4F3BD8] px-4 py-2 text-sm font-semibold text-white hover:bg-[#4331C4]"
				onclick={onRestore}>{m.evdRestoreThis()}</button
			>
		</div>
	</div>
</div>
