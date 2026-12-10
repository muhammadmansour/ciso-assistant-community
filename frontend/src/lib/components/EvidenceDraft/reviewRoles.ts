import { m } from '$paraglide/messages';

export interface ReviewComment {
	id: string;
	section: string;
	quote: string;
	text: string;
	severity: 'high' | 'medium' | 'low';
	status: 'open' | 'closed';
}

export interface Review {
	id: string;
	role: string;
	locale: string;
	summary: string;
	comments: ReviewComment[];
	open: number;
	created_at: string;
}

/** A reviewer's decision on the submitted drafts (the Documents review
 * workflow): one per decision, covering the languages it was made on. */
export interface ReviewerDecision {
	id: string;
	reviewer: string;
	status: 'change_requested' | 'validated';
	comments: string;
	when: string;
	locales: ('ar' | 'en')[];
	/** The author reopened the draft to address it. */
	addressed?: boolean;
}

export interface ReviewRole {
	key: string;
	label: () => string;
	question: () => string;
	/** Listed under "More readers". */
	more?: boolean;
}

// The one reader offered (backend/doc_management/reviews.py NAII_ROLE).
export const REVIEW_ROLES: ReviewRole[] = [
	{ key: 'naii-expert', label: m.evdRoleNaiiExpert, question: m.evdRoleNaiiExpertQ }
];

// Earlier readers, no longer offered: their past reviews keep their names.
const EARLIER_ROLES: ReviewRole[] = [
	{ key: 'assessor', label: m.evdRoleAssessor, question: m.evdRoleAssessorQ },
	{ key: 'internal-auditor', label: m.evdRoleAuditor, question: m.evdRoleAuditorQ },
	{ key: 'legal-counsel', label: m.evdRoleLegal, question: m.evdRoleLegalQ },
	{ key: 'dpo', label: m.evdRoleDpo, question: m.evdRoleDpoQ },
	{ key: 'risk-owner', label: m.evdRoleRiskOwner, question: m.evdRoleRiskOwnerQ, more: true },
	{ key: 'ciso', label: m.evdRoleCiso, question: m.evdRoleCisoQ, more: true },
	{ key: 'executive', label: m.evdRoleExecutive, question: m.evdRoleExecutiveQ, more: true },
	{ key: 'employee', label: m.evdRoleEmployee, question: m.evdRoleEmployeeQ, more: true }
];

export function roleLabel(key: string): string {
	if (key === 'author') return m.evdCommentByYou();
	return [...REVIEW_ROLES, ...EARLIER_ROLES].find((r) => r.key === key)?.label() ?? key;
}

/** "today 12:05" or "6 Dec", like the design. */
export function reviewWhen(iso: string, locale: string): string {
	const d = new Date(iso);
	if (Number.isNaN(d.getTime())) return '';
	if (d.toDateString() === new Date().toDateString()) {
		const time = d.toLocaleTimeString(locale, {
			hour: '2-digit',
			minute: '2-digit',
			hour12: false
		});
		return `${m.evdToday()} ${time}`;
	}
	return d.toLocaleDateString(locale, { day: 'numeric', month: 'short' });
}
