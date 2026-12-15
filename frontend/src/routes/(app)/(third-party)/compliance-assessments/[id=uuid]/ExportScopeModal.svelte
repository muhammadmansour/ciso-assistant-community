<script lang="ts">
	// Export an assessment, whole or limited to chosen branches of the
	// requirement tree, optionally cut at a tree depth (CSV / Excel only).
	import { untrack } from 'svelte';
	import { m } from '$paraglide/messages';

	type Format = 'csv' | 'xlsx' | 'word' | 'pdf' | 'zip';

	interface ScopeNode {
		urn: string;
		label: string;
		depth: number;
		assessable: boolean;
		parent: ScopeNode | null;
		children: ScopeNode[];
	}

	interface Props {
		open: boolean;
		assessmentId: string;
		tree: Record<string, any>;
		isThirdParty?: boolean;
		/** URN to pre-select, e.g. when opened from a row's "Export this section". */
		initialUrn?: string | null;
		onClose: () => void;
	}

	let { open, assessmentId, tree, isThirdParty = false, initialUrn = null, onClose }: Props =
		$props();

	function buildNodes(entries: Record<string, any>, depth: number, parent: ScopeNode | null) {
		return Object.values(entries ?? {}).map((raw: any) => {
			const refId = raw.ref_id ?? '';
			const name = raw.name ?? '';
			const label =
				refId && name ? `${refId} - ${name}` : refId || name || (raw.description ?? '').slice(0, 80);
			const node: ScopeNode = {
				urn: raw.urn,
				label,
				depth,
				assessable: Boolean(raw.assessable),
				parent,
				children: []
			};
			node.children = buildNodes(raw.children ?? {}, depth + 1, node);
			return node;
		});
	}

	let roots = $derived(buildNodes(tree, 1, null));

	let byUrn = $derived.by(() => {
		const map = new Map<string, ScopeNode>();
		const walk = (nodes: ScopeNode[]) =>
			nodes.forEach((n) => {
				map.set(n.urn, n);
				walk(n.children);
			});
		walk(roots);
		return map;
	});

	// First node found at each depth, used as an example in the depth picker.
	let levelExamples = $derived.by(() => {
		const examples: string[] = [];
		const walk = (nodes: ScopeNode[]) =>
			nodes.forEach((n) => {
				if (!examples[n.depth - 1]) examples[n.depth - 1] = n.label.split(' - ')[0];
				walk(n.children);
			});
		walk(roots);
		return examples;
	});

	const ALL_FORMATS: { value: Format; label: () => string }[] = [
		{ value: 'xlsx', label: () => 'Excel' },
		{ value: 'csv', label: () => 'CSV' },
		{ value: 'pdf', label: () => 'PDF' },
		{ value: 'word', label: () => 'Word' },
		{ value: 'zip', label: () => m.exportFormatZip() }
	];

	let scopeMode: 'whole' | 'selected' = $state('whole');
	let selected = $state(new Set<string>());
	let expanded = $state(new Set<string>());
	let search = $state('');
	let format: Format = $state('xlsx');
	let maxDepth: number | null = $state(null);

	let formats = $derived(
		isThirdParty
			? ALL_FORMATS.filter((f) => f.value === 'zip')
			: ALL_FORMATS.filter((f) => f.value !== 'word' || scopeMode === 'whole')
	);
	let depthApplies = $derived(format === 'csv' || format === 'xlsx');

	// Reset every time the dialog opens; pre-select the row it was opened from.
	// Only `open` and `initialUrn` re-trigger it, so a tree refresh never wipes
	// a selection in progress.
	$effect(() => {
		if (!open) return;
		const urn = initialUrn;
		untrack(() => reset(urn));
	});

	function reset(urnToSelect: string | null) {
		search = '';
		maxDepth = null;
		format = isThirdParty ? 'zip' : 'xlsx';
		const start = urnToSelect ? byUrn.get(urnToSelect) : undefined;
		if (start) {
			scopeMode = 'selected';
			selected = withBranch(new Set(), start, true);
			const ancestors = new Set<string>();
			for (let p = start.parent; p; p = p.parent) ancestors.add(p.urn);
			expanded = ancestors;
		} else {
			scopeMode = 'whole';
			selected = new Set();
			expanded = new Set();
		}
	}

	$effect(() => {
		if (!formats.some((f) => f.value === format)) format = formats[0].value;
	});

	function setBranch(set: Set<string>, node: ScopeNode, on: boolean) {
		if (on) set.add(node.urn);
		else set.delete(node.urn);
		node.children.forEach((c) => setBranch(set, c, on));
	}

	// A parent counts as selected exactly when all of its children are.
	function syncAncestors(set: Set<string>, node: ScopeNode) {
		for (let p = node.parent; p; p = p.parent) {
			if (p.children.every((c) => set.has(c.urn))) set.add(p.urn);
			else set.delete(p.urn);
		}
	}

	function withBranch(set: Set<string>, node: ScopeNode, on: boolean) {
		const next = new Set(set);
		setBranch(next, node, on);
		syncAncestors(next, node);
		return next;
	}

	function toggle(node: ScopeNode) {
		selected = withBranch(selected, node, !selected.has(node.urn));
	}

	function isPartial(node: ScopeNode): boolean {
		if (selected.has(node.urn)) return false;
		return node.children.some((c) => selected.has(c.urn) || isPartial(c));
	}

	function toggleExpanded(node: ScopeNode) {
		const next = new Set(expanded);
		if (next.has(node.urn)) next.delete(node.urn);
		else next.add(node.urn);
		expanded = next;
	}

	// The fewest nodes describing the selection: a fully selected branch is sent
	// as its top node, since the backend brings in everything below it.
	let topSelected = $derived.by(() => {
		const out: ScopeNode[] = [];
		const walk = (nodes: ScopeNode[]) =>
			nodes.forEach((n) => {
				if (selected.has(n.urn)) out.push(n);
				else walk(n.children);
			});
		walk(roots);
		return out;
	});

	let selectedRequirementCount = $derived(
		[...selected].filter((urn) => byUrn.get(urn)?.assessable).length
	);

	let query = $derived(search.trim().toLowerCase());
	function matches(node: ScopeNode): boolean {
		if (!query) return true;
		return node.label.toLowerCase().includes(query) || node.children.some(matches);
	}

	let canExport = $derived(scopeMode === 'whole' || topSelected.length > 0);

	function exportUrl(): string {
		const base = `/compliance-assessments/${assessmentId}/export`;
		const path = format === 'zip' ? base : `${base}/${format}`;
		const params = new URLSearchParams();
		if (scopeMode === 'selected') {
			params.set('nodes', topSelected.map((n) => n.urn).join(','));
			const refs = topSelected.map((n) => n.label.split(' - ')[0]);
			params.set('scope_label', refs.slice(0, 3).join('_') + (refs.length > 3 ? '_more' : ''));
		}
		if (depthApplies && maxDepth !== null) params.set('max_depth', String(maxDepth));
		const qs = params.toString();
		return qs ? `${path}?${qs}` : path;
	}

	function doExport() {
		if (!canExport) return;
		window.location.href = exportUrl();
		onClose();
	}

	function indeterminate(el: HTMLInputElement, value: boolean) {
		el.indeterminate = value;
		return {
			update(v: boolean) {
				el.indeterminate = v;
			}
		};
	}
