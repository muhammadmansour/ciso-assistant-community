import { env as _env } from '$env/dynamic/public';
import { m } from '$paraglide/messages';

// Defensive fallback if $env/dynamic/public fails to load on client
const env = _env ?? {};

export const BASE_API_URL = `${
	Object.hasOwn(env, 'PUBLIC_BACKEND_API_URL')
		? env.PUBLIC_BACKEND_API_URL
		: 'http://localhost:8000/api'
}`;

export const DEFAULT_LANGUAGE = `${
	Object.hasOwn(env, 'PUBLIC_DEFAULT_LANGUAGE') ? env.PUBLIC_DEFAULT_LANGUAGE : 'en'
}`;

export const ALLAUTH_API_URL = `${BASE_API_URL}/_allauth/app/v1`;

/**
 * Maximum number of pages allowed when a user uploads a PDF attachment.
 * Enforced client-side in `FileInput.svelte` (the backend remains the source
 * of truth). Override with the `PUBLIC_PDF_MAX_PAGES` env var.
 */
export const PDF_MAX_PAGES: number = (() => {
	const raw = env.PUBLIC_PDF_MAX_PAGES;
	const parsed = typeof raw === 'string' ? parseInt(raw, 10) : NaN;
	return Number.isFinite(parsed) && parsed > 0 ? parsed : 950;
})();

export const BACKEND_API_EXPOSED_URL = `${
	Object.hasOwn(env, 'PUBLIC_BACKEND_API_EXPOSED_URL')
		? env.PUBLIC_BACKEND_API_EXPOSED_URL
		: BASE_API_URL
}`;

/** Hostnames where the SPA and Django API share one origin (reverse proxy serves `/api`). */
const SAME_ORIGIN_API_HOSTS = new Set([
	'grc-stage.wathbahs.com',
	'grc-hrsd.wathbahs.com',
	'grc.wathbahs.com',
	'grc.wathbah.dev',
	'ciso.wathbahs.com'
]);

/**
 * API base URL for **browser** fetches (e.g. Policy widget). Uses same-origin `/api`
 * on known GRC hosts so staging works even if `PUBLIC_BACKEND_API_EXPOSED_URL` was
 * baked wrong at build time. SSR / Node still uses `BASE_API_URL` / env as usual.
 */
export function getBrowserApiBase(): string {
	if (typeof window === 'undefined') {
		return BACKEND_API_EXPOSED_URL;
	}
	if (SAME_ORIGIN_API_HOSTS.has(window.location.hostname)) {
		return `${window.location.origin}/api`;
	}
	return BACKEND_API_EXPOSED_URL;
}

/** External Wathbah GRC admin console (opens in a new tab).
 *  Override per environment with PUBLIC_WATHBAH_ADMIN_CONSOLE_URL (browser)
 *  or WATHBAH_ADMIN_CONSOLE_URL (server). */
export const WATHBAH_ADMIN_CONSOLE_URL =
	typeof env.PUBLIC_WATHBAH_ADMIN_CONSOLE_URL === 'string' &&
	env.PUBLIC_WATHBAH_ADMIN_CONSOLE_URL.trim().length > 0
		? env.PUBLIC_WATHBAH_ADMIN_CONSOLE_URL.trim().replace(/\/$/, '') + '/'
		: 'https://grc-admin.wathbah.dev/';

export const complianceResultColorMap: { [key: string]: string } = {
	// v2 result-* colours (graphics only)
	not_assessed: '#cdd4de',
	partially_compliant: '#f79009',
	non_compliant: '#d92d20',
	compliant: '#067647',
	not_applicable: '#98a2b3'
};

export const complianceResultTailwindColorMap: { [key: string]: string } = {
	// v2 status pairs: these carry text
	not_assessed: 'bg-[#f2f4f7] text-[#475467]',
	partially_compliant: 'bg-[#fffaeb] text-[#b54708]',
	non_compliant: 'bg-[#fef3f2] text-[#b42318]',
	compliant: 'bg-[#ecfdf3] text-[#067647]',
	not_applicable: 'bg-[#f2f4f7] text-[#667085]'
};

