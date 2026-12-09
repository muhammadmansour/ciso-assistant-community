<script lang="ts">
	import { m } from '$paraglide/messages';
	import {
		roleLabel,
		reviewWhen,
		type Review,
		type ReviewComment,
		type ReviewerDecision
	} from './reviewRoles';

	interface Props {
		/** AI readers' reviews ("Review as"). */
		reviews: Review[];
		/** Reviewers' decisions on the submitted drafts (Approve / Request changes). */
		decisions?: ReviewerDecision[];
		locale: string;
		/** Show this review first, its closed comments too (from "Earlier reviews"). */
		focusReview?: string | null;
		/** The reader whose review is running. */
		running?: string | null;
		onToggle: (review: Review, comment: ReviewComment) => void;
		/** Find the quoted words in the document. */
		onShow?: (quote: string) => void;
		/** Reopen the draft with a requested change loaded for the assistant. */
		onAddress?: (decision: ReviewerDecision) => void;
	}

	let {
		reviews,
		decisions = [],
		locale,
		focusReview = null,
		running = null,
		onToggle,
		onShow,
		onAddress
	}: Props = $props();

	let showResolved = $state(false);

	type Card = { review: Review; comment: ReviewComment };
	const cards: Card[] = $derived(
		[...reviews]
			.sort((a, b) => Number(b.id === focusReview) - Number(a.id === focusReview))
			.flatMap((review) => review.comments.map((comment) => ({ review, comment })))
	);
	const resolvedCount = $derived(cards.filter((c) => c.comment.status === 'closed').length);
	const shown = $derived(
		cards.filter((c) => showResolved || c.comment.status === 'open' || c.review.id === focusReview)
	);
	const openCount = $derived(
		cards.filter((c) => c.comment.status === 'open').length +
			decisions.filter((d) => d.status === 'change_requested' && !d.addressed).length
	);
	const SEVERITY: Record<ReviewComment['severity'], () => string> = {
		high: m.evdSeverityHigh,
		medium: m.evdSeverityMedium,
		low: m.evdSeverityLow
	};
</script>

<div class="space-y-2.5 text-sm" data-testid="comments-panel">
	<div class="flex items-center justify-between gap-2">
		<h2 class="font-semibold text-gray-900">{m.evdComments()}</h2>
		<span
			class="rounded-full bg-[#E6E8FB] px-2.5 py-0.5 text-xs font-medium text-[#3A2DB0]"
			data-testid="comments-open">{m.evdOpenCount({ count: openCount })}</span
		>
	</div>

	{#each decisions as decision (decision.id)}
		{@const open = decision.status === 'change_requested' && !decision.addressed}
		<article
			class="rounded-xl border p-3 {open
				? 'border-[#C9C3F5] bg-[#F3F4FE]'
				: 'border-gray-200 bg-white'}"
			data-testid="reviewer-decision"
		>
			<p class="flex items-center gap-2 font-semibold text-gray-900">
				<i class="fa-regular fa-file-lines text-gray-700"></i>{decision.reviewer || m.evdReviewer()}
			</p>
			<p class="mt-0.5 text-xs text-gray-600">
				{decision.status === 'change_requested' ? m.evdRequestedChanges() : m.evdApproved()} ·
				{reviewWhen(decision.when, locale)}{#if decision.locales.length < 2}
					· {decision.locales[0]?.toUpperCase()}{/if}
			</p>
			{#if decision.comments}
				<p class="mt-1.5 text-gray-900" dir="auto">{decision.comments}</p>
			{/if}
			{#if open && onAddress}
				<button
					type="button"
					class="mt-2 rounded-lg bg-[#4F3BD8] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#4331C4]"
					onclick={() => onAddress(decision)}
					data-testid="address-decision">{m.evdReopenAndAddress()}</button
				>
			{/if}
		</article>
	{/each}

	{#if running}
		<div class="rounded-xl border border-gray-200 p-3 text-xs text-gray-600">
			<i class="fa-solid fa-spinner fa-spin me-1"></i>{m.evdReviewRunning({
				role: roleLabel(running)
			})}
		</div>
	{/if}

	{#each shown as { review, comment } (`${review.id}:${comment.id}`)}
		{@const open = comment.status === 'open'}
		<article
			class="rounded-xl border p-3 {open
				? 'border-[#C9C3F5] bg-[#F3F4FE]'
				: 'border-gray-200 bg-white text-gray-600'}"
			data-testid="review-comment"
		>
			<p class="flex items-center gap-2 font-semibold text-gray-900">
				<i class="fa-regular fa-file-lines text-gray-700"></i>{roleLabel(review.role)}
			</p>
			<p class="mt-0.5 text-xs text-gray-600" dir="auto">
				{open ? SEVERITY[comment.severity]() : m.evdResolved()} · {comment.section ||
					m.evdWholeDocument()} ·
				{reviewWhen(review.created_at, locale)}
			</p>
			{#if comment.quote}
				<button
					type="button"
					class="mt-1.5 block w-full border-s-2 border-[#C9C3F5] ps-2 text-start text-xs text-gray-600 hover:text-[#3A2DB0]"
					dir="auto"
					title={m.evdShowInDocument()}
					onclick={() => onShow?.(comment.quote)}>“{comment.quote}”</button
				>
			{/if}
			<p class="mt-1.5 text-gray-900" dir="auto">{comment.text}</p>
			<button
				type="button"
				class="mt-2 rounded-lg px-3 py-1.5 text-xs font-semibold {open
					? 'bg-[#4F3BD8] text-white hover:bg-[#4331C4]'
					: 'border border-gray-300 text-gray-800 hover:bg-gray-50'}"
				onclick={() => onToggle(review, comment)}>{open ? m.evdResolve() : m.evdReopen()}</button
			>
		</article>
	{/each}

	{#if !decisions.length && !shown.length && !running}
		<p
			class="rounded-xl border border-dashed border-gray-300 p-4 text-center text-xs text-gray-500"
		>
			{cards.length ? m.evdNoOpenComments() : m.evdNoComments()}
		</p>
	{/if}

	{#if resolvedCount}
		<button
			type="button"
			class="text-xs text-[#3A2DB0] hover:underline"
			onclick={() => (showResolved = !showResolved)}
			>{showResolved ? m.evdHideResolved() : m.evdShowResolved({ count: resolvedCount })}</button
		>
	{/if}

	<p class="text-xs text-gray-600">{m.evdCommentsNote()}</p>
</div>
