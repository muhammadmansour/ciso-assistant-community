// Drafting logic for the "new evidence document" page: what the document should
// cover, a template-based first draft (no AI), and how much of it is covered.
// Plain functions, so the page stays thin and this stays testable.

export type DraftLocale = 'en' | 'ar';

export interface DraftRequirement {
	id: string;
	ref_id: string;
	name: string;
	description: string;
	typical_evidence: string;
	/** The section (parent requirement) it sits under, for grouping. */
	parent?: { id: string; ref_id: string; name: string } | null;
	/** Evidence already linked to its requirement assessment. */
	evidenceCount?: number;
}

export interface ChecklistItem {
	text: string;
	refId: string;
	/** Where the item comes from, when the AI wrote it. */
	source?: string;
}

/** A section of a document blueprint (doc_management.BlueprintSection). */
export interface BlueprintSectionDef {
	key: string;
	kind: 'text' | 'starting_point' | 'requirements' | 'coverage_items' | 'sources';
	required: boolean;
	skip_with_template: boolean;
	title: Record<string, string>;
	guidance: Record<string, string>;
}

export type LibraryKind =
	| 'risk-scenarios'
	| 'risk-matrix'
	| 'document'
	| 'evidence'
	| 'applied-control'
	| 'policy'
	| 'framework'
	| 'requirement'
	| 'finding'
	| 'asset'
	| 'third-party'
	| 'guidance'
	| 'upload'
	| 'risk-assessment'
	| 'security-exception'
	| 'ai-analysis';

export interface LibraryItem {
	key: string;
	kind: LibraryKind;
	id?: string;
	name: string;
	/** Extra text the draft and the assistant can use: a description, file excerpt. */
	text?: string;
	href?: string;
	count?: number;
	/** Already linked to the applied control this document is drafted for. */
	linkedToControl?: boolean;
	/** Special sources stay on and cannot be removed. */
	alwaysOn?: boolean;
	/** An upload is indexed (its text extracted) before it can be used. */
	status?: 'indexing' | 'ready' | 'failed';
	/** Upload progress, 0-100, while the file is sent; absent while the server indexes it. */
	progress?: number;
	error?: string;
	pages?: number;
	/** An upload's file indexed in Gemini File Search (like an evidence file),
	 * so the assistant retrieves its relevant passages. */
	file?: string;
	fileStatus?: 'pending' | 'uploading' | 'indexed' | 'failed';
}

/** What the server returns for an upload: its text, and its File Search index. */
export interface IndexedUpload {
	text: string;
	pages: number;
	file?: string;
	fileStatus?: LibraryItem['fileStatus'];
}

export type Tone = 'formal' | 'plain' | 'regulatory';
export type Length = 1 | 2 | 4;

export interface DraftInput {
	locale: DraftLocale;
	title: string;
	documentTypeLabel: string;
	brief: string;
	requirements: DraftRequirement[];
	checklist: ChecklistItem[];
	library: LibraryItem[];
	tone: Tone;
	length: Length;
	/** Tone or length asked for in the author's own words. */
	customStyle?: string;
	/** Markdown of a chosen document template, used as the body's skeleton. */
	templateContent?: string;
	/** An existing evidence the draft starts from. */
	startFrom?: LibraryItem;
	/** The blueprint's sections; without them the built-in evidence sections are used. */
	sections?: BlueprintSectionDef[];
}

/** Lines starting with this are guidance for the author, not document text. */
export const PLACEHOLDER = '_✎';