export const postureResultTailwindColorMap: { [key: string]: string } = {
	pass: 'bg-green-300 dark:bg-green-700',
	fail: 'bg-red-300 dark:bg-red-800',
	error: 'bg-amber-300 dark:bg-amber-600',
	not_applicable: 'bg-slate-600 text-white',
	not_checked: 'bg-surface-300-700'
};

export const complianceStatusColorMap: { [key: string]: string } = {
	to_do: '#98a2b3',
	in_progress: '#175cd3',
	in_review: '#f79009',
	done: '#067647'
};

export const complianceStatusTailwindColorMap = {
	to_do: 'bg-[#f2f4f7] text-[#475467]',
	in_progress: 'bg-[#eff8ff] text-[#175cd3]',
	in_review: 'bg-[#fffaeb] text-[#b54708]',
	done: 'bg-[#ecfdf3] text-[#067647]'
};

export const extendedResultColorMap: { [key: string]: string } = {
	not_set: '#d1d5db',
	major_nonconformity: '#dc2626',
	minor_nonconformity: '#f97316',
	observation: '#eab308',
	opportunity_for_improvement: '#3b82f6',
	good_practice: '#22c55e'
};

export const MONTH_LIST = [
	'January',
	'February',
	'March',
	'April',
	'May',
	'June',
	'July',
	'August',
	'September',
	'October',
	'November',
	'December'
];

export const TODAY = new Date();

export const UUID_REGEX = '([0-9a-f]{8}\\-[0-9a-f]{4}\\-[0-9a-f]{4}\\-[0-9a-f]{4}\\-[0-9a-f]{12})';
export const UUID_LIST_REGEX = new RegExp(`^${UUID_REGEX}(,${UUID_REGEX})*$`);

export const URN_REGEX =
	/^urn:([a-zA-Z0-9_-]+):([a-zA-Z0-9_-]+):([a-zA-Z0-9_-]+)(?::([a-zA-Z0-9_-]+))?:([0-9A-Za-z\[\]\(\)\-\._:]+)$/;

export const LOCALE_DISPLAY_MAP = {
	en: '🇬🇧 English',
	fr: '🇫🇷 Français',
	de: '🇩🇪 Deutsch',
	es: '🇪🇸 Español',
	it: '🇮🇹 Italiano',
	nl: '🇳🇱 Nederlands',
	pt: '🇵🇹 Português',
	pl: '🇵🇱 Polski',
	ro: '🇷🇴 Română',
	ar: '🇸🇦 العربية',
	cs: '🇨🇿 Český',
	sv: '🇸🇪 Svenska',
	id: '🇮🇩 Bahasa Indonesia',
	da: '🇩🇰 Dansk',
	uk: '🇺🇦 Українська',
	el: '🇬🇷 Ελληνικά',
	tr: '🇹🇷 Türkçe',
	hr: '🇭🇷 Hrvatski',
	zh: '🇨🇳 简体中文'
};

export const ISO_8601_REGEX =
	/^([+-]?\d{4}(?!\d{2}\b))((-?)((0[1-9]|1[0-2])(\3([12]\d|0[1-9]|3[01]))?|W([0-4]\d|5[0-2])(-?[1-7])?|(00[1-9]|0[1-9]\d|[12]\d{2}|3([0-5]\d|6[1-6])))([T\s]((([01]\d|2[0-3])((:?)[0-5]\d)?|24:?00)([.,]\d+(?!:))?)?(\17[0-5]\d([.,]\d+)?)?([zZ]|([+-])([01]\d|2[0-3]):?([0-5]\d)?)?)?)?$/;

export const SECURITY_OBJECTIVE_SCALE_MAP = {
	'0-3': ['0', '1', '2', '3', '3'],
	'0-4': ['0', '1', '2', '3', '4'],
	'1-4': ['1', '2', '3', '4', '4'],
	'1-5': ['1', '2', '3', '4', '5'],
	'FIPS-199': ['low', 'moderate', 'moderate', 'high', 'high']
};
