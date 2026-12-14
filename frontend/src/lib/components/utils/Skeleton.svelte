<script lang="ts">
	/**
	 * Skeleton placeholder shown while content loads (v2: quiet shimmer on
	 * border-subtle, no spinners). The shape hints at what is coming.
	 *
	 * - `lines`: a block of text lines
	 * - `chart`: a card with a title and a chart area
	 * - `table`: a header row and `rows` rows
	 * - `stats`: a row of `count` KPI tiles
	 * - `block`: one filled area (give it a height with `class`)
	 */
	import { m } from '$paraglide/messages';

	interface Props {
		variant?: 'lines' | 'chart' | 'table' | 'stats' | 'block';
		rows?: number;
		count?: number;
		columns?: number;
		label?: string;
		class?: string;
	}

	let {
		variant = 'lines',
		rows = 6,
		count = 4,
		columns = 4,
		label = m.loading(),
		class: classes = ''
	}: Props = $props();

	// Varying widths read as real text rather than a stack of bars.
	const widths = ['92%', '78%', '85%', '64%', '88%', '72%', '80%', '56%'];
</script>

<div
	class="wgrc-skeleton-group {classes}"
	role="status"
	aria-live="polite"
	aria-busy="true"
	aria-label={label}
	data-testid="skeleton"
>
	<span class="sr-only">{label}</span>
	{#if variant === 'lines'}
		<div class="flex flex-col gap-3">
			{#each Array(rows) as _, i}
				<div class="wgrc-skeleton h-3" style:width={widths[i % widths.length]}></div>
			{/each}
		</div>
	{:else if variant === 'chart'}
		<div class="flex flex-col gap-4 h-full min-h-48">
			<div class="wgrc-skeleton h-4 w-2/5"></div>
			<div class="wgrc-skeleton flex-1 min-h-36 rounded-[10px]"></div>
			<div class="flex gap-3">
				<div class="wgrc-skeleton h-3 w-16"></div>
				<div class="wgrc-skeleton h-3 w-20"></div>
				<div class="wgrc-skeleton h-3 w-14"></div>
			</div>
		</div>
	{:else if variant === 'table'}
		<div class="flex flex-col">
			<div class="flex gap-4 px-4 py-3 bg-[var(--surface-sunken)] border-b border-[var(--border-default)]">
				{#each Array(columns) as _}
					<div class="wgrc-skeleton h-3 flex-1 max-w-32"></div>
				{/each}
			</div>
			{#each Array(rows) as _, r}
				<div class="flex gap-4 px-4 py-4 border-b border-[var(--border-subtle)] last:border-b-0">
					{#each Array(columns) as _, c}
						<div
							class="wgrc-skeleton h-3 flex-1"
							style:max-width={c === 0 ? '14rem' : widths[(r + c) % widths.length]}
						></div>
					{/each}
				</div>
			{/each}
		</div>
	{:else if variant === 'stats'}
		<div class="grid gap-4" style:grid-template-columns="repeat({count}, minmax(0, 1fr))">
			{#each Array(count) as _}
				<div class="wgrc-stat-card">
					<div class="wgrc-skeleton h-3 w-1/2"></div>
					<div class="wgrc-skeleton h-8 w-1/3 mt-1"></div>
					<div class="wgrc-skeleton h-3 w-2/3"></div>
				</div>
			{/each}
		</div>
	{:else}
		<div class="wgrc-skeleton w-full h-full min-h-24 rounded-[10px]"></div>
	{/if}
</div>
