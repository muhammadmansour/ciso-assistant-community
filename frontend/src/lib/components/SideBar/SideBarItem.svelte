<script lang="ts">
	import { page } from '$app/state';
	import { safeTranslate } from '$lib/utils/i18n';
	import Anchor from '$lib/components/Anchor/Anchor.svelte';

	interface Props {
		item?: { name: string; href: string; fa_icon: string }[];
		sideBarVisibleItems: Record<string, boolean>;
	}

	let { item = [], sideBarVisibleItems }: Props = $props();

	// v2: the current page is action blue at 22% over navy; others white at 72%.
	let classesActive = $derived((href: string) =>
		href === page.url.pathname
			? 'bg-[rgb(0_119_204/0.22)] text-white font-semibold'
			: 'text-white/[.72] hover:bg-white/[.06] hover:text-white'
	);
</script>

{#each item as item}
	<!-- undefined and true must be shown -->
	{#if sideBarVisibleItems[item.name] !== false}
		<Anchor
			href={item.href}
			breadcrumbAction="replace"
			aria-current={item.href === page.url.pathname ? 'page' : undefined}
			class="unstyled flex whitespace-nowrap items-center py-2 text-sm rounded-[6px] transition-colors duration-150 {classesActive(
				item.href ?? ''
			)}"
			data-testid={'accordion-item-' + item.href.substring(1)}
		>
			<span
				class="px-2.5 flex items-center w-full gap-2.5"
				id={item.name}
				title={safeTranslate(item.name)}
			>
				<i class="{item.fa_icon} w-4 text-center text-[14px]"></i>
				<span class="text-[14px] leading-5 truncate">{safeTranslate(item.name)}</span>
			</span>
		</Anchor>
	{/if}
{/each}
