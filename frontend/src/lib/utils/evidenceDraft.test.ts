import { describe, expect, it } from 'vitest';
import {
	PLACEHOLDER,
	authoredText,
	buildTemplateDraft,
	checklistFromRequirements,
	coverage,
	outlineFromMarkdown,
	outlineNumbers,
	removeLibraryReferences,
	type DraftInput,
	type DraftRequirement
} from './evidenceDraft';

const req = (over: Partial<DraftRequirement> = {}): DraftRequirement => ({
	id: 'r1',
	ref_id: 'AI.AQ.GO.3',
	name: 'Reliability and Safety',
	description: '',
	typical_evidence: '',
	...over
});

describe('checklistFromRequirements', () => {
	it('reads typical evidence line by line, dropping bullets and duplicates', () => {
		const items = checklistFromRequirements([
			req({ typical_evidence: '- A documented way to assess AI risks\n* Risk levels.\n- Risk levels' })
		]);
		expect(items).toEqual([
			{ text: 'A documented way to assess AI risks', refId: 'AI.AQ.GO.3' },
			{ text: 'Risk levels', refId: 'AI.AQ.GO.3' }
		]);
	});

	it('falls back to description sentences', () => {
		const items = checklistFromRequirements([
			req({ description: 'Assess AI risks before go-live. Name an owner for the procedure.' })
		]);
		expect(items.map((i) => i.text)).toEqual([
			'Assess AI risks before go-live',
			'Name an owner for the procedure'
		]);
	});

	it('caps the items per requirement and skips empty requirements', () => {
		const many = Array.from({ length: 10 }, (_, i) => `Point number ${i}`).join('\n');
		expect(checklistFromRequirements([req({ typical_evidence: many })], 3)).toHaveLength(3);
		expect(checklistFromRequirements([req()])).toEqual([]);
	});
});

const input = (over: Partial<DraftInput> = {}): DraftInput => ({
	locale: 'en',
	title: 'AI risk assessment procedure',
	documentTypeLabel: 'Procedure',
	brief: 'A procedure for assessing AI risks before go-live.',
	requirements: [req()],
	checklist: [{ text: 'A documented way to assess AI risks', refId: 'AI.AQ.GO.3' }],
	library: [
		{ key: 'd', kind: 'document', id: 'doc-1', name: 'AI governance charter' },
		{ key: 'g', kind: 'guidance', name: 'Evidence guidance', alwaysOn: true }
	],
	tone: 'formal',
	length: 2,
	...over
});

describe('buildTemplateDraft', () => {
	it('builds titled, numbered sections with the brief, requirements and sources', () => {
		const md = buildTemplateDraft(input());
		expect(md.startsWith('# AI risk assessment procedure\n')).toBe(true);
		expect(md).toContain('## 1. Purpose\n\nA procedure for assessing AI risks before go-live.');
		expect(md).toContain('- **AI.AQ.GO.3** Reliability and Safety');
		expect(md).toContain('## 4. A documented way to assess AI risks');
		expect(md).toContain('- Document: [AI governance charter](document:doc-1)');
		// Guidance is a drafting aid, not a cited source.
		expect(md).not.toContain('Evidence guidance');
	});

	it('writes Arabic headings for the Arabic draft', () => {
		const md = buildTemplateDraft(input({ locale: 'ar' }));
		expect(md).toContain('## 1. الغرض');
		expect(md).toContain('المتطلبات المشمولة');
	});

	it('uses a template body instead of the default scope, roles and records', () => {
		const md = buildTemplateDraft(input({ templateContent: '# Template\n\n## Procedure steps\n\nStep one.' }));
		expect(md).toContain('## Procedure steps');
		expect(md).not.toContain('# Template');
		expect(md).not.toContain('Roles and responsibilities');
	});

	it('adds a starting point when drafting from an existing evidence', () => {
		const md = buildTemplateDraft(
			input({ startFrom: { key: 'e', kind: 'evidence', name: 'AI risk register export, Q3', text: 'Quarterly export.' } })
		);
		expect(md).toContain('## 2. Starting point\n\n**AI risk register export, Q3**\n\nQuarterly export.');
	});
});

describe('coverage', () => {
	const checklist = [
		{ text: 'A documented way to assess AI risks', refId: 'X' },
		{ text: 'An owner is named for AI risk', refId: 'X' }
	];

	it('does not count placeholders as coverage', () => {
		const md = buildTemplateDraft(input({ checklist }));
		expect(coverage(md, checklist)).toEqual([false, false]);
	});

	it('counts a section once it has real text', () => {
		const md = buildTemplateDraft(input({ checklist })).replace(
			`${PLACEHOLDER} Describe how the organization does this, who does it and how often. (X)_`,
			'Every new AI use case is scored by the risk team against the five by five matrix before any launch decision.'
		);
		expect(coverage(md, checklist)).toEqual([true, false]);
	});

	it('matches key words when the item has no section of its own', () => {
		const md = '# Doc\n\nThe chief data officer is the named owner for every AI risk.';
		expect(coverage(md, checklist)).toEqual([false, true]);
	});
});

describe('outline and authored text', () => {
	it('lists headings outside code fences', () => {
		const md = '# A\n\n```\n# not a heading\n```\n\n## B\n#### too deep';
		expect(outlineFromMarkdown(md)).toEqual([
			{ level: 1, text: 'A', line: 0 },
			{ level: 2, text: 'B', line: 6 }
		]);
	});

	it('drops placeholder lines', () => {
		expect(authoredText(`Real\n${PLACEHOLDER} hint_\nMore`)).toBe('Real\nMore');
	});
});

