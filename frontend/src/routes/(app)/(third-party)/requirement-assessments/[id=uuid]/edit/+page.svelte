<script lang="ts">
	import { safeTranslate } from '$lib/utils/i18n';
	import { FindingSchema, RequirementAssessmentSchema } from '$lib/utils/schemas';
	import type { z } from 'zod';
	import { getModelInfo } from '$lib/utils/crud';
	import { canPerformActionOnObject } from '$lib/utils/access-control';
	import { getFlash } from 'sveltekit-flash-message';
	import type { ActionData, PageData } from './$types';

	import { page } from '$app/state';
	import { page as pageStore } from '$app/stores';
	import AutocompleteSelect from '$lib/components/Forms/AutocompleteSelect.svelte';
	import SuperForm from '$lib/components/Forms/Form.svelte';
	import HiddenInput from '$lib/components/Forms/HiddenInput.svelte';
	import Score from '$lib/components/Forms/Score.svelte';
	import Select from '$lib/components/Forms/Select.svelte';
	import MarkdownField from '$lib/components/Forms/MarkdownField.svelte';
	import CreateModal from '$lib/components/Modals/CreateModal.svelte';
	import DraftEvidenceButton from '$lib/components/DocumentEditor/DraftEvidenceButton.svelte';
	import ModelTable from '$lib/components/ModelTable/ModelTable.svelte';
	import { getSecureRedirect, isQuestionVisible } from '$lib/utils/helpers';
	import { ProgressRing, Tabs } from '@skeletonlabs/skeleton-svelte';

	import { complianceResultColorMap } from '$lib/utils/constants';
	import { deserialize } from '$app/forms';
	import { hideSuggestions } from '$lib/utils/stores';
	import { m } from '$paraglide/messages';
	import { getLocale } from '$paraglide/runtime';
	import { formatDateOrDateTime } from '$lib/utils/datetime';
	import { countMasked } from '$lib/utils/related-visibility';

	import List from '$lib/components/List/List.svelte';
	import ConfirmModal from '$lib/components/Modals/ConfirmModal.svelte';
	import ConvertGapToFindingModal, {
		type GapFindingPrefill
	} from '$lib/components/Modals/ConvertGapToFindingModal.svelte';
	import {
		activeAiAnalysisJob,
		acknowledgeReportOpened,
		attachAnalysisPanel,
		startAiAnalysisJob
	} from '$lib/components/AiAnalysis/aiAnalysisJobs';
	import { zod } from 'sveltekit-superforms/adapters';
	import Checkbox from '$lib/components/Forms/Checkbox.svelte';
	import { defaults, superForm } from 'sveltekit-superforms';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '$lib/components/Modals/stores';
	import MarkdownRenderer from '$lib/components/MarkdownRenderer.svelte';
	import { fade, fly } from 'svelte/transition';
	import {
		computeRequirementScoreAndResult,
		formatScoreValue,
		displayScoreColor
	} from '$lib/utils/helpers';

	import { invalidateAll } from '$app/navigation';
	import { get } from 'svelte/store';
	import { tick } from 'svelte';

	interface Props {
		data: PageData;
		form: ActionData;
		[key: string]: any;
	}

	let { data, form, ...rest }: Props = $props();

	const threats = data.requirementAssessment.requirement.associated_threats ?? [];
	const reference_controls =
		data.requirementAssessment.requirement.associated_reference_controls ?? [];
	const annotation = data.requirement.annotation;
	const typical_evidence = data.requirement.typical_evidence;
	const typicalEvidenceLines = typical_evidence ? typical_evidence.split('\n') : [];

	const raw_admin_notes = data.requirement.admin_notes;

	// Muraji admin notes can be:
	//   1. a list of strings (legacy)
	//   2. a list of objects with { text, content_ar?, content_en?, excluded?, included_in_ai_scope? }
	//   3. a dict whose values are strings (legacy)
	//   4. a multiline string (legacy)
	// Prefer localized content (ar → en → text) and skip items marked excluded
	// or outside AI scope.
	function extractAdminNoteText(item: unknown): string | null {
		if (typeof item === 'string') {
			const trimmed = item.trim();
			return trimmed.length > 0 ? trimmed : null;
		}
		if (item && typeof item === 'object') {
			const obj = item as Record<string, unknown>;
			if (obj.excluded === true || obj.included_in_ai_scope === false) return null;
			const pick = (v: unknown) => (typeof v === 'string' && v.trim().length > 0 ? v.trim() : null);
			return pick(obj.content_ar) ?? pick(obj.content_en) ?? pick(obj.text) ?? null;
		}
		return null;
	}

	const adminNotesLines: string[] = Array.isArray(raw_admin_notes)
		? (raw_admin_notes.map(extractAdminNoteText).filter((v): v is string => v !== null))
		: raw_admin_notes && typeof raw_admin_notes === 'object'
			? (Object.values(raw_admin_notes)
					.map(extractAdminNoteText)
					.filter((v): v is string => v !== null))
			: typeof raw_admin_notes === 'string' && raw_admin_notes.trim().length > 0
				? raw_admin_notes.split('\n').filter((n) => n.trim().length > 0)
				: [];
	const has_admin_notes = adminNotesLines.length > 0;

	const has_threats = threats.length > 0;
	const has_reference_controls = reference_controls.length > 0;

	// Map implementation group ref_ids to their display names
	const implementationGroupsDefinition =
		data.requirementAssessment.compliance_assessment.framework?.implementation_groups_definition ??
		[];

	function getImplementationGroupName(refId: string): string {
		return implementationGroupsDefinition.find((g) => g.ref_id === refId)?.name ?? refId;
	}

	function cancel(): void {
		var currentUrl = window.location.href;
		var url = new URL(currentUrl);
		var nextValue = getSecureRedirect(url.searchParams.get('next'));
		if (nextValue) window.location.href = nextValue;
	}

	const complianceAssessmentURL = `/compliance-assessments/${data.requirementAssessment.compliance_assessment.id}`;
	const schema = RequirementAssessmentSchema;

	const modalStore: ModalStore = getModalStore();

	function modalMeasureCreateForm(): void {
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: data.measureCreateForm,
				formAction: '?/createAppliedControl',
				model: data.measureModel,
				debug: false,
				invalidateAll: false,
				origin: 'requirement-assessments',
				suggestions: { reference_control: reference_controls }
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + data.measureModel.localName)
		};
		modalStore.trigger(modal);
	}

	function modalEvidenceCreateForm(): void {
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: data.evidenceCreateForm,
				formAction: '?/createEvidence',
				model: data.evidenceModel,
				invalidateAll: false,
				debug: false
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + data.evidenceModel.localName)
		};
		modalStore.trigger(modal);
	}

	// Off by default: only teams who work this way see the button.
	const canRaiseFinding = $derived(
		!!page.data?.featureflags?.findings_from_requirements &&
			canPerformActionOnObject({
				user: page.data.user,
				action: 'add',
				model: 'finding',
				object: data.requirementAssessment
			})
	);
	// Picking an existing finding edits that finding, so it needs change rather than add.
	const canBindFinding = $derived(
		!!page.data?.featureflags?.findings_from_requirements &&
			canPerformActionOnObject({
				user: page.data.user,
				action: 'change',
				model: 'finding',
				object: data.requirementAssessment
			})
	);
	const showFindings = $derived(
		(canRaiseFinding || canBindFinding) && !page.data.user.is_third_party
	);

	const flash = getFlash(pageStore);

	async function modalFindingCreateForm(
		prefill: Partial<z.infer<typeof FindingSchema>> = {}
	): Promise<void> {
		// The audit's binder is created on first use, so the finding has somewhere to live
		// and the audit gets its findings list for free.
		const res = await fetch(
			`/requirement-assessments/${data.requirementAssessment.id}/findings-binder`,
			{ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }
		);
		if (!res.ok) {
			// Never fail silently: a missing route or a permission refusal both land here.
			flash.set({ type: 'error', message: `${m.anErrorOccurred()} (${res.status})` });
			return;
		}
		const binder = await res.json();

		const findingModel = getModelInfo('findings');
		// The requirement's controls, including any picked but not yet saved, are the
		// ones a finding on it is about.
		const requirementControls = ($formStore.applied_controls ?? []).filter(
			(id: unknown) => typeof id === 'string'
		);
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: defaults(
					{
						applied_controls: requirementControls,
						...prefill,
						findings_assessment: binder.id,
						// The assessment implies the requirement; setting the catalog node too
						// just renders the same thing twice on the finding.
						requirement_assessment: data.requirementAssessment.id
					},
					zod(FindingSchema)
				),
				formAction: '?/createFinding',
				model: findingModel,
				debug: false
			}
		};
		modalStore.trigger({
			type: 'component',
			component: modalComponent,
			title: m.raiseFinding()
		});
	}

	function modalSecurityExceptionCreateForm(): void {
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: data.securityExceptionCreateForm,
				formAction: '?/createSecurityException',
				model: data.securityExceptionModel,
				invalidateAll: false,
				debug: false
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + data.securityExceptionModel.localName)
		};
		modalStore.trigger(modal);
	}

	let createAppliedControlsLoading = $state(false);

	function modalConfirmCreateSuggestedControls(id: string, name: string, action: string): void {
		const modalComponent: ModalComponent = {
			ref: ConfirmModal,
			props: {
				_form: data.form,
				id: id,
				debug: false,
				URLModel: 'requirement-assessments',
				formAction: action,
				bodyComponent: List,
				bodyProps: {
					items: reference_controls,
					message: m.theFollowingControlsWillBeAddedColon()
				}
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.suggestControls(),
			body: m.createAppliedControlsFromSuggestionsConfirmMessage({
				count: reference_controls.length,
				message: m.theFollowingControlsWillBeAddedColon()
			}),
			response: (r: boolean) => {
				createAppliedControlsLoading = r;
			}
		};
		modalStore.trigger(modal);
	}

	const requirementAssessmentForm = superForm(data.form, {
		dataType: 'json',
		invalidateAll: true,
		applyAction: true,
		resetForm: false,
		validators: zod(schema),
		taintedMessage: false,
		validationMethod: 'auto'
	});

	let mappingInference = $derived({
		sourceRequirementAssessment:
			data.requirementAssessment.mapping_inference.source_requirement_assessment,
		result: data.requirementAssessment.mapping_inference.result,
		annotation: ''
	});

	let requirementAssessmentsList: string[] = $hideSuggestions;

	let hideSuggestion = $state(
		requirementAssessmentsList.includes(data.requirementAssessment.id) ? true : false
	);

	function toggleSuggestions() {
		if (!requirementAssessmentsList.includes(data.requirementAssessment.id)) {
			requirementAssessmentsList.push(data.requirementAssessment.id);
		} else {
			requirementAssessmentsList = requirementAssessmentsList.filter(
				(item) => item !== data.requirementAssessment.id
			);
		}
		hideSuggestion = !hideSuggestion;
		hideSuggestions.set(requirementAssessmentsList);
	}

	let classesText = $derived(
		complianceResultColorMap[mappingInference.result] === '#000000' ? 'text-white' : ''
	);

	let group = $state('applied_controls');

	// Refresh AutompleteSelect to assign created applied control/evidence
	let refreshKey = $state(false);

	let formStore = $derived(requirementAssessmentForm.form);

	$effect(() => {
		if (form?.newControls) {
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					applied_controls: [...current.applied_controls, ...form?.newControls]
				}),
				{ taint: false }
			);
			form.newControls = undefined;
			console.debug('formStore', $formStore);
		}
	});

	$effect(() => {
		if (form?.newEvidence) {
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					evidences: [...current.evidences, form?.newEvidence]
				}),
				{ taint: false }
			);
			form.newEvidence = undefined;
			console.debug('formStore', $formStore);
		}
	});

	$effect(() => {
		if (form?.newSecurityException) {
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					security_exceptions: [...current.security_exceptions, form?.newSecurityException]
				}),
				{ taint: false }
			);
			form.newSecurityException = undefined;
			console.debug('formStore', $formStore);
		}
	});

	$effect(() => {
		if (form?.newFinding) {
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					findings: [...(current.findings ?? []), form?.newFinding]
				}),
				{ taint: false }
			);
			form.newFinding = undefined;
		}
	});

	$effect(() => {
		if (createAppliedControlsLoading === true && form) createAppliedControlsLoading = false;
	});

	let computedScoreAndResult = $derived(
		computeRequirementScoreAndResult(data.requirementAssessment, $formStore.answers)
	);

	let computedResult = $derived(computedScoreAndResult.result);
	let computedScore = $derived(computedScoreAndResult.score);

	// AI Analysis state
	let isAnalyzing = $state(false);
	// Evidence the analysis would read: attached to the requirement or to any of
	// its applied controls (counted once). Empty controls don't matter as long
	// as at least one evidence exists.
	const hasAnalysisEvidence = $derived((data.gapContextEvidences ?? []).length > 0);
	let aiAnalysisResult: any = $state(null);
	let aiAnalysisError: string | null = $state(null);
	let showAnalysisModal = $state(false);
	let localAiAnalyses: any[] = $state(data.aiAnalyses || []);
	let showChangeHistory = $state(false);
	let auditEntries: any[] = $state(data.auditLogEntries ?? []);
	let isModalExpanded = $state(false);
	let deletingAnalysisId: string | null = $state(null);
	let selectedAnalysis: any = $state(null);
	// The side panel first shows the running analysis, then its report.
	let panelProgress = $state(false);
	let panelError: string | null = $state(null);
	// The report replaces the progress in place: no second slide-in.
	let reportFromProgress = $state(false);
	const panelJob = $derived(
		$activeAiAnalysisJob?.entityId === data.requirementAssessment.id ? $activeAiAnalysisJob : null
	);
	// Stores the latest aiData response so applyResults can read proposed values
	let latestAiData: any = $state(null);

	// AI Analysis Questions section state
	let showAiQuestions = $state(true);

	// Re-Analysis state
	let showReanalysisModal = $state(false);
	let reanalysisPrompt = $state('');
	let isReanalyzing = $state(false);

	// Auto-retry indicator state
	let isRetrying = $state(false);
	let retryAttempt = $state(1);
	let retryMaxAttempts = $state(3);

	const entityId = $derived(data.requirementAssessment.id);
	const entityLabel = $derived(
		`${data.requirement?.ref_id ?? ''} - ${data.requirement?.name || data.requirementAssessment?.name || ''}`.trim()
	);

	$effect(() => {
		const job = $activeAiAnalysisJob;
		if (!job || job.entityId !== entityId) {
			isAnalyzing = false;
			isRetrying = false;
			return;
		}

		isAnalyzing = job.status === 'running';
		isReanalyzing = job.status === 'running' && !!job.additionalPrompt;
		isRetrying = job.status === 'running' && job.retrying;
		retryAttempt = job.attempt;
		retryMaxAttempts = job.maxAttempts;

		if (job.status === 'error' && job.error) {
			aiAnalysisError = job.error;
		}

		if (job.status === 'complete' && job.pendingResult) {
			const raw = job.pendingResult._raw as Record<string, unknown> | undefined;
			if (raw) {
				aiAnalysisResult = raw;
				latestAiData = raw;
			}
			const entryId = job.pendingResult.id;
			if (entryId && !localAiAnalyses.some((a) => a.id === entryId)) {
				localAiAnalyses = [job.pendingResult, ...localAiAnalyses];
			}
		}

		if (panelProgress && showAnalysisModal) {
			if (job.status === 'complete' && job.pendingResult) {
				reportFromProgress = true;
				selectedAnalysis = job.pendingResult;
				panelProgress = false;
				acknowledgeReportOpened();
				return;
			}
			if (job.status === 'error') panelError = job.error ?? null;
		}

		if (job.openReportOnPage && job.pendingResult) {
			reportFromProgress = false;
			selectedAnalysis = job.pendingResult;
			showAnalysisModal = true;
			acknowledgeReportOpened();
		}
	});

	$effect(() => {
		if (data.aiAnalyses) {
			localAiAnalyses = data.aiAnalyses;
		}
	});

	// Convert a gap into a findings assessment (follow-up). Opens a styled modal
	// prefilled from the gap. Authors default to the current user (the finding
	// creator) and status to "planned"; due date and reviewers are intentionally
	// left for the user to fill in manually.
	function buildGapFindingPrefill(
		idx: number,
		gGap: string | null,
		gRec: string | null,
		gTitle: string | null = null
	): GapFindingPrefill {
		const ca = data.complianceAssessment;
		const gapText = gGap?.trim() || '';
		const titleText = gTitle?.trim() || '';
		const perimeterId = ca?.perimeter?.id ?? ca?.perimeter ?? '';
		const userActorId = data.userActorId;
		const evidences = (data.gapContextEvidences ?? []).map((ev: { id: string }) => ev.id);
		const evidenceLabels = (data.gapContextEvidences ?? []).map(
			(ev: { label: string }) => ev.label
		);

		return {
			name: titleText || gapText || `Gap ${idx + 1}`,
			description: gapText,
			observation: gRec?.trim() || '',
			perimeter: perimeterId,
			status: 'planned',
			authors: userActorId ? [userActorId] : [],
			evidences,
			evidenceLabels,
			source: 'requirement',
			source_object_id: data.requirementAssessment.id
		};
	}

	let showGapFindingModal = $state(false);
	let gapFindingPrefill: GapFindingPrefill | null = $state(null);

	function openConvertGapToFindingModal(
		idx: number,
		gGap: string | null,
		gRec: string | null,
		gTitle: string | null = null
	) {
		const prefill = buildGapFindingPrefill(idx, gGap, gRec, gTitle);
		// A finding raised in the audit's binder shows in the audit report against its
		// requirement; the follow-up modal remains for teams without that workflow.
		if (canRaiseFinding) {
			modalFindingCreateForm({
				name: prefill.name,
				description: prefill.description,
				observation: prefill.observation,
				evidences: prefill.evidences,
				status: 'identified'
			});
			return;
		}
		gapFindingPrefill = prefill;
		showGapFindingModal = true;
	}

	function closeConvertGapToFindingModal() {
		showGapFindingModal = false;
		gapFindingPrefill = null;
	}

	function runAiAnalysis(additionalPrompt?: string) {
		aiAnalysisResult = null;
		aiAnalysisError = null;
		startAiAnalysisJob({
			entityType: 'requirement',
			entityId: data.requirementAssessment.id,
			entityLabel,
			additionalPrompt
		});
		// Follow the analysis in the report's side panel.
		attachAnalysisPanel(true);
		selectedAnalysis = null;
		panelError = null;
		reportFromProgress = false;
		panelProgress = true;
		showAnalysisModal = true;
	}

	/** Close the panel; a running analysis carries on in the background. */
	function closeProgressPanel() {
		showAnalysisModal = false;
		panelProgress = false;
		panelError = null;
		if (panelJob?.status === 'running') attachAnalysisPanel(false);
		else if (panelJob?.status === 'error') acknowledgeReportOpened();
	}

	/** Sections of the report fade and rise in one after another, like the recap. */
	function revealSections(node: HTMLElement) {
		if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
		const items = Array.from(node.children) as HTMLElement[];
		for (const el of items) el.classList.add('ai-reveal');
		void node.offsetHeight; // paint the hidden state first
		const observer = new IntersectionObserver(
			(entries) => {
				entries
					.filter((e) => e.isIntersecting)
					.map((e) => e.target as HTMLElement)
					.sort((a, b) => items.indexOf(a) - items.indexOf(b))
					.forEach((el, i) => {
						el.style.setProperty('--reveal-delay', `${i * 140}ms`);
						el.classList.add('ai-revealed');
						observer.unobserve(el);
					});
			},
			{ root: node, threshold: 0.05 }
		);
		items.forEach((el) => observer.observe(el));
		return { destroy: () => observer.disconnect() };
	}

	// AI Apply state
	let aiAppliedFields: Set<string> = $state(new Set());
	let aiApplyBannerVisible = $state(false);
	let isApplyingResults = $state(false);
	let applyError: string | null = $state(null);

	// Keep auditEntries in sync with server data
	$effect(() => {
		auditEntries = data.auditLogEntries ?? [];
	});

	function dismissApplyBanner() {
		aiApplyBannerVisible = false;
		aiAppliedFields = new Set();
	}

	/**
	 * Apply AI analysis results: populates the form fields (questions,
	 * observations, result, status, score) client-side and logs an "info"
	 * entry in change history. Does NOT save to DB — the user must click
	 * Save to persist the changes (which creates an "update" audit entry).
	 */
	async function applyResults(analysisId: string | null) {
		isApplyingResults = true;
		applyError = null;

		try {
			// Determine the source of proposed values: either from the latest
			// fresh analysis (latestAiData) or from a selected historical analysis.
			const source = selectedAnalysis || latestAiData;
			if (!source) {
				applyError = 'No analysis data available to apply.';
				return;
			}

			// Extract proposed values — works for both fresh and historical analyses.
			// For fresh analyses, proposed_* are on the source directly.
			// For historical analyses, derive them from stored result/question_answers.
			const aiResult = source.result || source.ai_analysis || {};
			const overall = aiResult.overallAssessment || {};

			let proposedAnswers = source.proposed_answers || latestAiData?.proposed_answers || {};
			let proposedObservation = source.proposed_observation || latestAiData?.proposed_observation || '';
			let proposedResult = source.proposed_result || latestAiData?.proposed_result || '';
			let proposedStatus = source.proposed_status || latestAiData?.proposed_status || '';
			let proposedScore = source.score ?? overall.score ?? null;

			// ── Fallback: derive proposed values from stored analysis data ──
			// This covers historical analyses that don't have proposed_* fields.
			if (!proposedObservation && aiResult && typeof aiResult === 'object') {
				// Try to extract observation text from the stored result
				const summary = overall.summary || overall.reasoning || aiResult.summary || '';
				if (summary) {
					proposedObservation = `[AI Analysis]\n${summary}`;
				}
			}
			if ((!proposedResult || !proposedResult.trim()) && aiResult && typeof aiResult === 'object') {
				// Try to extract compliance result from stored result
				const statusVal = overall.status || aiResult.compliance_status || aiResult.complianceStatus || '';
				if (statusVal) {
					const statusLower = statusVal.toLowerCase().replace(/[\s-]/g, '_');
					const resultMap: Record<string, string> = {
						compliant: 'compliant',
						partially_compliant: 'partially_compliant',
						partial: 'partially_compliant',
						non_compliant: 'non_compliant',
						noncompliant: 'non_compliant',
						not_applicable: 'not_applicable',
					};
					proposedResult = resultMap[statusLower] || '';
				}
			}
			if (Object.keys(proposedAnswers).length === 0 && source.question_answers) {
				// Derive answer URNs from stored question_answers + requirement questions
				const reqQuestions = data.requirementAssessment?.requirement?.questions || {};
				const questionUrns = Object.keys(reqQuestions);
				const qaEntries = Object.values(source.question_answers);
				qaEntries.forEach((qa: any, idx: number) => {
					if (idx >= questionUrns.length) return;
					const qUrn = questionUrns[idx];
					const qDef = (reqQuestions as Record<string, any>)[qUrn];
					if (!qDef || !qDef.choices) return;
					const aiAnswer = (qa.answer || '').toLowerCase();
					for (const choice of qDef.choices) {
						if ((choice.value || '').toLowerCase() === aiAnswer) {
							if (qDef.type === 'multiple_choice') {
								proposedAnswers[qUrn] = [choice.urn];
							} else {
								proposedAnswers[qUrn] = choice.urn;
							}
							break;
						}
					}
				});
			}

			console.log('[Apply Results] source keys:', Object.keys(source));
			console.log('[Apply Results] proposedAnswers:', JSON.stringify(proposedAnswers, null, 2));
			console.log('[Apply Results] proposedResult:', proposedResult);
			console.log('[Apply Results] proposedStatus:', proposedStatus);
			console.log('[Apply Results] proposedObservation:', proposedObservation?.substring(0, 200));

			// ── Populate the form using get() + set() for reliable reactivity ──
			const current = get(requirementAssessmentForm.form);
			const updated = { ...current };
			const changedFields: string[] = [];
			const fieldChanges: Record<string, [any, any]> = {};

			console.log('[Apply Results] Current form BEFORE:', {
				result: current.result,
				status: current.status,
				observation: (current.observation || '').substring(0, 80),
				answers: JSON.stringify(current.answers),
			});

			if (proposedResult && proposedResult !== current.result) {
				fieldChanges['result'] = [current.result || '', proposedResult];
				updated.result = proposedResult;
				changedFields.push('result');
			}
			if (proposedStatus && proposedStatus !== current.status) {
				fieldChanges['status'] = [current.status || '', proposedStatus];
				updated.status = proposedStatus;
				changedFields.push('status');
			}
			if (proposedObservation && proposedObservation !== current.observation) {
				fieldChanges['observation'] = [current.observation || '', proposedObservation];
				updated.observation = proposedObservation;
				changedFields.push('observation');
			}
			if (proposedScore !== null && proposedScore !== current.score) {
				fieldChanges['score'] = [current.score ?? '', proposedScore];
				updated.score = proposedScore;
				changedFields.push('score');
			}
			if (proposedAnswers && Object.keys(proposedAnswers).length > 0) {
				const mergedAnswers = { ...(current.answers || {}), ...proposedAnswers };
				fieldChanges['answers'] = [current.answers || {}, mergedAnswers];
				updated.answers = mergedAnswers;
				changedFields.push('answers');
			}

			console.log('[Apply Results] Updated form AFTER:', {
				result: updated.result,
				status: updated.status,
				observation: (updated.observation || '').substring(0, 80),
				answers: JSON.stringify(updated.answers),
				changedFields,
			});

			// Set the form store directly (more reliable than .update() in Svelte 5)
			requirementAssessmentForm.form.set(updated);

			// Force a micro-task flush so Svelte picks up the store change
			await tick();

			// Verify the update took effect
			const verify = get(requirementAssessmentForm.form);
			console.log('[Apply Results] VERIFIED form after set():', {
				result: verify.result,
				observation: (verify.observation || '').substring(0, 80),
				answers: JSON.stringify(verify.answers),
			});

			// Track which fields were populated by AI
			aiAppliedFields = new Set(changedFields);
			aiApplyBannerVisible = changedFields.length > 0;

			// Log an "info" entry in change history via the backend
			const effectiveAnalysisId = analysisId || source.id || latestAiData?.analysis_id;
			if (effectiveAnalysisId) {
				try {
					const fd = new FormData();
					fd.append('analysisId', effectiveAnalysisId);
					fd.append('appliedFields', JSON.stringify(changedFields));
					fd.append('fieldChanges', JSON.stringify(fieldChanges));
					const logResp = await fetch(`?/logAiApply`, {
						method: 'POST',
						body: fd
					});
					const logText = await logResp.text();
					const logResult = deserialize(logText);
					console.log('[Apply Results] logAiApply response:', logResult);

					if (logResult.type === 'success') {
						// Add the info entry to local auditEntries so it appears immediately
						const infoEntry = {
							id: Date.now(),
							timestamp: new Date().toISOString(),
							actor: 'AI Service',
							action: 'info',
							changes: fieldChanges,
							object_repr: '',
							additional_data: {
								action_type: 'info',
								description: 'AI analysis results applied to form',
								analysis_id: effectiveAnalysisId,
								applied_fields: changedFields,
							}
						};
						auditEntries = [infoEntry, ...auditEntries];
					}
				} catch (e) {
					console.warn('[Apply Results] Failed to log info entry:', e);
				}
			}

			// Close the modal
			closeModal();
		} catch (e) {
			console.error('[Apply Results] Failed:', e);
			applyError = 'An error occurred while applying results.';
		} finally {
			isApplyingResults = false;
		}
	}


	// Metadata/scalar keys to exclude from report sections
	const metadataKeys = new Set([
		'_appliedcontrols', '_appliedControls', 'metadata', 'timestamp', 'model',
		'analysis_config', 'analysisconfig', 'text', 'content', 'message',
		'status', 'compliance_status', 'compliancestatus', 'effectiveness',
		'score', 'compliancelevel', 'compliance_level', 'evidencequality',
		'evidence_quality', 'summary', 'detailedanalysis', 'detailed_analysis',
		'riskassessment', 'risk_assessment', 'note', 'aimodel', 'ai_model',
	]);

	// Keys to always hide from any generic key/value renderer in the report.
	// Used to suppress implementation details (e.g. underlying model name) from
	// the rendered output regardless of where they appear in the response tree.
	const hiddenRenderKeys = new Set([
		'aimodel', 'ai_model', 'model', 'modelname', 'model_name',
		'provider', 'llm', 'llmmodel', 'llm_model',
	]);

	const shouldHideKey = (k: string): boolean =>
		hiddenRenderKeys.has(k) || hiddenRenderKeys.has(k.toLowerCase());

	// Recursively strip hidden keys from an arbitrary object tree. Used
	// before dumping raw JSON so nested implementation-detail fields never
	// surface in the rendered report.
	function stripHiddenKeys(value: any): any {
		if (Array.isArray(value)) return value.map(stripHiddenKeys);
		if (value !== null && typeof value === 'object') {
			const out: Record<string, any> = {};
			for (const [k, v] of Object.entries(value)) {
				if (shouldHideKey(k)) continue;
				out[k] = stripHiddenKeys(v);
			}
			return out;
		}
		return value;
	}

	const isReportSection = (key: string, value: any) =>
		typeof value === 'object' && value !== null && !metadataKeys.has(key) && !metadataKeys.has(key.toLowerCase());

	// Case-insensitive field getter
	function getField(obj: Record<string, any>, field: string): any {
		if (obj == null) return undefined;
		const lower = field.toLowerCase();
		for (const key of Object.keys(obj)) {
			if (key.toLowerCase() === lower) return obj[key];
		}
		return undefined;
	}

	// Section display order
	const sectionOrder = [
		'overallassessment', 'questionevaluation', 'questionsanswers',
		'questions_answers', 'typicalevidencecheck', 'typical_evidence_check',
		'appliedcontrolbreakdown', 'applied_control_breakdown',
		'filesanalyzed', 'files_analyzed', 'strengths', 'weaknesses',
		'gaps', 'recommendations', 'findings', 'nextsteps', 'next_steps',
	];

	function getOrderedSections(result: Record<string, any>): [string, any][] {
		const entries = Object.entries(result).filter(([key, val]) => isReportSection(key, val));
		return entries.sort((a, b) => {
			const idxA = sectionOrder.indexOf(a[0].toLowerCase());
			const idxB = sectionOrder.indexOf(b[0].toLowerCase());
			const orderA = idxA === -1 ? sectionOrder.length : idxA;
			const orderB = idxB === -1 ? sectionOrder.length : idxB;
			return orderA - orderB;
		});
	}

	function getStatusColor(status: string): string {
		const s = (status || '').toLowerCase().replace(/[_\s-]+/g, '');
		if (s === 'compliant') return 'text-emerald-700 bg-emerald-100';
		if (s === 'partiallycompliant') return 'text-amber-700 bg-amber-100';
		if (s === 'noncompliant') return 'text-red-700 bg-red-100';
		if (s === 'notassessed') return 'text-gray-700 bg-gray-100';
		if (s === 'notapplicable') return 'text-gray-600 bg-gray-100';
		return 'text-gray-700 bg-gray-100';
	}

	function getScoreColor(score: number | null): string {
		if (score === null || score === undefined) return 'text-gray-500';
		if (score >= 80) return 'text-emerald-600';
		if (score >= 50) return 'text-amber-600';
		return 'text-red-600';
	}

	// ── AI report presentation helpers ──
	type Tone = 'good' | 'warn' | 'bad' | 'neutral';
	const TONES: Record<Tone, { text: string; soft: string; border: string; icon: string }> = {
		good: { text: 'text-emerald-700', soft: 'bg-emerald-100', border: 'border-emerald-200', icon: 'fa-circle-check' },
		warn: { text: 'text-amber-700', soft: 'bg-amber-100', border: 'border-amber-200', icon: 'fa-circle-half-stroke' },
		bad: { text: 'text-red-700', soft: 'bg-red-100', border: 'border-red-200', icon: 'fa-circle-xmark' },
		neutral: { text: 'text-gray-600', soft: 'bg-gray-100', border: 'border-gray-200', icon: 'fa-circle-minus' }
	};

	// Muraji returns the status either as an English enum or as Arabic text.
	function getStatusTone(status: unknown): Tone {
		const s = String(status ?? '').toLowerCase().replace(/[_\s-]+/g, '');
		if (!s) return 'neutral';
		if (s.includes('partial') || s.includes('جزئ')) return 'warn';
		if (s.includes('non') || s.includes('غير') || s.includes('عدم')) return 'bad';
		if (s.includes('notapplicable') || s.includes('notassessed') || s.includes('ينطبق')) return 'neutral';
		if (s.includes('compliant') || s.includes('ممتثل') || s.includes('متوافق')) return 'good';
		return 'neutral';
	}

	function getStatusLabel(status: unknown): string | null {
		if (status === undefined || status === null || status === '') return null;
		const s = String(status).toLowerCase().replace(/[_\s-]+/g, '');
		const labels: Record<string, () => string> = {
			compliant: m.compliant,
			partiallycompliant: m.partiallyCompliant,
			noncompliant: m.nonCompliant,
			notapplicable: m.notApplicable,
			notassessed: m.notAssessed
		};
		return labels[s] ? labels[s]() : String(status);
	}

	function getQualityTone(quality: unknown): Tone {
		const q = String(quality ?? '').toLowerCase();
		if (!q) return 'neutral';
		if (['good', 'strong', 'high', 'excellent', 'جيد', 'قوي', 'عال', 'ممتاز'].some((w) => q.includes(w))) return 'good';
		if (['moderate', 'fair', 'medium', 'partial', 'متوسط', 'مقبول', 'جزئ'].some((w) => q.includes(w))) return 'warn';
		return 'bad';
	}

	// Extract top-level scalar fields for the summary bar
	function getScalarField(result: any, ...keys: string[]): any {
		if (!result || typeof result !== 'object') return undefined;
		for (const key of keys) {
			const val = getField(result, key);
			if (val !== undefined && val !== null && typeof val !== 'object') return val;
		}
		return undefined;
	}

	// ── Change History helpers ──────────────────────────────────
	const ALLOWED_CHANGE_FIELDS = new Set(['result', 'status', 'observation', 'answers', 'score']);

	// Build lookup maps: questionUrn→Q1/Q2, choiceUrn→label
	const questionUrnToLabel: Record<string, string> = {};
	const choiceUrnToLabel: Record<string, string> = {};
	$effect(() => {
		const reqQ = page.data.requirementAssessment?.requirement?.questions;
		if (reqQ && typeof reqQ === 'object') {
			Object.entries(reqQ).forEach(([urn, q]: [string, any], idx: number) => {
				questionUrnToLabel[urn] = `Q${idx + 1}`;
				if (Array.isArray(q?.choices)) {
					q.choices.forEach((c: any) => {
						if (c.urn && c.value) choiceUrnToLabel[c.urn] = c.value;
					});
				}
			});
		}
	});

	function cleanFieldLabel(field: string): string {
		if (field === 'result') return 'Result';
		if (field === 'status') return 'Status';
		if (field === 'observation') return 'Observation';
		if (field === 'answers') return 'Answers';
		if (field === 'score') return 'Score';
		return field.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
	}

	// Track which change-history values are expanded (key = "entryIdx-field-side")
	let expandedValues: Record<string, boolean> = $state({});

	function toggleExpand(key: string) {
		expandedValues[key] = !expandedValues[key];
	}

	const TRUNCATE_LENGTH = 120;

	function cleanValue(field: string, val: any): string {
		if (val === null || val === undefined || val === '' || val === 'None') return '—';

		if (field === 'status' || field === 'result') {
			return String(val).replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
		}

		if (field === 'observation') {
			let text = String(val);
			// Strip AI analysis headers like [AI Analysis — 2026-02-24 11:17]
			text = text.replace(/\[AI\s+An(?:alysis|a)[^\]]*\]\s*/gi, '').trim();
			return text || '—';
		}

		if (field === 'answers') {
			let obj = val;
			if (typeof obj === 'string') {
				try { obj = JSON.parse(obj); } catch { return '—'; }
			}
			if (typeof obj !== 'object' || obj === null) return '—';
			const parts: string[] = [];
			for (const [qUrn, aVal] of Object.entries(obj)) {
				const qLabel = questionUrnToLabel[qUrn] || qUrn.split(':').pop() || '?';
				if (aVal === null || aVal === undefined) {
					parts.push(`${qLabel}: —`);
				} else if (typeof aVal === 'string') {
					parts.push(`${qLabel}: ${choiceUrnToLabel[aVal] || aVal.split(':').pop() || aVal}`);
				} else if (Array.isArray(aVal)) {
					const labels = aVal.map((v: string) => choiceUrnToLabel[v] || v.split(':').pop() || v);
					parts.push(`${qLabel}: ${labels.join(', ')}`);
				} else {
					parts.push(`${qLabel}: ${String(aVal)}`);
				}
			}
			return parts.join(' · ') || '—';
		}

		return String(val);
	}

	function truncateText(text: string, maxLen: number = TRUNCATE_LENGTH): string {
		if (text.length <= maxLen) return text;
		return text.substring(0, maxLen) + '…';
	}

	function isLongText(text: string): boolean {
		return text.length > TRUNCATE_LENGTH;
	}

	// Filter and process audit entries to only show relevant fields
	let filteredAuditEntries = $derived.by(() => {
		return (auditEntries || []).map((entry: any) => {
			const changes = entry.changes && typeof entry.changes === 'object' ? entry.changes : {};
			const filtered: Record<string, any> = {};
			for (const [field, change] of Object.entries(changes)) {
				if (ALLOWED_CHANGE_FIELDS.has(field)) {
					filtered[field] = change;
				}
			}
			// Always keep "info" entries even if they have no field changes
			if (entry.action === 'info') {
				return { ...entry, changes: filtered };
			}
			if (Object.keys(filtered).length === 0) return null;
			return { ...entry, changes: filtered };
		}).filter(Boolean);
	});

	function openAnalysisDetail(analysis: any) {
		selectedAnalysis = analysis;
		showAnalysisModal = true;
	}

	function closeModal() {
		showAnalysisModal = false;
		selectedAnalysis = null;
		isModalExpanded = false;
		reportFromProgress = false;
	}

	async function runReanalysis() {
		showReanalysisModal = false;
		closeModal();
		const prompt = reanalysisPrompt;
		reanalysisPrompt = '';
		runAiAnalysis(prompt);
	}

	function formatDate(dateStr: string): string {
		return formatDateOrDateTime(dateStr, getLocale());
	}

	async function deleteAnalysis(analysisId: string) {
		if (!confirm(m.deleteAnalysisConfirm())) return;
		deletingAnalysisId = analysisId;
		try {
			const formData = new FormData();
			formData.append('analysisId', analysisId);
			const response = await fetch('?/deleteAiAnalysis', {
				method: 'POST',
				body: formData
			});
			if (response.ok) {
				localAiAnalyses = localAiAnalyses.filter((a) => a.id !== analysisId);
				await invalidateAll();
			}
		} catch (e) {
			console.error('Failed to delete analysis:', e);
		} finally {
			deletingAnalysisId = null;
		}
	}
