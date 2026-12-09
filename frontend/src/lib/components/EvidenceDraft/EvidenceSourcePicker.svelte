<script lang="ts">
	import { onMount } from 'svelte';
	import { m } from '$paraglide/messages';

	interface Props {
		/** Called with the query string for the drafting page. */
		onPick: (params: URLSearchParams) => void;
		onCancel: () => void;
	}

	let { onPick, onCancel }: Props = $props();

	type Tab = 'requirement' | 'control';
	interface Row {
		id: string;
		title: string;
		meta: string;
	}

	let tab: Tab = $state('requirement');
	let query = $state('');
	let audit = $state('');
	let audits: { id: string; name: string }[] = $state([]);
	let rows: Row[] = $state([]);
	let loading = $state(false);
	let input: HTMLInputElement | undefined = $state();
	let timer: ReturnType<typeof setTimeout> | undefined;
	let requestId = 0;

	const nameOf = (x: any) => x?.str ?? x?.name ?? '';

	async function search() {
		const id = ++requestId;
		loading = true;
		try {
			const params = new URLSearchParams({ limit: '15' });
			if (query.trim()) params.set('search', query.trim());
			let path: string;
			if (tab === 'requirement') {
				params.set('requirement__assessable', 'true');
				if (audit) params.set('compliance_assessment', audit);
				path = `/requirement-assessments?${params}`;
			} else {
				path = `/applied-controls?${params}`;
			}
			const res = await fetch(path);
			const body = res.ok ? await res.json() : { results: [] };
			if (id !== requestId) return;
			const list: any[] = body.results ?? body ?? [];
			rows = list.map((r) =>
				tab === 'requirement'
					? {
							id: r.id,
							title: r.name ?? r.str ?? r.requirement?.ref_id ?? r.id,
							meta: nameOf(r.compliance_assessment)
						}
					: { id: r.id, title: r.name ?? r.str ?? r.id, meta: nameOf(r.folder) }
			);
		} catch {
			if (id === requestId) rows = [];
		} finally {
			if (id === requestId) loading = false;
		}
	}

	function schedule() {
		clearTimeout(timer);
		timer = setTimeout(search, 250);
	}

	function switchTab(next: Tab) {
		if (tab === next) return;
		tab = next;
		rows = [];
		search();
		input?.focus();
	}

	function pick(row: Row) {
		const params = new URLSearchParams();
		params.set(tab === 'requirement' ? 'requirement_assessment' : 'applied_control', row.id);
		params.set('next', '/documents/new');
		onPick(params);
	}

	async function loadAudits() {
		const res = await fetch('/compliance-assessments?limit=200');
		if (!res.ok) return;
		const body = await res.json();
		audits = (body.results ?? body ?? []).map((a: any) => ({ id: a.id, name: a.name ?? a.str }));
	}

	onMount(() => {
		input?.focus();
		search();
		loadAudits();
		return () => clearTimeout(timer);
	});
</script>

<section
	class="rounded-xl border border-[#4F3BD8]/40 bg-white p-5 shadow-sm"
	data-testid="evidence-source-picker"
>
	<div class="flex items-center justify-between gap-3">
		<h2 class="font-semibold text-gray-900">{m.evdPickSource()}</h2>
		<button type="button" class="text-sm text-gray-500 hover:text-gray-800" onclick={onCancel}>
			<i class="fa-solid fa-arrow-left mr-1 rtl:rotate-180"></i>{m.evdBack()}
		</button>
	</div>

	<div class="mt-3 flex gap-1 text-sm" role="tablist">
		{#each [['requirement', m.evdRequirementTab()], ['control', m.appliedControls()]] as [key, label]}
			<button
				type="button"
				role="tab"
				aria-selected={tab === key}
				class="rounded-full px-3 py-1 {tab === key
					? 'bg-[#EEF0FF] font-semibold text-[#4F3BD8]'
					: 'text-gray-600 hover:bg-gray-100'}"
				onclick={() => switchTab(key as Tab)}>{label}</button
			>
		{/each}
	</div>

	<div class="mt-3 flex flex-wrap gap-2">
		<input
			bind:this={input}
			bind:value={query}
			oninput={schedule}
			type="search"
			class="input h-9 min-w-56 flex-1 text-sm"
			placeholder={tab === 'requirement' ? m.evdSearchRequirements() : m.evdSearchControls()}
			data-testid="evidence-source-search"
		/>
		{#if tab === 'requirement'}
			<select class="select h-9 w-auto py-0 text-sm" bind:value={audit} onchange={search}>
				<option value="">{m.evdAllAudits()}</option>
				{#each audits as a}
					<option value={a.id}>{a.name}</option>
				{/each}
			</select>
		{/if}
	</div>

	<ul
		class="mt-3 max-h-80 divide-y divide-gray-100 overflow-y-auto rounded-lg border border-gray-200"
	>
		{#if loading && !rows.length}
			<li class="px-3 py-3 text-sm text-gray-500"><i class="fa-solid fa-spinner fa-spin"></i></li>
		{:else if !rows.length}
			<li class="px-3 py-3 text-sm text-gray-500">{m.evdNoResults()}</li>
		{/if}
		{#each rows as row (row.id)}
			<li>
				<button
					type="button"
					class="block w-full px-3 py-2 text-start hover:bg-[#EEF0FF]"
					onclick={() => pick(row)}
					data-testid="evidence-source-row"
				>
					<span class="block text-sm text-gray-900">{row.title}</span>
					{#if row.meta}<span class="block text-xs text-gray-500">{row.meta}</span>{/if}
				</button>
			</li>
		{/each}
	</ul>
</section>
