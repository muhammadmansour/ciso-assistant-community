/**
 * Marks a freshly written draft for review without changing its text:
 * - each section the assistant wrote gets a side bar and tint, with a
 *   "Source: …" line (and Accept) under it, until the author accepts it;
 * - a section left empty for want of a source shows a "Nothing written here"
 *   box with "Add a source", until the author writes something in it.
 *
 * Sections are the document's level-2 headings, in order: `sections[i]` is the
 * i-th one (null when it is not under review). Only decorations are added, so
 * the Markdown the editor saves is the draft itself.
 */
import { Extension } from '@tiptap/core';
import type { Node as PMNode } from '@tiptap/pm/model';
import { Plugin, PluginKey } from '@tiptap/pm/state';
import { Decoration, DecorationSet } from '@tiptap/pm/view';

export interface ReviewSection {
	/** The library items the section was written from, as shown. */
	source: string;
	/** Left empty: no library item covered it. */
	empty: boolean;
}

export interface ReviewLabels {
	source: string;
	accept: string;
	reject: string;
	nothingTitle: string;
	nothingBody: string;
	addSource: string;
	more: string;
}

interface ReviewStorage {
	sections: (ReviewSection | null)[];
	labels: ReviewLabels;
	onAccept?: (index: number) => void;
	onReject?: (index: number) => void;
	onAddSource?: (index: number) => void;
	/** The section's ⋯ menu, opened at the button. */
	onMenu?: (index: number, button: HTMLElement) => void;
}

export const reviewKey = new PluginKey('draftReview');

/** The draft's placeholder lines ("✎ supply …") are not authored text. */
const PLACEHOLDER = /^[_*\s]*✎/;

function isPlaceholderOnly(blocks: PMNode[]): boolean {
	return blocks.every((b) => !b.textContent.trim() || PLACEHOLDER.test(b.textContent));
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, text?: string) {
	const node = document.createElement(tag);
	node.className = cls;
	if (text) node.textContent = text;
	return node;
}

function button(cls: string, text: string, onClick: () => void) {
	const b = el('button', cls, text);
	b.type = 'button';
	b.contentEditable = 'false';
	b.addEventListener('mousedown', (e) => e.preventDefault());
	b.addEventListener('click', (e) => {
		e.preventDefault();
		onClick();
	});
	return b;
}

/** The section's ⋯, always shown at the end of its heading. */
function menuButton(store: ReviewStorage, index: number): HTMLElement | null {
	if (!store.onMenu) return null;
	const b = el('button', 'bn-review-more');
	b.type = 'button';
	b.contentEditable = 'false';
	b.title = store.labels.more;
	b.setAttribute('aria-label', store.labels.more);
	b.setAttribute('aria-haspopup', 'menu');
	b.dataset.testid = 'editor-section-dots';
	b.append(el('i', 'fa-solid fa-ellipsis'));
	b.addEventListener('mousedown', (e) => e.preventDefault());
	b.addEventListener('click', (e) => {
		e.preventDefault();
		e.stopPropagation();
		store.onMenu?.(index, b);
	});
	return b;
}

function build(doc: PMNode, store: ReviewStorage): DecorationSet {
	if (!store.sections.some(Boolean) && !store.onMenu) return DecorationSet.empty;
	const decorations: Decoration[] = [];

	// Group top-level blocks under their level-2 heading.
	const groups: { index: number; headingEnd: number; blocks: { node: PMNode; pos: number }[] }[] =
		[];
	let current: (typeof groups)[number] | null = null;
	let h2 = -1;
	doc.forEach((node, pos) => {
		if (node.type.name === 'heading' && node.attrs.level <= 2) {
			current = null;
			if (node.attrs.level === 2) {
				h2++;
				current = { index: h2, headingEnd: pos + node.nodeSize, blocks: [] };
				groups.push(current);
				if (store.onMenu) {
					const index = h2;
					decorations.push(
						Decoration.node(pos, pos + node.nodeSize, { class: 'bn-section-heading' }),
						Decoration.widget(pos + node.nodeSize - 1, () => menuButton(store, index)!, {
							side: 1,
							key: `dots-${index}`,
							ignoreSelection: true
						})
					);
				}
			}
			return;
		}
		current?.blocks.push({ node, pos });
	});

	for (const group of groups) {
		const entry = store.sections[group.index];
		if (!entry) continue;
		const { index, blocks } = group;

		if (entry.empty) {
			if (!isPlaceholderOnly(blocks.map((b) => b.node))) continue; // the author wrote it
			for (const b of blocks)
				decorations.push(
					Decoration.node(b.pos, b.pos + b.node.nodeSize, { class: 'bn-review-hidden' })
				);
			decorations.push(
				Decoration.widget(
					group.headingEnd,
					() => {
						const box = el('div', 'bn-review-empty');
						box.contentEditable = 'false';
						const text = el('p', 'bn-review-empty-text');
						text.append(
							el('strong', '', store.labels.nothingTitle),
							` ${store.labels.nothingBody}`
						);
						box.append(
							text,
							button('bn-review-add', `+ ${store.labels.addSource}`, () =>
								store.onAddSource?.(index)
							)
						);
						return box;
					},
					{ side: 1, key: `empty-${index}-${store.labels.addSource}`, ignoreSelection: true }
				)
			);
			continue;
		}

		if (!blocks.length) continue;
		blocks.forEach((b, i) => {
			const cls = [
				'bn-review-mark',
				i === 0 ? 'is-first' : '',
				i === blocks.length - 1 ? 'is-last' : ''
			]
				.filter(Boolean)
				.join(' ');
			decorations.push(Decoration.node(b.pos, b.pos + b.node.nodeSize, { class: cls }));
		});
		const last = blocks[blocks.length - 1];
		decorations.push(
			Decoration.widget(
				last.pos + last.node.nodeSize,
				() => {
					const line = el('div', 'bn-review-source');
					line.contentEditable = 'false';
					const icon = el('i', 'fa-regular fa-bookmark');
					const label = el('span', '', `${store.labels.source}: ${entry.source}`);
					// The same framed Accept / Reject as a suggestion's card.
					const actions = el('span', 'bn-review-actions');
					actions.append(
						button('bn-review-accept', store.labels.accept, () => store.onAccept?.(index)),
						button('bn-review-reject', store.labels.reject, () => store.onReject?.(index))
					);
					line.append(icon, label, actions);
					return line;
				},
				{
					side: -1,
					key: `source-${index}-${entry.source}`,
					ignoreSelection: true
				}
			)
		);
	}
	return DecorationSet.create(doc, decorations);
}

export const DraftReview = Extension.create<Record<string, never>, ReviewStorage>({
	name: 'draftReview',

	addStorage() {
		return {
			sections: [],
			labels: {
				source: 'Source',
				accept: 'Accept',
				reject: 'Reject',
				nothingTitle: '',
				nothingBody: '',
				addSource: '',
				more: 'More'
			}
		};
	},

	addProseMirrorPlugins() {
		const store = this.storage;
		return [
			new Plugin({
				key: reviewKey,
				props: {
					decorations: (state) => build(state.doc, store)
				}
			})
		];
	}
});
