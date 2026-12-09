/** Arabic and English are separate versions of one document. A version made
 * by Translate remembers what each block of its source said then, so a block
 * edited since in the source shows as "behind" in the translation.
 *
 * A block is a level-2 section ("## …" and what follows it); whatever comes
 * before the first one (the title) is block 0. Blocks are matched one to one,
 * by position. */

import { settlePending } from './suggestionMarkdown';

export interface TranslationRecord {
	from: 'ar' | 'en';
	/** Fingerprint of the whole source version when it was translated. */
	source: string;
	/** Fingerprint of each source block then. */
	blocks?: string[];
}

export function splitBlocks(markdown: string): string[] {
	const blocks: string[] = [];
	let current: string[] = [];
	let fence = false;
	for (const line of settlePending(markdown).split('\n')) {
		if (/^\s*(```|~~~)/.test(line)) fence = !fence;
		if (!fence && /^##\s/.test(line) && (current.length || blocks.length)) {
			blocks.push(current.join('\n').trim());
			current = [];
		}
		current.push(line);
	}
	blocks.push(current.join('\n').trim());
	// A document with no title starts at its first section.
	if (blocks.length > 1 && !blocks[0]) blocks.shift();
	return blocks;
}

export function joinBlocks(blocks: string[]): string {
	return blocks.filter((b) => b.trim()).join('\n\n') + '\n';
}

export function fingerprint(text: string): string {
	const squashed = settlePending(text).replace(/\s+/g, ' ').trim();
	let h = 0;
	for (let i = 0; i < squashed.length; i++) h = (h * 31 + squashed.charCodeAt(i)) | 0;
	return `${squashed.length}:${h}`;
}

export function translationRecord(from: 'ar' | 'en', sourceMarkdown: string): TranslationRecord {
	return {
		from,
		source: fingerprint(sourceMarkdown),
		blocks: splitBlocks(sourceMarkdown).map(fingerprint)
	};
}

/** Which blocks of the source changed (or were added) since the translation. */
export function behindBlocks(
	record: TranslationRecord | undefined,
	sourceMarkdown: string
): boolean[] {
	const source = splitBlocks(sourceMarkdown);
	if (!record) return source.map(() => false);
	if (!record.blocks) {
		// Kept before blocks were tracked: only the whole version is known.
		const changed = fingerprint(sourceMarkdown) !== record.source;
		return source.map(() => changed);
	}
	return source.map((block, i) => record.blocks![i] !== fingerprint(block));
}
