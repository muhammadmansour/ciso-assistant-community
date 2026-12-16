<script lang="ts">
	import { navData } from '$lib/components/SideBar/navData';

	import SideBarItem from '$lib/components/SideBar/SideBarItem.svelte';
	import SideBarCategory from '$lib/components/SideBar/SideBarCategory.svelte';
	import { Accordion } from '@skeletonlabs/skeleton-svelte';
	import { page } from '$app/state';
	import { canSeeNavItem } from '$lib/components/SideBar/navVisibility';
	import { driverInstance, lastAccordionItem } from '$lib/utils/stores';
	import Anchor from '$lib/components/Anchor/Anchor.svelte';
	import { safeTranslate } from '$lib/utils/i18n';
	import { onMount } from 'svelte';

	interface Props {
		sideBarVisibleItems: Record<string, boolean>;
	}

	let { sideBarVisibleItems }: Props = $props();

	const user = page.data.user;

	// undefined and true must be shown
	const isFlagVisible = (name: string) => sideBarVisibleItems?.[name] !== false;
	const isVisible = (item: { name: string }) => canSeeNavItem(item, user) && isFlagVisible(item.name);

	const topItems = $derived(navData.topItems.filter(isVisible));

	const items = $derived(
		navData.items
			.filter((section) => isFlagVisible(section.name))
			.map((section) => ({ ...section, items: section.items.filter(isVisible) }))
			.filter((section) => section.items.length > 0)
	);

	const isCurrentPath = (href: string) =>
		page.url.pathname === href || page.url.pathname.startsWith(href + '/');

	// Browser only and once: the store is shared by every request during SSR, and
	// later navigation must leave the user's expanded sections alone.
	onMount(() => {
		const currentSection = items.find((section) =>
			section.items.some((subItem) => isCurrentPath(subItem.href))
		);
		if (currentSection && !$lastAccordionItem.includes(currentSection.name)) {
			$lastAccordionItem = [...$lastAccordionItem, currentSection.name];
		}
	});

	function handleNavClick() {
		setTimeout(() => {
			$driverInstance?.moveNext();
		}, 0);
	}

	// Same selected and hover colours as the section items (SideBarItem).
	const linkClass = (href: string) =>
		`unstyled flex items-center gap-3 px-4 py-2.5 rounded-[6px] transition-colors duration-150 ${
			isCurrentPath(href)
				? 'bg-[rgb(0_119_204/0.22)] text-white font-semibold'
				: 'text-white/[.72] hover:bg-white/[.06] hover:text-white'
		}`;
</script>

<nav class="grow scrollbar mt-2">
	<div class="space-y-0.5 mb-2">
		<Anchor
			href="/recap"
			breadcrumbAction="replace"
			class={linkClass('/recap')}
			data-testid="sidebar-home"
		>
			<i class="fa-solid fa-house w-4 text-center text-[13px] opacity-80"></i>
			<span class="text-[13px] tracking-wide">{safeTranslate('home')}</span>
		</Anchor>
		{#each topItems as item}
			<Anchor
				href={item.href}
				breadcrumbAction="replace"
				label={safeTranslate(item.name)}
				class={linkClass(item.href)}
				data-testid={'sidebar-' + item.name}
			>
				<i class="{item.fa_icon} w-4 text-center text-[13px] opacity-80"></i>
				<span class="text-[13px] tracking-wide" id={item.name}>{safeTranslate(item.name)}</span>
			</Anchor>
		{/each}
	</div>

	<Accordion
		spaceY="space-y-2"
		regionPanel="space-y-0.5"
		caretClosed="-rotate-90"
		caretOpen=""
		value={$lastAccordionItem}
		onValueChange={(e) => ($lastAccordionItem = e.value)}
		multiple
		collapsible
	>
		{#snippet iconOpen()}
			<svg xmlns="http://www.w3.org/2000/svg" width="12px" height="12px" viewBox="0 0 448 512" class="fill-white/50">
				<path
					d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
				/>
			</svg>
		{/snippet}
		{#snippet iconClosed()}
			<svg
				xmlns="http://www.w3.org/2000/svg"
				class="-rotate-90 fill-white/50"
				width="12px"
				height="12px"
				viewBox="0 0 448 512"
			>
				<path
					d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
				/>
			</svg>
		{/snippet}
		{#each items as item (item.name)}
			<Accordion.Item
				id={item.name.toLowerCase().replace(' ', '-')}
				onClick={handleNavClick}
				value={item.name}
				controlHover="hover:bg-white/8"
				controlPadding="py-2 px-2"
				controlRounded="rounded-lg"
				panelPadding="py-0 px-0"
			>
				{#snippet control()}
					<SideBarCategory {item} />
				{/snippet}
				{#snippet panel()}
					<SideBarItem item={item.items} {sideBarVisibleItems} />
				{/snippet}
			</Accordion.Item>
		{/each}
	</Accordion>
</nav>
