import { describe, expect, it } from 'vitest';
import { behindBlocks, joinBlocks, splitBlocks, translationRecord } from './languageVersions';

const AR =
	'# إجراء\n\n## الغرض والنطاق\n\nيحدد هذا الإجراء.\n\n## المراجعة والاعتماد\n\nيطبق على كل حالة.';

describe('language versions', () => {
	it('splits a draft into its title and level-2 sections', () => {
		expect(splitBlocks(AR)).toHaveLength(3);
		expect(splitBlocks('## A\n\nx\n\n## B\n\ny')).toEqual(['## A\n\nx', '## B\n\ny']);
		expect(splitBlocks('# T\n\n```\n## not a heading\n```\n\n## B')).toHaveLength(2);
		expect(joinBlocks(splitBlocks(AR))).toBe(AR + '\n');
	});

	it('marks only the source blocks changed or added since the translation', () => {
		const record = translationRecord('ar', AR);
		const edited = AR.replace('يطبق على كل حالة.', 'يطبق على كل حالة استخدام جديدة.');
		expect(behindBlocks(record, AR)).toEqual([false, false, false]);
		expect(behindBlocks(record, edited)).toEqual([false, false, true]);
		expect(behindBlocks(record, `${edited}\n\n## جديد\n\nنص`)).toEqual([false, false, true, true]);
		expect(behindBlocks(undefined, AR)).toEqual([false, false, false]);
	});

	it('ignores suggestions still waiting for a decision', () => {
		const record = translationRecord('ar', AR);
		expect(behindBlocks(record, `${AR}\n\n:::suggestion {kind="add"}\nمقترح\n:::`)).toEqual([
			false,
			false,
			false
		]);
	});
});
