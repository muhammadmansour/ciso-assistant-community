import { describe, expect, it } from 'vitest';
import { encode64, settlePending, hasPending } from './suggestionMarkdown';

const block = (kind: string, inner: string, orig = '') =>
	`:::suggestion {kind="${kind}" src="${encode64('المساعد')}"${orig ? ` orig="${encode64(orig)}"` : ''}}\n\n${inner}\n\n:::`;

describe('settlePending', () => {
	it('leaves an addition out', () => {
		expect(settlePending(`# T\n\n${block('add', '## الختام\n\nالسلام عليكم')}\n\n## B`)).toBe('# T\n\n## B');
	});
	it('keeps the original of a change, with quotes and braces', () => {
		const orig = 'Old "quoted" {text}.';
		expect(settlePending(`# T\n\n${block('change', 'New.', orig)}`)).toBe(`# T\n\n${orig}`);
	});
	it('keeps the text of a removal, including a table inside', () => {
		const table = '| A | B |\n| --- | --- |\n| 1 | 2 |';
		expect(settlePending(block('remove', table))).toBe(table);
	});
	it('does nothing without suggestions', () => {
		expect(settlePending('# T\n\nText')).toBe('# T\n\nText');
		expect(hasPending('# T')).toBe(false);
		expect(hasPending(block('add', 'x'))).toBe(true);
	});
});
