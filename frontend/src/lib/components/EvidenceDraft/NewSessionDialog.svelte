<script lang="ts">
	import { onMount } from 'svelte';
	import { m } from '$paraglide/messages';
	import type { LibraryItem } from '$lib/utils/evidenceDraft';
	import { displayName, kindLabel } from './libraryLabels';

	interface Props {
		/** The library items a session can be scoped to. */
		items: LibraryItem[];
		/** The session being left, offered for a summary (none when it is empty). */
		currentTitle?: string;
		onStart: (choice: { title: string; scope: string[] | null; carry: boolean }) => void;
		onClose: () => void;
	}

	let { items, currentTitle = '', onStart, onClose }: Props = $props();

	let title = $state('');
	// Every item is selected to start with.
	let chosen: Set<string> = $state(new Set(items.map((i) => i.key)));
	let carry = $state(true);
	let input: HTMLInputElement | undefined = $state();

	const allChosen = $derived(items.every((i) => chosen.has(i.key)));

	function toggle(key: string) {
		const next = new Set(chosen);
		if (next.has(key)) next.delete(key);
		else next.add(key);
		chosen = next;
	}

	function start() {
		onStart({
			title: title.trim() || m.evdNewSession(),
			// The whole library stays "whole" (it follows later additions).
			scope: allChosen ? null : items.filter((i) => chosen.has(i.key)).map((i) => i.key),
			carry: !!currentTitle && carry
		});
	}

	onMount(() => input?.focus());
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div
	class="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
	onclick={(e) => e.target === e.currentTarget && onClose()}
>
	<form
		class="flex max-h-[90vh] w-full max-w-xl flex-col rounded-2xl bg-white p-6 shadow-xl"
		role="dialog"
		aria-modal="true"
		aria-labelledby="new-session-title"
		onkeydown={(e) => e.key === 'Escape' && onClose()}
		onsubmit={(e) => {
			e.preventDefault();
			start();
		}}
		data-testid="new-session-dialog"
	>
		<h2 id="new-session-title" class="text-lg font-semibold text-gray-900">{m.evdNewSession()}</h2>
		<input
			bind:this={input}
			bind:value={title}
			class="mt-3 h-11 w-full rounded-lg border border-gray-300 px-3 text-sm focus:border-[#4F3BD8] focus:ring-0"
			placeholder={m.evdSessionNamePlaceholder()}
			aria-label={m.evdSessionName()}
			maxlength="200"
			data-testid="new-session-name"
		/>

		<div class="mt-5 flex items-center justify-between gap-2">
			<p class="text-xs font-semibold tracking-wide text-gray-600 uppercase">
				{m.evdSessionCanSee()}
			</p>
			<div class="flex items-center gap-2 text-sm">
				<span class="rounded-full bg-[#E6E8FB] px-2.5 py-0.5 text-xs font-medium text-[#3A2DB0]"
					>{m.evdSelectedOf({ count: chosen.size, total: items.length })}</span
				>
				<button
					type="button"
					class="text-gray-800 hover:underline"
					onclick={() => (chosen = allChosen ? new Set() : new Set(items.map((i) => i.key)))}
					>{allChosen ? m.evdClearAll() : m.evdSelectAll()}</button
				>
			</div>
		</div>

		<ul class="mt-2 min-h-0 flex-1 overflow-y-auto rounded-xl border border-gray-200 p-1">
			{#if !items.length}
				<li class="px-3 py-3 text-sm text-gray-500">{m.evdLibraryEmptyForSession()}</li>
			{/if}
			{#each items as item (item.key)}
				<li>
					<label
						class="flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2 hover:bg-gray-50"
					>
						<input
							type="checkbox"
							class="checkbox h-4 w-4 rounded text-[#4F3BD8]"
							checked={chosen.has(item.key)}
							onchange={() => toggle(item.key)}
						/>
						<span class="min-w-0 flex-1 truncate text-sm text-gray-900">{displayName(item)}</span>
						<span class="shrink-0 text-xs text-gray-500">{kindLabel(item.kind)}</span>
					</label>
				</li>
			{/each}
		</ul>
		<p class="mt-2 text-xs text-gray-600">{m.evdSessionScopeHint()}</p>

		{#if currentTitle}
			<label class="mt-4 flex items-center justify-between gap-3 text-sm text-gray-900">
				<span>{m.evdCarrySummary({ title: currentTitle })}</span>
				<input
					type="checkbox"
					class="peer sr-only"
					bind:checked={carry}
					data-testid="new-session-carry"
				/>
				<span
					class="relative h-6 w-11 shrink-0 rounded-full bg-gray-300 transition peer-checked:bg-[#4F3BD8] after:absolute after:start-0.5 after:top-0.5 after:h-5 after:w-5 after:rounded-full after:bg-white after:transition peer-checked:after:translate-x-5 rtl:peer-checked:after:-translate-x-5"
					aria-hidden="true"
				></span>
			</label>
		{/if}
		<p class="mt-3 text-xs text-gray-600">{m.evdSessionsStay()}</p>

		<div class="mt-5 flex justify-end gap-2">
			<button
				type="button"
				class="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50"
				onclick={onClose}>{m.cancel()}</button
			>
			<button
				type="submit"
				class="rounded-lg bg-[#4F3BD8] px-4 py-2 text-sm font-semibold text-white hover:bg-[#4331C4]"
				data-testid="new-session-start">{m.evdStartSession()}</button
			>
		</div>
	</form>
</div>
