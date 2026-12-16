<script lang="ts">
	import type { DataHandler } from '@vincjo/datatables/remote';
	import { page } from '$app/state';
	import { m } from '$paraglide/messages';
	import { afterNavigate } from '$app/navigation';
	import { tableStates } from '$lib/utils/stores';
	import { breadcrumbs } from '$lib/utils/breadcrumbs';
	interface Props {
		handler: DataHandler;
		URLModel: string;
	}

	let { handler, URLModel }: Props = $props();

	const pageNumber = handler.getPageNumber();
	const rowsPerPage = handler.getRowsPerPage();
	const pageCount = handler.getPageCount();
	const pages = handler.getPages({ ellipsis: true });

	const setPage = (value: 'previous' | 'next' | number) => {
		handler.setPage(value);
		$tableStates[page.url.pathname] = {
			pageNumber: $pageNumber,
			rowsPerPage: $rowsPerPage as number
		};
		page.url.searchParams.set('page', $pageNumber.toString());
		const fullPath = page.url.pathname + page.url.search;
		const hrefPattern = new RegExp(`^/${URLModel}(\\?.*)?$`);
		if (hrefPattern.test(fullPath)) {
			breadcrumbs.updateCrumb(hrefPattern, { href: fullPath });
		}
		handler.invalidate();
	};

	let currentEndpoint: string | null = $state(null);

	afterNavigate(() => {
		if (page.url && page.url.pathname !== currentEndpoint) {
			const endpoint = page.url.pathname;
			let newPageNumber = parseInt(page.url.searchParams.get('page') ?? '1');
			setTimeout(() => {
				handler.setPage(newPageNumber);
				handler.invalidate();
			}, 300);
			currentEndpoint = endpoint;
		}
	});
</script>

<nav class="pager" aria-label="Pagination">
	<button
		type="button"
		class="nav"
		disabled={$pageNumber === 1}
		onclick={() => setPage('previous')}
		aria-label={m.previous()}
	>
		<i class="fa-solid fa-chevron-left rtl:rotate-180"></i>
		<span>{m.previous()}</span>
	</button>
	{#if $pages === undefined}
		<button type="button" class="num active" aria-current="page" onclick={() => setPage($pageNumber)}>
			{$pageNumber}
		</button>
	{:else}
		{#each $pages as page}
			{#if page === null}
				<span class="ellipsis" aria-hidden="true">…</span>
			{:else}
				<button
					type="button"
					class="num"
					class:active={$pageNumber === page}
					aria-current={$pageNumber === page ? 'page' : undefined}
					onclick={() => setPage(page)}
				>
					{page}
				</button>
			{/if}
		{/each}
	{/if}
	<button
		type="button"
		class="nav"
		disabled={$pageNumber === $pageCount || !$pageCount}
		onclick={() => setPage('next')}
		aria-label={m.next()}
	>
		<span>{m.next()}</span>
		<i class="fa-solid fa-chevron-right rtl:rotate-180"></i>
	</button>
</nav>

<style>
	.pager {
		display: flex;
		align-items: center;
		gap: 4px;
	}
	button {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: 6px;
		height: 32px;
		min-width: 32px;
		padding: 0 8px;
		border: 1px solid transparent;
		border-radius: 8px;
		background: transparent;
		color: #475569;
		font-size: 13px;
		font-weight: 500;
		line-height: 1;
		cursor: pointer;
		transition:
			background-color 0.15s ease,
			border-color 0.15s ease,
			color 0.15s ease;
	}
	button.nav {
		padding: 0 10px;
		border-color: #e2e8f0;
		background: #fff;
	}
	button.nav i {
		font-size: 10px;
	}
	button:not(.active):not(:disabled):hover {
		background: #f1f5f9;
		color: #0a1628;
	}
	button.nav:not(:disabled):hover {
		border-color: #cbd5e1;
	}
	button.active {
		background: #e8f2fb;
		border-color: #b9d7f0;
		color: #0064b0;
		font-weight: 600;
		cursor: default;
	}
	button:disabled {
		color: #cbd5e1;
		background: #fff;
		cursor: not-allowed;
	}
	button:focus-visible {
		outline: none;
		box-shadow: 0 0 0 3px rgb(0 119 204 / 0.3);
	}
	.ellipsis {
		min-width: 24px;
		text-align: center;
		color: #94a3b8;
		font-size: 13px;
		user-select: none;
	}
	@media (max-width: 640px) {
		button.nav span {
			display: none;
		}
	}
</style>
