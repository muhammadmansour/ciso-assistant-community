import { nestedWriteFormAction } from '$lib/utils/actions';
import { BASE_API_URL } from '$lib/utils/constants';
import { getModelInfo } from '$lib/utils/crud';
import { loadValidationFlowFormData } from '$lib/utils/load';
import { ComplianceAssessmentSchema } from '$lib/utils/schemas';
import { type Actions } from '@sveltejs/kit';
import { fail, superValidate } from 'sveltekit-superforms';
import { zod } from 'sveltekit-superforms/adapters';
import type { PageServerLoad } from './$types';
import { z } from 'zod';
import { setFlash } from 'sveltekit-flash-message/server';
import { m } from '$paraglide/messages';

export const load = (async ({ fetch, params }) => {
	const URLModel = 'compliance-assessments';
	const endpoint = `${BASE_API_URL}/${URLModel}/${params.id}/`;
	const objectEndpoint = `${endpoint}object/`;

	const json = (url: string) => fetch(url).then((res) => res.json());

	// The charts are not awaited: the page shows first and fills them in as
	// they arrive (SvelteKit streams these promises to the browser).
	const compliance_assessment_donut_values = json(
		`${BASE_API_URL}/${URLModel}/${params.id}/donut_data/`
	).catch(() => null);
	const global_score = json(`${BASE_API_URL}/${URLModel}/${params.id}/global_score/`).catch(
		() => null
	);
	const threats = json(`${BASE_API_URL}/${URLModel}/${params.id}/threats_metrics/`).catch(
		() => null
	);

	const auditModel = getModelInfo('compliance-assessments');

	// Everything else at once: none of these calls needs another's answer.
	const selectFieldsLoad = Promise.all(
		(auditModel.selectFields ?? []).map(async (selectField) => {
			const response = await fetch(`${BASE_API_URL}/compliance-assessments/${selectField.field}/`);
			if (!response.ok) {
				console.error(`Failed to fetch data for ${selectField.field}: ${response.statusText}`);
				return null;
			}
			const data = await response.json();
			return [
				selectField.field,
				Object.entries(data).map(([key, value]) => ({
					label: value,
					value: selectField.valueType === 'number' ? parseInt(key) : key
				}))
			] as const;
		})
	);
	const appliedControlsLoad = fetch(
		`${BASE_API_URL}/compliance-assessments/${params.id}/action-plan/`
	)
		.then((res) => (res.ok ? res.json() : []))
		.catch(() => []);

	const [
		compliance_assessment,
		object,
		tree,
		frameworksMappings,
		selectFields,
		appliedControlsList
	] = await Promise.all([
		json(endpoint),
		json(objectEndpoint),
		json(`${endpoint}tree/`),
		json(`/compliance-assessments/${params.id}/frameworks`),
		selectFieldsLoad,
		appliedControlsLoad
	]);
	const initialData = { baseline: compliance_assessment.id };
	const auditCreateForm = await superValidate(initialData, zod(ComplianceAssessmentSchema), {
		errors: false
	});

	const cloneInitialData = {
		baseline: compliance_assessment.id,
		framework: compliance_assessment.framework.id,
		perimeter: compliance_assessment.perimeter?.id
	};
	const auditCloneForm = await superValidate(cloneInitialData, zod(ComplianceAssessmentSchema), {
		errors: false
	});

	const selectOptions: Record<string, any> = {};
	for (const entry of selectFields) if (entry) selectOptions[entry[0]] = entry[1];
	auditModel.selectOptions = selectOptions;

	const form = await superValidate(zod(z.object({ id: z.string().uuid() })));

	const { validationFlowForm } = await loadValidationFlowFormData({
		event: { fetch },
		folderId: compliance_assessment.folder.id,
		targetField: 'compliance_assessments',
		targetIds: [params.id]
	});

	const appliedControlsCount = Array.isArray(appliedControlsList)
		? appliedControlsList.length
		: (appliedControlsList?.count ?? 0);

	return {
		URLModel,
		compliance_assessment,
		auditCreateForm,
		auditCloneForm,
		auditModel,
		object,
		tree,
		compliance_assessment_donut_values,
		global_score,
		threats,
		form,
		frameworksMappings,
		validationFlowForm,
		appliedControlsCount,
		title: compliance_assessment.name
	};
}) satisfies PageServerLoad;

export const actions: Actions = {
	create: async (event) => {
		const request = event.request.clone();
		const formData = await request.formData();
		const form = await superValidate(formData, zod(ComplianceAssessmentSchema));
		const redirectToWrittenObject = Boolean(form.data.baseline);
		return nestedWriteFormAction({ event, action: 'create', redirectToWrittenObject });
	},
	createSuggestedControls: async (event) => {
		const formData = await event.request.formData();

		if (!formData) {
			return fail(400, { form: null });
		}

		const schema = z.object({ id: z.string().uuid() });
		const form = await superValidate(formData, zod(schema));

		const response = await event.fetch(
			`/compliance-assessments/${event.params.id}/suggestions/applied-controls`,
			{
				method: 'POST',
				headers: {
					'Content-Type': 'application/json'
				}
			}
		);
		if (response.ok) {
			setFlash(
				{
					type: 'success',
					message: m.createAppliedControlsFromSuggestionsSuccess()
				},
				event
			);
		} else {
			setFlash(
				{
					type: 'error',
					message: m.createAppliedControlsFromSuggestionsError()
				},
				event
			);
		}
		return { form };
	},
	syncToActions: async (event) => {
		const formData = await event.request.formData();

		if (!formData) {
			return fail(400, { form: null });
		}

		const schema = z.object({ id: z.string().uuid() });
		const form = await superValidate(formData, zod(schema));

		const response = await event.fetch(
			`${BASE_API_URL}/compliance-assessments/${event.params.id}/syncToActions/?dry_run=false`,
			{
				method: 'POST',
				headers: {
					'Content-Type': 'application/json'
				}
			}
		);
		if (response.ok) {
			setFlash(
				{
					type: 'success',
					message: m.syncToAppliedControlsSuccess()
				},
				event
			);
		} else {
			setFlash(
				{
					type: 'error',
					message: m.syncToAppliedControlsError()
				},
				event
			);
		}
		return { form, message: { requirementAssessmentsSync: await response.json() } };
	}
};
