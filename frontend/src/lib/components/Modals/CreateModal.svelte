<script lang="ts">
	// Stores
	import type { ModelInfo } from '$lib/utils/types';
	import type { ModalStore } from '@skeletonlabs/skeleton-svelte';
	const modalStore: ModalStore = getModalStore();

	let closeModal = true;

	// Base Classes
	// Fixed width: with `w-fit` the modal resized itself to its widest content, so
	// opening "More" or picking a long option (e.g. a user's name + email) made it
	// jump wider. Now it keeps one width and long values wrap instead.
	const cBase =
		'card bg-white p-6 w-[min(calc(100vw-2rem),48rem)] min-w-0 shadow-2xl space-y-4 rounded-2xl border border-gray-100';
	const cHeader = 'text-xl font-bold text-gray-900 whitespace-pre-line';

	import ModelForm from '$lib/components/Forms/ModelForm.svelte';
	import type { SuperValidated } from 'sveltekit-superforms';
	import type { AnyZodObject } from 'zod';
	import { getModalStore } from './stores';
	import { onMount, tick } from 'svelte';
	interface Props {
		/** Exposes parent props to this component. */
		parent: any;
		form: SuperValidated<AnyZodObject>;
		customNameDescription?: boolean;
		importFolder?: boolean;
		model: ModelInfo;
		duplicate?: boolean;
		invalidateAll?: boolean; // set to false to keep form data using muliple forms on a page
		formAction?: string;
		context?: string;
		origin?: string | null;
		additionalInitialData?: any;
		suggestions?: { [key: string]: any };
		taintedMessage?: string | boolean;
		debug?: boolean;
		[key: string]: any;
	}

	let {
		parent,
		form,
		importFolder = false,
		model,
		customNameDescription = model.customNameDescription ?? false,
		duplicate = false,
		invalidateAll = true,
		formAction = '?/create',
		context = 'create',
		origin = null,
		additionalInitialData = {},
		suggestions = {},
		taintedMessage = false,
		debug = false,
		...rest
	}: Props = $props();

	// Focus the first field when modal opens
	onMount(async () => {
		await tick(); // Wait for DOM to render
		const firstField = document.querySelector('input[data-focusindex="0"]');
		if (firstField instanceof HTMLElement) {
			firstField.focus();
		}
	});
</script>

{#if $modalStore[0]}
	<div class="modal-example-form {cBase} relative">
		<button
			type="button"
			class="absolute top-4 end-4 z-10 flex items-center justify-center w-8 h-8 rounded-lg text-gray-500 hover:text-primary-500 hover:bg-gray-100 cursor-pointer"
			onclick={parent.onClose}
			aria-label="Close"
		>
			<i class="fa-solid fa-xmark"></i>
		</button>
		<div class="flex items-center justify-between pe-10">
			<header class={cHeader} data-testid="modal-title">
				{$modalStore[0].title ?? '(title missing)'}
			</header>
		</div>
		<ModelForm
			{form}
			{customNameDescription}
			{importFolder}
			{additionalInitialData}
			{suggestions}
			{parent}
			{invalidateAll}
			{model}
			{closeModal}
			{context}
			{origin}
			{duplicate}
			{taintedMessage}
			caching={true}
			action={formAction}
			{debug}
			{...rest}
		/>
	</div>
{/if}

<style>
	/* Keep fields inside the modal's width: long selected values wrap or
	   truncate instead of widening the form. */
	.modal-example-form :global(form),
	.modal-example-form :global(.multiselect) {
		min-width: 0;
		max-width: 100%;
	}
	.modal-example-form :global(.multiselect ul.selected) {
		min-width: 0;
		flex-wrap: wrap;
	}
	.modal-example-form :global(.multiselect ul.selected > li) {
		max-width: 100%;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.modal-example-form :global(.multiselect ul.options > li) {
		white-space: normal;
		overflow-wrap: anywhere;
	}
</style>
