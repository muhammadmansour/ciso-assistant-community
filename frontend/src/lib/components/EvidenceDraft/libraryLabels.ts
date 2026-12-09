import { m } from '$paraglide/messages';
import type { LibraryItem, LibraryKind } from '$lib/utils/evidenceDraft';

export function kindLabel(kind: LibraryKind): string {
	switch (kind) {
		case 'risk-scenarios':
			return m.evdKindRiskScenarios();
		case 'risk-matrix':
			return m.evdKindRiskMatrix();
		case 'document':
			return m.evdKindDocument();
		case 'evidence':
			return m.evdKindEvidence();
		case 'applied-control':
			return m.evdKindAppliedControl();
		case 'policy':
			return m.evdKindPolicy();
		case 'framework':
			return m.frameworks();
		case 'requirement':
			return m.evdKindRequirement();
		case 'finding':
			return m.evdKindFinding();
		case 'asset':
			return m.evdKindAsset();
		case 'third-party':
			return m.evdKindThirdParty();
		case 'upload':
			return m.evdKindUpload();
		case 'guidance':
			return m.evdEvidenceGuidance();
		case 'risk-assessment':
			return m.evdKindRiskAssessment();
		case 'security-exception':
			return m.evdKindException();
		case 'ai-analysis':
			return m.evdKindAiAnalysis();
	}
}

export function displayName(item: LibraryItem): string {
	if (item.kind === 'guidance') return m.evdEvidenceGuidance();
	if (item.kind === 'risk-scenarios' && (item.count ?? 0) > 1)
		return `${m.evdLinkedRiskScenarios()} (${item.count})`;
	return item.name;
}
