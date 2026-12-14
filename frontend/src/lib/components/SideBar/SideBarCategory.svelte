<script lang="ts">
	import { safeTranslate } from '$lib/utils/i18n';
	interface Props {
		item: any;
	}

	let { item }: Props = $props();
</script>

<span
	class="whitespace-nowrap text-white/[.48] font-medium text-[12px] leading-4 flex items-center gap-2"
	data-testid={'accordion-item-' + item.name.toLowerCase().replace(' ', '-')}
>
	{safeTranslate(item.name)}
</span>
