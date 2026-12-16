<script lang="ts">
	import AutocompleteSelect from '$lib/components/Forms/AutocompleteSelect.svelte';
	import SuperForm from '$lib/components/Forms/Form.svelte';
	import { goto } from '$lib/utils/breadcrumbs';
	import { getSecureRedirect } from '$lib/utils/helpers';
	import { defaults, superForm, type SuperValidated } from 'sveltekit-superforms';
	import { zod } from 'sveltekit-superforms/adapters';

	import * as m from '$paraglide/messages';
	import TextField from '$lib/components/Forms/TextField.svelte';
	import { quickStartSchema } from '$lib/utils/schemas';
	import { getLocale } from '$paraglide/runtime';
	import { getModalStore, type ModalStore } from '$lib/components/Modals/stores';

	const modalStore: ModalStore = getModalStore();

	interface Props {
		/** Exposes parent props to this component. */
		parent: any;
		invalidateAll?: boolean; // set to false to keep form data using muliple forms on a page
		formAction?: string;
		additionalInitialData?: any;
		suggestions?: { [key: string]: any };
		debug?: boolean;
		[key: string]: any;
	}

	let {
		parent,
		invalidateAll = true,
		formAction = '/quick-start?/create',
		additionalInitialData = {},
		suggestions = {},
		debug = false,
		...rest
	}: Props = $props();

	let closeModal = true;


	const form = defaults(
		{
			risk_matrix: 'urn:intuitem:risk:library:critical_risk_matrix_5x5',
			audit_name: `Quick start audit ${new Date().toLocaleTimeString(getLocale(), { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`,
			risk_assessment_name: `Quick start risk assessment ${new Date().toLocaleTimeString(getLocale(), { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`,
			create_risk_assessment: false
		},
		zod(quickStartSchema)
	);

	const _form = superForm(form, {
		dataType: 'json',
		invalidateAll,
		applyAction: rest.applyAction ?? true,
		resetForm: rest.resetForm ?? false,
		validators: zod(quickStartSchema),
		taintedMessage: m.taintedFormMessage(),
		validationMethod: 'auto',
		onUpdated: async ({ form }) => {
			if (form.valid && form.message?.redirect) {
				// Close modal first, then redirect
				modalStore.close();
				goto(getSecureRedirect(form.message.redirect));
			}
		}
	});
</script>

{#if $modalStore[0]}
	<!-- Fixed, responsive width so the dialog no longer resizes with the
	     selected framework's name or overflows small screens. -->
	<div
		class="wgrc-modal flex w-[min(94vw,36rem)] max-h-[calc(100dvh-2rem)] flex-col text-start"
		data-testid="quick-start-modal"
	>
		<header class="flex items-start gap-4 border-b border-gray-200 px-6 py-5">
			<div class="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-[#0077CC]/10">
				<i class="fa-solid fa-clipboard-check text-[#0064B0]"></i>
			</div>
			<div class="min-w-0 flex-1">
				<h2 class="text-lg font-semibold leading-7 text-[#0A1628]" data-testid="modal-title">
					{$modalStore[0].title ?? m.startAudit()}
				</h2>
				<p class="mt-0.5 text-sm leading-5 text-gray-500">{m.startAuditSubtitle()}</p>
			</div>
			<button
				type="button"
				class="-me-2 -mt-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-700"
				aria-label={m.close()}
				title={m.close()}
				onclick={parent.onClose}
			>
				<i class="fa-solid fa-xmark text-lg"></i>
			</button>
		</header>
		<SuperForm
			class="flex min-h-0 flex-1 flex-col"
			dataType="json"
			enctype="application/x-www-form-urlencoded"
			data={form}
			{_form}
			{invalidateAll}
			validators={zod(quickStartSchema)}
			action={formAction}
			{...rest}
		>
			{#snippet children({ form, data, initialData, delayed })}
				<div class="space-y-5 px-6 py-5">
					<AutocompleteSelect
						{form}
						field="framework"
						label={m.framework()}
						optionsEndpoint="frameworks"
						optionsLabelField="name"
						optionsValueField="id"
						additionalMultiselectOptions={{
							liOptionClass: 'whitespace-normal break-words'
						}}
					/>
					<TextField {form} field="audit_name" label={m.auditName()} />
				</div>
				<footer
					class="flex flex-col-reverse gap-2 rounded-b-[inherit] border-t border-gray-200 bg-gray-50 px-6 py-4 sm:flex-row sm:justify-end"
				>
					<button
						class="wgrc-btn wgrc-btn-secondary"
						data-testid="cancel-button"
						type="button"
						disabled={delayed}
						onclick={(event) => {
							parent.onClose(event);
						}}>{m.cancel()}</button
					>
					<button
						class="wgrc-btn wgrc-btn-primary min-w-[9rem]"
						data-testid="save-button"
						type="submit"
						disabled={delayed}
					>
						{#if delayed}
							<i class="fa-solid fa-spinner fa-spin"></i>
						{:else}
							<i class="fa-solid fa-play text-xs rtl:rotate-180"></i>
						{/if}
						{m.startAudit()}
					</button>
				</footer>
			{/snippet}
		</SuperForm>
	</div>
{/if}
