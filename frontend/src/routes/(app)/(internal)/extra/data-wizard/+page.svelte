<script lang="ts">
	import { enhance } from '$app/forms';
	import { page } from '$app/state';
	import { m } from '$paraglide/messages';
	import type { PageData } from './$types';

	import PromptConfirmModal from '$lib/components/Modals/PromptConfirmModal.svelte';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '$lib/components/Modals/stores.js';
	import FolderTreeSelect from '$lib/components/Forms/FolderTreeSelect.svelte';
	import AutocompleteSelect from '$lib/components/Forms/AutocompleteSelect.svelte';
	import ImportResults from '$lib/components/DataWizard/ImportResults.svelte';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';

	interface Props {
		data: PageData;
		form: any;
	}

	let { data, form }: Props = $props();

	const modalStore: ModalStore = getModalStore();

	let formElement: HTMLFormElement | null = $state(null);
	let fileInputRef: HTMLInputElement | null = $state(null);
	let files: FileList | null = $state(null); // Fixed: Changed from HTMLInputElement to FileList
	let selectedModel = $state('Asset'); // Default selection
	let searchQuery = $state('');
	let showModelDropdown = $state(false);
	let searchInputRef: HTMLInputElement | null = $state(null);
	let onConflict = $state('stop');

	// SPA form backing the scope pickers; each renders its own name={field} hidden
	// input, so the values post with the upload form.
	const scopeSchema = z.object({
		folder: z.string().nullish(),
		perimeter: z.string().nullish(),
		framework: z.string().nullish(),
		matrix: z.string().nullish(),
		target: z.string().nullish()
	});
	const scopeForm = superForm(
		defaults(
			{ folder: null, perimeter: null, framework: null, matrix: null, target: null },
			zod(scopeSchema)
		),
		{ dataType: 'json', taintedMessage: false, validators: zod(scopeSchema), SPA: true }
	);
	const scope = scopeForm.form;

	// Composite models: perimeter optional, domain derived from it when set.
	const ASSESSMENT_MODELS = [
		'ComplianceAssessment',
		'CyFunAssessment',
		'RiskAssessment',
		'FindingsAssessment',
		'BusinessImpactAnalysis'
	];

	// Models offering an explicit "update existing" target, mapped to their list
	// endpoint. BIA is excluded: it already reconciles by name on import.
	const TARGET_ENDPOINTS: Record<string, string> = {
		ComplianceAssessment: 'compliance-assessments',
		RiskAssessment: 'risk-assessments',
		FindingsAssessment: 'findings-assessments'
	};

	// Model configuration
	const modelOptions = [
		{ id: 'Asset', label: m.assets(), description: '' },
		{ id: 'User', label: m.users(), description: '' },
		{ id: 'AppliedControl', label: m.appliedControls(), description: '' },
		{ id: 'Policy', label: m.policies(), description: '' },
		{ id: 'Evidence', label: m.evidences(), description: m.dataWizardEvidenceDescription() },
		{ id: 'Folder', label: m.domains(), description: '' },
		{ id: 'Perimeter', label: m.perimeters(), description: '' },
		{ id: 'ComplianceAssessment', label: m.complianceAssessment(), description: '' },
		{
			id: 'CyFunAssessment',
			label: m.cyFunAssessment(),
			description: m.dataWizardCyFunDescription()
		},
		{
			id: 'BusinessImpactAnalysis',
			label: m.businessImpactAnalysis(),
			description: m.businessImpactAnalysisDescription()
		},
		{
			id: 'FindingsAssessment',
			label: m.findingsAssessment(),
			description: m.dataWizardFindingsAssessmentDescription()
		},
		{
			id: 'RiskAssessment',
			label: m.riskAssessment(),
			description: m.dataWizardRiskAssessmentDescription()
		},
		{
			id: 'ElementaryAction',
			label: m.elementaryActions(),
			description: m.dataWizardElementaryActionDescription()
		},
		{ id: 'Vulnerability', label: m.vulnerabilities(), description: '' },
		{ id: 'ReferenceControl', label: m.referenceControls(), description: '' },
		{ id: 'Threat', label: m.threats(), description: '' },
		{
			id: 'Processing',
			label: m.processings(),
			description: m.dataWizardProcessingDescription()
		},
		{ id: 'SecurityException', label: m.securityExceptions(), description: '' },
		{ id: 'Incident', label: m.incidents(), description: '' },
		{
			id: 'TPRM',
			label: m.thirdPartyCategory(),
			description: m.thirdPartiesImportHelpText()
		},
		{
			id: 'TaskTemplate',
			label: m.taskTemplates(),
			description: m.taskTemplatesDescription()
		}
	];

	// Models with a downloadable xlsx template served by the backend
	// (data_wizard IMPORT_TEMPLATES). The others depend on a framework or an
	// external tool export, so only the docs link applies.
	const TEMPLATE_MODELS = new Set([
		'Asset',
		'AppliedControl',
		'Perimeter',
		'User',
		'ElementaryAction',
		'ReferenceControl',
		'Threat',
		'Folder',
		'SecurityException',
		'Incident',
		'Policy',
		'Vulnerability',
		'Processing',
		'TPRM',
		'Evidence',
		'FindingsAssessment',
		'RiskAssessment',
		'BusinessImpactAnalysis',
		'TaskTemplate'
	]);

	// Per-model accepted file extensions. Most importers consume Excel.
	const CSV_CAPABLE_MODELS = new Set(['TaskTemplate', 'Processing']);
	function extensionsFor(modelId: string): string[] {
		if (CSV_CAPABLE_MODELS.has(modelId)) return ['.xls', '.xlsx', '.csv'];
		return ['.xls', '.xlsx'];
	}

	function modalConfirm(): void {
		const modalComponent: ModalComponent = {
			ref: PromptConfirmModal
		};

		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: 'Caution',
			body: 'The following will create multiple objects in batch mode and possibly on different domains. This operation cannot be undone and you will need to do the clean up in case of an issue.',
			response: (r: boolean) => {
				if (r) formElement?.requestSubmit();
			}
		};

		// Fixed: Check for files instead of file
		if (files && files.length > 0) {
			modalStore.trigger(modal);
		}
	}

	// Assessment domain is derived from the perimeter; with none picked the user
	// selects a fallback domain directly.
	let isDomainDisabled = $derived(
		selectedModel === 'User' ||
			selectedModel === 'Folder' ||
			(ASSESSMENT_MODELS.includes(selectedModel) && !!$scope.perimeter)
	);

	let isFrameworkDisabled = $derived(selectedModel !== 'ComplianceAssessment');

	let isMatrixDisabled = $derived(
		selectedModel !== 'RiskAssessment' && selectedModel !== 'BusinessImpactAnalysis'
	);

	// Models that don't need perimeter selection
	const modelsWithoutPerimeter = [
		'Folder',
		'User',
		'Asset',
		'AppliedControl',
		'Policy',
		'Perimeter',
		'ElementaryAction',
		'ReferenceControl',
		'Threat',
		'Processing',
		'SecurityException',
		'Incident',
		'TPRM',
		'TaskTemplate',
		'Vulnerability'
	];

	// Determine if perimeter selection should be disabled
	let isPerimeterDisabled = $derived(modelsWithoutPerimeter.includes(selectedModel));

	let targetEndpoint = $derived(TARGET_ENDPOINTS[selectedModel]);
	let isTargetEnabled = $derived(!!targetEndpoint);

	// Scope required to create a NEW assessment. A chosen target reuses the
	// existing container's framework/matrix, so neither is needed then.
	let isScopeIncomplete = $derived(
		!$scope.target &&
			((selectedModel === 'RiskAssessment' && !$scope.matrix) ||
				(selectedModel === 'ComplianceAssessment' && !$scope.framework))
	);

	// Fixed: Check files correctly
	let uploadButtonStyles = $derived(files && files.length > 0 ? '' : 'chip-disabled');

	// Helper to check if the form has been processed (form action has run)
	let formSubmitted = $derived(form !== null && form !== undefined);

	let authorizedExtensions = $derived(extensionsFor(selectedModel));

	$effect(() => {
		selectedModel;
		files = null;
		// Model-specific scope is no longer valid; keep the chosen domain.
		scope.update((v) => ({ ...v, perimeter: null, framework: null, matrix: null, target: null }));
		if (fileInputRef) fileInputRef.value = '';
	});

	// Filter models based on search query
	let filteredModels = $derived(
		searchQuery.length > 0
			? modelOptions.filter(
					(model) =>
						model.label.toLowerCase().includes(searchQuery.toLowerCase()) ||
						model.description.toLowerCase().includes(searchQuery.toLowerCase())
				)
			: modelOptions
	);

	// Get currently selected model info
	let selectedModelInfo = $derived(modelOptions.find((m) => m.id === selectedModel));

	// Close dropdown when clicking outside
	function handleClickOutside(e: any) {
		if (!e.target.closest('[data-model-selector]')) {
			showModelDropdown = false;
		}
	}

	// Focus search input when dropdown opens
	$effect(() => {
		if (showModelDropdown && searchInputRef) {
			searchInputRef.focus();
		}
	});