const LABELS: Record<DraftLocale, Record<string, string>> = {
	en: {
		draftNote: 'Template draft. Replace each ✎ note with your own text.',
		purpose: 'Purpose',
		scope: 'Scope',
		scopeHint: 'Say which systems, teams and use cases this applies to, and which it does not.',
		requirements: 'Requirements addressed',
		coverHint: 'Describe how the organization does this, who does it and how often.',
		roles: 'Roles and responsibilities',
		rolesHint: 'Name the owner of this document and who carries out each step.',
		records: 'Records and evidence',
		recordsHint: 'List the records this produces and where they are kept.',
		sources: 'Sources in Muhkam',
		startingPoint: 'Starting point',
		startingPointHint: 'This draft builds on an existing evidence. Carry over what still holds.',
		review: 'Review and approval',
		reviewHint: 'Say how often this document is reviewed and who approves it.',
		toneFormal: 'Write in a formal register.',
		tonePlain: 'Write in plain language: short sentences, everyday words.',
		toneRegulatory: 'Write in clause style, with numbered clauses.',
		lengthDetailed: 'Be detailed: 4 pages or more.',
		length: 'Aim for about {n} page(s).',
		purposeHint: 'Say what this document is for.'
	},
	ar: {
		draftNote: 'مسودة من قالب. استبدل كل ملاحظة ✎ بنصك.',
		purpose: 'الغرض',
		scope: 'النطاق',
		scopeHint:
			'حدد الأنظمة والفرق وحالات الاستخدام التي ينطبق عليها هذا المستند، وما لا ينطبق عليه.',
		requirements: 'المتطلبات المشمولة',
		coverHint: 'صف كيف تقوم الجهة بذلك، ومن يقوم به، وكم مرة.',
		roles: 'الأدوار والمسؤوليات',
		rolesHint: 'حدد مالك هذا المستند ومن ينفذ كل خطوة.',
		records: 'السجلات والأدلة',
		recordsHint: 'اذكر السجلات الناتجة وأين تحفظ.',
		sources: 'المصادر في محكم',
		startingPoint: 'نقطة البداية',
		startingPointHint: 'تبني هذه المسودة على دليل قائم. انقل منه ما زال صالحاً.',
		review: 'المراجعة والاعتماد',
		reviewHint: 'حدد دورية مراجعة هذا المستند ومن يعتمده.',
		toneFormal: 'اكتب بأسلوب رسمي.',
		tonePlain: 'اكتب بلغة بسيطة: جمل قصيرة وكلمات مألوفة.',
		toneRegulatory: 'اكتب بصياغة البنود، مع ترقيم البنود.',
		lengthDetailed: 'كن مفصلاً: 4 صفحات أو أكثر.',
		length: 'استهدف نحو {n} صفحة.',
		purposeHint: 'اذكر الغرض من هذا المستند.'
	}
};

const KIND_LABELS: Record<DraftLocale, Record<LibraryKind, string>> = {
	en: {
		'risk-scenarios': 'Risk scenarios',
		'risk-matrix': 'Risk matrix',
		document: 'Document',
		evidence: 'Evidence',
		'applied-control': 'Applied control',
		policy: 'Policy',
		framework: 'Framework',
		guidance: 'Guidance',
		upload: 'Uploaded file',
		requirement: 'Requirement',
		finding: 'Finding',
		asset: 'Asset',
		'third-party': 'Third party',
		'risk-assessment': 'Risk assessment',
		'security-exception': 'Exception',
		'ai-analysis': 'AI analysis result'
	},
	ar: {
		'risk-scenarios': 'سيناريوهات المخاطر',
		'risk-matrix': 'مصفوفة المخاطر',
		document: 'مستند',
		evidence: 'دليل',
		'applied-control': 'ضابط مطبق',
		policy: 'سياسة',
		framework: 'إطار',
		guidance: 'إرشادات',
		upload: 'ملف مرفوع',
		requirement: 'متطلب',
		finding: 'ملاحظة',
		asset: 'أصل',
		'third-party': 'طرف ثالث',
		'risk-assessment': 'تقييم مخاطر',
		'security-exception': 'استثناء',
		'ai-analysis': 'نتيجة تحليل الذكاء الاصطناعي'
	}
};

function styleGuidance(input: DraftInput, L: Record<string, string>): string {
	const tone = { formal: L.toneFormal, plain: L.tonePlain, regulatory: L.toneRegulatory }[
		input.tone
	];
	const length =
		input.length >= 4 ? L.lengthDetailed : L.length.replace('{n}', String(input.length));
	return [L.draftNote, tone, length, input.customStyle?.trim()].filter(Boolean).join(' ');
}

function placeholder(text: string): string {
	return `${PLACEHOLDER} ${text}_`;
}

function clean(line: string): string {
	return line
		.replace(/^\s*(?:[-*•▪◦]|\d+[.)]|[a-z][.)])\s+/i, '')
		.replace(/\s+/g, ' ')
		.trim()
		.replace(/[.;:,]+$/, '');
}

/** Points a document must cover, from each requirement's typical evidence, or
 * its description when there is none. */
