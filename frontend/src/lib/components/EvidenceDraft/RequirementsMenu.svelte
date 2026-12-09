<script lang="ts">
	import { onMount } from 'svelte';
	import { m } from '$paraglide/messages';
	import type { DraftRequirement } from '$lib/utils/evidenceDraft';

	/**
	 * The requirement chip's menu: the audit's requirements in the section the
	 * document started from, then the other sections. Several can be picked;
	 * the outline and the checklist then cover each of them.
	 */
	interface Props {
		audit: { id: string; name: string } | null;
		/** Requirements already on the page (selected or not). */
		known: DraftRequirement[];
		selectedIds: string[];
		/** The requirement the document was started from. */
		startedId?: string;
		onDone: (chosen: DraftRequirement[]) => void;
	}

	let { audit, known, selectedIds, startedId, onDone }: Props = $props();

	const LIMIT = 500;

	let all: DraftRequirement[] = $state([]);
	let loading = $state(false);
	let search = $state('');
	let showOthers = $state(false);
	let picked = $state(new Set<string>());

	onMount(() => {
		picked = new Set(selectedIds);
		load();
	});

	async function load() {
		if (!audit) {
			all = [...known];
			return;
		}
		loading = true;
		try {
			const res = await fetch(
				`/requirement-assessments?compliance_assessment=${encodeURIComponent(audit.id)}&requirement__assessable=true&limit=${LIMIT}`
			);
			const body = res.ok ? await res.json() : {};
			const rows: any[] = Array.isArray(body) ? body : (body.results ?? []);
			const fetched: DraftRequirement[] = rows.map((ra) => ({
				id: ra.id,
				ref_id: ra.requirement?.ref_id ?? '',
				name: ra.requirement?.name ?? '',
				description: ra.requirement?.description ?? ra.description ?? '',
				typical_evidence: ra.requirement?.typical_evidence ?? '',
				parent: ra.requirement?.parent_requirement?.id
					? {
							id: ra.requirement.parent_requirement.id,
							ref_id: ra.requirement.parent_requirement.ref_id ?? '',
							name:
								ra.requirement.parent_requirement.name ??
								ra.requirement.parent_requirement.str ??
								''
						}
					: null,
				evidenceCount: (ra.evidences ?? []).length
			}));
			const ids = new Set(fetched.map((r) => r.id));
			all = [...fetched, ...known.filter((r) => !ids.has(r.id))];
		} finally {
			loading = false;
		}
	}

	interface Group {
		key: string;
		name: string;
		items: DraftRequirement[];
	}

	const groupName = (r: DraftRequirement) =>
		r.parent ? r.parent.name || r.parent.ref_id : m.evdReqUngrouped();

	const groups = $derived.by(() => {
		const map = new Map<string, Group>();
		for (const r of all) {
			const key = r.parent?.id ?? '';
			if (!map.has(key)) map.set(key, { key, name: groupName(r), items: [] });
			map.get(key)!.items.push(r);
		}
		return [...map.values()];
	});

	const started = $derived(all.find((r) => r.id === startedId) ?? known[0]);
	const mainGroup = $derived(
		groups.find((g) => g.key === (started?.parent?.id ?? '')) ?? groups[0]
	);
	const otherGroups = $derived(groups.filter((g) => g !== mainGroup));

	const term = $derived(search.trim().toLowerCase());
	const matches = $derived(
		term ? all.filter((r) => `${r.ref_id} ${r.name}`.toLowerCase().includes(term)).slice(0, 50) : []
	);

	function status(r: DraftRequirement): string {
		if (r.id === startedId) return m.evdReqStartedHere();
		return (r.evidenceCount ?? 0) > 0 ? m.evdReqEvidenceLinked() : m.evdReqNoEvidence();
	}

	function toggle(id: string) {
		const next = new Set(picked);
		next.has(id) ? next.delete(id) : next.add(id);
		picked = next;
	}

	function done() {
		onDone(all.filter((r) => picked.has(r.id)));
	}
