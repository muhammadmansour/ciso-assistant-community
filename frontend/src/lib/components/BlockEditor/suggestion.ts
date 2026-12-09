import { Node, createBlockMarkdownSpec, mergeAttributes } from '@tiptap/core';
import { TextSelection } from '@tiptap/pm/state';
import { Fragment, type Node as ProseMirrorNode } from '@tiptap/pm/model';
import { m } from '$paraglide/messages';
import { decode64, encode64 } from '$lib/utils/suggestionMarkdown';

/**
 * A proposed change (from the library or the assistant): a block with a dashed
 * frame, its source, and Accept / Edit / Ignore.
 *
 * - kind "add": Accept and Edit keep its content; Ignore drops it.
 * - kind "change": its content replaces `original` (Markdown); Accept
 *   and Edit keep the new content, Ignore puts the original back.
 * - kind "remove": its content is what the assistant would delete, shown
 *   struck through; Accept deletes it, Ignore keeps it.
 *
 * In Markdown it is a `:::suggestion` block (see suggestionMarkdown.ts), so a
 * pending suggestion survives a reload; what is saved as the document has
 * them settled as not accepted.
 */
const spec = createBlockMarkdownSpec({
	nodeName: 'suggestion',
	parseAttributes: (raw) => {
		const get = (name: string) => raw.match(new RegExp(`(?:^|\\s)${name}="([^"]*)"`))?.[1] ?? '';
		return {
			kind: get('kind') || 'add',
			source: decode64(get('src')),
			original: decode64(get('orig')) || null
		};
	},
	serializeAttributes: (attrs) =>
		[
			`kind="${attrs.kind || 'add'}"`,
			attrs.source ? `src="${encode64(String(attrs.source))}"` : '',
			attrs.original ? `orig="${encode64(String(attrs.original))}"` : ''
		]
			.filter(Boolean)
			.join(' ')
});
export const Suggestion = Node.create({
	name: 'suggestion',
	group: 'block',
	content: 'block+',
	defining: true,
	isolating: true,

	addAttributes() {
		return {
			source: { default: '' },
			kind: {
				default: 'add',
				parseHTML: (el) => el.getAttribute('data-kind') || 'add',
				renderHTML: (attrs) => ({ 'data-kind': attrs.kind })
			},
			original: { default: null, rendered: false }
		};
	},

	parseHTML() {
		return [{ tag: 'div[data-suggestion]' }];
	},

	renderHTML({ HTMLAttributes }) {
		return ['div', mergeAttributes(HTMLAttributes, { 'data-suggestion': '' }), 0];
	},

	markdownTokenizer: spec.markdownTokenizer,
	parseMarkdown: spec.parseMarkdown,
	renderMarkdown: spec.renderMarkdown,

	addNodeView() {
		return ({ node, editor, getPos }) => {
			const dom = document.createElement('div');
			dom.className = 'bn-suggestion';
			dom.setAttribute('data-suggestion', '');

			const contentDOM = document.createElement('div');
			contentDOM.className = 'bn-suggestion-body';

			const footer = document.createElement('div');
			footer.className = 'bn-suggestion-footer';
			footer.contentEditable = 'false';

			const source = document.createElement('div');
			source.className = 'bn-suggestion-source';
			const KIND_LABEL: Record<string, () => string> = {
				change: m.blkSuggestionChange,
				remove: m.blkSuggestionRemove
			};
			let kind = String(node.attrs.kind || 'add');
			const setSource = (text: string) => {
				const tag = KIND_LABEL[kind]?.() ?? '';
				const from = text ? `${m.blkSuggestionSource()}: ${text}` : '';
				source.textContent = [tag, from].filter(Boolean).join(' · ');
				source.hidden = !source.textContent;
			};
			const setKind = (next: string) => {
				kind = next || 'add';
				dom.classList.toggle('is-remove', kind === 'remove');
				dom.classList.toggle('is-change', kind === 'change');
			};
			setKind(node.attrs.kind);
			setSource(node.attrs.source);

			const actions = document.createElement('div');
			actions.className = 'bn-suggestion-actions';

			const range = () => {
				const pos = typeof getPos === 'function' ? getPos() : undefined;
				if (pos === undefined) return null;
				const current = editor.state.doc.nodeAt(pos);
				return current ? { pos, node: current } : null;
			};
			const keep = (focusInside: boolean) => {
				const r = range();
				if (!r) return;
				const tr = editor.state.tr.replaceWith(r.pos, r.pos + r.node.nodeSize, r.node.content);
				if (focusInside) tr.setSelection(TextSelection.near(tr.doc.resolve(r.pos + 1)));
				editor.view.dispatch(tr.scrollIntoView());
				editor.view.focus();
			};
			const drop = () => {
				const r = range();
				if (!r) return;
				editor.view.dispatch(editor.state.tr.delete(r.pos, r.pos + r.node.nodeSize));
				editor.view.focus();
			};
			// Ignore on a change: the blocks it replaced come back.
			const restore = () => {
				const r = range();
				if (!r) return;
				const original = String(r.node.attrs.original ?? '');
				let nodes: ProseMirrorNode[] = [];
				try {
					const parsed = original ? editor.markdown?.parse(original) : null;
					const loose: ProseMirrorNode[] = [];
					for (const j of parsed?.content ?? []) {
						const n = editor.schema.nodeFromJSON(j);
						if (n.isInline) loose.push(n);
						else {
							if (loose.length) nodes.push(editor.schema.nodes.paragraph.create(null, loose.splice(0)));
							nodes.push(n);
						}
					}
					if (loose.length) nodes.push(editor.schema.nodes.paragraph.create(null, loose));
				} catch {
					nodes = [];
				}
				if (!nodes.length) return drop();
				editor.view.dispatch(
					editor.state.tr.replaceWith(r.pos, r.pos + r.node.nodeSize, Fragment.fromArray(nodes))
				);
				editor.view.focus();
			};
			const accept = () => (kind === 'remove' ? drop() : keep(false));
			const ignore = () => (kind === 'remove' ? keep(false) : kind === 'change' ? restore() : drop());
			const button = (label: string, cls: string, run: () => void) => {
				const b = document.createElement('button');
				b.type = 'button';
				b.className = cls;
				b.textContent = label;
				b.addEventListener('mousedown', (e) => e.preventDefault());
				b.addEventListener('click', run);
				return b;
			};
			const editButton = button(m.blkSuggestionEdit(), 'bn-sg-edit', () => keep(true));
			editButton.hidden = kind === 'remove';
			actions.append(
				button(m.blkSuggestionAccept(), 'bn-sg-accept', accept),
				editButton,
				button(m.blkSuggestionIgnore(), 'bn-sg-ignore', ignore)
			);
			footer.append(source, actions);
			dom.append(contentDOM, footer);

			return {
				dom,
				contentDOM,
				update(updated) {
					if (updated.type.name !== 'suggestion') return false;
					setKind(updated.attrs.kind);
					editButton.hidden = kind === 'remove';
					setSource(updated.attrs.source);
					return true;
				},
				stopEvent(event) {
					return footer.contains(event.target as globalThis.Node);
				},
				ignoreMutation(mutation) {
					return footer.contains(mutation.target as globalThis.Node);
				}
			};
		};
	}
});
