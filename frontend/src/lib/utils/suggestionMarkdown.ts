/**
 * Pending suggestions live in the draft's Markdown as fenced blocks, so they
 * survive a reload, a switch of language or view, and the editor re-mounting:
 *
 *     :::suggestion {kind="change" src="<base64>" orig="<base64>"}
 *
 *     the proposed content
 *
 *     :::
 *
 * `src` is the source label and `orig` the Markdown a change replaces, both
 * base64 (UTF-8) so quotes and braces never break the fence.
 */

export type SuggestionKind = 'add' | 'change' | 'remove';

export function encode64(text: string): string {
	if (!text) return '';
	const bytes = new TextEncoder().encode(text);
	let binary = '';
	for (const b of bytes) binary += String.fromCharCode(b);
	return btoa(binary);
}

export function decode64(value: string): string {
	if (!value) return '';
	try {
		const binary = atob(value);
		return new TextDecoder().decode(Uint8Array.from(binary, (c) => c.charCodeAt(0)));
	} catch {
		return '';
	}
}

const OPEN = /^:::suggestion(?:\s+\{([^}]*)\})?\s*$/;
const ANY_OPEN = /^:::[\w-]+/;
const CLOSE = /^:::\s*$/;

function attribute(attrs: string, name: string): string {
	return attrs.match(new RegExp(`(?:^|\\s)${name}="([^"]*)"`))?.[1] ?? '';
}

/**
 * The draft as it stands without its pending suggestions, as if each were
 * ignored: an addition is left out, a change keeps the original, a removal
 * keeps its text. Used for saving, export, preview, translation, the
 * checklist and what the assistant reads.
 */
export function settlePending(markdown: string): string {
	if (!markdown || !markdown.includes(':::suggestion')) return markdown;
	const lines = markdown.split(/\r?\n/);
	const out: string[] = [];
	for (let i = 0; i < lines.length; i++) {
		const open = lines[i].match(OPEN);
		if (!open) {
			out.push(lines[i]);
			continue;
		}
		// Find the matching close, allowing other fenced blocks inside.
		let depth = 1;
		let end = -1;
		for (let j = i + 1; j < lines.length; j++) {
			if (CLOSE.test(lines[j])) {
				depth--;
				if (depth === 0) {
					end = j;
					break;
				}
			} else if (ANY_OPEN.test(lines[j])) depth++;
		}
		if (end < 0) {
			out.push(lines[i]);
			continue;
		}
		const attrs = open[1] ?? '';
		const kind = (attribute(attrs, 'kind') || 'add') as SuggestionKind;
		const inner = lines.slice(i + 1, end).join('\n').trim();
		if (kind === 'remove') out.push(inner);
		else if (kind === 'change') out.push(decode64(attribute(attrs, 'orig')).trim());
		i = end;
	}
	return out
		.join('\n')
		.replace(/\n{3,}/g, '\n\n')
		.trim();
}

/** Whether a draft still has suggestions waiting for a decision. */
/** How many suggestions are still waiting for a decision. */
export function countPending(markdown: string): number {
	return (markdown ?? '').match(/^:::suggestion\b/gm)?.length ?? 0;
}

export function hasPending(markdown: string): boolean {
	return /^:::suggestion\b/m.test(markdown ?? '');
}
