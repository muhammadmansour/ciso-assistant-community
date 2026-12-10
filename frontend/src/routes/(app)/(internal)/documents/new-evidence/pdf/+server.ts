import { error } from '@sveltejs/kit';
import { marked } from 'marked';
import sanitizeHtml from 'sanitize-html';
import { BASE_API_URL } from '$lib/utils/constants';
import { isFeatureFlagOn } from '$lib/feature-flags';
import type { RequestHandler } from './$types';

/** What a draft can contain once rendered: text structure only, no scripts,
 * styles or forms. */
const PDF_HTML = {
	allowedTags: [
		'p',
		'blockquote',
		'h1',
		'h2',
		'h3',
		'h4',
		'h5',
		'h6',
		'ul',
		'ol',
		'li',
		'strong',
		'b',
		'em',
		'i',
		's',
		'del',
		'u',
		'a',
		'code',
		'pre',
		'table',
		'thead',
		'tbody',
		'tr',
		'th',
		'td',
		'img',
		'hr',
		'br'
	],
	allowedAttributes: {
		a: ['href'],
		img: ['src', 'alt'],
		th: ['colspan', 'rowspan', 'align'],
		td: ['colspan', 'rowspan', 'align'],
		ol: ['start']
	},
	allowedSchemes: ['https', 'mailto', 'data'],
	allowedSchemesByTag: { img: ['https', 'data'] }
};

/** Export PDF: the draft's Markdown is turned into sanitized HTML here (the
 * same libraries that show drafts in the app), and the API renders that HTML
 * as a styled PDF, which is passed on as a download. */
export const POST: RequestHandler = async ({ request, fetch, locals }) => {
	if (!isFeatureFlagOn(locals.featureflags, 'document_management')) error(404, 'Not found');

	const body = await request.json().catch(() => ({}));
	const markdown = typeof body.markdown === 'string' ? body.markdown : '';
	if (!markdown.trim())
		return Response.json({ error: 'There is no draft to export.' }, { status: 400 });
	const html = sanitizeHtml(await marked.parse(markdown, { gfm: true, breaks: true }), PDF_HTML);

	const res = await fetch(`${BASE_API_URL}/document-containers/draft-pdf/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ folder: body.folder, title: body.title, locale: body.locale, html })
	});
	if (!res.ok) {
		const data = await res
			.json()
			.catch(() => ({ error: `PDF export failed (error ${res.status}).` }));
		return Response.json(data, { status: res.status });
	}
	return new Response(res.body, {
		status: 200,
		headers: {
			'Content-Type': 'application/pdf',
			'Content-Disposition': res.headers.get('Content-Disposition') ?? 'attachment'
		}
	});
};