</script>

{#if data.requirementAssessment.compliance_assessment.is_locked}
	<div
		class="alert bg-yellow-100 border border-yellow-300 text-yellow-800 px-4 py-3 rounded-lg shadow-sm mb-4"
	>
		<div class="flex items-center">
			<i class="fa-solid fa-lock text-yellow-600 mr-2"></i>
			<span class="font-medium">{m.lockedAssessment()}</span>
			<span class="ml-2 text-sm">{m.lockedRequirementAssessmentMessage()}</span>
		</div>
	</div>
{/if}
<!-- ═══ HEADER ═══ -->
<div class="flex items-start justify-between mb-6 bg-white rounded-xl border border-gray-100 shadow-sm px-6 py-5">
	<div class="flex items-start gap-3">
		<a
			class="mt-1.5 text-gray-400 hover:text-[#004F8C] transition-colors"
			href={complianceAssessmentURL}
			aria-label="Go back"
		>
			<i class="fa-solid fa-arrow-left text-lg"></i>
		</a>
		<div>
			<div class="flex items-center gap-3 mb-1">
				<h1 class="text-2xl font-bold text-gray-900">{data.requirement.ref_id}</h1>
			</div>
			<p class="text-sm text-gray-500">{data.requirementAssessment.name}</p>
		</div>
	</div>
	<div class="flex items-center gap-2">
		{#if !hasAnalysisEvidence}
			<span class="relative group inline-flex" data-testid="run-ai-analysis-info">
				<i
					class="fa-solid fa-circle-info text-lg text-gray-400 hover:text-[#004F8C] focus:text-[#004F8C] cursor-help outline-none"
					tabindex="0"
					role="img"
					aria-label={m.runAiAnalysisNeedsEvidence()}
					aria-describedby="run-ai-analysis-tip"
				></i>
				<span
					id="run-ai-analysis-tip"
					role="tooltip"
					class="pointer-events-none absolute top-full mt-2 end-0 z-50 w-64 rounded-lg bg-gray-900 px-3 py-2 text-xs font-normal leading-snug text-white shadow-lg opacity-0 invisible transition-opacity group-hover:opacity-100 group-hover:visible group-focus-within:opacity-100 group-focus-within:visible"
				>
					{m.runAiAnalysisNeedsEvidence()}
				</span>
			</span>
		{/if}
		<button
			type="button"
			class="btn bg-[#0A1628] text-white hover:bg-[#1a2740] transition-all duration-200 shadow-md hover:shadow-lg disabled:opacity-50 rounded-lg px-5 py-2.5"
			disabled={isAnalyzing ||
				data.requirementAssessment.compliance_assessment.is_locked ||
				!hasAnalysisEvidence}
			title={hasAnalysisEvidence ? m.runAiAnalysisTitle() : undefined}
			data-testid="run-ai-analysis"
			onclick={() => runAiAnalysis()}
		>
			{#if isRetrying}
				<i class="fa-solid fa-rotate-right fa-spin mr-2"></i>
				<span>Retrying ({retryAttempt}/{retryMaxAttempts})…</span>
			{:else if isAnalyzing}
				<i class="fa-solid fa-spinner fa-spin mr-2"></i>
				<span>{m.analyzing()}</span>
			{:else}
				<i class="fa-solid fa-wand-magic-sparkles mr-2"></i>
				<span>{m.runAiAnalysis()}</span>
			{/if}
		</button>
	</div>
</div>

{#if data.requirement?.implementation_groups?.length > 0}
	<div class="mb-4">
		{#each data.requirement.implementation_groups as ig}
			<span class="badge bg-blue-100 mr-2">
				{getImplementationGroupName(ig)}
			</span>
		{/each}
	</div>
{/if}

<!-- Error/Banner blocks (full width above grid) -->
{#if aiAnalysisError}
	<div class="p-4 bg-red-50 border border-red-200 rounded-lg mb-3">
		<div class="flex items-center justify-between">
			<div class="flex items-center gap-2 text-red-700">
				<i class="fa-solid fa-circle-exclamation"></i>
				<span class="font-semibold">{m.aiAnalysisFailed()}</span>
			</div>
			<button type="button" class="text-red-400 hover:text-red-600" onclick={() => (aiAnalysisError = null)}>
				<i class="fa-solid fa-xmark"></i>
			</button>
		</div>
		<p class="text-red-600 text-sm mt-2">{aiAnalysisError}</p>
	</div>
{/if}
{#if applyError}
	<div class="p-4 bg-red-50 border border-red-200 rounded-lg mb-3">
		<div class="flex items-center justify-between">
			<div class="flex items-center gap-2 text-red-700">
				<i class="fa-solid fa-circle-exclamation"></i>
				<span class="font-semibold">{m.applyFailed()}</span>
			</div>
			<button type="button" class="text-red-400 hover:text-red-600" onclick={() => (applyError = null)}>
				<i class="fa-solid fa-xmark"></i>
			</button>
		</div>
		<p class="text-red-600 text-sm mt-2">{applyError}</p>
	</div>
{/if}
{#if aiApplyBannerVisible}
	<div class="p-4 bg-[#0077CC]/5 border border-[#0077CC]/15 rounded-lg mb-3">
		<div class="flex items-center justify-between">
			<div class="flex items-center gap-3">
				<div class="p-2 bg-[#0077CC]/10 rounded-lg">
					<i class="fa-solid fa-wand-magic-sparkles text-[#0064B0]"></i>
				</div>
				<div>
					<p class="font-semibold text-[#0064B0]">{m.aiResultsApplied()}</p>
					<p class="text-gray-600 text-sm">
						Fields updated: <strong>{[...aiAppliedFields].join(', ')}</strong>.
						{m.reviewAndSave()}
					</p>
				</div>
			</div>
			<button type="button" class="text-gray-400 hover:text-gray-600" onclick={dismissApplyBanner}>
				<i class="fa-solid fa-xmark"></i>
			</button>
		</div>
	</div>
{/if}

<!-- ═══ TWO-COLUMN LAYOUT (grid starts from top so sidebar aligns with Description) ═══ -->
<SuperForm
	class="flex flex-col"
	_form={requirementAssessmentForm}
	data={data.form}
	action="?/updateRequirementAssessment"
	{...rest}
>
	{#snippet children({ form, data })}
		<HiddenInput {form} field="folder" />
		<HiddenInput {form} field="requirement" />
		<HiddenInput {form} field="compliance_assessment" />

		<div class="grid grid-cols-1 lg:grid-cols-[1fr_420px] gap-5">
			<!-- ── LEFT COLUMN ── -->
			<div class="space-y-4 min-w-0">
				<!-- Description -->
				{#if page.data.requirement.description}
					<div class="card bg-white shadow-sm border border-gray-200 rounded-xl p-5">
						<h2 class="flex items-center gap-2 font-semibold text-base text-gray-900 mb-3">
							<i class="fa-solid fa-circle-info text-[#0064B0]"></i>
							{m.description()}
						</h2>
						<div class="text-sm text-gray-600 leading-relaxed">
							<MarkdownRenderer content={page.data.requirement.description} />
						</div>
					</div>
				{/if}

				<!-- Additional Information -->
				{#if has_threats || has_reference_controls || annotation || mappingInference.result || typical_evidence || has_admin_notes}
					<div class="card bg-white shadow-sm border border-gray-200 rounded-xl p-5 text-sm">
						<div class="flex items-center justify-between mb-3">
							<h2 class="flex items-center gap-2 font-semibold text-base text-gray-900">
								<i class="fa-solid fa-circle-info text-[#0064B0]"></i>
								{m.additionalInformation()}
							</h2>
							<button type="button" onclick={toggleSuggestions} class="text-gray-400 hover:text-gray-600 transition-colors">
								{#if !hideSuggestion}
									<i class="fa-solid fa-eye"></i>
								{:else}
									<i class="fa-solid fa-eye-slash"></i>
								{/if}
							</button>
						</div>
						{#if !hideSuggestion}
						{#if typical_evidence}
							<div class="mb-3">
								<p class="font-semibold text-xs uppercase tracking-wider text-[#0064B0] mb-1.5">
									<i class="fa-solid fa-clipboard-list mr-1.5 text-[#0064B0]"></i>
									{m.typicalEvidence()}
								</p>
								<div class="text-sm text-gray-600 leading-relaxed" dir="auto">
									{#each typicalEvidenceLines as line}
										{#if line.trim().includes('[EXCLUDED]')}
											<div class="opacity-50 flex items-start gap-1">
												<span class="inline-flex items-center shrink-0 mt-0.5 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-100 text-amber-700 border border-amber-200">
													<i class="fa-solid fa-ban mr-1 text-[8px]"></i>Excluded from AI Analysis
												</span>
												<MarkdownRenderer content={line.replace('[EXCLUDED]', '').trim()} />
											</div>
										{:else if line.trim()}
											<MarkdownRenderer content={line} />
										{/if}
									{/each}
								</div>
							</div>
						{/if}
						{#if has_admin_notes}
							<div class="mb-3">
								<p class="font-semibold text-xs uppercase tracking-wider text-[#0064B0] mb-1.5" title={m.adminNotesHelp()}>
									<i class="fa-solid fa-user-shield mr-1.5 text-[#0064B0]"></i>
									{m.adminNotes()}
								</p>
								<div class="text-sm text-gray-600 leading-relaxed" dir="auto">
									{#each adminNotesLines as line}
										{#if line.trim().includes('[EXCLUDED]')}
											<div class="opacity-50 flex items-start gap-1">
												<span class="inline-flex items-center shrink-0 mt-0.5 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-100 text-amber-700 border border-amber-200">
													<i class="fa-solid fa-ban mr-1 text-[8px]"></i>Excluded from AI Analysis
												</span>
												<MarkdownRenderer content={line.replace('[EXCLUDED]', '').trim()} />
											</div>
										{:else if line.trim()}
											<MarkdownRenderer content={line} />
										{/if}
									{/each}
								</div>
							</div>
						{/if}
							{#if annotation}
								<div class="text-sm text-gray-600 italic leading-relaxed mb-3" dir="auto">
									<MarkdownRenderer content={annotation} />
								</div>
							{/if}
							{#if has_threats || has_reference_controls}
								<div class="my-2 flex flex-col">
									<div class="flex-1">
										{#if reference_controls.length > 0}
											<p class="font-medium">
												<i class="fa-solid fa-gears"></i>
												{m.suggestedReferenceControls()}
											</p>
											<ul class="list-disc ml-4">
												{#each reference_controls as func}
													<li>
														{#if func.id}
															<a class="anchor" href="/reference-controls/{func.id}">
																{func.str}
															</a>
														{:else}
															<p>{func.str}</p>
														{/if}
													</li>
												{/each}
											</ul>
										{/if}
									</div>
									<div class="flex-1">
										{#if threats.length > 0}
											<p class="font-medium">
												<i class="fa-solid fa-gears"></i>
												{m.threatsCovered()}
											</p>
											<ul class="list-disc ml-4">
												{#each threats as threat}
													<li>
														{#if threat.id}
															<a class="anchor" href="/threats/{threat.id}">
																{threat.str}
															</a>
														{:else}
															<p>{threat.str}</p>
														{/if}
													</li>
												{/each}
											</ul>
										{/if}
									</div>
								</div>
							{/if}
							{#if mappingInference.result}
								<div class="my-2">
									<p class="font-medium">
										<i class="fa-solid fa-link"></i>
										{m.mappingInference()}
									</p>
									<span class="text-xs text-gray-500"
										><i class="fa-solid fa-circle-info"></i> {m.mappingInferenceHelpText()}</span
									>
									<ul class="list-disc ml-4">
										<li>
											<p>
												<a
													class="anchor"
													href="/requirement-assessments/{mappingInference.sourceRequirementAssessment
														.id}"
												>
													{mappingInference.sourceRequirementAssessment.str}
												</a>
											</p>
											<p class="whitespace-pre-line py-1">
												<span class="italic">{m.coverageColon()}</span>
												<span class="badge h-fit">
													{safeTranslate(mappingInference.sourceRequirementAssessment.coverage)}
												</span>
											</p>
											{#if mappingInference.sourceRequirementAssessment.is_scored}
												<p class="whitespace-pre-line py-1">
													<span class="italic">{m.scoreSemiColon()}</span>
													<span class="badge h-fit">
														{safeTranslate(mappingInference.sourceRequirementAssessment.score)}
													</span>
												</p>
											{/if}
											<p class="whitespace-pre-line py-1">
												<span class="italic">{m.suggestionColon()}</span>
												<span
													class="badge {classesText} h-fit"
													style="background-color: {complianceResultColorMap[mappingInference.result]};"
												>
													{safeTranslate(mappingInference.result)}
												</span>
											</p>
											{#if mappingInference.annotation}
												<p class="whitespace-pre-line py-1">
													<span class="italic">{m.annotationColon()}</span>
													{mappingInference.annotation}
												</p>
											{/if}
										</li>
									</ul>
								</div>
							{/if}
						{/if}
					</div>
				{/if}

			<!-- Tabs Card -->
				<div class="card shadow-sm bg-white border border-gray-200 rounded-xl">
					<Tabs
					value={group}
					onValueChange={(e) => {
						group = e.value;
					}}
				>
					{#snippet list()}
						<div class="flex border-b border-gray-200">
							{#if !page.data.user.is_third_party}
								<button type="button"
									class="px-5 py-3 text-sm font-medium border-b-2 -mb-px transition-colors {group === 'applied_controls' ? 'border-[#0077CC] text-[#0064B0]' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}"
									onclick={() => (group = 'applied_controls')}
								>{m.appliedControls()}</button>
							{/if}
							<!--
								Hidden per request: Evidences and Security Exceptions tab triggers.
								Re-enable by removing the {#if false} guards below.
							-->
							{#if false}
								<button type="button"
									class="px-5 py-3 text-sm font-medium border-b-2 -mb-px transition-colors {group === 'evidences' ? 'border-[#0077CC] text-[#0064B0]' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}"
									onclick={() => (group = 'evidences')}
								>{m.evidences()}</button>
								<button type="button"
									class="px-5 py-3 text-sm font-medium border-b-2 -mb-px transition-colors {group === 'security_exceptions' ? 'border-[#0077CC] text-[#0064B0]' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}"
									onclick={() => (group = 'security_exceptions')}
								>{m.securityExceptions()}</button>
							{/if}
							{#if showFindings}
								<button type="button"
									class="px-5 py-3 text-sm font-medium border-b-2 -mb-px transition-colors {group === 'findings' ? 'border-[#0077CC] text-[#0064B0]' : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'}"
									onclick={() => (group = 'findings')}
									data-testid="findings-tab"
								>{m.findings()}</button>
							{/if}
					</div>
					{/snippet}
						{#snippet content()}
							<Tabs.Panel value="applied_controls">
								<div class="flex items-center mb-2 px-2 text-xs space-x-2">
									<i class="fa-solid fa-info-circle"></i>
									<p>{m.requirementAppliedControlHelpText()}</p>
								</div>
								<div class="h-full flex flex-col space-y-2 rounded-container p-4">
									<span class="flex flex-row justify-end items-center space-x-2">
										{#if Object.hasOwn(page.data.user.permissions, 'add_appliedcontrol') && reference_controls.length > 0}
											<button
												class="btn bg-[#0A1628] text-white hover:bg-[#1a2740] shadow-sm h-fit whitespace-normal"
												type="button"
												onclick={() => {
													modalConfirmCreateSuggestedControls(
														page.data.requirementAssessment.id,
														page.data.requirementAssessment.name,
														'?/createSuggestedControls'
													);
												}}
											>
												<span class="mr-2">
													{#if createAppliedControlsLoading}
														<ProgressRing
															strokeWidth="16px"
															meterStroke="stroke-white"
															classes="-ml-2"
															size="size-6"
														/>
													{:else}
														<i class="fa-solid fa-fire-extinguisher"></i>
													{/if}
												</span>
												{m.suggestControls()}
											</button>
										{/if}
										<button
											class="btn preset-filled-primary-500 self-end"
											onclick={modalMeasureCreateForm}
											type="button"
											><i class="fa-solid fa-plus mr-2"></i>{m.addAppliedControl()}</button
										>
										<!-- A document cannot point at a requirement directly, so it is linked
											to the requirement's applied controls, including unsaved picks. -->
										<DraftEvidenceButton
											label={m.draftEvidenceDocument()}
											requirementAssessments={[page.data.requirementAssessment.id]}
											from={{ kind: 'requirement_assessment', id: page.data.requirementAssessment.id }}
											appliedControls={($formStore.applied_controls ?? []).filter(
												(id: unknown): id is string => typeof id === 'string'
											)}
										/>
									</span>
									{#key refreshKey}
										<AutocompleteSelect
											multiple
											{form}
											optionsEndpoint="applied-controls"
											optionsDetailedUrlParameters={[
												['scope_folder_id', page.data.requirementAssessment.folder.id]
											]}
											optionsExtraFields={[['folder', 'str']]}
											field="applied_controls"
											placeholder={m.appliedControlsPlaceholder()}
										/>
									{/key}
									<ModelTable
										baseEndpoint="/applied-controls?requirement_assessments={page.data
											.requirementAssessment.id}"
										source={page.data.tables['applied-controls']}
										hideFilters={true}
										URLModel="applied-controls"
										expectedCount={countMasked(page.data.requirementAssessment.applied_controls)}
									/>
								</div>
							</Tabs.Panel>
							<!--
								Hidden per request: Evidences and Security Exceptions tab panels.
								Re-enable by removing the {#if false} guards below.
							-->
							{#if false}
								<Tabs.Panel value="evidences">
									<div class="flex items-center mb-2 px-2 text-xs space-x-2">
										<i class="fa-solid fa-info-circle"></i>
										<p>{m.requirementEvidenceHelpText()}</p>
									</div>
									<div class="h-full flex flex-col space-y-2 rounded-container p-4">
										<span class="flex flex-row justify-end items-center">
											<button
												class="btn preset-filled-primary-500 self-end"
												onclick={modalEvidenceCreateForm}
												type="button"><i class="fa-solid fa-plus mr-2"></i>{m.addEvidence()}</button
											>
										</span>
										{#key refreshKey}
											<AutocompleteSelect
												multiple
												{form}
												optionsEndpoint="evidences"
												optionsExtraFields={[['folder', 'str']]}
												optionsDetailedUrlParameters={[
													['scope_folder_id', page.data.requirementAssessment.folder.id]
												]}
												field="evidences"
											/>
										{/key}
										<ModelTable
											source={page.data.tables['evidences']}
											hideFilters={true}
											URLModel="evidences"
											expectedCount={countMasked(page.data.requirementAssessment.evidences)}
											baseEndpoint="/evidences?requirement_assessments={page.data
												.requirementAssessment.id}"
										/>
									</div>
								</Tabs.Panel>
								<Tabs.Panel value="security_exceptions">
									<div class="h-full flex flex-col space-y-2 rounded-container p-4">
										<span class="flex flex-row justify-end items-center">
											<button
												class="btn preset-filled-primary-500 self-end"
												onclick={modalSecurityExceptionCreateForm}
												type="button"
												><i class="fa-solid fa-plus mr-2"></i>{m.addSecurityException()}</button
											>
										</span>
										{#key refreshKey}
											<AutocompleteSelect
												multiple
												{form}
												optionsEndpoint="security-exceptions"
												optionsExtraFields={[['folder', 'str']]}
												field="security_exceptions"
											/>
										{/key}
										<ModelTable
											source={page.data.tables['security-exceptions']}
											hideFilters={true}
											URLModel="security-exceptions"
											expectedCount={countMasked(page.data.requirementAssessment.security_exceptions)}
											baseEndpoint="/security-exceptions?requirement_assessments={page.data
												.requirementAssessment.id}"
										/>
									</div>
								</Tabs.Panel>
							{/if}
							{#if showFindings}
								<Tabs.Panel value="findings">
									<div class="h-full flex flex-col space-y-2 rounded-container p-4">
										{#if canRaiseFinding}
											<span class="flex flex-row justify-end items-center">
												<button
													class="btn preset-filled-primary-500 self-end"
													onclick={() => modalFindingCreateForm()}
													data-testid="raise-finding-button"
													type="button"
												>
													<i class="fa-solid fa-plus mr-2"></i>
													{m.raiseFinding()}
												</button>
											</span>
										{/if}
										{#key refreshKey}
											{#if canBindFinding}
												<AutocompleteSelect
													multiple
													{form}
													optionsEndpoint="findings"
													optionsDetailedUrlParameters={[
														['requirement_assessment', '--'],
														['requirement_assessment', page.data.requirementAssessment.id]
													]}
													optionsExtraFields={[['folder', 'str']]}
													field="findings"
												/>
											{/if}
											<ModelTable
												source={page.data.tables['findings']}
												hideFilters={true}
												URLModel="findings"
												expectedCount={countMasked(page.data.requirementAssessment.findings)}
												baseEndpoint="/findings?requirement_assessment={page.data
													.requirementAssessment.id}"
											/>
										{/key}
									</div>
								</Tabs.Panel>
							{/if}
				{/snippet}
			</Tabs>
			</div>

				<!-- AI Analysis Questions (interactive) -->
				<!-- Assessment Questions: hidden for now (commented out, kept to restore).
				{#if page.data.requirementAssessment.requirement.questions != null && Object.keys(page.data.requirementAssessment.requirement.questions).length !== 0}
					{@const reqQuestions = page.data.requirementAssessment.requirement.questions}
					{@const questionEntries = Object.entries(reqQuestions)}
					<div class="card bg-white shadow-sm border border-gray-200 rounded-xl overflow-hidden relative">
						<button
							type="button"
							class="w-full flex items-center justify-between px-5 py-4 hover:bg-gray-50 transition-colors"
							onclick={() => (showAiQuestions = !showAiQuestions)}
						>
							<span class="flex items-center gap-2.5">
								<i class="fa-solid fa-robot text-[#0064B0]"></i>
								<span class="text-sm font-semibold text-gray-800">{m.assessmentQuestions()}</span>
								<span class="inline-flex items-center justify-center min-w-[22px] h-[22px] px-1.5 rounded-full text-xs font-semibold bg-[#0077CC]/10 text-[#0064B0]">
									{questionEntries.length}
								</span>
							</span>
							<i class="fa-solid {showAiQuestions ? 'fa-chevron-up' : 'fa-chevron-down'} text-gray-400 text-xs"></i>
						</button>

						{#if showAiQuestions}
							<div class="px-5 pb-5 space-y-3">
								{#each questionEntries as [urn, question], idx}
									{@const currentAnswer = data?.answers?.[urn]}
									{#if isQuestionVisible(question, data?.answers || {})}
										<div class="border border-gray-200 rounded-xl px-5 py-4 {question.excluded ? 'opacity-50' : ''}">
											[Header row: Q number + question text]
											<div class="flex items-start gap-4 mb-3">
												<div class="shrink-0 min-w-[60px]">
													<div class="text-sm font-bold text-gray-500">Q{idx + 1}</div>
													<div class="text-[11px] text-gray-400 capitalize whitespace-nowrap">
														{question.type === 'unique_choice' ? 'Unique Choice' : question.type === 'multiple_choice' ? 'Multiple Choice' : question.type?.replace(/_/g, ' ') || ''}
													</div>
												</div>
												<div class="flex-1 text-sm text-gray-700 font-medium" dir="auto">
													{question.text}
													{#if question.excluded}
														<span class="ml-2 inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-100 text-amber-700 border border-amber-200">
															<i class="fa-solid fa-ban mr-1 text-[8px]"></i>Excluded from AI Analysis
														</span>
													{/if}
												</div>
											</div>

											[Interactive choice buttons]
											{#if question.type === 'unique_choice'}
												<div class="flex flex-row flex-wrap gap-1.5">
													{#each question.choices as option}
														{@const selected = currentAnswer === option.urn}
														<button
															type="button"
															class="px-3 py-1 text-sm rounded-lg border transition-all duration-150
																{selected ? 'text-white shadow-sm border-transparent' : 'bg-gray-100 text-gray-600 border-gray-200 hover:bg-gray-200'}"
															style={selected ? `background-color: ${option.color || '#005FA3'}; border-color: ${option.color || '#005FA3'};` : ''}
															onclick={() => {
																form.form.update((d) => {
																	const newAnswers = { ...(d.answers || {}) };
																	if (newAnswers[urn] === option.urn) {
																		newAnswers[urn] = null;
																	} else {
																		newAnswers[urn] = option.urn;
																	}
																	return { ...d, answers: newAnswers };
																});
															}}
														>
															{option.value}
														</button>
													{/each}
												</div>
											{:else if question.type === 'multiple_choice'}
												<div class="flex flex-row flex-wrap gap-1.5">
													{#each question.choices as option}
														{@const selected = Array.isArray(currentAnswer) && currentAnswer.includes(option.urn)}
														<button
															type="button"
															class="px-3 py-1 text-sm rounded-lg border transition-all duration-150
																{selected ? 'text-white shadow-sm border-transparent' : 'bg-gray-100 text-gray-600 border-gray-200 hover:bg-gray-200'}"
															style={selected ? `background-color: ${option.color || '#005FA3'}; border-color: ${option.color || '#005FA3'};` : ''}
															onclick={() => {
																form.form.update((d) => {
																	const newAnswers = { ...(d.answers || {}) };
																	if (!Array.isArray(newAnswers[urn])) newAnswers[urn] = [];
																	if (newAnswers[urn].includes(option.urn)) {
																		newAnswers[urn] = newAnswers[urn].filter((v) => v !== option.urn);
																	} else {
																		newAnswers[urn] = [...newAnswers[urn], option.urn];
																	}
																	return { ...d, answers: newAnswers };
																});
															}}
														>
															{option.value}
														</button>
													{/each}
												</div>
											{:else if question.type === 'date'}
												<input
													type="date"
													class="input w-fit"
													value={currentAnswer || ''}
													onchange={(e) => {
														form.form.update((d) => {
															return { ...d, answers: { ...(d.answers || {}), [urn]: e.target.value } };
														});
													}}
												/>
											{:else if question.type === 'text'}
												<textarea
													placeholder=""
													class="input w-full"
													value={currentAnswer || ''}
													onchange={(e) => {
														form.form.update((d) => {
															return { ...d, answers: { ...(d.answers || {}), [urn]: e.target.value } };
														});
													}}
												></textarea>
											{/if}
										</div>
									{/if}
								{/each}
							</div>
						{/if}
					</div>
				{/if}
				-->

				<!-- Observation -->
					<div class="relative bg-white rounded-xl border border-gray-100 shadow-sm p-5">
						<MarkdownField {form} field="observation" label="Observation" />
					</div>

					<!-- Change History (inline below observation) -->
					<div class="border border-gray-200 rounded-lg overflow-hidden bg-white">
						<button
							type="button"
							class="w-full flex items-center justify-between px-4 py-3 bg-white hover:bg-gray-50 transition-colors"
							onclick={() => (showChangeHistory = !showChangeHistory)}
						>
							<span class="text-sm font-semibold text-gray-700 flex items-center gap-2">
								<i class="fa-solid fa-clock-rotate-left text-gray-500"></i>
								Change History
								{#if filteredAuditEntries.length > 0}
									<span class="inline-flex items-center px-1.5 py-0.5 rounded-full text-xs font-medium bg-gray-200 text-gray-600">
										{filteredAuditEntries.length}
									</span>
								{/if}
							</span>
							<i class="fa-solid {showChangeHistory ? 'fa-chevron-up' : 'fa-chevron-down'} text-gray-400 text-xs"></i>
						</button>
						{#if showChangeHistory}
							<div class="px-4 pb-4">
								{#if filteredAuditEntries.length === 0}
									<div class="text-center py-6 text-gray-400">
										<i class="fa-solid fa-clock-rotate-left text-2xl mb-2"></i>
										<p class="text-sm">{m.noChangesRecordedYet()}</p>
									</div>
								{:else}
									<div class="mt-3 space-y-3">
										{#each filteredAuditEntries as entry, entryIdx}
											<div class="border border-gray-100 rounded-lg overflow-hidden">
												<!-- Entry header -->
												<div class="flex items-center justify-between px-4 py-2.5 bg-gray-50 border-b border-gray-100">
													<div class="flex items-center gap-2 text-xs text-gray-500">
														{#if entry.actor}
															{#if entry.actor.toLowerCase().includes('ai') || entry.actor.toLowerCase().includes('service')}
																<i class="fa-solid fa-robot text-[#0064B0]"></i>
															{:else}
																<i class="fa-solid fa-user text-gray-400"></i>
															{/if}
															<span class="font-medium text-gray-700">{entry.actor}</span>
														{:else}
															<i class="fa-solid fa-gear text-gray-400"></i>
															<span class="text-gray-400">{m.systemLabel()}</span>
														{/if}
														<span class="text-gray-300">·</span>
														<span>{new Date(entry.timestamp).toLocaleString()}</span>
													</div>
													<span class="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-semibold uppercase tracking-wide
														{entry.action === 'create' ? 'bg-emerald-100 text-emerald-700' :
														 entry.action === 'info' ? 'bg-amber-100 text-amber-700' :
														 entry.action === 'update' ? 'bg-blue-100 text-blue-700' :
														 entry.action === 'delete' ? 'bg-red-100 text-red-700' :
														 'bg-gray-100 text-gray-600'}">
												{entry.action}
												</span>
												</div>
												<!-- Info entry (AI apply) — show description instead of changes -->
												{#if entry.action === 'info' && entry.additional_data?.description}
													<div class="px-4 py-2.5">
														<p class="text-xs text-amber-700">
															<i class="fa-solid fa-wand-magic-sparkles mr-1"></i>
															{entry.additional_data.description}
															{#if entry.additional_data.applied_fields?.length}
																— fields: <strong>{entry.additional_data.applied_fields.join(', ')}</strong>
															{/if}
														</p>
													</div>
												{/if}
												<!-- Changed fields -->
												<div class="divide-y divide-gray-50">
													{#each Object.entries(entry.changes) as [field, change]}
														<div class="px-4 py-2.5 flex items-start gap-3">
															<span class="text-xs font-semibold text-gray-500 min-w-[80px] shrink-0 pt-0.5">
																{cleanFieldLabel(field)}
															</span>
															<div class="flex-1 text-xs">
																{#if Array.isArray(change) && change.length >= 2}
																	{@const oldText = cleanValue(field, change[0])}
																	{@const newText = cleanValue(field, change[1])}
																	{@const oldIsEmpty = !oldText || oldText === '—' || oldText.trim() === ''}
																	<div class="flex flex-col gap-1.5">
																		{#if !oldIsEmpty}
																			<!-- Old value -->
																			<div class="flex items-start gap-2">
																				<span class="inline-flex items-center px-2 py-0.5 rounded bg-red-50 text-red-600 line-through whitespace-pre-wrap break-words max-w-full">
																					{#if isLongText(oldText) && !expandedValues[`${entryIdx}-${field}-old`]}
																						{truncateText(oldText)}
																					{:else}
																						{oldText}
																					{/if}
																				</span>
																			</div>
																			{#if isLongText(oldText)}
																				<button
																					type="button"
																					class="text-[#0064B0] hover:underline text-[10px] font-medium self-start"
																					onclick={() => toggleExpand(`${entryIdx}-${field}-old`)}
																				>
																					{expandedValues[`${entryIdx}-${field}-old`] ? 'Show less' : 'Read more'}
																				</button>
																			{/if}
																			<!-- Arrow -->
																			<i class="fa-solid fa-arrow-down text-gray-300 text-[8px] self-start ml-2"></i>
																		{/if}
																		<!-- New value -->
																		<div class="flex items-start gap-2">
																			<span class="inline-flex items-center px-2 py-0.5 rounded bg-green-50 text-green-700 font-medium whitespace-pre-wrap break-words max-w-full">
																				{#if isLongText(newText) && !expandedValues[`${entryIdx}-${field}-new`]}
																					{truncateText(newText)}
																				{:else}
																					{newText}
																				{/if}
																			</span>
																		</div>
																		{#if isLongText(newText)}
																			<button
																				type="button"
																				class="text-[#0064B0] hover:underline text-[10px] font-medium self-start"
																				onclick={() => toggleExpand(`${entryIdx}-${field}-new`)}
																			>
																				{expandedValues[`${entryIdx}-${field}-new`] ? 'Show less' : 'Read more'}
																			</button>
																		{/if}
																	</div>
																{:else}
																	{@const singleText = cleanValue(field, change)}
																	<span class="text-gray-600 whitespace-pre-wrap break-words">
																		{#if isLongText(singleText) && !expandedValues[`${entryIdx}-${field}`]}
																			{truncateText(singleText)}
																		{:else}
																			{singleText}
																		{/if}
																	</span>
																	{#if isLongText(singleText)}
																		<button
																			type="button"
																			class="text-[#0064B0] hover:underline text-[10px] font-medium block mt-0.5"
																			onclick={() => toggleExpand(`${entryIdx}-${field}`)}
																		>
																			{expandedValues[`${entryIdx}-${field}`] ? 'Show less' : 'Read more'}
																		</button>
																	{/if}
																{/if}
															</div>
														</div>
													{/each}
												</div>
											</div>
										{/each}
									</div>
								{/if}
							</div>
						{/if}
					</div>

					<!-- Spacer for fixed bottom bar -->
					<div class="h-20"></div>
				</div>

				<!-- ── RIGHT SIDEBAR ── -->
				<div class="space-y-4">
				<!-- STATUS & RESULT -->
				<div class="card bg-white shadow-sm border border-gray-200 rounded-xl p-5 space-y-4">
					<!-- STATUS -->
					<div class="relative">
						<label class="flex items-center gap-2 text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">
							<i class="fa-regular fa-clock text-[#0064B0]"></i>
							{m.status()}
							<span class="text-red-500">*</span>
						</label>
						<Select
							{form}
							options={page.data.model.selectOptions['status']}
							field="status"
							label=""
							helpText={m.requirementAssessmentStatusHelpText()}
						/>
					</div>

					<div class="border-t border-gray-100"></div>

					<!-- RESULT -->
					{#if computedResult}
						<div>
							<label class="flex items-center gap-2 text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">
								<i class="fa-regular fa-circle-check text-[#0064B0]"></i>
								{m.result()}
							</label>
							<span
								class="inline-flex items-center gap-1.5 mt-1 text-sm font-semibold"
							>
								<span class="w-2 h-2 rounded-full" style="background-color: {complianceResultColorMap[computedResult || 'not_assessed'] || '#ddd'}"></span>
								{safeTranslate(computedResult || 'not_assessed')}
							</span>
						</div>
					{:else}
						<div class="relative">
							<label class="flex items-center gap-2 text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">
								<i class="fa-regular fa-circle-check text-[#0064B0]"></i>
								{m.result()}
								<span class="text-red-500">*</span>
							</label>
							<Select
								{form}
								options={page.data.model.selectOptions['result']}
								field="result"
								label=""
								helpText={m.requirementAssessmentResultHelpText()}
							/>
						</div>
					{/if}
					{#if page.data.requirementAssessment.compliance_assessment.extended_result_enabled}
						<div class="mt-1">
							<Select
								{form}
								options={page.data.model.selectOptions['extended_result']}
								field="extended_result"
								label={m.extendedResult()}
								helpText={m.extendedResultHelpText()}
							/>
						</div>
					{/if}
				</div>

					<!-- SCORING -->
					<div class="card bg-white shadow-sm border border-gray-200 rounded-xl p-5">
						<label class="flex items-center gap-2 text-xs font-semibold text-gray-500 uppercase tracking-wider mb-2">
							<i class="fa-solid fa-chart-bar text-[#0064B0]"></i>
							{m.scoringSection()}
						</label>
						{#if computedScore !== null}
							<div class="flex flex-row items-center space-x-4">
								<ProgressRing
									strokeWidth="20px"
									meterStroke={displayScoreColor(
										computedScore,
										page.data.compliance_assessment_score.max_score
									)}
									value={formatScoreValue(
										computedScore || 0,
										page.data.compliance_assessment_score.max_score
									)}
									classes="shrink-0"
									size="size-10">{computedScore}</ProgressRing
								>
							</div>
						{:else}
							<div class="flex flex-col">
								<Score
									{form}
									min_score={page.data.compliance_assessment_score.min_score}
									max_score={page.data.compliance_assessment_score.max_score}
									scores_definition={page.data.compliance_assessment_score.scores_definition}
									field="score"
									label=""
									disabled={!data.is_scored || data.result === 'not_applicable'}
								>
									{#snippet left()}
										<div>
											<Checkbox
												{form}
												field="is_scored"
												label={''}
												helpText={m.scoringHelpText()}
												checkboxComponent="switch"
												classes="h-full flex flex-row items-center justify-center my-1"
												classesContainer="h-full flex flex-row items-center space-x-4"
											/>
										</div>
									{/snippet}
								</Score>
							</div>
							{#if page.data.compliance_assessment_score.show_documentation_score}
								<div class="mt-3">
									<Score
										{form}
										min_score={page.data.compliance_assessment_score.min_score}
										max_score={page.data.compliance_assessment_score.max_score}
										scores_definition={page.data.compliance_assessment_score.scores_definition}
										field="documentation_score"
										label={m.documentationScore()}
										isDoc={true}
										disabled={!data.is_scored || data.result === 'not_applicable'}
									/>
								</div>
							{/if}
						{/if}
					</div>

					<!-- AI HISTORY -->
					<div class="card bg-white shadow-sm border border-gray-200 rounded-xl p-5">
						<div class="flex items-center justify-between mb-3">
							<h3 class="flex items-center gap-2 text-xs font-semibold text-gray-500 uppercase tracking-wider">
								<i class="fa-solid fa-wand-magic-sparkles text-[#0064B0]"></i>
								{m.aiAnalysisHistory()}
							</h3>
							{#if localAiAnalyses?.length > 0}
								<span class="inline-flex items-center justify-center min-w-[22px] h-[22px] px-1.5 rounded-full text-xs font-semibold bg-gray-100 text-gray-600">
									{localAiAnalyses.length}
								</span>
							{/if}
						</div>

						{#if localAiAnalyses?.length > 0}
							<div class="space-y-1">
								{#each localAiAnalyses as analysis}
									<!-- svelte-ignore a11y_no_static_element_interactions -->
									<!-- svelte-ignore a11y_click_events_have_key_events -->
									<div
										class="w-full flex items-start gap-3 px-3 py-2.5 rounded-lg hover:bg-gray-50 transition-colors text-left group cursor-pointer"
										onclick={() => openAnalysisDetail(analysis)}
									>
										<span class="mt-1.5 w-2.5 h-2.5 rounded-full shrink-0 {analysis.status === 'completed' ? 'bg-emerald-500' : 'bg-red-400'}"></span>
										<div class="flex-1 min-w-0">
											<p class="text-sm font-medium text-gray-900">{formatDate(analysis.created_at)}</p>
											<p class="text-xs text-gray-500">
												{m.filesAnalyzedCount({ count: analysis.gemini_files_count || 0 })}
											</p>
										</div>
										<div class="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity shrink-0">
											<button
												type="button"
												class="p-1 text-gray-400 hover:text-red-500 transition-colors"
												title={m.deleteAnalysis()}
												disabled={deletingAnalysisId === analysis.id}
												onclick={(e) => { e.stopPropagation(); deleteAnalysis(analysis.id); }}
											>
												{#if deletingAnalysisId === analysis.id}
													<i class="fa-solid fa-spinner fa-spin text-xs"></i>
												{:else}
													<i class="fa-solid fa-trash text-xs"></i>
												{/if}
											</button>
										</div>
									</div>
								{/each}
							</div>
						{:else}
							<div class="text-center py-6">
								<div class="inline-block p-3 rounded-full bg-[#0077CC]/5 mb-2">
									<i class="fa-solid fa-wand-magic-sparkles text-xl text-[#0064B0]/40"></i>
								</div>
								<p class="text-sm text-gray-500">{m.noAnalysesYet()}</p>
							</div>
						{/if}
					</div>
				</div>
			</div>
				<!-- Fixed Bottom Action Bar -->
			<!-- Full-bleed bar (same width EN/AR). pe-* clears the floating chat widget. -->
			<div
				class="fixed bottom-0 inset-x-0 z-40 bg-white border-t border-gray-200 shadow-[0_-2px_8px_rgba(0,0,0,0.06)]"
			>
				<div class="px-6 pe-24 py-3 flex items-center justify-between gap-4">
					<button
						type="button"
						class="text-sm font-medium text-gray-600 hover:text-gray-900 transition-colors shrink-0"
						onclick={cancel}
					>
						{m.cancel()}
					</button>
					<div class="flex items-center gap-3 shrink-0">
						<button
							class="btn border border-gray-300 bg-white text-gray-700 hover:bg-gray-50 font-medium px-5 py-2 rounded-lg text-sm transition-colors whitespace-nowrap"
							data-testid="save-no-continue-button"
							type="submit"
							onclick={() =>
								form.form.update((data) => {
									return { ...data, noRedirect: true };
								})}
						>
							{m.saveAndContinue()}
						</button>
						<button
							class="btn bg-[#0A1628] hover:bg-[#1a2740] text-white font-medium px-8 py-2 rounded-lg text-sm transition-colors shadow-sm whitespace-nowrap"
							data-testid="save-button"
							type="submit"
							onclick={() =>
								form.form.update((data) => {
									return { ...data, noRedirect: false };
								})}
						>
							{m.save()}
						</button>
					</div>
				</div>
			</div>
	{/snippet}
</SuperForm>

{#snippet reportSection(icon: string, title: string, count: number | null = null)}
	<div class="mb-3 mt-8 flex items-center gap-3">
		<i class="fa-solid {icon} text-sm text-[#0064B0]"></i>
		<h4 class="text-sm font-semibold uppercase tracking-[0.08em] text-[#0A1628]">{title}</h4>
		{#if count !== null}
			<span class="rounded-full bg-[#0A1628]/[0.06] px-2 py-0.5 text-xs font-semibold text-[#0A1628]/70">{count}</span>
		{/if}
		<div class="h-px flex-1 bg-gray-200"></div>
	</div>
{/snippet}

<!-- AI Analysis Modal -->
{#if showAnalysisModal && panelProgress}
	{@const job = panelJob}
	{@const complete = !!job?.analysisComplete}
	{@const percent = Math.round(job?.analysisPercent ?? 0)}
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div class="fixed inset-0 z-50 flex justify-end" onkeydown={(e) => e.key === 'Escape' && closeProgressPanel()}>
		<!-- svelte-ignore a11y_click_events_have_key_events -->
		<div class="absolute inset-0 bg-[#0A1628]/50 backdrop-blur-[2px]" onclick={closeProgressPanel} in:fade={{ duration: 200 }}></div>
		<div
			class="relative flex h-full flex-col overflow-hidden bg-[#F6F8FB] shadow-2xl ring-1 ring-black/5 transition-[width] duration-300 ease-out"
			style="width: {isModalExpanded ? '100vw' : 'min(100vw, max(70vw, 640px))'};"
			in:fly={{ x: (document.documentElement.dir === 'rtl' ? -1 : 1) * 480, duration: 280, opacity: 1 }}
			role="dialog"
			aria-modal="true"
			aria-labelledby="ai-progress-title"
			data-testid="ai-progress-panel"
		>
			<header class="relative shrink-0 border-b border-gray-200 bg-gradient-to-b from-[#EEF4FA] to-white px-6 pt-5 pb-5 text-[#0A1628]">
				<div class="pointer-events-none absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-[#0064B0] to-[#0A1628]"></div>
				<div class="flex items-start justify-between gap-4">
					<div class="flex min-w-0 items-start gap-4">
						<div class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#0077CC]/10 ring-1 ring-[#0077CC]/20">
							<i class="fa-solid fa-wand-magic-sparkles text-lg text-[#0064B0]"></i>
						</div>
						<div class="min-w-0">
							<p class="text-[11px] font-semibold uppercase tracking-[0.14em] text-[#0064B0]">{m.aiAnalysisReport()}</p>
							<h2 id="ai-progress-title" class="mt-0.5 truncate text-lg font-semibold leading-snug" dir="auto">
								<span class="font-mono text-gray-500">{data.requirement.ref_id}</span>
								{#if data.requirement.name}<span class="mx-1.5 text-gray-300">·</span>{data.requirement.name}{/if}
							</h2>
						</div>
					</div>
					<button type="button" class="rounded-lg p-2 text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-800" onclick={closeProgressPanel} title={m.close()} aria-label={m.close()}>
						<i class="fa-solid fa-xmark text-lg"></i>
					</button>
				</div>
			</header>

			<div class="flex flex-1 items-start justify-center overflow-y-auto px-6 py-12">
				<div class="w-full max-w-xl">
					{#if panelError}
						<div class="rounded-2xl border border-rose-200 bg-white p-6 text-center shadow-sm">
							<span class="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-rose-50 text-rose-600"><i class="fa-solid fa-circle-exclamation text-2xl"></i></span>
							<h3 class="mt-4 text-base font-semibold text-[#0A1628]">{m.aiPanelFailed()}</h3>
							<p class="mt-1.5 text-sm text-gray-500" dir="auto">{panelError}</p>
							<div class="mt-5 flex justify-center gap-2">
								<button type="button" class="btn preset-filled-surface-200-800" onclick={closeProgressPanel}>{m.close()}</button>
								<button type="button" class="btn bg-[#0A1628] text-white hover:bg-[#1a2740]" onclick={() => runAiAnalysis()}><i class="fa-solid fa-rotate-right me-2"></i>{m.aiPanelTryAgain()}</button>
							</div>
						</div>
					{:else}
						<div class="rounded-2xl border border-gray-200 bg-white p-6 shadow-sm">
							<div class="flex flex-col items-center text-center">
								<span class="ai-progress-orb flex h-16 w-16 items-center justify-center rounded-full {job?.retrying ? 'bg-amber-50 text-amber-500' : complete ? 'bg-emerald-50 text-emerald-600' : 'bg-[#0077CC]/10 text-[#0064B0]'}">
									{#if complete}
										<i class="fa-solid fa-circle-check text-3xl"></i>
									{:else if job?.retrying}
										<i class="fa-solid fa-rotate-right fa-spin text-2xl"></i>
									{:else}
										<i class="fa-solid fa-wand-magic-sparkles text-2xl animate-pulse"></i>
									{/if}
								</span>
								<h3 class="mt-4 text-base font-semibold text-[#0A1628]">
									{complete ? m.aiPanelPreparing() : job?.retrying ? m.aiPanelRetrying({ attempt: job.attempt, max: job.maxAttempts }) : m.aiPanelAnalyzing()}
								</h3>
								<p class="mt-1 text-sm text-gray-500">{m.aiPanelHint()}</p>
							</div>

							<div class="mt-6">
								<div class="mb-2 flex items-center justify-between text-xs font-medium text-gray-500">
									<span>{m.aiPanelProgress()}</span>
									<span class="tabular-nums">{percent}%</span>
								</div>
								<div class="h-2 w-full overflow-hidden rounded-full bg-gray-100" dir="ltr">
									<div class="h-full rounded-full transition-all duration-500 ease-out {complete ? 'bg-emerald-500' : 'bg-[#0077CC]'}" style="width: {percent}%"></div>
								</div>
							</div>

							<ol class="mt-6 space-y-2">
								{#each job?.steps ?? [] as step, idx}
									{@const isDone = idx < (job?.analysisStep ?? 0) || complete}
									{@const isActive = idx === (job?.analysisStep ?? 0) && !complete}
									<li class="flex items-center gap-3 rounded-xl px-4 py-3 transition-colors duration-300 {isDone ? 'bg-emerald-50/70' : isActive ? 'bg-[#0077CC]/5' : ''}">
										{#if isDone}
											<i class="fa-solid fa-check w-4 text-center text-sm text-emerald-500"></i>
										{:else if isActive}
											<i class="fa-solid fa-spinner fa-spin w-4 text-center text-sm text-[#0064B0]"></i>
										{:else}
											<i class="fa-regular fa-circle w-4 text-center text-sm text-gray-300"></i>
										{/if}
										<span class="text-sm {isDone ? 'font-medium text-emerald-700' : isActive ? 'font-medium text-[#0064B0]' : 'text-gray-400'}">{step.label}</span>
									</li>
								{/each}
							</ol>

							{#if job?.retrying}
								<p class="mt-4 flex items-start gap-2 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-700">
									<i class="fa-solid fa-triangle-exclamation mt-0.5"></i>{m.aiPanelRetryNote()}
								</p>
							{/if}
						</div>
						<div class="mt-4 flex justify-center">
							<button type="button" class="rounded-lg px-3 py-2 text-sm font-medium text-[#0064B0] transition-colors hover:bg-[#0077CC]/5 hover:text-[#004F8C]" onclick={closeProgressPanel}>
								<i class="fa-solid fa-arrow-down-short-wide me-1.5"></i>{m.aiPanelRunInBackground()}
							</button>
						</div>
					{/if}
				</div>
			</div>
		</div>
	</div>
{/if}

{#if showAnalysisModal && selectedAnalysis}
	{@const result = selectedAnalysis.result || selectedAnalysis}
	{@const appliedControls = result._appliedControls || []}
	{@const questionAnswers = selectedAnalysis.question_answers || {}}
	{@const questionAnswerEntriesFromDb = Object.values(questionAnswers)}
	{@const questionAnswerEntriesFromResult = (() => {
		// Fallback: extract from the AI result body if question_answers is empty
		if (questionAnswerEntriesFromDb.length > 0) return [];
		if (!result || typeof result !== 'object') return [];
		for (const key of Object.keys(result)) {
			const lower = key.toLowerCase().replace(/_/g, '');
			if (['questionevaluation', 'questionsanswers', 'questionanswers', 'questionsandanswers'].includes(lower)) {
				const section = result[key];
				if (Array.isArray(section)) {
					return section.map((item, idx) => {
						if (typeof item !== 'object' || !item) return { question: `Question ${idx + 1}`, answer: 'Partial' };
						const qText = item.question || item.text || item.questionText || `Question ${idx + 1}`;
						let rawAnswer = item.answer || item.answered || item.selectedChoice || item.value || item.response || '';
						const normalized = typeof rawAnswer === 'string' ? rawAnswer.trim() : String(rawAnswer);
						const lower = normalized.toLowerCase();
						const answer = lower === 'yes' ? 'Yes' : lower === 'no' ? 'No' : 'Partial';
						return {
							question: qText,
							answer,
							source: item.source || item.sourceFile || item.appliedControl || item.applied_control || null,
							justification: item.justification || item.explanation || item.reasoning || item.notes || null,
						};
					});
				}
				break;
			}
		}
		return [];
	})()}
	{@const questionAnswerEntries = questionAnswerEntriesFromDb.length > 0 ? questionAnswerEntriesFromDb : questionAnswerEntriesFromResult}
	{@const score = selectedAnalysis.score ?? getScalarField(result, 'score') ?? getField(getField(result, 'overallAssessment') || {}, 'score')}
	{@const complianceStatus = selectedAnalysis.compliance_status ?? getScalarField(result, 'compliance_status', 'complianceStatus', 'status') ?? getField(getField(result, 'overallAssessment') || {}, 'status')}
	{@const evidenceQuality = getScalarField(result, 'evidenceQuality', 'evidence_quality')}
	{@const summaryText = getScalarField(result, 'summary') ?? getField(getField(result, 'overallAssessment') || {}, 'summary')}
	{@const markdownText = result.text || result.content || result.message}

	{@const statusTone = getStatusTone(complianceStatus)}
	{@const statusLabel = getStatusLabel(complianceStatus)}
	{@const qualityTone = getQualityTone(evidenceQuality)}
	{@const scoreValue = typeof score === 'number' ? score : (score !== undefined && score !== null && !isNaN(Number(score)) ? Number(score) : null)}
	{@const gapItems = getOrderedSections(result)
		.filter(([k]) => k.toLowerCase().includes('gap'))
		.flatMap(([, v]) => (Array.isArray(v) ? v : Array.isArray(v?.gaps) ? v.gaps : []))}
	{@const totalFiles = appliedControls.reduce((n, ac) => n + (ac.fileNames?.length || 0), 0)}
	{@const hasStructured = typeof result === 'object' && !markdownText}

	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		class="fixed inset-0 z-50 flex justify-end"
		onkeydown={(e) => e.key === 'Escape' && closeModal()}
	>
		<!-- Backdrop -->
		<!-- svelte-ignore a11y_click_events_have_key_events -->
		<div
			class="absolute inset-0 bg-[#0A1628]/50 backdrop-blur-[2px]"
			onclick={closeModal}
			in:fade={{ duration: reportFromProgress ? 0 : 200 }}
		></div>

		<!-- Report: a full-height side panel, 70% wide or full screen when expanded.
		     It slides in from the end side (right in LTR, left in RTL). -->
		<div
			class="relative flex h-full flex-col overflow-hidden bg-[#F6F8FB] shadow-2xl ring-1 ring-black/5 transition-[width] duration-300 ease-out"
			style="width: {isModalExpanded ? '100vw' : 'min(100vw, max(70vw, 640px))'};"
			in:fly={{ x: (document.documentElement.dir === 'rtl' ? -1 : 1) * 480, duration: reportFromProgress ? 0 : 280, opacity: 1 }}
			role="dialog"
			aria-modal="true"
			aria-labelledby="ai-report-title"
			data-testid="ai-report-modal"
		>
			<!-- Header -->
			<header class="relative shrink-0 border-b border-gray-200 bg-gradient-to-b from-[#EEF4FA] to-white px-6 pt-5 pb-5 text-[#0A1628]">
				<div class="pointer-events-none absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-[#0064B0] to-[#0A1628]"></div>
				<div class="flex items-start justify-between gap-4">
					<div class="flex min-w-0 items-start gap-4">
						<div class="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#0077CC]/10 ring-1 ring-[#0077CC]/20">
							<i class="fa-solid fa-file-contract text-lg text-[#0064B0]"></i>
						</div>
						<div class="min-w-0">
							<p class="text-[11px] font-semibold uppercase tracking-[0.14em] text-[#0064B0]">
								{m.aiAnalysisReport()}
							</p>
							<h2 id="ai-report-title" class="mt-0.5 truncate text-lg font-semibold leading-snug" dir="auto">
								<span class="font-mono text-gray-500">{data.requirement.ref_id}</span>
								{#if data.requirement.name}
									<span class="mx-1.5 text-gray-300">·</span>{data.requirement.name}
								{/if}
							</h2>
							<div class="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-500">
								{#if selectedAnalysis?.created_at}
									<span><i class="fa-regular fa-calendar me-1.5"></i>{formatDate(selectedAnalysis.created_at)}</span>
								{/if}
								<span><i class="fa-solid fa-shield-halved me-1.5"></i>{m.aiReportControlsCount({ count: appliedControls.length })}</span>
								<span><i class="fa-regular fa-file-lines me-1.5"></i>{m.aiReportFilesCount({ count: totalFiles })}</span>
							</div>
						</div>
					</div>
					<div class="flex shrink-0 items-center gap-1">
						<button
							type="button"
							class="rounded-lg p-2 text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-800"
							onclick={() => (isModalExpanded = !isModalExpanded)}
							title={isModalExpanded ? m.aiReportRestoreSize() : m.aiReportFullscreen()}
							aria-label={isModalExpanded ? m.aiReportRestoreSize() : m.aiReportFullscreen()}
						>
							<i class="fa-solid {isModalExpanded ? 'fa-compress' : 'fa-expand'}"></i>
						</button>
						<button
							type="button"
							class="rounded-lg p-2 text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-800"
							onclick={closeModal}
							title={m.close()}
							aria-label={m.close()}
						>
							<i class="fa-solid fa-xmark text-lg"></i>
						</button>
					</div>
				</div>
			</header>

			<!-- Body -->
			<div class="flex-1 overflow-y-auto px-6 py-6" use:revealSections>
				<!-- Verdict cards -->
				<section class="grid grid-cols-2 gap-3 lg:grid-cols-4">
					<!-- Compliance -->
					<div class="col-span-2 flex items-center gap-4 rounded-xl border bg-white p-4 shadow-sm lg:col-span-1 {TONES[statusTone].border}">
						<div class="flex h-11 w-11 shrink-0 items-center justify-center rounded-full {TONES[statusTone].soft}">
							<i class="fa-solid {TONES[statusTone].icon} text-lg {TONES[statusTone].text}"></i>
						</div>
						<div class="min-w-0">
							<p class="text-[11px] font-semibold uppercase tracking-wider text-gray-500">{m.compliance()}</p>
							<p class="mt-0.5 text-base font-semibold leading-tight {TONES[statusTone].text}" dir="auto">
								{statusLabel ?? '—'}
							</p>
						</div>
					</div>

					<!-- Score -->
					<div class="flex items-center gap-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
						<div class="relative h-12 w-12 shrink-0">
							<svg viewBox="0 0 36 36" class="h-12 w-12 -rotate-90">
								<circle cx="18" cy="18" r="15.5" fill="none" stroke="#E5E9F0" stroke-width="3.5" />
								{#if scoreValue !== null}
									<circle
										cx="18" cy="18" r="15.5" fill="none"
										stroke="currentColor" stroke-width="3.5" stroke-linecap="round"
										class={getScoreColor(scoreValue)}
										stroke-dasharray="{Math.max(0, Math.min(100, scoreValue)) * 0.974} 97.4"
									/>
								{/if}
							</svg>
							<span class="absolute inset-0 flex items-center justify-center text-xs font-bold {getScoreColor(scoreValue)}">
								{scoreValue ?? '—'}
							</span>
						</div>
						<div>
							<p class="text-[11px] font-semibold uppercase tracking-wider text-gray-500">{m.score()}</p>
							<p class="mt-0.5 text-base font-semibold text-gray-900">
								{#if scoreValue !== null}{scoreValue}<span class="text-sm font-normal text-gray-400"> / 100</span>{:else}—{/if}
							</p>
						</div>
					</div>

					<!-- Evidence quality -->
					<div class="flex items-center gap-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
						<div class="flex h-11 w-11 shrink-0 items-center justify-center rounded-full {TONES[qualityTone].soft}">
							<i class="fa-solid fa-magnifying-glass-chart {TONES[qualityTone].text}"></i>
						</div>
						<div class="min-w-0">
							<p class="text-[11px] font-semibold uppercase tracking-wider text-gray-500">{m.evidenceQualityPlain()}</p>
							<p class="mt-0.5 truncate text-base font-semibold capitalize {evidenceQuality ? TONES[qualityTone].text : 'text-gray-400'}" dir="auto">
								{evidenceQuality ?? '—'}
							</p>
						</div>
					</div>

					<!-- Applied controls -->
					<div class="flex items-center gap-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
						<div class="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#0077CC]/10">
							<i class="fa-solid fa-shield-halved text-[#0064B0]"></i>
						</div>
						<div>
							<p class="text-[11px] font-semibold uppercase tracking-wider text-gray-500">{m.appliedControlsHeading()}</p>
							<p class="mt-0.5 text-base font-semibold text-gray-900">{appliedControls.length}</p>
						</div>
					</div>
				</section>

				<!-- Summary -->
				{#if hasStructured && summaryText && typeof summaryText === 'string'}
					{@render reportSection('fa-align-left', m.summary())}
					<article class="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
						<p class="whitespace-pre-wrap text-[15px] leading-8 text-gray-800" dir="auto">{summaryText}</p>
					</article>
				{/if}

				<!-- Free-text report (older analyses) -->
				{#if markdownText && typeof markdownText === 'string'}
					{@render reportSection('fa-file-lines', m.summary())}
					<article class="prose prose-sm max-w-none rounded-xl border border-gray-200 bg-white p-5 text-gray-800 shadow-sm" dir="auto">
						<MarkdownRenderer content={markdownText} />
					</article>
				{/if}

				<!-- Gaps -->
				{#if hasStructured}
					{@render reportSection('fa-triangle-exclamation', m.aiReportGaps(), gapItems.length)}
					{#if gapItems.length === 0}
						<div class="flex items-center gap-3 rounded-xl border border-emerald-200 bg-emerald-50/60 p-4 text-sm text-emerald-800">
							<i class="fa-solid fa-circle-check"></i>{m.noGapsIdentified()}
						</div>
					{:else}
						<ol class="space-y-3">
							{#each gapItems as item, idx}
								{@const gTitle = typeof item === 'object' ? (getField(item, 'title') || getField(item, 'gapTitle') || getField(item, 'findingName')) : null}
								{@const gRequirement = typeof item === 'object' ? (getField(item, 'requirement') || getField(item, 'requirement_text')) : null}
								{@const gCurrentState = typeof item === 'object' ? (getField(item, 'currentState') || getField(item, 'current_state') || getField(item, 'currentStatus')) : null}
								{@const gGap = typeof item === 'string' ? item : (getField(item, 'gap') || getField(item, 'description') || getField(item, 'text'))}
								{@const gRec = typeof item === 'object' ? (getField(item, 'recommendation') || getField(item, 'action')) : null}
								<li class="overflow-hidden rounded-xl border border-gray-200 border-s-4 border-s-amber-500 bg-white shadow-sm">
									<div class="flex items-start gap-4 p-5">
										<span class="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-amber-100 text-xs font-bold text-amber-800">
											{idx + 1}
										</span>
										<div class="min-w-0 flex-1 space-y-3" dir="auto">
											{#if gTitle}
												<h5 class="font-semibold text-gray-900">{gTitle}</h5>
											{/if}
											{#if gGap}
												<p class="text-[15px] leading-7 text-gray-800">{gGap}</p>
											{/if}
											{#if gRequirement || gCurrentState}
												<dl class="grid gap-3 text-sm sm:grid-cols-2">
													{#if gRequirement}
														<div>
															<dt class="text-[11px] font-semibold uppercase tracking-wider text-gray-500">{m.requirement()}</dt>
															<dd class="mt-0.5 text-gray-700">{gRequirement}</dd>
														</div>
													{/if}
													{#if gCurrentState}
														<div>
															<dt class="text-[11px] font-semibold uppercase tracking-wider text-gray-500">{m.currentStateLabel()}</dt>
															<dd class="mt-0.5 text-gray-700">{gCurrentState}</dd>
														</div>
													{/if}
												</dl>
											{/if}
											{#if gRec}
												<div class="rounded-lg border border-[#0077CC]/15 bg-[#0077CC]/[0.04] p-3.5">
													<p class="mb-1 text-[11px] font-semibold uppercase tracking-wider text-[#0064B0]">
														<i class="fa-solid fa-lightbulb me-1.5"></i>{m.aiReportRecommendation()}
													</p>
													<p class="text-sm leading-6 text-gray-800">{gRec}</p>
												</div>
											{/if}
										</div>
									</div>
									<div class="flex justify-end border-t border-gray-100 bg-gray-50/70 px-5 py-2.5">
										<button
											type="button"
											class="inline-flex items-center gap-1.5 rounded-lg border border-[#0A1628]/15 bg-white px-3 py-1.5 text-xs font-semibold text-[#0A1628] transition-colors hover:border-[#0A1628] hover:bg-[#0A1628] hover:text-white"
											onclick={() => openConvertGapToFindingModal(idx, gGap, gRec, gTitle)}
										>
											<i class="fa-solid fa-clipboard-list"></i>
											{m.convertToFinding()}
										</button>
									</div>
								</li>
							{/each}
						</ol>
					{/if}
				{/if}

				<!-- Evidence sources -->
				{#if appliedControls.length > 0}
					{@render reportSection('fa-layer-group', m.aiReportEvidenceSources(), appliedControls.length)}
					<div class="grid grid-cols-1 gap-3 md:grid-cols-2">
						{#each appliedControls as ac}
							<div class="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
								<div class="flex items-start gap-3">
									<div class="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[#0077CC]/10">
										<i class="fa-solid fa-shield-halved text-sm text-[#0064B0]"></i>
									</div>
									<div class="min-w-0 flex-1">
										<p class="truncate text-sm font-semibold text-gray-900" dir="auto" title={ac.name}>{ac.name}</p>
										<p class="mt-0.5 text-xs text-gray-500">
											{m.aiReportEvidenceCount({ count: ac.evidenceCount || 0 })}
											<span class="mx-1 text-gray-300">|</span>
											{m.aiReportFilesCount({ count: ac.fileNames?.length || 0 })}
											{#if ac.status}
												<span class="mx-1 text-gray-300">|</span>
												<span class="capitalize">{ac.status.replace(/_/g, ' ')}</span>
											{/if}
										</p>
									</div>
								</div>
								{#if ac.fileNames && ac.fileNames.length > 0}
									<ul class="mt-3 space-y-1.5 border-t border-gray-100 pt-3">
										{#each ac.fileNames as fname}
											<li class="flex items-center gap-2 text-xs text-gray-600" title={fname}>
												<i class="fa-regular fa-file-lines shrink-0 text-gray-400"></i>
												<span class="truncate" dir="auto">{fname}</span>
											</li>
										{/each}
									</ul>
								{/if}
							</div>
						{/each}
					</div>
				{/if}

				<!-- Fallback: nothing recognisable, show the raw result -->
				{#if hasStructured && getOrderedSections(result).length === 0 && !summaryText}
					{@const displayResult = stripHiddenKeys(Object.fromEntries(
						Object.entries(result).filter(([k]) => !metadataKeys.has(k) && !metadataKeys.has(k.toLowerCase()))
					))}
					<div class="mt-6 rounded-xl border border-gray-200 bg-white p-4">
						<pre class="whitespace-pre-wrap text-sm text-gray-700">{JSON.stringify(displayResult, null, 2)}</pre>
					</div>
				{/if}
			</div>

			<!-- Footer -->
			<footer class="shrink-0 border-t border-gray-200 bg-white px-6 py-4">
				<div class="flex flex-wrap items-center gap-3">
					<p class="flex items-center gap-2 text-xs text-gray-500">
						<i class="fa-solid fa-circle-info text-gray-400"></i>{m.aiReportDisclaimer()}
					</p>
					<div class="flex-1"></div>
					{#if applyError}
						<span class="text-xs text-red-600">{applyError}</span>
					{/if}
					<button
						type="button"
						class="inline-flex items-center rounded-lg px-4 py-2 text-sm font-medium text-gray-600 transition-colors hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50"
						disabled={isApplyingResults}
						onclick={closeModal}
					>
						{m.close()}
					</button>
					<button
						type="button"
						class="inline-flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-semibold text-gray-700 shadow-sm transition-colors hover:border-gray-400 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50"
						disabled={isApplyingResults || isAnalyzing}
						onclick={() => {
							reanalysisPrompt = '';
							showReanalysisModal = true;
						}}
					>
						<i class="fa-solid fa-rotate"></i>
						{m.reAnalyze()}
					</button>
					<button
						type="button"
						class="inline-flex items-center gap-2 rounded-lg bg-[#0A1628] px-4 py-2 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-[#1a2740] disabled:cursor-not-allowed disabled:opacity-60"
						disabled={isApplyingResults}
						onclick={() => applyResults(selectedAnalysis?.id || null)}
					>
						{#if isApplyingResults}
							<i class="fa-solid fa-circle-notch fa-spin"></i>
							{m.aiReportApplying()}
						{:else}
							<i class="fa-solid fa-check-double"></i>
							{m.aiReportApplyResults()}
						{/if}
					</button>
				</div>
			</footer>
		</div>
	</div>
{/if}

<!-- Re-Analysis Prompt Modal -->
{#if showReanalysisModal}
	<div
		class="fixed inset-0 z-[60] flex items-center justify-center"
		role="dialog"
		aria-modal="true"
		onkeydown={(e) => e.key === 'Escape' && (showReanalysisModal = false)}
	>
		<div class="absolute inset-0 bg-black/50 backdrop-blur-sm" onclick={() => (showReanalysisModal = false)}></div>
		<div class="relative bg-white rounded-2xl shadow-2xl w-full max-w-lg mx-4 overflow-hidden">
			<!-- Header -->
			<div class="flex items-center gap-3 px-6 py-4 border-b border-gray-200 bg-gradient-to-r from-amber-50 to-white">
				<div class="p-2 bg-amber-100 rounded-lg">
					<i class="fa-solid fa-rotate text-amber-600 text-lg"></i>
				</div>
				<div>
					<h3 class="text-lg font-bold text-gray-800">{m.reAnalyze()}</h3>
					<p class="text-sm text-gray-500">{m.provideAiInstructions()}</p>
				</div>
				<div class="flex-1"></div>
				<button
					type="button"
					class="p-2 hover:bg-gray-100 rounded-lg transition-colors"
					onclick={() => (showReanalysisModal = false)}
				>
					<i class="fa-solid fa-xmark text-gray-500 text-lg"></i>
				</button>
			</div>

			<!-- Body -->
			<div class="px-6 py-5 space-y-3">
				<label for="reanalysis-prompt" class="block text-sm font-medium text-gray-700">
					Additional Instructions
				</label>
				<textarea
					id="reanalysis-prompt"
					bind:value={reanalysisPrompt}
					class="w-full h-36 px-4 py-3 border border-gray-300 rounded-xl text-sm text-gray-700
						placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-amber-500/40
						focus:border-amber-500 resize-none transition-all"
					placeholder={m.reanalyzeInstructions()}
				></textarea>
				<p class="text-xs text-gray-400">
					These instructions will be appended to the analysis prompt. Leave empty to re-run with default settings.
				</p>
			</div>

			<!-- Footer -->
			<div class="flex items-center justify-end gap-3 px-6 py-4 border-t border-gray-200 bg-gray-50">
				<button
					type="button"
					class="btn preset-filled-surface-200-800 transition-all duration-200"
					onclick={() => (showReanalysisModal = false)}
				>
					{m.cancel()}
				</button>
				<button
					type="button"
					class="btn bg-amber-500 hover:bg-amber-600 text-white shadow-sm font-semibold transition-all duration-200"
					onclick={runReanalysis}
				>
					<i class="fa-solid fa-play mr-2"></i>
					Run Analysis
				</button>
			</div>
		</div>
	</div>
{/if}

{#if showGapFindingModal && gapFindingPrefill}
	<ConvertGapToFindingModal prefill={gapFindingPrefill} onClose={closeConvertGapToFindingModal} />
{/if}

<style>
	/* Report sections reveal one after another (classes set by revealSections) */
	:global(.ai-reveal) {
		opacity: 0;
		transform: translateY(32px) scale(0.98);
		filter: blur(3px);
		transition:
			opacity 0.9s ease,
			transform 1.1s cubic-bezier(0.16, 1, 0.3, 1),
			filter 0.9s ease;
		transition-delay: var(--reveal-delay, 0ms);
	}
	:global(.ai-reveal.ai-revealed) {
		opacity: 1;
		transform: none;
		filter: none;
	}
	@media (prefers-reduced-motion: reduce) {
		:global(.ai-reveal) {
			opacity: 1;
			transform: none;
			filter: none;
		}
	}
	.ai-progress-orb {
		box-shadow: 0 0 0 8px rgb(0 119 204 / 0.05);
	}
</style>