</script>

{#snippet row(r: DraftRequirement)}
	{@const on = picked.has(r.id)}
	<li>
		<button
			type="button"
			class="flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-start {on
				? 'bg-[#EEF0FF]'
				: 'hover:bg-gray-50'}"
			onclick={() => toggle(r.id)}
			data-testid="req-option"
		>
			<span class="flex min-w-0 items-center gap-2">
				<i class="fa-solid fa-check w-3 text-xs {on ? 'text-[#3B2DB0]' : 'invisible'}"></i>
				<span class="truncate {on ? 'font-medium text-[#3B2DB0]' : 'text-gray-800'}">
					<span class="font-mono">{r.ref_id}</span>{#if on && r.name}<span> · {r.name}</span>{/if}
				</span>
			</span>
			<span class="shrink-0 text-xs text-gray-500">{status(r)}</span>
		</button>
	</li>
{/snippet}

<div class="w-[30rem] text-sm" data-testid="requirements-menu">
	<div class="px-4 pt-4">
		<input
			bind:value={search}
			type="search"
			class="input h-10 w-full text-sm"
			placeholder={audit
				? m.evdReqSearchIn({ audit: audit.name })
				: m.evdMentionSearchRequirements()}
			data-testid="req-search"
		/>
	</div>
	<div class="max-h-80 overflow-y-auto px-2 py-2">
		{#if loading && !all.length}
			<p class="px-3 py-2 text-gray-500"><i class="fa-solid fa-spinner fa-spin"></i></p>
		{:else if term}
			{#if matches.length}
				<ul>
					{#each matches as r (r.id)}{@render row(r)}{/each}
				</ul>
			{:else}
				<p class="px-3 py-2 text-gray-500">{m.evdNoResults()}</p>
			{/if}
		{:else if mainGroup}
			<p class="px-3 pb-1 pt-1 text-xs font-semibold uppercase tracking-wide text-gray-500">
				{m.evdReqSelectMany({ group: mainGroup.name })}
			</p>
			<ul>
				{#each mainGroup.items as r (r.id)}{@render row(r)}{/each}
			</ul>
			{#if otherGroups.length}
				{#if showOthers}
					{#each otherGroups as g (g.key)}
						<p class="px-3 pb-1 pt-3 text-xs font-semibold uppercase tracking-wide text-gray-500">
							{g.name}
						</p>
						<ul>
							{#each g.items as r (r.id)}{@render row(r)}{/each}
						</ul>
					{/each}
				{:else}
					<button
						type="button"
						class="mt-1 flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-start text-gray-800 hover:bg-gray-50"
						onclick={() => (showOthers = true)}
						data-testid="req-other-groups"
					>
						<span class="truncate ps-5">
							{m.evdReqOtherGroups({
								names:
									otherGroups
										.slice(0, 3)
										.map((g) => g.name)
										.join(', ') + (otherGroups.length > 3 ? '…' : '')
							})}
						</span>
						<i class="fa-solid fa-chevron-right text-[10px] text-gray-500 rtl:rotate-180"></i>
					</button>
				{/if}
			{/if}
		{/if}
	</div>
	<div class="border-t border-gray-100 px-4 py-3">
		<p class="text-xs text-gray-600">{m.evdReqFootnote()}</p>
		<div class="mt-2 flex items-center justify-between">
			<span class="rounded-full bg-[#EEF0FF] px-2.5 py-0.5 text-xs text-[#3B2DB0]">
				{m.evdMentionSelected({ count: picked.size })}
			</span>
			<button
				type="button"
				class="btn btn-sm bg-[#4F3BD8] font-semibold text-white hover:bg-[#3B2DB0]"
				disabled={!picked.size}
				onclick={done}
				data-testid="req-done"
			>
				{m.evdReqDone()}
			</button>
		</div>
	</div>
</div>