</script>

<div class="dw grid grid-cols-1 gap-6 lg:grid-cols-4" onclick={handleClickOutside}>
	<!-- ═════════════ Import form ═════════════ -->
	<div class="wgrc-card lg:col-span-2 !p-0">
		<form enctype="multipart/form-data" method="post" use:enhance bind:this={formElement}>
			<!-- Header -->
			<header class="flex items-center gap-3 border-b border-[var(--border-default)] px-6 py-5">
				<span class="dw-icon-tile"><i class="fa-solid fa-file-import"></i></span>
				<div class="min-w-0 flex-1">
					<h2 class="wgrc-card-title">{m.dataWizardLoadData()}</h2>
				</div>
			</header>

			<!-- How it works -->
			<ol class="dw-steps grid grid-cols-2 gap-2 border-b border-[var(--border-default)] bg-[var(--surface-sunken)] px-6 py-4 sm:grid-cols-4">
				<li><span class="dw-step-num">1</span>{m.dataWizardSelectFile()}</li>
				<li><span class="dw-step-num">2</span>{m.dataWizardChooseModel()}</li>
				<li><span class="dw-step-num">3</span>{m.dataWizardSelectScope()}</li>
				<li><span class="dw-step-num">4</span>{m.dataWizardClickUpload()}</li>
			</ol>

			<div class="space-y-6 px-6 py-6">
				<!-- 1 · File -->
				<section class="space-y-2">
					<h3 class="dw-section-title"><span class="dw-step-num">1</span>{m.dataWizardSelectFile()}</h3>
					<input
						id="file"
						type="file"
						name="file"
						bind:this={fileInputRef}
						accept={authorizedExtensions.join(',')}
						required
						bind:files
						class="sr-only"
					/>
					<label for="file" class="dw-dropzone" class:dw-dropzone-filled={files && files.length > 0}>
						{#if files && files.length > 0}
							<span class="dw-file-icon"><i class="fa-regular fa-file-excel"></i></span>
							<span class="min-w-0 flex-1 text-start">
								<span class="block truncate text-sm font-semibold text-[var(--text-primary)]">{files[0].name}</span>
								<span class="block text-xs text-[var(--text-muted)]">
									{(files[0].size / 1024 / 1024).toFixed(2)} MB
								</span>
							</span>
							<i class="fa-solid fa-circle-check shrink-0 text-lg text-[var(--status-success-text)]"></i>
						{:else}
							<span class="dw-file-icon dw-file-icon-empty"><i class="fa-solid fa-cloud-arrow-up"></i></span>
							<span class="text-center">
								<span class="block text-sm font-semibold text-[var(--text-link)]">{m.clickToUpload()}</span>
								<span class="block text-xs text-[var(--text-muted)]">
									{m.fileAcceptOnly({ extensions: authorizedExtensions.join(', ') })}
								</span>
							</span>
						{/if}
					</label>
				</section>

				<!-- 2 · Object -->
				<section class="space-y-2">
					<h3 class="dw-section-title"><span class="dw-step-num">2</span>{m.object()}</h3>
					<p class="wgrc-help">{m.dataWizardChooseModel()}</p>

					<div class="relative" data-model-selector="true">
						<button
							type="button"
							onclick={() => (showModelDropdown = !showModelDropdown)}
							class="dw-select"
							aria-haspopup="listbox"
							aria-expanded={showModelDropdown}
						>
							<span class="min-w-0 flex-1 text-start">
								{#if selectedModelInfo}
									<span class="block truncate text-sm font-semibold text-[var(--text-primary)]">
										{selectedModelInfo.label}
									</span>
									{#if selectedModelInfo.description}
										<span class="block truncate text-xs text-[var(--text-muted)]">
											{selectedModelInfo.description}
										</span>
									{/if}
								{/if}
							</span>
							<i
								class="fa-solid fa-chevron-down text-xs text-[var(--text-muted)] transition-transform {showModelDropdown
									? 'rotate-180'
									: ''}"
							></i>
						</button>

						{#if showModelDropdown}
							<div class="dw-menu" onclick={(e) => e.stopPropagation()} role="listbox">
								<div class="sticky top-0 border-b border-[var(--border-subtle)] bg-white p-2">
									<div class="relative">
										<i
											class="fa-solid fa-magnifying-glass pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-xs text-[var(--text-muted)]"
										></i>
										<input
											type="text"
											placeholder={m.searchPlaceholder()}
											bind:this={searchInputRef}
											bind:value={searchQuery}
											autofocus
											class="wgrc-input !ps-8"
										/>
									</div>
								</div>
								<div class="max-h-80 overflow-y-auto p-1">
									{#if filteredModels.length > 0}
										{#each filteredModels as model (model.id)}
											<button
												type="button"
												role="option"
												aria-selected={model.id === selectedModel}
												onclick={() => {
													selectedModel = model.id;
													showModelDropdown = false;
													searchQuery = '';
												}}
												class="dw-option"
											>
												<span class="min-w-0 flex-1 text-start">
													<span class="block text-sm font-medium">{model.label}</span>
													{#if model.description}
														<span class="mt-0.5 block text-xs text-[var(--text-muted)]">{model.description}</span>
													{/if}
												</span>
												{#if model.id === selectedModel}
													<i class="fa-solid fa-check mt-0.5 text-sm text-[var(--action-600)]"></i>
												{/if}
											</button>
										{/each}
									{:else}
										<p class="px-4 py-8 text-center text-sm text-[var(--text-muted)]">
											{m.noResultsFound?.() ?? 'No results found'}
										</p>
									{/if}
								</div>
							</div>
						{/if}

						<!-- Hidden select for form submission -->
						<select name="model" bind:value={selectedModel} class="sr-only">
							{#each modelOptions as model}
								<option value={model.id}>{model.label}</option>
							{/each}
						</select>
					</div>

					{#if selectedModelInfo?.description}
						<div class="dw-note">
							<i class="fa-solid fa-circle-info mt-0.5"></i>
							<p>{selectedModelInfo.description}</p>
						</div>
					{/if}

					{#if TEMPLATE_MODELS.has(selectedModel)}
						<a
							class="wgrc-btn wgrc-btn-secondary wgrc-btn-sm mt-1"
							href={`/extra/data-wizard/template/${selectedModel}`}
							download
						>
							<i class="fa-solid fa-download text-xs"></i>
							{m.dataWizardDownloadTemplate()}
						</a>
					{:else if selectedModel === 'ComplianceAssessment' && $scope.framework}
						<!-- Audit templates are framework-specific: reuse the catalog's generated file -->
						<a
							class="wgrc-btn wgrc-btn-secondary wgrc-btn-sm mt-1"
							href={`/frameworks/${$scope.framework}/excel-template`}
							download
						>
							<i class="fa-solid fa-download text-xs"></i>
							{m.dataWizardDownloadTemplate()}
						</a>
					{/if}
				</section>

				<!-- 3 · On conflict -->
				<section class="space-y-2">
					<h3 class="dw-section-title"><span class="dw-step-num">3</span>{m.dataWizardOnConflict()}</h3>
					<div class="grid grid-cols-1 gap-2 sm:grid-cols-3">
						{#each [{ value: 'stop', icon: 'fa-hand', label: m.dataWizardOnConflictStop(), desc: m.dataWizardOnConflictStopDescription() }, { value: 'skip', icon: 'fa-forward', label: m.dataWizardOnConflictSkip(), desc: m.dataWizardOnConflictSkipDescription() }, { value: 'update', icon: 'fa-arrows-rotate', label: m.dataWizardOnConflictUpdate(), desc: m.dataWizardOnConflictUpdateDescription() }] as opt (opt.value)}
							<label class="dw-choice" class:dw-choice-active={onConflict === opt.value}>
								<input type="radio" name="onConflictRadio" value={opt.value} bind:group={onConflict} class="sr-only" />
								<span class="flex items-center gap-2 text-sm font-semibold">
									<i class="fa-solid {opt.icon} text-xs"></i>{opt.label}
								</span>
								<span class="mt-1 block text-xs text-[var(--text-muted)]">{opt.desc}</span>
							</label>
						{/each}
					</div>
					<input type="hidden" name="onConflict" value={onConflict} />
				</section>

				<!-- 4 · Scope -->
				<section class="space-y-3">
					<h3 class="dw-section-title"><span class="dw-step-num">4</span>{m.dataWizardSelectScope()}</h3>

					{#if !isDomainDisabled}
						<FolderTreeSelect form={scopeForm} field="folder" nullable label={m.dataWizardSelectFallbackDomain()} />
					{:else}
						<div class="wgrc-field">
							<span class="wgrc-label">{m.dataWizardSelectFallbackDomain()}</span>
							<div class="dw-readonly">
								<i class="fa-solid fa-wand-magic-sparkles text-xs"></i>{m.automatic?.() ?? 'Automatic'}
							</div>
						</div>
					{/if}

					{#if !isPerimeterDisabled}
						<AutocompleteSelect
							form={scopeForm}
							field="perimeter"
							optionsEndpoint="perimeters"
							optionsExtraFields={[['folder', 'str']]}
							nullable
							label={m.dataWizardSelectPerimeter()}
						/>
					{/if}

					{#if !isFrameworkDisabled}
						<AutocompleteSelect
							form={scopeForm}
							field="framework"
							optionsEndpoint="frameworks"
							mandatory={!$scope.target}
							label={m.dataWizardSelectFramework()}
						/>
					{/if}

					{#if !isMatrixDisabled}
						<AutocompleteSelect
							form={scopeForm}
							field="matrix"
							optionsEndpoint="risk-matrices"
							mandatory={selectedModel === 'RiskAssessment' && !$scope.target}
							label={m.dataWizardSelectRiskMatrix()}
						/>
					{/if}

					{#if isTargetEnabled}
						{#key selectedModel}
							<div>
								<AutocompleteSelect
									form={scopeForm}
									field="target"
									optionsEndpoint={targetEndpoint}
									optionsExtraFields={[['folder', 'str']]}
									nullable
									label={m.dataWizardUpdateExisting?.() ?? 'Update existing assessment'}
								/>
								<p class="wgrc-help mt-1">
									{m.dataWizardUpdateExistingHint?.() ??
										'Leave empty to create a fresh assessment. Pick an existing one to reconcile the imported rows into it; the conflict strategy then applies to its children.'}
								</p>
							</div>
						{/key}
					{/if}
				</section>
			</div>

			<!-- Upload -->
			<footer class="border-t border-[var(--border-default)] bg-[var(--surface-sunken)] px-6 py-4">
				<button
					class="wgrc-btn wgrc-btn-primary wgrc-btn-lg w-full {uploadButtonStyles}"
					type="button"
					disabled={!files || files.length === 0 || isScopeIncomplete}
					onclick={modalConfirm}
				>
					<i class="fa-solid fa-cloud-arrow-up"></i>
					{m.upload()}
				</button>
			</footer>
		</form>
	</div>

	<!-- ═════════════ Results ═════════════ -->
	<div class="wgrc-card lg:col-span-2 !p-0 self-start lg:sticky lg:top-4">
		<header class="flex items-center gap-3 border-b border-[var(--border-default)] px-6 py-5">
			<span class="dw-icon-tile"><i class="fa-solid fa-list-check"></i></span>
			<h2 class="wgrc-card-title">{m.dataWizardParsingResults()}</h2>
		</header>
		<div class="px-6 py-5">
			{#if formSubmitted}
				<ImportResults
					success={!!form?.success}
					errorLabel={form?.error
						? typeof m[form.error] === 'function'
							? m[form.error]()
							: form.error
						: undefined}
					message={form?.message}
					results={form?.results}
				/>
			{:else}
				<div class="flex flex-col items-center justify-center py-14 text-center">
					<span class="dw-empty-icon"><i class="fa-regular fa-file-lines"></i></span>
					<p class="mt-3 text-sm text-[var(--text-muted)]">{m.dataWizardClickUpload()}</p>
				</div>
			{/if}
		</div>
	</div>
</div>

<style>
	.dw-icon-tile {
		display: inline-flex;
		height: 2.5rem;
		width: 2.5rem;
		flex-shrink: 0;
		align-items: center;
		justify-content: center;
		border-radius: var(--radius-card);
		background: var(--action-50);
		color: var(--text-link);
	}

	.dw-steps li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		font-size: 12px;
		line-height: 16px;
		color: var(--text-secondary);
	}
	.dw-step-num {
		display: inline-flex;
		height: 1.25rem;
		min-width: 1.25rem;
		flex-shrink: 0;
		align-items: center;
		justify-content: center;
		border-radius: var(--radius-pill);
		background: var(--brand-navy-900);
		color: var(--text-on-brand);
		font-size: 11px;
		font-weight: 700;
	}
	.dw-section-title {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		font-size: 14px;
		line-height: 20px;
		font-weight: 700;
		color: var(--text-primary);
	}

	.dw-dropzone {
		display: flex;
		cursor: pointer;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: var(--space-2);
		border: 1.5px dashed var(--border-strong);
		border-radius: var(--radius-card);
		background: var(--surface-sunken);
		padding: var(--space-6);
		transition:
			border-color 0.15s ease,
			background-color 0.15s ease;
	}
	.dw-dropzone:hover {
		border-color: var(--action-600);
		background: var(--action-50);
	}
	.dw-dropzone-filled {
		flex-direction: row;
		border-style: solid;
		border-color: var(--action-600);
		background: var(--action-50);
		padding: var(--space-4);
	}
	.dw-file-icon {
		display: inline-flex;
		height: 2.75rem;
		width: 2.75rem;
		flex-shrink: 0;
		align-items: center;
		justify-content: center;
		border-radius: var(--radius-card);
		background: var(--surface-card);
		color: var(--status-success-text);
		font-size: 1.25rem;
		box-shadow: inset 0 0 0 1px var(--border-default);
	}
	.dw-file-icon-empty {
		color: var(--text-link);
	}

	.dw-select {
		display: flex;
		width: 100%;
		min-height: 44px;
		align-items: center;
		gap: var(--space-3);
		border: 1px solid var(--border-strong);
		border-radius: var(--radius-control);
		background: var(--surface-card);
		padding: var(--space-2) var(--space-3);
		transition:
			border-color 0.15s ease,
			box-shadow 0.15s ease;
	}
	.dw-select:hover {
		border-color: var(--action-600);
	}
	.dw-select:focus-visible,
	.dw-select[aria-expanded='true'] {
		outline: none;
		border-color: var(--action-600);
		box-shadow: var(--focus-ring-input);
	}
	.dw-menu {
		position: absolute;
		z-index: 50;
		margin-top: var(--space-2);
		width: 100%;
		overflow: hidden;
		border: 1px solid var(--border-default);
		border-radius: var(--radius-card);
		background: var(--surface-card);
		box-shadow: var(--shadow-raised);
	}
	.dw-option {
		display: flex;
		width: 100%;
		align-items: flex-start;
		gap: var(--space-3);
		border-radius: var(--radius-control);
		padding: var(--space-2) var(--space-3);
		color: var(--text-primary);
		transition: background-color 0.12s ease;
	}
	.dw-option:hover {
		background: var(--surface-sunken);
	}
	.dw-option[aria-selected='true'] {
		background: var(--action-50);
		color: var(--action-700);
	}

	.dw-note {
		display: flex;
		gap: var(--space-2);
		border-radius: var(--radius-control);
		background: var(--status-info-bg);
		padding: var(--space-3);
		font-size: 12px;
		line-height: 18px;
		color: var(--status-info-text);
	}

	.dw-choice {
		display: block;
		cursor: pointer;
		border: 1px solid var(--border-strong);
		border-radius: var(--radius-control);
		background: var(--surface-card);
		padding: var(--space-3);
		color: var(--text-primary);
		transition:
			border-color 0.15s ease,
			background-color 0.15s ease;
	}
	.dw-choice:hover {
		border-color: var(--action-600);
	}
	.dw-choice:focus-within {
		box-shadow: var(--focus-ring-input);
	}
	.dw-choice-active {
		border: 1.5px solid var(--action-600);
		background: var(--action-50);
		color: var(--action-700);
	}

	.dw-readonly {
		display: flex;
		min-height: 36px;
		align-items: center;
		gap: var(--space-2);
		border: 1px solid var(--border-default);
		border-radius: var(--radius-control);
		background: var(--surface-sunken);
		padding: 0 var(--space-3);
		font-size: 14px;
		color: var(--text-muted);
	}

	.dw-empty-icon {
		display: inline-flex;
		height: 3.5rem;
		width: 3.5rem;
		align-items: center;
		justify-content: center;
		border-radius: 1rem;
		background: var(--surface-sunken);
		color: var(--text-disabled);
		font-size: 1.5rem;
		box-shadow: inset 0 0 0 1px var(--border-default);
	}
</style>