describe('buildTemplateDraft with blueprint sections', () => {
	const t = (en: string, ar = en) => ({ en, ar });
	const sections = [
		{ key: 'purpose', kind: 'text', required: true, skip_with_template: false, title: t('Purpose', 'الغرض'), guidance: t('Say why.') },
		{ key: 'scope', kind: 'text', required: true, skip_with_template: true, title: t('Scope'), guidance: t('Say where.') },
		{ key: 'requirements', kind: 'requirements', required: true, skip_with_template: false, title: t('Requirements addressed'), guidance: {} },
		{ key: 'coverage', kind: 'coverage_items', required: true, skip_with_template: false, title: t('Covers'), guidance: t('How it is done.') },
		{ key: 'review', kind: 'text', required: true, skip_with_template: false, title: t('Review'), guidance: t('How often.') }
	] as const;
	const input = (over: Partial<DraftInput> = {}): DraftInput => ({
		locale: 'en',
		title: 'Chair evidence',
		documentTypeLabel: 'Procedure',
		brief: '',
		requirements: [req()],
		checklist: [{ text: 'Chair is from top management', refId: 'AI.AQ.GO.3' }],
		library: [],
		tone: 'formal',
		length: 2,
		sections: sections.map((s) => ({ ...s })),
		...over
	});

	it('lays out the sections in blueprint order, one per coverage item', () => {
		const headings = outlineFromMarkdown(buildTemplateDraft(input()))
			.filter((h) => h.level === 2)
			.map((h) => h.text);
		expect(headings).toEqual([
			'1. Purpose',
			'2. Scope',
			'3. Requirements addressed',
			'4. Chair is from top management',
			'5. Review'
		]);
	});

	it('uses the locale and puts a template in place of its skipped sections', () => {
		const md = buildTemplateDraft(
			input({ locale: 'ar', templateContent: '# T\n## Steps\nDo it.' })
		);
		expect(md).toContain('## 1. الغرض');
		expect(md).not.toContain('Scope');
		expect(md.indexOf('## Steps')).toBeLessThan(md.indexOf('Requirements addressed'));
	});

	it('writes the brief under Purpose and guidance under the others', () => {
		const md = buildTemplateDraft(input({ brief: 'Shows who chairs the committee.' }));
		expect(md).toContain('## 1. Purpose\n\nShows who chairs the committee.');
		expect(md).toContain(`${PLACEHOLDER} How often.`);
	});
});

describe('removeLibraryReferences', () => {
	const doc = { kind: 'document' as const, id: 'd1', name: 'Cloud computing policy', href: '/document-containers/d1/document' };
	const draft = [
		'# Charter',
		'',
		'## Sources',
		'- Document: [Cloud computing policy](document:d1)',
		'- Evidence: Cloud migration roadmap',
		'',
		'[Cloud computing policy](document:d1)',
		'',
		'The rules follow the [policy](document:d1) approved in 2024.',
		'Our Cloud computing policy applies to all systems.'
	].join('\n');

	it('deletes list items and bare links, and unlinks prose', () => {
		const { markdown, removed } = removeLibraryReferences(draft, doc);
		expect(removed).toBe(2);
		expect(markdown).not.toContain('document:d1');
		expect(markdown).toContain('- Evidence: Cloud migration roadmap');
		expect(markdown).toContain('The rules follow the policy approved in 2024.');
		expect(markdown).toContain('Our Cloud computing policy applies to all systems.');
		expect(markdown).not.toMatch(/\n{3,}/);
	});

	it('matches items without an id by name in list items', () => {
		const { markdown, removed } = removeLibraryReferences(draft, {
			kind: 'evidence',
			name: 'Cloud migration roadmap'
		});
		expect(removed).toBe(1);
		expect(markdown).not.toContain('Cloud migration roadmap');
	});

	it('leaves a draft without references alone', () => {
		expect(removeLibraryReferences('# Title\n\nText', doc)).toEqual({ markdown: '# Title\n\nText', removed: 0 });
	});
});

describe('coverage in Arabic', () => {
	it('matches words with joined prefixes and other spellings', () => {
		const draft =
			'# ميثاق\n\n## رئيس اللجنة العليا\n\nيوجه حاكمة تقنية المعلومات تفاصيل التعيين بما في ذلك جهة الإصدار وتاريخ الإصدار ورقم المرجع بناء على نموذج تفاصيل قرار التعيين.';
		const item = { text: 'تفاصيل قرار التعيين: الجهة المصدرة، التاريخ، ورقم المرجع.', refId: '5-108-01' };
		expect(coverage(draft, [item])).toEqual([true]);
	});
	it('still needs most of the words', () => {
		const item = { text: 'تفاصيل قرار التعيين: الجهة المصدرة، التاريخ، ورقم المرجع.', refId: 'x' };
		expect(coverage('# T\n\n## A\n\nنص عن موضوع آخر تماماً.', [item])).toEqual([false]);
	});
});

describe('placeholders written by the editor', () => {
	it('are left out in either italic form, on their own line or after a sentence', () => {
		const md = 'Real text. *✎ Supply the date.*\n\n*✎ Supply the owner.*\n\n_✎ Supply the number._';
		expect(authoredText(md)).not.toContain('Supply');
		expect(authoredText(md)).toContain('Real text.');
	});
});

describe('outline numbers', () => {
	it('numbers sections under the title, and subsections with a dot', () => {
		const md = '# Title\n\n## Scope\n\n## Method\n\n### Levels\n\n### Owners\n\n## Review';
		expect(outlineNumbers(outlineFromMarkdown(md))).toEqual(['', '1', '2', '2.1', '2.2', '3']);
	});
	it('numbers from the top level when there is no single title', () => {
		expect(outlineNumbers(outlineFromMarkdown('## A\n\n## B\n\n### B1'))).toEqual(['1', '2', '2.1']);
	});
});
