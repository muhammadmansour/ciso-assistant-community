<script lang="ts">
	import { m } from '$paraglide/messages';
	import { getToastStore } from '$lib/components/Toast/stores.js';

	// Review of an incident's corrective actions: the incident owner accepts
	// completed work, or returns it to the assignee with a comment.
	interface Props {
		incidentId: string;
	}
	let { incidentId }: Props = $props();

	type Action = {
		id: string;
		task_template: { id: string; name: string };
		assigned_to: { id: string; str: string }[];
		due_date: string | null;
		status: string;
		status_label: string;
		observation: string | null;
		evidences: { id: string; str: string }[];
		review_status: 'awaiting_review' | 'accepted' | 'returned' | null;
		review_comment: string | null;
		reviewed_by: string | null;
		reviewed_at: string | null;
		can_review: boolean;
	};

	const toastStore = getToastStore();
	let actions = $state<Action[]>([]);
	let loading = $state(true);
	let returningId = $state<string | null>(null);
	let comment = $state('');
	let busyId = $state<string | null>(null);

	async function load(id: string) {
		const res = await fetch(`/incidents/${id}/corrective-actions`);
		const body = await res.json().catch(() => ({}));
		actions = res.ok ? (body.results ?? []) : [];
		loading = false;
	}
	$effect(() => {
		load(incidentId);
	});

	async function review(action: Action, decision: 'accept' | 'return') {
		if (decision === 'return' && !comment.trim()) return;
		busyId = action.id;
		const res = await fetch(`/incidents/${incidentId}/corrective-actions`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				node_id: action.id,
				decision,
				comment: decision === 'return' ? comment.trim() : ''
			})
		});
		const body = await res.json().catch(() => ({}));
		busyId = null;
		if (!res.ok) {
			toastStore.trigger({
				message: body.error ?? body.comment ?? body.decision ?? m.anErrorOccurred(),
				preset: 'error'
			});
			return;
		}
		actions = actions.map((a) => (a.id === action.id ? body : a));
		returningId = null;
		comment = '';
		toastStore.trigger({
			message:
				decision === 'accept' ? m.correctiveActionAccepted() : m.correctiveActionReturned(),
			preset: 'success'
		});
	}

	const pendingCount = $derived(actions.filter((a) => a.can_review).length);

	function statusTone(status: string): string {
		switch (status) {
			case 'completed':
				return 'bg-emerald-50 text-emerald-700 ring-emerald-600/20';
			case 'in_progress':
				return 'bg-sky-50 text-sky-700 ring-sky-600/20';
			case 'cancelled':
				return 'bg-slate-100 text-slate-500 ring-slate-500/20';
			default:
				return 'bg-amber-50 text-amber-700 ring-amber-600/20';
		}
	}
	function reviewTone(status: Action['review_status']): string {
		switch (status) {
			case 'accepted':
				return 'bg-emerald-50 text-emerald-700 ring-emerald-600/20';
			case 'returned':
				return 'bg-rose-50 text-rose-700 ring-rose-600/20';
			default:
				return 'bg-[#0077CC]/10 text-[#0064B0] ring-[#0077CC]/20';
		}
	}
	function reviewLabel(status: Action['review_status']): string {
		if (status === 'accepted') return m.reviewAccepted();
		if (status === 'returned') return m.reviewReturned();
		return m.awaitingReview();
	}
	function reviewIcon(status: Action['review_status']): string {
		if (status === 'accepted') return 'fa-circle-check';
		if (status === 'returned') return 'fa-rotate-left';
		return 'fa-hourglass-half';
	}
	function formatDate(d: string | null): string {
		if (!d) return '';
		try {
			return new Date(d).toLocaleDateString(document.documentElement.lang || undefined, {
				year: 'numeric',
				month: 'short',
				day: 'numeric'
			});
		} catch {
			return d;
		}
	}
</script>

<section
	class="mb-4 rounded-xl border border-slate-200 bg-white"
	data-testid="corrective-action-reviews"
