<script lang="ts">
	import { page } from '$app/state';
	import DeleteConfirmModal from '$lib/components/Modals/DeleteConfirmModal.svelte';
	import PromptConfirmModal from '$lib/components/Modals/PromptConfirmModal.svelte';
	import type { ModelMapEntry } from '$lib/utils/crud';
	import type { urlModel } from '$lib/utils/types';
	import type { SuperValidated } from 'sveltekit-superforms';
	import type { AnyZodObject } from 'zod';

	import { m } from '$paraglide/messages';
	import Anchor from '$lib/components/Anchor/Anchor.svelte';
	import { canPerformAction } from '$lib/utils/access-control';
	import {
		getModalStore,
		type ModalStore,
		type ModalComponent,
		type ModalSettings
	} from '$lib/components/Modals/stores';

	const modalStore: ModalStore = getModalStore();

	interface Props {
		row: Record<string, any>;
		model?: ModelMapEntry;
		detailURL: string;
		editURL?: string;
		disableEdit?: boolean;
		disableView?: boolean;
		deleteForm?: SuperValidated<AnyZodObject> | null;
		URLModel?: urlModel | string;
		identifierField?: string;
		preventDelete?: boolean;
		preventEdit?: boolean;
		baseClass?: string;
		hasBody?: boolean;
		head?: import('svelte').Snippet;
		body?: import('svelte').Snippet;
		tail?: import('svelte').Snippet;
	}

	let {
		row,
		model = undefined,
		detailURL,
		editURL,
		disableEdit = false,
		disableView = false,
		deleteForm = null,
		URLModel,
		identifierField = 'id',
		preventDelete = false,
		preventEdit = false,
		baseClass = 'flex flex-row items-center justify-end gap-1 whitespace-nowrap text-base',
		hasBody = false,
		head,
		body,
		tail
	}: Props = $props();

	function stopPropagation(event: Event): void {
		event.stopPropagation();
	}

	function modalConfirmDelete(
		id: string,
		row: { [key: string]: string | number | boolean | null }
	): void {
		const modalComponent: ModalComponent = {
			ref: DeleteConfirmModal,
			props: {
				_form: deleteForm,
				id: id,
				debug: false,
				URLModel: URLModel
			}
		};
		const name =
			URLModel === 'users' && row.first_name
				? `${row.first_name} ${row.last_name} (${row.email})`
				: (row.name ?? row.meta.str ?? Object.values(row)[0]);
		const body =
			URLModel === 'users'
				? m.deleteUserMessage({ name: name })
				: m.deleteModalMessage({ name: name });
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.deleteModalTitle(),
			body: body
		};
		modalStore.trigger(modal);
	}

	function promptModalConfirmDelete(
		id: string,
		row: { [key: string]: string | number | boolean | null }
	): void {
		const modalComponent: ModalComponent = {
			ref: PromptConfirmModal,
			props: {
				_form: deleteForm,
				id: id,
				debug: false,
				URLModel: URLModel,
				formAction: '?/delete'
			}
		};
		const name =
			URLModel === 'users' && row.first_name
				? `${row.first_name} ${row.last_name} (${row.email})`
				: (row.name ?? Object.values(row)[0]);
		const body =
			URLModel === 'users'
				? m.deleteUserMessage({ name: name as string })
				: m.deleteModalMessage({ name: name as string });
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.deleteModalTitle(),
			body: body
		};
		modalStore.trigger(modal);
	}

	const user = page.data.user;

	let canDeleteObject = $derived(
		!preventDelete &&
			(model
				? page.params.id
					? canPerformAction({
							user,
							action: 'delete',
							model: model.name,
							domain:
								model.name === 'folder'
									? row.meta.id
									: (row.meta.folder?.id ?? row.meta.folder ?? user.root_folder_id)
						})
					: Object.hasOwn(user.permissions, `delete_${model.name}`)
				: false)
	);
	let canEditObject = $derived(
		!preventEdit &&
			(model
				? page.params.id
					? canPerformAction({
							user,
							action: 'change',
							model: model.name,
							domain:
								model.name === 'folder'
									? row.meta.id
									: (row.meta.folder?.id ?? row.meta.folder ?? user.root_folder_id)
						})
					: Object.hasOwn(user.permissions, `change_${model.name}`)
				: false)
	);

	let displayDetail = $derived(detailURL && !disableView);
	let displayEdit = $derived(
		canEditObject &&
			!disableEdit &&
			URLModel &&
			!['frameworks', 'risk-matrices', 'ebios-rm'].includes(URLModel) &&
			editURL
	);
	let displayDelete = $derived(canDeleteObject && deleteForm !== null);

	// Row action icon buttons: a quiet square that fills on hover, with a
	// focus ring for keyboard users. Delete turns red only on hover.
	const iconButton =
		'unstyled inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-transparent text-[13px] text-slate-500 transition-colors duration-150 hover:border-slate-200 hover:bg-slate-100 hover:text-[#0A1628] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0077CC]/40';
	const dangerButton =
		'unstyled inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-transparent text-[13px] text-slate-500 transition-colors duration-150 hover:border-red-100 hover:bg-red-50 hover:text-red-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-500/30';
</script>

<span class={baseClass}>
	{@render head?.()}
	{@render body?.()}
	{#if !hasBody}
		{#if displayDetail}
			<Anchor
				breadcrumbAction="push"
				href={detailURL}
				class={iconButton}
				title={m.view()}
				aria-label={m.view()}
				data-testid="tablerow-detail-button"><i class="fa-regular fa-eye"></i></Anchor
			>
		{/if}
		{#if URLModel === 'operating-modes'}
			<Anchor
				breadcrumbAction="push"
				label={m.graph()}
				href={`/operating-modes/${row.meta.id}/graph/`}
				stopPropagation
				class={iconButton}
				title={m.graph()}
				aria-label={m.graph()}
				data-testid="tablerow-edit-button"><i class="fa-solid fa-project-diagram"></i></Anchor
			>
		{/if}
		{#if displayEdit}
			<Anchor
				breadcrumbAction="push"
				label={m.edit()}
				href={editURL}
				stopPropagation
				class={iconButton}
				title={m.edit()}
				aria-label={m.edit()}
				data-testid="tablerow-edit-button"><i class="fa-regular fa-pen-to-square"></i></Anchor
			>
		{/if}
		{#if displayDelete}
			{#if URLModel === 'folders'}
				<button
					onclick={(e) => {
						promptModalConfirmDelete(row.meta[identifierField], row);
						stopPropagation(e);
					}}
					onkeydown={(e) => {
						if (e.key === 'Tab') return;
						modalConfirmDelete(row.meta.id, row);
						stopPropagation(e);
					}}
					type="button"
					class={dangerButton}
					title={m.delete()}
					aria-label={m.delete()}
					data-testid="tablerow-delete-button"><i class="fa-regular fa-trash-can"></i></button
				>
			{:else}
				<button
					onclick={(e) => {
						modalConfirmDelete(row.meta[identifierField], row);
						stopPropagation(e);
					}}
					onkeydown={(e) => {
						if (e.key === 'Tab') return;
						modalConfirmDelete(row.meta.id, row);
						stopPropagation(e);
					}}
					type="button"
					class={dangerButton}
					title={m.delete()}
					aria-label={m.delete()}
					data-testid="tablerow-delete-button"><i class="fa-regular fa-trash-can"></i></button
				>
			{/if}
		{/if}
	{/if}
	{@render tail?.()}
</span>
