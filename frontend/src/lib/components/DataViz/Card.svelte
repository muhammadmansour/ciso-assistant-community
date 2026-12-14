<script lang="ts">
	import Anchor from '$lib/components/Anchor/Anchor.svelte';

	interface Props {
		count?: string;
		label: string;
		href?: string;
		// export let help: string;
		icon?: string;
		section?: string;
		emphasis?: boolean;
		customClass?: string;
	}

	let {
		count = '0',
		label,
		href = '#',
		icon = '',
		section = '',
		emphasis = false,
		customClass = ''
	}: Props = $props();

	// v2 KPI tile: flat, border-only, label then figure. `emphasis` is kept for
	// callers but no longer draws a side border (v2 has no left-border cards).
</script>

{#snippet tile()}
	<span class="wgrc-stat-label flex items-center gap-2">
		{#if icon}
			<i class="{icon} text-[13px]" aria-hidden="true"></i>
		{/if}
		{section || label}
	</span>
	<span class="wgrc-stat-number" data-testid="card-{section}-{label}">{count}</span>
	{#if section}
		<span class="wgrc-stat-context">{label}</span>
	{/if}
{/snippet}

{#if href && href !== '#'}
	<Anchor
		{href}
		{label}
		class="wgrc-stat-card hover:border-[#cdd4de] transition-colors {customClass}"
	>
		{@render tile()}
	</Anchor>
{:else}
	<div class="wgrc-stat-card {customClass}">
		{@render tile()}
	</div>
{/if}

<style>
	@import url('https://fonts.googleapis.com/css2?family=Inter:ital,opsz,wght@0,14..32,100..900;1,14..32,100..900&display=swap');

	.custom-font {
		font-family: 'Inter', sans-serif;
		font-optical-sizing: auto;
		font-style: normal;
	}
</style>
