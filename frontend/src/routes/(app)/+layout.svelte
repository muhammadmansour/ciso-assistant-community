<script lang="ts">
	import { run } from 'svelte/legacy';

	// Most of your app wide CSS should be put in this file
	import '../../app.css';

	import { safeTranslate } from '$lib/utils/i18n';

	import SideBar from '$lib/components/SideBar/SideBar.svelte';
	import Breadcrumbs from '$lib/components/Breadcrumbs/Breadcrumbs.svelte';
	import { pageTitle, modelName, modelDescription, clientSideToast } from '$lib/utils/stores';
	import { getCookie, deleteCookie } from '$lib/utils/cookies';
	import { browser } from '$app/environment';
	import { page } from '$app/stores';
	import { m } from '$paraglide/messages';
	import { getLocale, locales, setLocale } from '$paraglide/runtime';
	import { getTextDirection } from '$lib/utils/i18n';

	import type { PageData, ActionData } from './$types';
	import QuickStartModal from '$lib/components/SideBar/QuickStart/QuickStartModal.svelte';

	import { getSidebarVisibleItems } from '$lib/utils/sidebar-config';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '$lib/components/Modals/stores';

	import CommandPalette from '$lib/components/CommandPalette/CommandPalette.svelte';
	import FloatingPolicyWidget from '$lib/components/FloatingPolicyWidget/FloatingPolicyWidget.svelte';
	import AiAnalysisBackgroundHost from '$lib/components/AiAnalysis/AiAnalysisBackgroundHost.svelte';
	import {
		interceptExternalLinks,
		setGlobalModalStore,
		setShowWarningExternalLinks
	} from '$lib/utils/external-links';

	let sidebarOpen = $state(true);

	let classesSidebarOpen = $derived((open: boolean) => (open ? 'ltr:ml-64 rtl:mr-64' : 'ltr:ml-7 rtl:mr-7'));

	interface Props {
		data: PageData;
		form: ActionData;
		sideBarVisibleItems?: any;
		children?: import('svelte').Snippet;
	}

	let {
		data,
		form,
		sideBarVisibleItems = getSidebarVisibleItems(data?.featureflags),
		children
	}: Props = $props();

	const modalStore: ModalStore = getModalStore();

	// Display title, model name, and description from either page data or manual store setting
	const displayTitle = $derived($page.data?.title || $pageTitle);

	// Auto-detect model from URL for list pages
	const urlModel = $derived(() => {
		const path = $page.url.pathname;
		const match = path.match(/^\/([a-z-]+)\/?$/);
		return match ? match[1] : null;
	});

	// Generate description key from URL model
	const urlDescriptionKey = $derived(() => {
		const model = urlModel();
		if (!model) return null;
		const camelCase = model
			.split('-')
			.map((word, index) => (index === 0 ? word : word.charAt(0).toUpperCase() + word.slice(1)))
			.join('');
		return `${camelCase}Description`;
	});

	const matchesListUrl = $derived(!!urlModel());
	const hasObjectTitle = $derived(!!$page.data?.title);

	const displayModelName = $derived(
		hasObjectTitle ? $page.data?.modelVerboseName || $modelName : ''
	);

	const displayModelDescription = $derived(
		(() => {
			if (hasObjectTitle) return '';
			if (!matchesListUrl && !$page.data?.modelDescriptionKey) return '';
			const descKey = $page.data?.modelDescriptionKey || urlDescriptionKey();
			if (descKey && m[descKey]) {
				return m[descKey]();
			}
			return $modelDescription;
		})()
	);

	// Initialize external link interceptor
	$effect(() => {
		if (browser) {
			setGlobalModalStore(modalStore);
			const showWarning = data?.settings?.show_warning_external_links ?? true;
			setShowWarningExternalLinks(showWarning);
			interceptExternalLinks();
		}
	});

	// Handle login-specific logic
	run(() => {
		if (browser) {
			const fromLogin = getCookie('from_login');
			if (fromLogin === 'true') {
				deleteCookie('from_login');
				fetch('/fe-api/waiting-risk-acceptances').then(async (res) => {
					const data = await res.json();
					const number = data.count ?? 0;
					if (number <= 0) return;
				});
			}
		}
	});

	function modalQuickStart(): void {
		let modalComponent: ModalComponent = {
			ref: QuickStartModal,
			props: {}
		};
		let modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: m.startAudit()
		};
		modalStore.trigger(modal);
	}

	let searchQuery = $state('');
	let langValue = $state(getLocale());

	async function handleLocaleChange(newLang: (typeof locales)[number]) {
		if (newLang === langValue) return;
		langValue = newLang;
		if (browser) {
			const dir = getTextDirection(newLang);
			document.documentElement.dir = dir;
			document.documentElement.lang = newLang;
			document.documentElement.setAttribute('data-dir', dir);
		}
		await fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			body: JSON.stringify({ lang: newLang })
		}).then(() => setLocale(newLang));
	}

	function handleGlobalSearch() {
		const q = searchQuery.trim();
		if (q && browser) {
			window.location.href = `/search?q=${encodeURIComponent(q)}`;
		}
	}

	function handleSearchKeydown(e: KeyboardEvent) {
		if (e.key === 'Enter') {
			e.preventDefault();
			e.stopPropagation();
			handleGlobalSearch();
		}
	}
