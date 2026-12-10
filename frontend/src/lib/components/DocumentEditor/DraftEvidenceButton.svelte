<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';

	interface Props {
		label: string;
		/** Requirement assessments the document supports. */
		requirementAssessments?: string[];
		/** Applied controls the document is linked to, read when the button is clicked. */
		appliedControls?: string[];
		/** The object whose page holds the button (kept for callers; the button
		 * now always opens a new evidence document). */
		from?: { kind: 'applied_control' | 'requirement_assessment'; id: string };
	}

	let { label, requirementAssessments = [], appliedControls = [] }: Props = $props();

	const visible = $derived(
		(page.data?.featureflags?.document_management ?? true) &&
			Object.hasOwn(page.data?.user?.permissions ?? {}, 'add_documentcontainer')
	);

	/** A new evidence document: the editor with this requirement and its controls. */
	function newDocument() {
		const params = new URLSearchParams();
		for (const id of requirementAssessments) params.append('requirement_assessment', id);
		for (const id of appliedControls) params.append('applied_control', id);
		params.set('next', page.url.pathname + page.url.search);
		goto(`/documents/new-evidence?${params}`);
	}
</script>

{#if visible}
	<button
		type="button"
		class="btn self-end my-auto border border-[#1D53DA]/30 bg-[#1D53DA] text-white shadow-sm hover:bg-[#1846B8]"
		data-testid="draft-evidence-button"
		onclick={newDocument}
	>
		<i class="fa-solid fa-wand-magic-sparkles me-2"></i>{label}
	</button>
{/if}
