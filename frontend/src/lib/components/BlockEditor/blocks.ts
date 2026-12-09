import type { Editor } from '@tiptap/core';
import { m } from '$paraglide/messages';

/** One entry of the "/" menu and of the block "Turn into" menu. */
export interface BlockItem {
	key: string;
	group: 'headings' | 'basic' | 'advanced' | 'media';
	icon: string;
	label: () => string;
	hint: () => string;
	/** English words that also find the item, whatever the interface language. */
	aliases: string[];
	run: (editor: Editor) => void;
	/** Is the block at the cursor already of this type (for "Turn into"). */
	isActive?: (editor: Editor) => boolean;
	/** Can a block be turned into this type (headings, lists, quote, code). */
	convertible?: boolean;
	/** Text shown on the left of the menu row, as BlockNote shows a shortcut. */
	badge?: string;
}

const chain = (editor: Editor) => editor.chain().focus();

export const BLOCK_ITEMS: BlockItem[] = [
	{
		key: 'heading1',
		group: 'headings',
		icon: 'H1',
		label: () => m.blkHeading1(),
		hint: () => m.blkHeading1Hint(),
		aliases: ['h', 'h1', 'heading', 'title'],
		badge: 'Ctrl+Alt+1',
		convertible: true,
		run: (e) => chain(e).setNode('heading', { level: 1 }).run(),
		isActive: (e) => e.isActive('heading', { level: 1 })
	},
	{
		key: 'heading2',
		group: 'headings',
		icon: 'H2',
		label: () => m.blkHeading2(),
		hint: () => m.blkHeading2Hint(),
		aliases: ['h2', 'heading', 'subtitle'],
		badge: 'Ctrl+Alt+2',
		convertible: true,
		run: (e) => chain(e).setNode('heading', { level: 2 }).run(),
		isActive: (e) => e.isActive('heading', { level: 2 })
	},
	{
		key: 'heading3',
		group: 'headings',
		icon: 'H3',
		label: () => m.blkHeading3(),
		hint: () => m.blkHeading3Hint(),
		aliases: ['h3', 'heading', 'subheading'],
		badge: 'Ctrl+Alt+3',
		convertible: true,
		run: (e) => chain(e).setNode('heading', { level: 3 }).run(),
		isActive: (e) => e.isActive('heading', { level: 3 })
	},
	{
		key: 'numberedList',
		group: 'basic',
		icon: 'fa-list-ol',
		label: () => m.blkNumberedList(),
		hint: () => m.blkNumberedListHint(),
		aliases: ['ol', 'numbered', 'ordered', 'list'],
		badge: 'Ctrl+Shift+7',
		convertible: true,
		run: (e) => (e.isActive('orderedList') ? chain(e).run() : chain(e).setParagraph().toggleOrderedList().run()),
		isActive: (e) => e.isActive('orderedList')
	},
	{
		key: 'bulletList',
		group: 'basic',
		icon: 'fa-list-ul',
		label: () => m.blkBulletList(),
		hint: () => m.blkBulletListHint(),
		aliases: ['ul', 'bullet', 'unordered', 'list'],
		badge: 'Ctrl+Shift+8',
		convertible: true,
		run: (e) => (e.isActive('bulletList') ? chain(e).run() : chain(e).setParagraph().toggleBulletList().run()),
		isActive: (e) => e.isActive('bulletList')
	},
	{
		key: 'checkList',
		group: 'basic',
		icon: 'fa-square-check',
		label: () => m.blkCheckList(),
		hint: () => m.blkCheckListHint(),
		aliases: ['todo', 'check', 'task', 'checkbox', 'list'],
		badge: 'Ctrl+Shift+9',
		convertible: true,
		run: (e) => (e.isActive('taskList') ? chain(e).run() : chain(e).setParagraph().toggleTaskList().run()),
		isActive: (e) => e.isActive('taskList')
	},
	{
		key: 'paragraph',
		group: 'basic',
		icon: 'fa-paragraph',
		label: () => m.blkParagraph(),
		hint: () => m.blkParagraphHint(),
		aliases: ['p', 'paragraph', 'text'],
		badge: 'Ctrl+Alt+0',
		convertible: true,
		run: (e) => {
			const c = chain(e);
			if (e.isActive('bulletList')) c.toggleBulletList();
			else if (e.isActive('orderedList')) c.toggleOrderedList();
			else if (e.isActive('taskList')) c.toggleTaskList();
			if (e.isActive('blockquote')) c.lift('blockquote');
			c.setParagraph().run();
		},
		isActive: (e) =>
			e.isActive('paragraph') &&
			!e.isActive('bulletList') &&
			!e.isActive('orderedList') &&
			!e.isActive('taskList') &&
			!e.isActive('blockquote')
	},
	{
		key: 'quote',
		group: 'basic',
		icon: 'fa-quote-left',
		label: () => m.blkQuote(),
		hint: () => m.blkQuoteHint(),
		aliases: ['quote', 'blockquote', 'citation'],
		convertible: true,
		run: (e) => (e.isActive('blockquote') ? chain(e).run() : chain(e).setParagraph().toggleBlockquote().run()),
		isActive: (e) => e.isActive('blockquote')
	},
	{
		key: 'codeBlock',
		group: 'basic',
		icon: 'fa-code',
		label: () => m.blkCode(),
		hint: () => m.blkCodeHint(),
		aliases: ['code', 'pre', 'snippet'],
		convertible: true,
		run: (e) => chain(e).setCodeBlock().run(),
		isActive: (e) => e.isActive('codeBlock')
	},
	{
		key: 'table',
		group: 'advanced',
		icon: 'fa-table',
		label: () => m.blkTable(),
		hint: () => m.blkTableHint(),
		aliases: ['table', 'grid', 'rows', 'columns'],
		run: (e) => chain(e).insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()
	},
	{
		key: 'divider',
		group: 'advanced',
		icon: 'fa-minus',
		label: () => m.blkDivider(),
		hint: () => m.blkDividerHint(),
		aliases: ['hr', 'divider', 'separator', 'line'],
		run: (e) => chain(e).setHorizontalRule().run()
	},
	{
		key: 'image',
		group: 'media',
		icon: 'fa-image',
		label: () => m.blkImage(),
		hint: () => m.blkImageHint(),
		aliases: ['image', 'picture', 'photo', 'upload', 'media'],
		// The editor component opens its file picker for this one.
		run: () => {}
	}
];

export const GROUP_LABELS: Record<BlockItem['group'], () => string> = {
	headings: () => m.blkGroupHeadings(),
	basic: () => m.blkGroupBasic(),
	advanced: () => m.blkGroupAdvanced(),
	media: () => m.blkGroupMedia()
};

/** Items whose label, or one of their English aliases, starts a word with ``query``. */
export function filterItems(query: string, items: BlockItem[] = BLOCK_ITEMS): BlockItem[] {
	const q = query.trim().toLowerCase();
	if (!q) return items;
	return items.filter((item) => {
		const words = [item.label(), ...item.aliases].join(' ').toLowerCase().split(/\s+/);
		return words.some((w) => w.startsWith(q)) || item.label().toLowerCase().includes(q);
	});
}