export function checklistFromRequirements(
	requirements: DraftRequirement[],
	maxPerRequirement = 6
): ChecklistItem[] {
	const seen = new Set<string>();
	const items: ChecklistItem[] = [];
	for (const req of requirements) {
		const source = (req.typical_evidence ?? '').trim() || (req.description ?? '').trim();
		if (!source) continue;
		const pieces = source.includes('\n')
			? source.split(/\r?\n/)
			: source.split(/(?<=[.;])\s+(?=[A-Z؀-ۿ])/);
		let added = 0;
		for (const piece of pieces) {
			const text = clean(piece);
			if (text.length < 4) continue;
			const key = text.toLowerCase();
			if (seen.has(key)) continue;
			seen.add(key);
			items.push({ text, refId: req.ref_id });
			if (++added >= maxPerRequirement) break;
		}
	}
	return items;
}

function sourceLine(item: LibraryItem, locale: DraftLocale): string {
	const kind = KIND_LABELS[locale][item.kind];
	const count = item.count ? ` (${item.count})` : '';
	const name =
		item.kind === 'document' && item.id ? `[${item.name}](document:${item.id})` : item.name;
	return `- ${kind}: ${name}${count}`;
}

/** A first draft built from the template, requirements, checklist and sources. */
export function buildTemplateDraft(input: DraftInput): string {
	if (input.sections?.length) return buildFromSections(input, input.sections);
	const L = LABELS[input.locale];
	const out: string[] = [];
	const guidance = styleGuidance(input, L);

	out.push(`# ${input.title.trim() || input.documentTypeLabel}`, '', placeholder(guidance), '');

	let n = 0;
	const section = (title: string) => {
		n += 1;
		out.push(`## ${n}. ${title}`, '');
	};

	section(L.purpose);
	out.push(input.brief.trim() || placeholder(L.purposeHint), '');

	if (input.startFrom) {
		section(L.startingPoint);
		out.push(`**${input.startFrom.name}**`, '');
		if (input.startFrom.text?.trim()) out.push(input.startFrom.text.trim(), '');
		out.push(placeholder(L.startingPointHint), '');
	}

	if (input.templateContent?.trim()) {
		// Keep the template's own sections; renumbering them is the author's call.
		out.push(input.templateContent.trim().replace(/^#\s.*\n?/, ''), '');
	} else {
		section(L.scope);
		out.push(placeholder(L.scopeHint), '');
	}

	if (input.requirements.length) {
		section(L.requirements);
		for (const req of input.requirements) {
			out.push(`- **${req.ref_id}** ${req.name}`.trimEnd());
		}
		out.push('');
	}

	for (const item of input.checklist) {
		section(item.text);
		out.push(placeholder(`${L.coverHint} (${item.refId})`), '');
	}

	if (!input.templateContent?.trim()) {
		section(L.roles);
		out.push(placeholder(L.rolesHint), '');
		section(L.records);
		out.push(placeholder(L.recordsHint), '');
	}

	const sources = input.library.filter((i) => i.kind !== 'guidance');
	if (sources.length) {
		section(L.sources);
		out.push(...sources.map((i) => sourceLine(i, input.locale)), '');
	}

	section(L.review);
	out.push(placeholder(L.reviewHint), '');

	return (
		out
			.join('\n')
			.replace(/\n{3,}/g, '\n\n')
			.trim() + '\n'
	);
}

/** The draft laid out by a blueprint's sections, in their order. */
function buildFromSections(input: DraftInput, sections: BlueprintSectionDef[]): string {
	const L = LABELS[input.locale];
	const text = (t: Record<string, string>) => t[input.locale] ?? t.en ?? '';
	const hasTemplate = !!input.templateContent?.trim();
	const out: string[] = [];
	const guidance = styleGuidance(input, L);
	out.push(`# ${input.title.trim() || input.documentTypeLabel}`, '', placeholder(guidance), '');

	let n = 0;
	const heading = (title: string) => {
		n += 1;
		out.push(`## ${n}. ${title}`, '');
	};
	let templatePlaced = false;
	const placeTemplate = () => {
		if (!hasTemplate || templatePlaced) return;
		templatePlaced = true;
		// Keep the template's own sections; renumbering them is the author's call.
		out.push(input.templateContent!.trim().replace(/^#\s.*\n?/, ''), '');
	};

	for (const s of sections) {
		if (hasTemplate && s.skip_with_template) {
			placeTemplate();
			continue;
		}
		const hint = text(s.guidance);
		switch (s.kind) {
			case 'starting_point':
				if (!input.startFrom) break;
				heading(text(s.title));
				out.push(`**${input.startFrom.name}**`, '');
				if (input.startFrom.text?.trim()) out.push(input.startFrom.text.trim(), '');
				if (hint) out.push(placeholder(hint), '');
				break;
			case 'requirements':
				if (!input.requirements.length) break;
				heading(text(s.title));
				for (const req of input.requirements) out.push(`- **${req.ref_id}** ${req.name}`.trimEnd());
				out.push('');
				break;
			case 'coverage_items':
				// One section per checklist item, so each can be checked on its own.
				for (const item of input.checklist) {
					heading(item.text);
					out.push(placeholder(`${hint || L.coverHint} (${item.refId})`), '');
				}
				break;
			case 'sources': {
				const sources = input.library.filter((i) => i.kind !== 'guidance');
				if (!sources.length) break;
				heading(text(s.title));
				out.push(...sources.map((i) => sourceLine(i, input.locale)), '');
				break;
			}
			default:
				heading(text(s.title));
				out.push(
					s.key === 'purpose' && input.brief.trim()
						? input.brief.trim()
						: placeholder(hint || L.purposeHint),
					''
				);
		}
	}
	placeTemplate();
	return (
		out
			.join('\n')
			.replace(/\n{3,}/g, '\n\n')
			.trim() + '\n'
	);
}

const STOPWORDS = new Set(
	'that this with from have been they their there which when where what will shall must should about into over under each than then them these those also only such more most other some your ours'.split(
		' '
	)
);

const ARABIC_STOPWORDS = new Set(
	'في من على الى عن مع هذا هذه ذلك تلك التي الذي الذين التي كان كانت او ثم بين حيث عند كل غير قد لا ما لم لن هو هي هم'.split(
		' '
	)
);
const ARABIC = /[؀-ۿ]/;
// Prefixes joined to Arabic words (and, by, for, the...), longest first.
const ARABIC_PREFIXES = ['وبال', 'وال', 'بال', 'كال', 'فال', 'لل', 'ال', 'و', 'ب', 'ل', 'ف'];

/** An Arabic word reduced to a comparable form: one spelling of alef, heh
 * for teh marbuta, yeh for alef maqsura, no diacritics or joined prefix, so
 * "والتاريخ" and "تاريخ", "الجهة" and "جهة" match. */
function arabicStem(word: string): string {
	let w = word
		.replace(/[ً-ْـ]/g, '')
		.replace(/[أإآ]/g, 'ا')
		.replace(/ة/g, 'ه')
		.replace(/ى/g, 'ي');
	for (const p of ARABIC_PREFIXES) {
		if (w.startsWith(p) && w.length - p.length >= 3) {
			w = w.slice(p.length);
			break;
		}
	}
	return w;
}

function words(text: string): string[] {
	const out: string[] = [];
	for (const raw of text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []) {
		if (ARABIC.test(raw)) {
			const w = arabicStem(raw);
			if (w.length >= 3 && !ARABIC_STOPWORDS.has(w)) out.push(w);
		} else if (raw.length > 3 && !STOPWORDS.has(raw)) out.push(raw);
	}
	return out;
}

function normalize(text: string): string {
	return words(text).join(' ');
}

/** The draft without author guidance, so placeholders never count as coverage. */
export function authoredText(markdown: string): string {
	return markdown
		.split(/\r?\n/)
		.filter((line) => !isPlaceholderLine(line))
		.map((line) => line.replace(INLINE_PLACEHOLDER, ' '))
		.join('\n');
}

// The editor writes italics as *…*, the AI as _…_: both are placeholders.
const PLACEHOLDER_LINE = /^\s*[_*]✎/;
// A placeholder after a sentence, up to its closing mark (or the line's end).
const INLINE_PLACEHOLDER = /[_*]✎[^_*\n]*[_*]?/g;

export function isPlaceholderLine(line: string): boolean {
	return PLACEHOLDER_LINE.test(line);
}

/** Per level-2 section of the draft, in order: whether the AI wrote real
 * text under it (lines that are only "✎ add…" guidance do not count). */
export function writtenSections(markdown: string): boolean[] {
	const out: boolean[] = [];
	let inFence = false;
	for (const line of markdown.split(/\r?\n/)) {
		if (/^\s*```/.test(line)) inFence = !inFence;
		if (!inFence && /^##\s/.test(line)) {
			out.push(false);
			continue;
		}
		if (!out.length || out[out.length - 1] || isPlaceholderLine(line)) continue;
		if (/^#{1,6}\s/.test(line)) continue;
		const text = line.replace(INLINE_PLACEHOLDER, ' ');
		if (/[\p{L}\p{N}]/u.test(text)) out[out.length - 1] = true;
	}
	return out;
}

export interface Heading {
	level: number;
	text: string;
	line: number;
}

export function outlineFromMarkdown(markdown: string): Heading[] {
	const headings: Heading[] = [];
	let inFence = false;
	markdown.split(/\r?\n/).forEach((raw, line) => {
		if (/^\s*```/.test(raw)) inFence = !inFence;
		if (inFence) return;
		const m = raw.match(/^(#{1,3})\s+(.+?)\s*#*\s*$/);
		if (m) headings.push({ level: m[1].length, text: m[2], line });
	});
	return headings;
}

/** Words written under the heading whose title matches `item`, or -1 when no
 * heading matches. */
function sectionWords(markdown: string, item: string): number {
	const lines = markdown.split(/\r?\n/);
	const target = normalize(item);
	if (!target) return -1;
	const start = lines.findIndex((l) => /^#{1,6}\s/.test(l) && normalize(l).includes(target));
	if (start < 0) return -1;
	let count = 0;
	for (let i = start + 1; i < lines.length; i++) {
		if (/^#{1,6}\s/.test(lines[i])) break;
		if (isPlaceholderLine(lines[i])) continue;
		count += (lines[i].replace(INLINE_PLACEHOLDER, ' ').match(/[\p{L}\p{N}]+/gu) ?? []).length;
	}
	return count;
}

export const MIN_SECTION_WORDS = 12;

/** Which checklist items the draft covers. An item is covered when its own
 * section has real text, or, without a section of its own, when most of its
 * key words appear in the authored text. */
export function coverage(markdown: string, checklist: ChecklistItem[]): boolean[] {
	const body = new Set(words(authoredText(markdown)));
	return checklist.map((item) => {
		const inSection = sectionWords(markdown, item.text);
		if (inSection >= 0) return inSection >= MIN_SECTION_WORDS;
		const key = [...new Set(words(item.text))];
		if (!key.length) return false;
		const hits = key.filter((w) => body.has(w)).length;
		return hits / key.length >= 0.7;
	});
}

function escapeRegExp(text: string): string {
	return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Take a library item that was removed out of a draft:
 * - list items that name or link to it are deleted (the Sources list, lines
 *   inserted from the library);
 * - a line that is only a link to it is deleted;
 * - other links to it become plain text.
 * Returns the new Markdown and how many lines were deleted.
 */
export function removeLibraryReferences(
	markdown: string,
	item: Pick<LibraryItem, 'id' | 'name' | 'href' | 'kind'>
): { markdown: string; removed: number } {
	if (!markdown) return { markdown, removed: 0 };
	const targets = [
		item.kind === 'document' && item.id ? `document:${item.id}` : '',
		item.href ?? ''
	]
		.filter(Boolean)
		.map(escapeRegExp);
	const link = targets.length
		? new RegExp(`\\[([^\\]]*)\\]\\((?:${targets.join('|')})\\)`, 'g')
		: null;
	const name = (item.name ?? '').trim();
	const listItem = /^\s*(?:[-*+]|\d+[.)])\s+/;
	let removed = 0;
	const out: string[] = [];
	for (const line of markdown.split('\n')) {
		const linked = link ? new RegExp(link.source).test(line) : false;
		const named = name.length >= 3 && line.includes(name);
		if (listItem.test(line) && (linked || named)) {
			removed++;
			continue;
		}
		if (linked && link && !line.replace(link, '').replace(listItem, '').trim()) {
			removed++;
			continue;
		}
		out.push(link ? line.replace(link, '$1') : line);
	}
	// Don't leave a run of blank lines where a block was.
	return { markdown: out.join('\n').replace(/\n{3,}/g, '\n\n'), removed };
}

export interface ChartData {
	title: string;
	unit: string;
	labels: string[];
	values: number[];
}

function escapeXml(text: string): string {
	return text.replace(/[<>&"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

/** A horizontal bar chart as an SVG image in Markdown (a data URL), so it
 * lives in the draft like any image. */
export function chartMarkdown(chart: ChartData, rtl = false): string {
	const rows = chart.labels.map((label, i) => ({ label, value: Number(chart.values[i]) || 0 }));
	const max = Math.max(1, ...rows.map((r) => r.value));
	const width = 640;
	const labelWidth = 200;
	const barArea = width - labelWidth - 80;
	const rowHeight = 34;
	const top = chart.title ? 40 : 12;
	const height = top + rows.length * rowHeight + 12;
	const bars = rows
		.map((r, i) => {
			const y = top + i * rowHeight;
			const w = Math.max(2, (r.value / max) * barArea);
			const value = `${Number.isInteger(r.value) ? r.value : r.value.toFixed(1)}${chart.unit ? ' ' + chart.unit : ''}`;
			const labelX = rtl ? width - 8 : labelWidth - 10;
			const barX = rtl ? width - labelWidth - w : labelWidth;
			const valueX = rtl ? barX - 8 : barX + w + 8;
			return [
				`<text x="${labelX}" y="${y + 21}" text-anchor="end" font-size="13" fill="#3A4256" direction="${rtl ? 'rtl' : 'ltr'}">${escapeXml(r.label)}</text>`,
				`<rect x="${barX}" y="${y + 6}" width="${w}" height="20" rx="4" fill="#4F3BD8"/>`,
				`<text x="${valueX}" y="${y + 21}" text-anchor="${rtl ? 'end' : 'start'}" font-size="12" fill="#3A4256">${escapeXml(value)}</text>`
			].join('');
		})
		.join('');
	const title = chart.title
		? `<text x="${rtl ? width - 8 : 8}" y="24" text-anchor="${rtl ? 'end' : 'start'}" font-size="15" font-weight="600" fill="#0A1628">${escapeXml(chart.title)}</text>`
		: '';
	const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" font-family="Inter, Arial, sans-serif"><rect width="100%" height="100%" fill="#fff"/>${title}${bars}</svg>`;
	const base64 =
		typeof btoa === 'function'
			? btoa(String.fromCharCode(...new TextEncoder().encode(svg)))
			: Buffer.from(svg, 'utf8').toString('base64');
	const alt = (chart.title || 'Chart').replace(/[[\]]/g, '');
	return `![${alt}](data:image/svg+xml;base64,${base64})`;
}

// Fields that say nothing to a reader of the record.
const SKIP_FIELDS = new Set([
	'id',
	'created_at',
	'updated_at',
	'is_published',
	'path',
	'urn',
	'translations',
	'object_type',
	'filtering_labels',
	'attachment',
	'attachment_hash',
	'link',
	'owner_role'
]);

function fieldValue(v: unknown): string {
	if (v == null || v === '' || v === '--') return '';
	if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') return String(v);
	if (Array.isArray(v)) return v.map(fieldValue).filter(Boolean).join(', ');
	if (typeof v === 'object') {
		const o = v as Record<string, unknown>;
		const label = o.str ?? o.name ?? o.label ?? o.value;
		if (label != null && typeof label !== 'object') return String(label);
	}
	return '';
}

/** Every readable field of one Muhkam record, the way the MCP get_object tool
 * writes it (one "field: value" line each), description first, so the
 * assistant can use the record itself and not only its title. */
export function recordText(record: Record<string, unknown>, max = 4000): string {
	const lines: string[] = [];
	const desc = fieldValue(record.description);
	if (desc) lines.push(desc);
	for (const key of Object.keys(record).sort()) {
		if (key === 'description' || key === 'name' || SKIP_FIELDS.has(key) || key.endsWith('_id'))
			continue;
		const value = fieldValue(record[key]);
		if (value) lines.push(`${key.replace(/_/g, ' ')}: ${value}`);
	}
	return lines.join('\n').slice(0, max);
}

/** "1", "2", "2.1"… for each heading: the title (a lone level-1 heading at the
 * top) is not numbered; numbering starts at the next level down. */
export function outlineNumbers(headings: Heading[]): string[] {
	if (!headings.length) return [];
	const titled = headings[0].level === 1 && !headings.slice(1).some((h) => h.level === 1);
	const base = titled ? 2 : Math.min(...headings.map((h) => h.level));
	const counters: number[] = [];
	return headings.map((h, i) => {
		if (titled && i === 0) return '';
		const depth = Math.max(0, h.level - base);
		counters.length = depth + 1;
		for (let d = 0; d < depth; d++) counters[d] ||= 1;
		counters[depth] = (counters[depth] ?? 0) + 1;
		return counters.join('.');
	});
}
