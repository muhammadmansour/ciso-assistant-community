<script lang="ts">
	import { m } from '$paraglide/messages';
	import { goto } from '$app/navigation';
	import { getLocale, setLocale } from '$paraglide/runtime';
	import DocumentCreate from '$lib/components/DocumentEditor/DocumentCreate.svelte';
	import EvidenceSourcePicker from '$lib/components/EvidenceDraft/EvidenceSourcePicker.svelte';

	type View = 'cards' | 'evidence' | 'blank' | 'template' | 'file';

	let view: View = $state('cards');

	interface Card {
		key: string;
		title: () => string;
		description: () => string;
		/** Opens a view, or a page with href; cards with neither are not built yet. */
		view?: View;
		href?: string;
		tag?: () => string;
	}

	const cards: Card[] = [
		{
			key: 'evidence',
			title: m.evdCardEvidenceTitle,
			description: m.evdCardEvidenceDesc,
			view: 'evidence'
		},
		{
			key: 'last-cycle',
			title: m.evdCardLastCycleTitle,
			description: m.evdCardLastCycleDesc,
			href: '/documents/new-from-last-cycle',
			tag: m.evdWorkflowTag
		},
		{ key: 'policy', title: m.evdCardPolicyTitle, description: m.evdCardPolicyDesc },
		{ key: 'audit-plan', title: m.evdCardAuditPlanTitle, description: m.evdCardAuditPlanDesc },
		{ key: 'report', title: m.evdCardReportTitle, description: m.evdCardReportDesc }
	];

	// The existing create form: authoring lands in the editor, which offers a blank
	// page or a template; a file is uploaded or linked.
	const manualSources: Record<string, Array<'author' | 'upload' | 'link'>> = {
		blank: ['author'],
		template: ['author'],
		file: ['upload', 'link']
	};
	const manualTitle: Record<string, () => string> = {
		blank: m.evdBlankPage,
		template: m.evdFromTemplate,
		file: m.evdFromFile
	};

	async function switchUiLanguage() {
		const next = getLocale() === 'ar' ? 'en' : 'ar';
		await fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			body: JSON.stringify({ lang: next })
		});
		setLocale(next);
	}
</script>

<svelte:head><title>{m.addDocumentContainer()}</title></svelte:head>

<div class="min-h-[calc(100vh-4.5rem)] bg-[#F4F5F9]" data-testid="new-document-chooser">
	<header class="flex items-center justify-between border-b border-gray-200 bg-white px-4 py-3">
		<nav class="text-sm">
			<a href="/documents" class="text-gray-500 hover:text-[#4F3BD8]">{m.documents()}</a>
			<span class="text-gray-400">›</span>
			<span class="font-semibold text-gray-900">{m.addDocumentContainer()}</span>
		</nav>
		<button type="button" class="text-sm text-gray-700 hover:text-[#4F3BD8]" onclick={switchUiLanguage}>
			{getLocale() === 'ar' ? 'English' : 'العربية'}
		</button>
	</header>

	<div class="mx-auto max-w-4xl px-4 py-10">
		<div class="text-center">
			<h1 class="text-2xl font-bold text-gray-900">{m.evdChooserTitle()}</h1>
			<p class="mt-2 text-sm text-gray-600">{m.evdChooserSubtitle()}</p>
		</div>

		<div class="mt-8">
			{#if view === 'cards'}
				<div class="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
					{#each cards as card, i (card.key)}
						{@const ready = !!(card.view || card.href)}
						<button
							type="button"
							disabled={!ready}
							aria-disabled={!ready}
							onclick={() => (card.href ? goto(card.href) : card.view && (view = card.view))}
							data-testid="draft-card-{card.key}"
							class="flex min-h-36 flex-col rounded-xl border p-4 text-start transition {i === 0
								? 'border-[#4F3BD8] bg-[#EEF0FF] hover:shadow-md'
								: ready
									? 'border-[#C9CEF5] bg-white hover:border-[#4F3BD8] hover:shadow-md'
									: 'cursor-not-allowed border-[#DDE0F5] bg-white'}"
						>
							<span class="font-semibold text-gray-900 {ready ? '' : 'opacity-60'}">{card.title()}</span>
							<span class="mt-2 text-sm text-gray-600 {ready ? '' : 'opacity-60'}">{card.description()}</span>
							{#if card.tag || !ready}
								<span class="mt-auto flex flex-wrap gap-1 pt-3">
									{#if card.tag}
										<span class="rounded-full bg-[#EEF0FF] px-2 py-0.5 text-xs text-[#3B2DB0]">{card.tag()}</span>
									{/if}
									{#if !ready}
										<span class="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600">{m.evdComingSoon()}</span>
									{/if}
								</span>
							{/if}
						</button>
					{/each}
				</div>

				<div class="mt-8 flex flex-wrap items-center justify-center gap-2 text-sm">
					<span class="text-gray-600">{m.evdStartWithoutAi()}</span>
					{#each ['blank', 'template', 'file'] as key}
						<button
							type="button"
							class="btn btn-sm border border-gray-300 bg-white font-medium hover:border-gray-400"
							onclick={() => (view = key as View)}
							data-testid="start-{key}">{manualTitle[key]()}</button
						>
					{/each}
				</div>
			{:else if view === 'evidence'}
				<EvidenceSourcePicker
					onPick={(params) => goto(`/documents/new-evidence?${params}`)}
					onCancel={() => (view = 'cards')}
				/>
			{:else}
				<section class="mx-auto max-w-2xl rounded-xl border border-gray-200 bg-white p-6 shadow-sm">
					<div class="mb-4 flex items-center justify-between">
						<h2 class="font-semibold text-gray-900">{manualTitle[view]()}</h2>
						<button type="button" class="text-sm text-gray-500 hover:text-gray-800" onclick={() => (view = 'cards')}>
							<i class="fa-solid fa-arrow-left mr-1 rtl:rotate-180"></i>{m.evdBack()}
						</button>
					</div>
					{#key view}
						<DocumentCreate
							sources={manualSources[view]}
							onCreated={(c) => goto(`/document-containers/${c.id}/document`)}
						/>
					{/key}
				</section>
			{/if}
		</div>

		<p class="mt-8 text-center text-sm text-gray-600">{m.evdLandsInDocuments()}</p>
	</div>
</div>
