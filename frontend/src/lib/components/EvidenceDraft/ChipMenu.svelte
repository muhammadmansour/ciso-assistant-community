<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		label: string;
		icon?: string;
		/** Highlighted, like the requirement chip in the design. */
		accent?: boolean;
		testid?: string;
		/** Classes for the open panel (width, padding), replacing the default. */
		panelClass?: string;
		/** Open towards the end edge, for chips near the right of the row. */
		alignEnd?: boolean;
		caret?: boolean;
		children: Snippet<[() => void]>;
	}

	let {
		label,
		icon = '',
		accent = false,
		testid,
		panelClass = 'min-w-56 p-1 text-xs',
		alignEnd = false,
		caret = true,
		children
	}: Props = $props();

	let open = $state(false);
	let root: HTMLElement | undefined = $state();

	const close = () => (open = false);

	function onWindowClick(e: MouseEvent) {
		if (open && root && !root.contains(e.target as Node)) close();
	}
</script>

<svelte:window onclick={onWindowClick} onkeydown={(e) => e.key === 'Escape' && close()} />

<div class="relative" bind:this={root}>
	<button
		type="button"
		class="inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs {accent
			? 'border-[#1D53DA]/40 bg-[#EAF1FF] font-mono font-semibold text-[#1D53DA]'
			: 'border-gray-200 bg-gray-50 text-gray-700 hover:bg-gray-100'} {open
			? 'ring-2 ring-[#4F3BD8]'
			: ''}"
		aria-expanded={open}
		data-testid={testid}
		onclick={() => (open = !open)}
	>
		{#if icon}<i class="fa-solid {icon} text-[10px]"></i>{/if}
		<span>{label}</span>
		{#if caret}<i class="fa-solid fa-caret-down text-[10px]"></i>{/if}
	</button>
	{#if open}
		<div
			class="absolute {alignEnd
				? 'end-0'
				: 'start-0'} top-full z-20 mt-2 rounded-xl border border-gray-200 bg-white shadow-lg {panelClass}"
		>
			{@render children(close)}
		</div>
	{/if}
</div>
