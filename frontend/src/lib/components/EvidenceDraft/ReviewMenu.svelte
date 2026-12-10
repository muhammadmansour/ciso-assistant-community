<script lang="ts">
	import { m } from '$paraglide/messages';
	import { REVIEW_ROLES, roleLabel, reviewWhen, type Review } from './reviewRoles';

	interface Props {
		reviews: Review[];
		locale: string;
		/** The reader whose review is running. */
		running?: string | null;
		onAsk: (role: string) => void;
		onOpenReview: (id: string) => void;
	}

	let { reviews, locale, running = null, onAsk, onOpenReview }: Props = $props();

	let selected = $state(REVIEW_ROLES[0].key);
	let showMore = $state(false);
	const visible = $derived(REVIEW_ROLES.filter((r) => !r.more || showMore || r.key === selected));
</script>

<div class="w-[26rem] max-w-[90vw] p-3 text-sm" data-testid="review-menu">
	<p class="px-1 pb-2 text-xs font-semibold tracking-wide text-gray-500 uppercase">
		{m.evdWhoShouldRead()}
	</p>
	<div class="space-y-0.5" role="radiogroup">
		{#each visible as role (role.key)}
			<button
				type="button"
				role="radio"
				aria-checked={selected === role.key}
				class="block w-full rounded-lg px-3 py-2 text-start {selected === role.key
					? 'bg-[#EEF0FD]'
					: 'hover:bg-gray-50'}"
				onclick={() => (selected = role.key)}
			>
				<span class="block font-medium {selected === role.key ? 'text-[#3A2DB0]' : 'text-gray-900'}"
					>{role.label()}</span
				>
				<span class="block text-xs text-gray-600">{role.question()}</span>
			</button>
		{/each}
		{#if REVIEW_ROLES.some((r) => r.more)}
			<button
				type="button"
				class="flex w-full items-center justify-between rounded-lg px-3 py-2 text-start text-gray-800 hover:bg-gray-50"
				aria-expanded={showMore}
				onclick={() => (showMore = !showMore)}
			>
				{showMore ? m.evdFewerReaders() : m.evdMoreReaders()}
				<i
					class="fa-solid {showMore
						? 'fa-chevron-up'
						: 'fa-chevron-right rtl:rotate-180'} text-[10px] text-gray-500"
				></i>
			</button>
		{/if}
	</div>

	{#if reviews.length}
		<div class="mt-2 border-t border-gray-200 pt-2">
			<p class="px-1 pb-1 text-xs font-semibold tracking-wide text-gray-500 uppercase">
				{m.evdEarlierReviews()}
			</p>
			<ul class="max-h-40 overflow-y-auto">
				{#each reviews as review (review.id)}
					<li>
						<button
							type="button"
							class="flex w-full items-center justify-between gap-2 rounded-lg px-3 py-1.5 text-start hover:bg-gray-50"
							onclick={() => onOpenReview(review.id)}
						>
							<span class="truncate text-gray-900"
								>{roleLabel(review.role)} · {reviewWhen(review.created_at, locale)}</span
							>
							<span class="shrink-0 text-xs text-gray-500">
								{m.evdReviewComments({ count: review.comments.length })} ·
								{review.open ? m.evdReviewOpen({ count: review.open }) : m.evdReviewAllClosed()}
							</span>
						</button>
					</li>
				{/each}
			</ul>
		</div>
	{/if}

	<div class="mt-3 flex justify-end">
		<button
			type="button"
			class="rounded-lg bg-[#4F3BD8] px-4 py-2 text-sm font-semibold text-white hover:bg-[#4331C4] disabled:opacity-60"
			disabled={!!running}
			onclick={() => onAsk(selected)}
			data-testid="review-ask"
		>
			{#if running}<i class="fa-solid fa-spinner fa-spin me-1"></i>{/if}
			{m.evdAskReader({ role: roleLabel(selected) })}
		</button>
	</div>
</div>
