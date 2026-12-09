<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { m } from '$paraglide/messages';

	interface Props {
		label: string;
		/** Requirement assessments the document supports. */
		requirementAssessments?: string[];
		/** Applied controls the document is linked to, read when the button is clicked. */
		appliedControls?: string[];
		/** The object whose page holds the button: scopes "existing evidence" and "last cycle". */
		from?: { kind: 'applied_control' | 'requirement_assessment'; id: string };
	}

	let { label, requirementAssessments = [], appliedControls = [], from }: Props = $props();

	const visible = $derived(
		(page.data?.featureflags?.document_management ?? true) &&
			Object.hasOwn(page.data?.user?.permissions ?? {}, 'add_documentcontainer')
	);

	let open = $state(false);
	let root: HTMLDivElement | undefined = $state();
	let latest: { id: string; name: string } | null = $state(null);
	let latestState: 'idle' | 'loading' | 'done' = $state('idle');

	const here = () => page.url.pathname + page.url.search;

	function draftParams() {
		const params = new URLSearchParams();
		for (const id of requirementAssessments) params.append('requirement_assessment', id);
		for (const id of appliedControls) params.append('applied_control', id);
		params.set('next', here());
		return params;
	}

	function newDocument() {
		open = false;
		goto(`/documents/new-evidence?${draftParams()}`);
	}

	function fromExisting() {
		if (!latest) return;
		open = false;
		const params = draftParams();
		params.set('start_from', latest.id);
		goto(`/documents/new-evidence?${params}`);
	}

	function fromLastCycle() {
		if (!from) return;
		open = false;
		const params = new URLSearchParams({ [from.kind]: from.id, next: here() });
		goto(`/documents/new-from-last-cycle?${params}`);
	}

	/** The most recently updated evidence of this control or requirement. */
	async function loadLatest() {
		if (latestState !== 'idle' || !from) return;
		latestState = 'loading';
		const filter = from.kind === 'applied_control' ? 'applied_controls' : 'requirement_assessments';
		try {
			const res = await fetch(
				`/evidences?${filter}=${encodeURIComponent(from.id)}&ordering=-updated_at&limit=1`
			);
			if (!res.ok) return;
			const body = await res.json();
			const first = (body.results ?? body ?? [])[0];
			if (first) latest = { id: first.id, name: first.name ?? first.str ?? '' };
		} catch {
			latest = null;
		} finally {
			latestState = 'done';
		}
	}

	function toggle() {
		open = !open;
		if (open) loadLatest();
	}

	function onWindowClick(e: MouseEvent) {
		if (open && root && !root.contains(e.target as Node)) open = false;
	}
</script>

<svelte:window onclick={onWindowClick} onkeydown={(e) => e.key === 'Escape' && (open = false)} />

{#if visible}
	<div class="relative self-end my-auto" bind:this={root}>
		<button
			type="button"
			class="btn border border-[#1D53DA]/30 bg-[#1D53DA] text-white shadow-sm hover:bg-[#1846B8]"
			aria-haspopup="menu"
			aria-expanded={open}
			data-testid="draft-evidence-button"
			onclick={toggle}
		>
			<i class="fa-solid fa-wand-magic-sparkles me-2"></i>{label}
			<i class="fa-solid fa-caret-down ms-2 text-xs"></i>
		</button>

		{#if open}
			<div
				role="menu"
				class="absolute end-0 z-50 mt-2 w-72 rounded-xl border border-gray-200 bg-white p-1.5 shadow-lg"
				data-testid="draft-evidence-menu"
			>
				<button
					type="button"
					role="menuitem"
					class="block w-full rounded-lg bg-[#EEF4FF] px-3 py-2 text-start hover:bg-[#E2ECFF]"
					onclick={newDocument}
					data-testid="draft-evidence-new"
				>
					<span class="block text-sm font-semibold text-[#1D53DA]">{m.evdMenuNew()}</span>
					<span class="block text-xs text-gray-600">
						{from?.kind === 'requirement_assessment'
							? m.evdMenuNewHintRequirement()
							: m.evdMenuNewHint()}
					</span>
				</button>
				{#if from}
					<button
						type="button"
						role="menuitem"
						class="mt-1 block w-full rounded-lg px-3 py-2 text-start hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:bg-transparent"
						disabled={!latest}
						onclick={fromExisting}
						data-testid="draft-evidence-existing"
					>
						<span class="block text-sm text-gray-900">{m.evdMenuExisting()}</span>
						<span class="block truncate text-xs text-gray-500">
							{#if latestState !== 'done'}
								…
							{:else if latest}
								{latest.name}
							{:else}
								{m.evdMenuNoEvidence()}
							{/if}
						</span>
					</button>
					<button
						type="button"
						role="menuitem"
						class="mt-1 block w-full cursor-not-allowed rounded-lg px-3 py-2 text-start opacity-50"
						disabled
						aria-disabled="true"
						title={m.evdComingSoon()}
						onclick={fromLastCycle}
						data-testid="draft-evidence-last-cycle"
					>
						<span class="block text-sm text-gray-900">{m.evdMenuLastCycle()}</span>
						<span class="block text-xs text-gray-500">
							{from.kind === 'applied_control'
								? m.evdMenuLastCycleHint()
								: m.evdMenuLastCycleHintRequirement()}
						</span>
					</button>
				{/if}
			</div>
		{/if}
	</div>
{/if}