</script>

<!-- App Shell -->
<div class="overflow-x-hidden min-h-screen bg-[#F9FAFB]">
	<SideBar bind:open={sidebarOpen} {sideBarVisibleItems} />
	
	<!-- Top Header Bar -->
	<header
		class="sticky top-0 z-10 bg-white shadow-sm transition-all duration-300 {classesSidebarOpen(sidebarOpen)}"
	>
		<div class="flex items-center justify-between px-6 py-3">
			<!-- Search Bar -->
			<div class="relative flex-1 max-w-xl">
				<i class="fa-solid fa-magnifying-glass absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 text-sm"></i>
				<input
					type="text"
					placeholder={m.searchPlaceholder()}
					bind:value={searchQuery}
					onkeydown={handleSearchKeydown}
					class="w-full ps-10 pe-4 py-2 bg-[#f4f6f9] border-0 rounded-lg text-sm text-gray-700 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:bg-white transition-all"
				/>
			</div>

			<!-- Trailing actions (start Audit / language / brand) -->
			<div class="flex items-center gap-3 ms-4">
				{#if data?.user?.is_admin}
					<button
						onclick={modalQuickStart}
						class="inline-flex items-center gap-2 px-4 py-2 bg-[#0A1628] text-white text-sm font-medium rounded-lg shadow-sm hover:bg-[#1a2740] transition-all duration-200"
					>
						<i class="fa-solid fa-play text-xs rtl:rotate-180"></i>
						{m.startAudit()}
					</button>
				{/if}

				<div
					class="inline-flex items-center rounded-lg bg-[#f4f6f9] p-0.5"
					role="group"
					aria-label="Change language"
					data-testid="language-toggle"
				>
					{#each locales as lang}
						<button
							type="button"
							onclick={() => handleLocaleChange(lang)}
							aria-pressed={lang === langValue}
							class="px-2.5 py-1.5 rounded-md text-xs font-semibold uppercase transition-all duration-150 {lang ===
							langValue
								? 'bg-white text-[#0A1628] shadow-sm'
								: 'text-gray-500 hover:text-gray-700'}"
						>
							{lang}
						</button>
					{/each}
				</div>

				<img
					src="/brand/muhkam/svg/muhkam-lockup-horizontal.svg"
					alt="Muhkam"
					class="h-6 w-auto max-w-[120px] opacity-70 hover:opacity-100 transition-opacity ms-2"
				/>
			</div>
		</div>
	</header>

	<!-- Breadcrumbs + Page Title -->
	<div class="transition-all duration-300 {classesSidebarOpen(sidebarOpen)} px-6 pt-4">
		<Breadcrumbs />
		<div class="mt-2 mb-4">
			{#if $page.data?.titleIcon}
				<!-- Pages can opt into an icon + one-line summary next to their title -->
				<div class="flex items-center gap-3">
					<span
						class="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#0077CC]/10 text-[#0064B0] ring-1 ring-inset ring-[#0077CC]/15"
						aria-hidden="true"
					>
						<i class="{$page.data.titleIcon} text-lg"></i>
					</span>
					<div class="min-w-0">
						<h1 class="text-2xl font-bold tracking-tight text-[#0A1628]" id="page-title">
							{safeTranslate(displayTitle)}
						</h1>
						{#if $page.data?.subtitle}
							<p class="mt-0.5 text-sm text-slate-500">{$page.data.subtitle}</p>
						{/if}
					</div>
				</div>
			{:else}
			<h1 class="text-2xl font-bold text-gray-900" id="page-title">
				{safeTranslate(displayTitle)}
			</h1>
			{#if displayModelName}
				<p class="text-sm text-gray-500 mt-0.5">
					{safeTranslate(displayModelName)}
				</p>
			{/if}
			{#if displayModelDescription}
				<p class="text-xs text-gray-400 mt-0.5 italic">
					{safeTranslate(displayModelDescription)}
				</p>
			{/if}
			{/if}
		</div>
	</div>

	<!-- Router Slot -->
	<CommandPalette />
	<main
		class="px-6 pb-8 transition-all duration-300 {classesSidebarOpen(sidebarOpen)}"
	>
		{@render children?.()}
	</main>

	<!-- Floating Policy Chat Widget -->
	<FloatingPolicyWidget />
	<AiAnalysisBackgroundHost />
</div>