>
	<header class="flex items-center gap-2.5 border-b border-slate-100 px-4 py-3">
		<span
			class="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-[#0077CC]/10 text-[#0064B0]"
		>
			<i class="fa-solid fa-clipboard-check text-sm"></i>
		</span>
		<div class="min-w-0 flex-1">
			<h3 class="text-sm font-semibold text-[#0A1628]">{m.correctiveActionReviews()}</h3>
			<p class="text-xs text-slate-500">{m.correctiveActionReviewsHelp()}</p>
		</div>
		{#if pendingCount > 0}
			<span class="rounded-full bg-[#0A1628] px-2.5 py-0.5 text-xs font-semibold text-white">
				{m.awaitingYourReview({ count: pendingCount })}
			</span>
		{/if}
	</header>

	{#if loading}
		<div class="space-y-2 p-4">
			<div class="h-14 animate-pulse rounded-lg bg-slate-100"></div>
			<div class="h-14 animate-pulse rounded-lg bg-slate-100"></div>
		</div>
	{:else if actions.length === 0}
		<p class="px-4 py-6 text-center text-sm text-slate-500">{m.noCorrectiveActions()}</p>
	{:else}
		<ul class="divide-y divide-slate-100">
			{#each actions as action (action.id)}
				<li class="px-4 py-3.5" data-testid="corrective-action">
					<div class="flex flex-wrap items-start gap-3">
						<div class="min-w-0 flex-1">
							<a
								href="/task-templates/{action.task_template.id}"
								class="text-sm font-semibold text-[#0A1628] hover:text-[#0064B0]"
							>
								{action.task_template.name}
							</a>
							<div
								class="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500"
							>
								{#if action.assigned_to.length}
									<span
										><i class="fa-regular fa-user me-1"></i>{action.assigned_to
											.map((a) => a.str)
											.join(', ')}</span
									>
								{/if}
								{#if action.due_date}
									<span
										><i class="fa-regular fa-calendar me-1"></i>{formatDate(action.due_date)}</span
									>
								{/if}
							</div>
							{#if action.observation}
								<p class="mt-1.5 text-sm text-slate-600">{action.observation}</p>
							{/if}
							{#if action.evidences.length}
								<div class="mt-2 flex flex-wrap gap-1.5">
									{#each action.evidences as ev (ev.id)}
										<a
											href="/evidences/{ev.id}"
											class="inline-flex items-center gap-1.5 rounded-md bg-slate-50 px-2 py-1 text-xs text-slate-700 ring-1 ring-inset ring-slate-200 hover:text-[#0064B0]"
										>
											<i class="fa-solid fa-paperclip text-[10px] text-slate-400"></i>{ev.str}
										</a>
									{/each}
								</div>
							{/if}
							{#if action.review_comment}
								<p
									class="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600 ring-1 ring-inset ring-slate-200"
								>
									<i class="fa-regular fa-comment me-1 text-slate-400"></i>{action.review_comment}
									{#if action.reviewed_by}
										<span class="text-slate-400"> · {action.reviewed_by}</span>
									{/if}
								</p>
							{/if}
						</div>
						<div class="flex shrink-0 flex-wrap items-center gap-1.5">
							<span
								class="rounded-md px-2 py-1 text-xs font-medium ring-1 ring-inset {statusTone(
									action.status
								)}"
							>
								{action.status_label}
							</span>
							{#if action.review_status}
								<span
									class="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium ring-1 ring-inset {reviewTone(
										action.review_status
									)}"
								>
									<i class="fa-solid {reviewIcon(action.review_status)} text-[10px]"></i>{reviewLabel(
										action.review_status
									)}
								</span>
							{/if}
						</div>
					</div>

					{#if action.can_review}
						{#if returningId === action.id}
							<div class="mt-3 space-y-2">
								<textarea
									class="w-full rounded-lg border border-slate-200 p-2.5 text-sm focus:border-[#0077CC] focus:ring-2 focus:ring-[#0077CC]/20"
									rows="3"
									placeholder={m.returnCommentPlaceholder()}
									bind:value={comment}
									data-testid="return-comment"
								></textarea>
								<div class="flex justify-end gap-2">
									<button
										type="button"
										class="wgrc-btn wgrc-btn-secondary"
										onclick={() => {
											returningId = null;
											comment = '';
										}}>{m.cancel()}</button
									>
									<button
										type="button"
										class="wgrc-btn bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50"
										disabled={!comment.trim() || busyId === action.id}
										onclick={() => review(action, 'return')}
										data-testid="confirm-return"
									>
										<i class="fa-solid fa-rotate-left me-1.5"></i>{m.returnToAssignee()}
									</button>
								</div>
							</div>
						{:else}
							<div class="mt-3 flex justify-end gap-2">
								<button
									type="button"
									class="wgrc-btn wgrc-btn-secondary"
									disabled={busyId === action.id}
									onclick={() => {
										returningId = action.id;
										comment = '';
									}}
									data-testid="return-button"
								>
									<i class="fa-solid fa-rotate-left me-1.5"></i>{m.returnWithComment()}
								</button>
								<button
									type="button"
									class="wgrc-btn wgrc-btn-primary"
									disabled={busyId === action.id}
									onclick={() => review(action, 'accept')}
									data-testid="accept-button"
								>
									<i class="fa-solid fa-check me-1.5"></i>{m.acceptWork()}
								</button>
							</div>
						{/if}
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>