</script>

{#snippet row(node: ScopeNode)}
	{#if matches(node)}
		{@const hasChildren = node.children.length > 0}
		{@const isOpen = query ? true : expanded.has(node.urn)}
		<li>
			<div
				class="flex items-start gap-2 rounded-md px-2 py-1.5 hover:bg-gray-50"
				style="padding-inline-start: {(node.depth - 1) * 1.25 + 0.5}rem"
			>
				{#if hasChildren}
					<button
						type="button"
						class="mt-0.5 w-4 shrink-0 text-gray-400 hover:text-gray-700"
						aria-label={node.label}
						aria-expanded={isOpen}
						onclick={() => toggleExpanded(node)}
					>
						<i class="fa-solid {isOpen ? 'fa-chevron-down' : 'fa-chevron-right rtl:rotate-180'} text-xs"
						></i>
					</button>
				{:else}
					<span class="w-4 shrink-0"></span>
				{/if}
				<label class="flex flex-1 cursor-pointer items-start gap-2 text-sm text-gray-700">
					<input
						type="checkbox"
						class="checkbox mt-0.5"
						checked={selected.has(node.urn)}
						use:indeterminate={isPartial(node)}
						onchange={() => toggle(node)}
					/>
					<span class:font-semibold={hasChildren}>{node.label}</span>
				</label>
			</div>
			{#if hasChildren && isOpen}
				<ul>
					{#each node.children as child (child.urn)}
						{@render row(child)}
					{/each}
				</ul>
			{/if}
		</li>
	{/if}
{/snippet}

{#if open}
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		class="fixed inset-0 z-[1100] flex items-center justify-center p-4"
		onkeydown={(e) => e.key === 'Escape' && onClose()}
	>
		<!-- svelte-ignore a11y_click_events_have_key_events -->
		<div class="absolute inset-0 bg-black/50 backdrop-blur-sm" onclick={onClose}></div>

		<div
			class="relative flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl bg-white shadow-2xl"
			role="dialog"
			aria-modal="true"
			aria-labelledby="export-scope-title"
		>
			<div class="flex items-center justify-between border-b border-gray-200 px-6 py-4">
				<h2 id="export-scope-title" class="text-lg font-bold text-gray-800">
					<i class="fa-solid fa-download me-2 text-[#005FA3]"></i>{m.exportAssessmentTitle()}
				</h2>
				<button
					type="button"
					class="rounded-lg p-2 hover:bg-gray-100"
					aria-label={m.cancel()}
					onclick={onClose}
				>
					<i class="fa-solid fa-xmark text-gray-500"></i>
				</button>
			</div>

			<div class="flex-1 space-y-5 overflow-y-auto px-6 py-5">
				<fieldset class="space-y-2">
					<legend class="mb-1 text-sm font-semibold text-gray-800">{m.exportScope()}</legend>
					<label class="flex items-center gap-2 text-sm text-gray-700">
						<input type="radio" class="radio" value="whole" bind:group={scopeMode} />
						{m.exportWholeAssessment()}
					</label>
					<label class="flex items-center gap-2 text-sm text-gray-700">
						<input type="radio" class="radio" value="selected" bind:group={scopeMode} />
						{m.exportSelectedSections()}
					</label>

					{#if scopeMode === 'selected'}
						<div class="ms-6 mt-2 rounded-lg border border-gray-200">
							<div class="flex items-center gap-2 border-b border-gray-200 p-2">
								<i class="fa-solid fa-magnifying-glass ps-1 text-xs text-gray-400"></i>
								<input
									type="search"
									class="flex-1 border-0 bg-transparent p-1 text-sm focus:ring-0"
									placeholder={m.exportSearchSections()}
									bind:value={search}
								/>
								{#if selected.size > 0}
									<button
										type="button"
										class="px-2 text-xs text-[#005FA3] hover:underline"
										onclick={() => (selected = new Set())}>{m.exportClearSelection()}</button
									>
								{/if}
							</div>
							<ul class="max-h-72 overflow-y-auto py-1">
								{#each roots as node (node.urn)}
									{@render row(node)}
								{/each}
							</ul>
							{#if query && !roots.some(matches)}
								<p class="px-4 pb-3 text-sm text-gray-400 italic">{m.exportNoMatches()}</p>
							{/if}
							<div class="border-t border-gray-200 px-3 py-2 text-xs text-gray-500">
								{#if topSelected.length > 0}
									{m.exportSelectionSummary({
										sections: topSelected.length,
										requirements: selectedRequirementCount
									})}
								{:else}
									{m.exportNothingSelected()}
								{/if}
							</div>
						</div>
					{/if}
				</fieldset>

				<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
					<label class="block text-sm">
						<span class="mb-1 block font-semibold text-gray-800">{m.exportFormat()}</span>
						<select class="select w-full text-sm" bind:value={format}>
							{#each formats as f (f.value)}
								<option value={f.value}>{f.label()}</option>
							{/each}
						</select>
					</label>
					{#if depthApplies && levelExamples.length > 1}
						<label class="block text-sm">
							<span class="mb-1 block font-semibold text-gray-800">{m.exportDepth()}</span>
							<select class="select w-full text-sm" bind:value={maxDepth}>
								<option value={null}>{m.exportAllLevels()}</option>
								{#each levelExamples as example, i}
									<option value={i + 1}
										>{m.exportLevel({ level: i + 1 })}{example ? ` (${example})` : ''}</option
									>
								{/each}
							</select>
						</label>
					{/if}
				</div>
				{#if !isThirdParty && scopeMode === 'selected'}
					<p class="text-xs text-gray-500">
						<i class="fa-solid fa-circle-info me-1"></i>{m.exportWordWholeOnly()}
					</p>
				{/if}
			</div>

			<div class="flex justify-end gap-3 border-t border-gray-200 bg-gray-50 px-6 py-4">
				<button type="button" class="btn preset-filled-surface-200-800" onclick={onClose}
					>{m.cancel()}</button
				>
				<button
					type="button"
					class="btn bg-[#0077CC] text-white hover:bg-[#005FA3] disabled:opacity-50"
					disabled={!canExport}
					onclick={doExport}
				>
					<i class="fa-solid fa-download me-2"></i>{m.exportButton()}
				</button>
			</div>
		</div>
	</div>
{/if}
