<script lang="ts">
	import type { Snippet } from 'svelte';
	import { m } from '$paraglide/messages';

	interface Props {
		/** Named reviewers; empty: anyone allowed to review in the domain. null while loading. */
		reviewers: string[] | null;
		/** e.g. "Arabic v4 · English v4". */
		versions: string;
		/** false when one language version is behind the other. */
		inSync: boolean;
		requirementRefs: string[];
		controls: string[];
		sources: number;
		checklist: { covered: number; total: number };
		written: { assistant: number; author: number };
		busy?: boolean;
		/** The "Review as" menu, run before people see the document. */
		reviewAs?: Snippet;
		onCancel: () => void;
		onSubmit: () => void;
	}

	let {
		reviewers,
		versions,
		inSync,
		requirementRefs,
		controls,
		sources,
		checklist,
		written,
		busy = false,
		reviewAs,
		onCancel,
		onSubmit
	}: Props = $props();
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4"
	onkeydown={(e) => e.key === 'Escape' && onCancel()}
	data-testid="submit-review-dialog"
>
	<div
		class="flex w-[35rem] max-w-full flex-col gap-3 rounded-2xl bg-white p-6 text-sm shadow-xl"
		role="dialog"
		aria-modal="true"
		aria-labelledby="submit-review-title"
	>
		<h2 id="submit-review-title" class="text-lg font-bold text-gray-900">{m.submitForReview()}</h2>
		<dl class="grid grid-cols-[10.5rem_1fr] gap-x-4 gap-y-2">
			<dt class="text-gray-600">{m.evdSubmitReviewers()}</dt>
			<dd>
				{#if reviewers === null}<i class="fa-solid fa-spinner fa-spin text-gray-400"></i>
				{:else if reviewers.length}{reviewers.join(' · ')}
				{:else}<span class="text-gray-600">{m.evdSubmitAnyReviewer()}</span>{/if}
			</dd>
			<dt class="text-gray-600">{m.evdSubmitVersions()}</dt>
			<dd>
				{versions}{#if versions},
				{/if}<span class={inSync ? '' : 'text-amber-700'}
					>{inSync ? m.evdInSync() : m.evdOutOfSync()}</span
				>
			</dd>
			<dt class="text-gray-600">{m.evdSubmitEvidenceFor()}</dt>
			<dd>
				{#if requirementRefs.length || controls.length}
					{#each requirementRefs as ref, i}<span class="font-mono text-xs" dir="ltr">{ref}</span
						>{#if i < requirementRefs.length - 1 || controls.length}
							·
						{/if}{/each}{#each controls as control, i}{m.evdSubmitControl({
							name: control
						})}{#if i < controls.length - 1}
							·
						{/if}{/each}
				{:else}<span class="text-gray-600">{m.evdSubmitNoEvidence()}</span>{/if}
			</dd>
			<dt class="text-gray-600">{m.evdSubmitSources()}</dt>
			<dd>{m.evdSubmitSourcesCount({ count: sources })}</dd>
			{#if checklist.total}
				<dt class="text-gray-600">{m.evdSubmitChecklist()}</dt>
				<dd>{m.evdSubmitChecklistCount(checklist)}</dd>
			{/if}
			<dt class="text-gray-600">{m.evdSubmitHowWritten()}</dt>
			<dd>{m.evdSubmitWritten(written)}</dd>
		</dl>
		{#if reviewAs}
			<div
				class="flex flex-wrap items-center gap-3 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2"
			>
				<span class="min-w-0 flex-1"><b>{m.evdOptional()}</b> {m.evdSubmitReviewAsFirst()}</span>
				{@render reviewAs()}
			</div>
		{/if}
		<p class="text-xs text-gray-600">{m.evdSubmitExistingStep()}</p>
		<div class="flex justify-end gap-2">
			<button
				type="button"
				class="rounded-lg border border-gray-300 bg-white px-3.5 py-1.5 font-semibold hover:bg-gray-50"
				onclick={onCancel}>{m.cancel()}</button
			>
			<button
				type="button"
				class="rounded-lg bg-amber-400 px-3.5 py-1.5 font-semibold text-amber-950 hover:bg-amber-500 disabled:opacity-50"
				disabled={busy}
				onclick={onSubmit}
				data-testid="submit-review-confirm"
				>{#if busy}<i class="fa-solid fa-spinner fa-spin me-1"
					></i>{/if}{m.submitForReview()}</button
			>
		</div>
	</div>
</div>
