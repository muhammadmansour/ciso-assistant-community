<!--
	A block editor in the style of BlockNote, built on Tiptap (ProseMirror, the
	engine BlockNote itself uses):
	- a side menu on the hovered block: "+" adds a block below, the handle drags
	  the block or opens its menu (delete, duplicate, turn into);
	- a "/" menu of block types, grouped, filtered as you type, keyboard driven;
	- a formatting toolbar over selected text;
	- placeholders on the empty block at the cursor.
	The value is Markdown, as documents store it.
-->
<script lang="ts">
	import { onDestroy, onMount, untrack, type Snippet } from 'svelte';
	import { Fragment, type Node as PmNode } from '@tiptap/pm/model';
	import { diffBlocks } from './diff';
	import { Editor } from '@tiptap/core';
	import { NodeSelection, TextSelection } from '@tiptap/pm/state';
	import StarterKit from '@tiptap/starter-kit';
	import { Markdown } from '@tiptap/markdown';
	import { TaskList, TaskItem } from '@tiptap/extension-list';
	import { TableKit } from '@tiptap/extension-table';
	import Image from '@tiptap/extension-image';
	import { Placeholder } from '@tiptap/extensions';
	import { m } from '$paraglide/messages';
	import { BLOCK_ITEMS, GROUP_LABELS, filterItems, type BlockItem } from './blocks';
	import { Suggestion } from './suggestion';
	import { DraftReview, reviewKey, type ReviewSection } from './review';

	interface Props {
		value?: string;
		editable?: boolean;
		dir?: 'ltr' | 'rtl' | 'auto';
		placeholder?: string;
		minHeight?: string;
		/** Uploads a pasted or picked image and returns its URL, or null. */
		uploadImage?: (file: File) => Promise<string | null>;
		onchange?: (markdown: string) => void;
		class?: string;
		/** A freshly written draft under review: one entry per level-2 section,
		 * in order (null: not under review). Only marks it; the text is unchanged. */
		review?: (ReviewSection | null)[] | null;
		onAcceptSection?: (index: number) => void;
		/** Reject a drafted section: back to empty. */
		onRejectSection?: (index: number) => void;
		onAddSource?: (index: number) => void;
		/** A source is being added: "Add source" waits. */
		addingSource?: boolean;
		/** Shown under a text selection ("Ask AI about"): gets the selection. */
		selectionTools?: Snippet<[SelectionInfo]>;
		/** The ⋯ beside a "## " section heading: its place among the sections and
		 * where to open the menu (viewport coordinates). */
		onSectionMenu?: (section: number, at: { x: number; y: number }) => void;
	}

	export interface SelectionInfo {
		text: string;
		words: number;
		from: number;
		to: number;
		close: () => void;
	}

	let {
		value = $bindable(''),
		editable = true,
		dir = 'auto',
		placeholder,
		minHeight = '500px',
		uploadImage,
		onchange,
		class: className = '',
		review = null,
		onAcceptSection,
		onRejectSection,
		onAddSource,
		addingSource = false,
		selectionTools,
		onSectionMenu
	}: Props = $props();

	let host: HTMLDivElement | undefined = $state();
	let mount: HTMLDivElement | undefined = $state();
	let fileInput: HTMLInputElement | undefined = $state();
	let editor: Editor | null = $state(null);
	// Bumped on each transaction so derived UI (toolbar state) re-reads the editor.
	let tick = $state(0);
	let lastEmitted = '';

	/** The draft has text but the editor shows none yet: still rendering. */
	const rendering = $derived.by(() => {
		void tick;
		if (!editor) return true;
		const doc = editor.state.doc;
		return value.trim() !== '' && doc.childCount <= 1 && doc.textContent.trim() === '';
	});

	// --- Side menu -------------------------------------------------------------
	let hoverPos: number | null = $state(null);

	let hoverEl: HTMLElement | null = null;
	let sideTop = $state(0);
	let blockMenuOpen = $state(false);
	let dragging = $state(false);

	// --- Slash menu ------------------------------------------------------------
	let slash = $state<{ from: number; to: number; query: string; x: number; y: number } | null>(
		null
	);
	let slashIndex = $state(0);
	let slashEl: HTMLDivElement | undefined = $state();
	let slashItems = $derived(slash ? filterItems(slash.query) : []);
	let slashGroups = $derived.by(() => {
		const groups: { key: BlockItem['group']; items: { item: BlockItem; index: number }[] }[] = [];
		slashItems.forEach((item, index) => {
			let g = groups.find((x) => x.key === item.group);
			if (!g) groups.push((g = { key: item.group, items: [] }));
			g.items.push({ item, index });
		});
		return groups;
	});

	// --- Formatting toolbar ----------------------------------------------------
	let toolbar = $state<{ x: number; y: number } | null>(null);
	// The selection-tools panel, under the selection; kept while focus is in it.
	let selPanel = $state<{ x: number; y: number; from: number; to: number; text: string } | null>(
		null
	);
	let selPanelEl: HTMLDivElement | undefined = $state();
	let turnIntoOpen = $state(false);
	let linkEditing = $state(false);
	let linkValue = $state('');

	const MARKDOWN = { contentType: 'markdown' as const };

	onMount(() => {
		editor = new Editor({
			element: mount!,
			editable,
			content: value || '',
			...MARKDOWN,
			extensions: [
				StarterKit.configure({
					heading: { levels: [1, 2, 3, 4] },
					link: {
						openOnClick: false,
						autolink: true,
						protocols: ['document', 'mailto'],
						HTMLAttributes: { rel: 'noopener noreferrer', target: null }
					},
					dropcursor: {
						color: 'color-mix(in oklab, var(--color-primary-500) 60%, transparent)',
						width: 3
					}
				}),
				TaskList,
				TaskItem.configure({ nested: true }),
				TableKit.configure({ table: { resizable: false } }),
				// Charts are inserted as SVG data images.
				Image.configure({ inline: true, allowBase64: true }),
				Suggestion,
				DraftReview,
				Markdown,
				Placeholder.configure({
					showOnlyCurrent: true,
					includeChildren: true,
					placeholder: ({ node }) => {
						if (node.type.name === 'heading') return m.blkHeadingPlaceholder();
						if (node.type.name === 'paragraph') return placeholder || m.blkPlaceholder();
						return '';
					}
				})
			],
			editorProps: {
				attributes: { class: 'bn-content', dir, spellcheck: 'true' },
				handleKeyDown: (_view, event) => onEditorKey(event),
				handlePaste: (_view, event) => onPaste(event),
				handleDrop: (_view, event) => onDropFiles(event)
			},
			onTransaction: () => {
				tick++;
			},
			onUpdate: ({ editor: e }) => {
				lastEmitted = e.getMarkdown();
				value = lastEmitted;
				onchange?.(lastEmitted);
				refreshSlash();
			},
			onSelectionUpdate: () => {
				refreshSlash();
				refreshToolbar();
			},
			onBlur: ({ event }) => {
				const next = (event as FocusEvent).relatedTarget as Node | null;
				if (next && host?.contains(next)) return;
				toolbar = null;
				selPanel = null;
				slash = null;
			},
			onFocus: () => refreshToolbar()
		});
		lastEmitted = editor.getMarkdown();
	});

	onDestroy(() => editor?.destroy());

	// The parent changed the value (another revision, a template): load it.
	$effect(() => {
		const incoming = value ?? '';
		if (!editor || incoming === lastEmitted) return;
		lastEmitted = incoming;
		const ed = editor;
		untrack(() => ed.commands.setContent(incoming, { ...MARKDOWN, emitUpdate: false }));
	});

	// The review marks follow the page's state; the text is never touched.
	$effect(() => {
		const sections = review ? [...review] : [];
		if (!editor) return;
		const store = (editor.storage as unknown as Record<string, any>).draftReview;
		store.sections = sections;
		store.labels = {
			source: m.blkSuggestionSource(),
			accept: m.blkSuggestionAccept(),
			reject: m.blkSuggestionReject(),
			nothingTitle: m.blkReviewNothingTitle(),
			nothingBody: m.blkReviewNothingBody(),
			addSource: addingSource ? m.blkReviewAddingSource() : m.blkReviewAddSource(),
			more: m.more()
		};
		store.onAccept = (i: number) => onAcceptSection?.(i);
		store.onReject = (i: number) => onRejectSection?.(i);
		store.onAddSource = (i: number) => onAddSource?.(i);
		store.onMenu = onSectionMenu
			? (i: number, b: HTMLElement) => {
					const r = b.getBoundingClientRect();
					onSectionMenu?.(i, { x: r.left, y: r.bottom + 4 });
				}
			: undefined;
		// Untracked: the redraw bumps `tick`, which must not re-run this effect.
		const ed = editor;
		untrack(() =>
			ed.view.dispatch(ed.state.tr.setMeta(reviewKey, true).setMeta('addToHistory', false))
		);
	});

	$effect(() => {
		const ed = editor;
		const on = editable;
		untrack(() => ed?.setEditable(on, false));
		if (!editable) {
			toolbar = null;
			slash = null;
			hoverPos = null;
		}
	});

	// ---------------------------------------------------------------------------
	// Public API (bind:this)
	// ---------------------------------------------------------------------------

	/** Insert Markdown at the cursor (a document link, an image). */
	export function insertMarkdown(markdown: string) {
		editor?.chain().focus().insertContent(markdown, MARKDOWN).run();
	}

	export function focus() {
		editor?.commands.focus();
	}

	/** Bold, italic... on the selection (for an outside toolbar). */
	export function toggleMark(name: 'bold' | 'italic' | 'underline' | 'strike' | 'code') {
		editor?.chain().focus().toggleMark(name).run();
	}

	/** Turn the block at the cursor into a type of the "/" menu (heading2, bulletList...). */
	export function setBlock(key: string) {
		const item = BLOCK_ITEMS.find((i) => i.key === key);
		if (editor && item) item.run(editor);
	}

	export function insertTable() {
		editor?.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run();
	}

	/** Put the cursor in the n-th heading (levels 1-3) and scroll to it. */
	/** The section (level-2 heading) the cursor is in: its number and title. */
	export function currentSection(): { number: number; title: string } | null {
		if (!editor) return null;
		const doc = editor.state.doc;
		const at = editor.state.selection.$from.index(0);
		let number = 0;
		let found: { number: number; title: string } | null = null;
		for (let i = 0; i < doc.childCount && i <= at; i++) {
			const node = doc.child(i);
			if (node.type.name === 'heading' && node.attrs.level === 2) {
				number++;
				found = { number, title: node.textContent };
			}
		}
		return found;
	}

	/**
	 * Propose content: a suggestion block (Accept / Edit / Ignore) at the end of
	 * the cursor's section, or at the cursor when it is in no section.
	 */
	/** The parser leaves an image on its own line (a chart) as a bare inline
	 * node; a suggestion holds only blocks, so loose inline nodes are wrapped
	 * in paragraphs. */
	type JsonNode = { type?: string; content?: JsonNode[]; [key: string]: unknown };
	function asBlocks(nodes: JsonNode[]): JsonNode[] {
		if (!editor) return nodes;
		const schema = editor.schema;
		const out: JsonNode[] = [];
		let loose: JsonNode[] = [];
		const flush = () => {
			if (loose.length) out.push({ type: 'paragraph', content: loose });
			loose = [];
		};
		for (const n of nodes) {
			if (schema.nodes[n.type ?? '']?.isInline) loose.push(n);
			else {
				flush();
				out.push(n);
			}
		}
		flush();
		return out.length ? out : [{ type: 'paragraph' }];
	}

	export function insertSuggestion(markdown: string, source = '') {
		if (!editor) return;
		const parsed = editor.markdown?.parse(markdown);
		const content = asBlocks(parsed?.content ?? []);
		const node = { type: 'suggestion', attrs: { source }, content };
		const doc = editor.state.doc;
		const at = editor.state.selection.$from.index(0);
		let inSection = false;
		for (let i = 0; i <= at && i < doc.childCount; i++) {
			const n = doc.child(i);
			if (n.type.name === 'heading' && n.attrs.level === 2) inSection = true;
		}
		let pos = doc.content.size;
		if (inSection) {
			let offset = 0;
			for (let i = 0; i < doc.childCount; i++) {
				const n = doc.child(i);
				if (i > at && n.type.name === 'heading' && n.attrs.level <= 2) {
					pos = offset;
					break;
				}
				offset += n.nodeSize;
			}
		} else {
			pos = editor.state.selection.$from.after(1);
		}
		editor.chain().insertContentAt(pos, node).run();
		const dom = editor.view.nodeDOM(pos);
		if (dom instanceof HTMLElement) dom.scrollIntoView({ behavior: 'smooth', block: 'center' });
	}

	/**
	 * Propose an edited draft: blocks the edit adds, changes or removes become
	 * suggestions (Accept / Edit / Ignore) and the rest stays as it is.
	 * Returns the number of suggestions made.
	 */
	export function proposeDraft(markdown: string, source = ''): number {
		if (!editor) return 0;
		const schema = editor.schema;
		const parsed = editor.markdown?.parse(markdown);
		const next = asBlocks(parsed?.content ?? []).map((j) => schema.nodeFromJSON(j));
		// Compared with the draft as it stands without pending suggestions (what
		// the assistant read); a new proposal replaces older ones.
		const current: PmNode[] = [];
		editor.state.doc.forEach((n) => {
			if (n.type.name !== 'suggestion') return void current.push(n);
			if (n.attrs.kind === 'remove') n.forEach((c) => current.push(c));
			else if (n.attrs.kind === 'change' && n.attrs.original) {
				const parsed = editor!.markdown?.parse(String(n.attrs.original));
				for (const j of asBlocks(parsed?.content ?? [])) current.push(schema.nodeFromJSON(j));
			}
		});
		const key = (n: PmNode) => JSON.stringify(n.toJSON());
		const ops = diffBlocks(current.map(key), next.map(key));

		const out: PmNode[] = [];
		let removed: PmNode[] = [];
		let added: PmNode[] = [];
		let made = 0;
		const flush = () => {
			if (removed.length && added.length) {
				out.push(
					schema.nodes.suggestion.create(
						{
							source,
							kind: 'change',
							original:
								editor!.markdown?.serialize({
									type: 'doc',
									content: removed.map((n) => n.toJSON())
								}) ?? ''
						},
						added
					)
				);
				made++;
			} else if (added.length) {
				out.push(schema.nodes.suggestion.create({ source, kind: 'add' }, added));
				made++;
			} else if (removed.length) {
				out.push(schema.nodes.suggestion.create({ source, kind: 'remove' }, removed));
				made++;
			}
			removed = [];
			added = [];
		};
		for (const op of ops) {
			if (op.kind === 'same') {
				flush();
				out.push(current[op.a]);
			} else if (op.kind === 'del') removed.push(current[op.a]);
			else added.push(next[op.b]);
		}
		flush();
		if (!made) return 0;
		const tr = editor.state.tr.replaceWith(
			0,
			editor.state.doc.content.size,
			Fragment.fromArray(out)
		);
		editor.view.dispatch(tr);
		// Bring the first suggestion into view.
		let first = -1;
		editor.state.doc.forEach((n, offset) => {
			if (first < 0 && n.type.name === 'suggestion') first = offset;
		});
		if (first >= 0) {
			const dom = editor.view.nodeDOM(first);
			if (dom instanceof HTMLElement) dom.scrollIntoView({ behavior: 'smooth', block: 'center' });
		}
		return made;
	}

	/** Select and scroll to the first place these words appear (a review
	 * comment's quote). Falls back to the quote's start when Markdown marks
	 * make the whole quote differ from the text. Returns whether it was found. */
	export function findText(quote: string): boolean {
		if (!editor) return false;
		const plain = quote
			.replace(/[*_`#>]/g, '')
			.replace(/\s+/g, ' ')
			.trim();
		for (const needle of [plain, plain.slice(0, 40)]) {
			if (needle.length < 3) continue;
			let hit: { from: number; to: number } | null = null;
			editor.state.doc.descendants((node, pos) => {
				if (hit) return false;
				if (!node.isTextblock) return true;
				const at = node.textContent.indexOf(needle);
				if (at >= 0) hit = { from: pos + 1 + at, to: pos + 1 + at + needle.length };
				return false;
			});
			if (!hit) continue;
			const { from, to } = hit;
			editor.chain().focus().setTextSelection({ from, to }).run();
			const { node } = editor.view.domAtPos(from);
			const el = node instanceof HTMLElement ? node : node.parentElement;
			el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
			return true;
		}
		return false;
	}

	/** Scroll to the i-th level-2 section (as `review` counts them). */
	export function scrollToSection(index: number) {
		if (!editor) return;
		let seen = -1;
		let found: number | null = null;
		editor.state.doc.forEach((node, pos) => {
			if (found !== null || node.type.name !== 'heading' || node.attrs.level !== 2) return;
			if (++seen === index) found = pos;
		});
		if (found === null) return;
		const dom = editor.view.nodeDOM(found);
		if (dom instanceof HTMLElement) dom.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}

	/** Select the text of the nth heading (as in scrollToHeading), to type over it. */
	export function selectHeading(index: number) {
		if (!editor) return;
		let seen = 0;
		let range: { from: number; to: number } | null = null;
		editor.state.doc.descendants((node, pos) => {
			if (range) return false;
			if (node.type.name === 'heading' && node.attrs.level <= 3) {
				if (seen === index) range = { from: pos + 1, to: pos + node.nodeSize - 1 };
				seen++;
				return false;
			}
			return true;
		});
		if (!range) return;
		const { from, to } = range;
		editor.chain().focus().setTextSelection({ from, to }).run();
		const dom = editor.view.domAtPos(from).node;
		(dom instanceof HTMLElement ? dom : dom.parentElement)?.scrollIntoView({
			behavior: 'smooth',
			block: 'center'
		});
	}

	export function scrollToHeading(index: number) {
		if (!editor) return;
		let seen = 0;
		let target: number | null = null;
		editor.state.doc.descendants((node, pos) => {
			if (target !== null) return false;
			if (node.type.name === 'heading' && node.attrs.level <= 3) {
				if (seen === index) target = pos + 1;
				seen++;
				return false;
			}
			return true;
		});
		if (target === null) return;
		editor.chain().focus().setTextSelection(target).run();
		const dom = editor.view.domAtPos(target).node;
		(dom instanceof HTMLElement ? dom : dom.parentElement)?.scrollIntoView({
			behavior: 'smooth',
			block: 'start'
		});
	}

	// ---------------------------------------------------------------------------
	// Side menu
	// ---------------------------------------------------------------------------

	/** The top-level block under the pointer's height, and the position before it. */
	function blockAt(clientY: number): { el: HTMLElement; pos: number } | null {
		if (!editor) return null;
		const view = editor.view;
		const children = Array.from(view.dom.children) as HTMLElement[];
		let best: HTMLElement | null = null;
		let bestDistance = Infinity;
		for (const el of children) {
			const r = el.getBoundingClientRect();
			if (clientY >= r.top && clientY <= r.bottom) {
				best = el;
				bestDistance = 0;
				break;
			}
			const d = Math.min(Math.abs(clientY - r.top), Math.abs(clientY - r.bottom));
			if (d < bestDistance) {
				bestDistance = d;
				best = el;
			}
		}
		if (!best || bestDistance > 24) return null;
		return { el: best, pos: topLevelPos(best) };
	}

	function topLevelPos(el: HTMLElement): number {
		const view = editor!.view;
		const index = Array.from(view.dom.children).indexOf(el);
		let pos = 0;
		const doc = view.state.doc;
		if (index >= 0 && doc.childCount === view.dom.children.length) {
			for (let i = 0; i < index; i++) pos += doc.child(i).nodeSize;
			return pos;
		}
		const inner = view.posAtDOM(el, 0);
		return view.state.doc.resolve(inner).before(1);
	}

	function onHostMove(e: MouseEvent) {
		if (!editor || !editable || blockMenuOpen || dragging || !host) return;
		const found = blockAt(e.clientY);
		if (!found) return;
		hoverEl = found.el;
		hoverPos = found.pos;
		const hostRect = host.getBoundingClientRect();
		const r = found.el.getBoundingClientRect();
		const style = getComputedStyle(found.el);
		const line = parseFloat(style.lineHeight) || 24;
		const firstLine = Math.min(r.height, line);
		sideTop = r.top - hostRect.top + parseFloat(style.paddingTop || '0') + firstLine / 2 - 12;
	}

	function onHostLeave(e: MouseEvent) {
		if (blockMenuOpen || dragging) return;
		const next = e.relatedTarget as Node | null;
		if (next && host?.contains(next)) return;
		hoverPos = null;
	}

	function addBlockBelow() {
		if (!editor || hoverPos === null) return;
		const node = editor.state.doc.nodeAt(hoverPos);
		if (!node) return;
		if (node.type.name === 'paragraph' && node.content.size === 0) {
			editor
				.chain()
				.focus()
				.setTextSelection(hoverPos + 1)
				.insertContent('/')
				.run();
			return;
		}
		const after = hoverPos + node.nodeSize;
		editor
			.chain()
			.focus()
			.insertContentAt(after, { type: 'paragraph', content: [{ type: 'text', text: '/' }] })
			.setTextSelection(after + 2)
			.run();
	}

	function selectHoveredBlock() {
		if (!editor || hoverPos === null) return;
		const { state, view } = editor;
		view.dispatch(state.tr.setSelection(NodeSelection.create(state.doc, hoverPos)));
	}

	function onHandleDragStart(e: DragEvent) {
		if (!editor || hoverPos === null || !e.dataTransfer) return;
		const view = editor.view;
		selectHoveredBlock();
		const selection = view.state.selection as NodeSelection;
		const slice = selection.content();
		e.dataTransfer.clearData();
		e.dataTransfer.setData('text/html', hoverEl?.outerHTML ?? '');
		e.dataTransfer.setData('text/plain', hoverEl?.textContent ?? '');
		e.dataTransfer.effectAllowed = 'move';
		if (hoverEl) e.dataTransfer.setDragImage(hoverEl, 0, 0);
		// ProseMirror moves the dragged slice when it is dropped in the editor.
		(view as any).dragging = { slice, move: true };
		dragging = true;
		blockMenuOpen = false;
	}

	function onHandleDragEnd() {
		dragging = false;
		hoverPos = null;
	}

	function openBlockMenu() {
		if (hoverPos === null) return;
		selectHoveredBlock();
		blockMenuOpen = !blockMenuOpen;
	}

	function deleteBlock() {
		if (!editor || hoverPos === null) return;
		const node = editor.state.doc.nodeAt(hoverPos);
		if (node)
			editor
				.chain()
				.focus()
				.deleteRange({ from: hoverPos, to: hoverPos + node.nodeSize })
				.run();
		blockMenuOpen = false;
		hoverPos = null;
	}

	function duplicateBlock() {
		if (!editor || hoverPos === null) return;
		const node = editor.state.doc.nodeAt(hoverPos);
		if (node)
			editor
				.chain()
				.focus()
				.insertContentAt(hoverPos + node.nodeSize, node.toJSON())
				.run();
		blockMenuOpen = false;
	}

	function turnHoveredInto(item: BlockItem) {
		if (!editor || hoverPos === null) return;
		const node = editor.state.doc.nodeAt(hoverPos);
		if (!node) return;
		// Put the cursor at the end of the block's text, then convert it.
		const end = hoverPos + node.nodeSize - 1;
		const endPos = editor.state.doc.resolve(Math.max(hoverPos + 1, end));
		editor.view.dispatch(editor.state.tr.setSelection(TextSelection.near(endPos, -1)));
		item.run(editor);
		blockMenuOpen = false;
	}

	// ---------------------------------------------------------------------------
	// Slash menu
	// ---------------------------------------------------------------------------

	const SLASH = /(?:^|\s)\/([\p{L}\p{N}_-]*)$/u;

	function refreshSlash() {
		if (!editor || !editable || !host) return;
		const { selection } = editor.state;
		if (!selection.empty || editor.isActive('codeBlock')) {
			slash = null;
			return;
		}
		const head = selection.$from;
		const before = head.parent.textBetween(0, head.parentOffset, undefined, '￼');
		const match = before.match(SLASH);
		if (!match) {
			slash = null;
			return;
		}
		const query = match[1];
		const from = selection.from - query.length - 1;
		const coords = editor.view.coordsAtPos(from);
		const hostRect = host.getBoundingClientRect();
		if (!slash || slash.from !== from) slashIndex = 0;
		slash = {
			from,
			to: selection.from,
			query,
			x: coords.left - hostRect.left,
			y: coords.bottom - hostRect.top + 6
		};
		if (slashIndex >= slashItems.length) slashIndex = 0;
	}

	function runSlash(item: BlockItem) {
		if (!editor || !slash) return;
		const range = { from: slash.from, to: slash.to };
		slash = null;
		editor.chain().focus().deleteRange(range).run();
		if (item.key === 'image') {
			fileInput?.click();
			return;
		}
		item.run(editor);
	}

	function scrollSlashIntoView() {
		requestAnimationFrame(() => {
			slashEl?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' });
		});
	}

	function onEditorKey(event: KeyboardEvent): boolean {
		if (slash && slashItems.length) {
			if (event.key === 'ArrowDown') {
				slashIndex = (slashIndex + 1) % slashItems.length;
				scrollSlashIntoView();
				return true;
			}
			if (event.key === 'ArrowUp') {
				slashIndex = (slashIndex - 1 + slashItems.length) % slashItems.length;
				scrollSlashIntoView();
				return true;
			}
			if (event.key === 'Enter' || event.key === 'Tab') {
				runSlash(slashItems[slashIndex]);
				return true;
			}
		}
		if (slash && event.key === 'Escape') {
			slash = null;
			return true;
		}
		if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
			startLink();
			return true;
		}
		return false;
	}

	// ---------------------------------------------------------------------------
	// Formatting toolbar
	// ---------------------------------------------------------------------------

	function refreshToolbar() {
		if (!editor || !editable || !host) return;
		const { selection } = editor.state;
		if (selection.empty || selection instanceof NodeSelection || !editor.isFocused) {
			if (!linkEditing) toolbar = null;
			turnIntoOpen = false;
			if (editor.isFocused) selPanel = null;
			return;
		}
		const view = editor.view;
		const start = view.coordsAtPos(selection.from);
		const end = view.coordsAtPos(selection.to);
		const hostRect = host.getBoundingClientRect();
		const top = Math.min(start.top, end.top);
		toolbar = {
			x: (Math.min(start.left, end.left) + Math.max(start.right, end.right)) / 2 - hostRect.left,
			y: top - hostRect.top - 8
		};
		if (selectionTools) {
			const text = editor.state.doc.textBetween(selection.from, selection.to, '\n').trim();
			const width = Math.min(480, hostRect.width - 16);
			const left = Math.min(start.left, end.left) - hostRect.left;
			selPanel = text
				? {
						x: Math.max(8, Math.min(left, hostRect.width - width - 8)),
						y: Math.max(start.bottom, end.bottom) - hostRect.top + 10,
						from: selection.from,
						to: selection.to,
						text
					}
				: null;
		}
	}

	/** The draft as Markdown with `markdown` in place of from..to ("replace"),
	 * or as new blocks after the block holding `to` ("after"). The editor is
	 * not changed: the result goes through the suggestions (proposeDraft). */
	export function withSelection(
		from: number,
		to: number,
		markdown: string,
		how: 'replace' | 'after'
	): string | null {
		if (!editor) return null;
		const { state, schema } = editor;
		const parsed = asBlocks(editor.markdown?.parse(markdown)?.content ?? []);
		if (!parsed.length || to > state.doc.content.size) return null;
		const blocks = parsed.map((j) => schema.nodeFromJSON(j));
		const tr = state.tr;
		try {
			if (how === 'after') {
				tr.insert(state.doc.resolve(to).after(1), blocks);
			} else if (blocks.length === 1 && blocks[0].type.name === 'paragraph') {
				// One paragraph: its words replace the selected words in place.
				tr.replaceWith(from, to, blocks[0].content);
			} else {
				tr.replaceWith(from, to, Fragment.from(blocks));
			}
		} catch {
			return null;
		}
		return editor.markdown?.serialize(tr.doc.toJSON()) ?? null;
	}

	function closeSelPanel() {
		selPanel = null;
		editor?.commands.focus();
	}

	const MARKS = [
		{ key: 'bold', icon: 'fa-bold', label: () => m.formatBold(), shortcut: 'Ctrl+B' },
		{ key: 'italic', icon: 'fa-italic', label: () => m.formatItalic(), shortcut: 'Ctrl+I' },
		{ key: 'underline', icon: 'fa-underline', label: () => m.blkUnderline(), shortcut: 'Ctrl+U' },
		{
			key: 'strike',
			icon: 'fa-strikethrough',
			label: () => m.blkStrike(),
			shortcut: 'Ctrl+Shift+S'
		},
		{ key: 'code', icon: 'fa-code', label: () => m.blkInlineCode(), shortcut: 'Ctrl+E' }
	] as const;

	function isMark(key: string) {
		void tick;
		return editor?.isActive(key) ?? false;
	}

	let currentBlock = $derived.by(() => {
		void tick;
		if (!editor) return BLOCK_ITEMS[6];
		const order = [
			'heading1',
			'heading2',
			'heading3',
			'checkList',
			'numberedList',
			'bulletList',
			'quote',
			'codeBlock'
		];
		for (const key of order) {
			const item = BLOCK_ITEMS.find((i) => i.key === key)!;
			if (item.isActive?.(editor)) return item;
		}
		return BLOCK_ITEMS.find((i) => i.key === 'paragraph')!;
	});

	function startLink() {
		if (!editor || editor.state.selection.empty) return;
		linkValue = editor.getAttributes('link').href ?? '';
		linkEditing = true;
		turnIntoOpen = false;
		requestAnimationFrame(() => host?.querySelector<HTMLInputElement>('.bn-link-input')?.focus());
	}

	function applyLink() {
		if (!editor) return;
		const href = linkValue.trim();
		const c = editor.chain().focus().extendMarkRange('link');
		if (href) c.setLink({ href }).run();
		else c.unsetLink().run();
		linkEditing = false;
	}

	// ---------------------------------------------------------------------------
	// Images
	// ---------------------------------------------------------------------------

	async function insertImageFile(file: File) {
		if (!editor || !uploadImage) return;
		const url = await uploadImage(file);
		if (url) editor.chain().focus().setImage({ src: url, alt: file.name }).run();
	}

	function firstImage(list: DataTransferItemList | FileList | undefined | null): File | null {
		if (!list) return null;
		for (const entry of Array.from(list as ArrayLike<DataTransferItem | File>)) {
			const file = entry instanceof File ? entry : entry.kind === 'file' ? entry.getAsFile() : null;
			if (file && file.type.startsWith('image/')) return file;
		}
		return null;
	}

	function onPaste(event: ClipboardEvent): boolean {
		const file = uploadImage ? firstImage(event.clipboardData?.items) : null;
		if (!file) return false;
		event.preventDefault();
		insertImageFile(file);
		return true;
	}

	function onDropFiles(event: DragEvent): boolean {
		const file = uploadImage ? firstImage(event.dataTransfer?.files) : null;
		if (!file) return false;
		event.preventDefault();
		insertImageFile(file);
		return true;
	}

	function onFilePicked(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (file) insertImageFile(file);
	}

	function onWindowPointerDown(e: PointerEvent) {
		if (!host?.contains(e.target as Node)) {
			blockMenuOpen = false;
			turnIntoOpen = false;
		}
	}

	function iconIsText(icon: string) {
		return !icon.startsWith('fa-');
	}
</script>

<svelte:window onpointerdown={onWindowPointerDown} />

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	bind:this={host}
	class="bn-container relative {className}"
	class:bn-readonly={!editable}
	style="--bn-min-height: {minHeight}"
	{dir}
	onmousemove={onHostMove}
	onmouseleave={onHostLeave}
>
	<div bind:this={mount} class="bn-editor" class:bn-rendering={rendering}></div>

	{#if rendering}
		<div class="bn-loader" role="status" aria-live="polite" data-testid="editor-rendering">
			<div class="bn-loader-badge">
				<span class="bn-loader-spin" aria-hidden="true"></span>{m.blkRendering()}
			</div>
			<div class="bn-skel bn-skel-h"></div>
			<div class="bn-skel"></div>
			<div class="bn-skel"></div>
			<div class="bn-skel bn-skel-short"></div>
			<div class="bn-skel bn-skel-h"></div>
			<div class="bn-skel"></div>
			<div class="bn-skel bn-skel-short"></div>
		</div>
	{/if}

	<!-- Side menu: add a block, drag or open the block's menu -->
	{#if editable && hoverPos !== null}
		<div class="bn-side-menu" style="top: {sideTop}px">
			<button
				type="button"
				class="bn-side-button"
				title={m.blkAddBlock()}
				aria-label={m.blkAddBlock()}
				onmousedown={(e) => e.preventDefault()}
				onclick={addBlockBelow}
			>
				<i class="fa-solid fa-plus"></i>
			</button>
			<button
				type="button"
				class="bn-side-button bn-drag-handle"
				draggable="true"
				title={m.blkDragHandle()}
				aria-label={m.blkDragHandle()}
				ondragstart={onHandleDragStart}
				ondragend={onHandleDragEnd}
				onclick={openBlockMenu}
			>
				<i class="fa-solid fa-grip-vertical"></i>
			</button>

			{#if blockMenuOpen}
				<div class="bn-menu bn-block-menu" role="menu">
					<button type="button" class="bn-menu-item" role="menuitem" onclick={deleteBlock}>
						<i class="fa-regular fa-trash-can bn-menu-icon"></i>{m.blkDelete()}
					</button>
					<button type="button" class="bn-menu-item" role="menuitem" onclick={duplicateBlock}>
						<i class="fa-regular fa-copy bn-menu-icon"></i>{m.blkDuplicate()}
					</button>
					<div class="bn-menu-label">{m.blkTurnInto()}</div>
					{#each BLOCK_ITEMS.filter((i) => i.convertible) as item (item.key)}
						<button
							type="button"
							class="bn-menu-item"
							role="menuitem"
							onclick={() => turnHoveredInto(item)}
						>
							{#if iconIsText(item.icon)}
								<span class="bn-menu-icon bn-text-icon">{item.icon}</span>
							{:else}
								<i class="fa-solid {item.icon} bn-menu-icon"></i>
							{/if}
							{item.label()}
						</button>
					{/each}
				</div>
			{/if}
		</div>
	{/if}

	<!-- "/" menu -->
	{#if slash}
		<div
			bind:this={slashEl}
			class="bn-menu bn-slash-menu"
			style="left: {slash.x}px; top: {slash.y}px"
			role="listbox"
		>
			{#if slashItems.length === 0}
				<div class="bn-menu-empty">{m.blkNoResults()}</div>
			{/if}
			{#each slashGroups as group (group.key)}
				<div class="bn-menu-label">{GROUP_LABELS[group.key]()}</div>
				{#each group.items as { item, index } (item.key)}
					<button
						type="button"
						class="bn-slash-item"
						role="option"
						aria-selected={index === slashIndex}
						data-active={index === slashIndex}
						onmousedown={(e) => e.preventDefault()}
						onmouseenter={() => (slashIndex = index)}
						onclick={() => runSlash(item)}
					>
						<span class="bn-slash-icon">
							{#if iconIsText(item.icon)}
								<span class="bn-text-icon">{item.icon}</span>
							{:else}
								<i class="fa-solid {item.icon}"></i>
							{/if}
						</span>
						<span class="flex-1 min-w-0 text-start">
							<span class="bn-slash-title">{item.label()}</span>
							<span class="bn-slash-hint">{item.hint()}</span>
						</span>
						{#if item.badge}
							<span class="bn-slash-badge" dir="ltr">{item.badge}</span>
						{/if}
					</button>
				{/each}
			{/each}
		</div>
	{/if}

	<!-- Formatting toolbar over selected text (not while the block menu is open) -->
	{#if toolbar && !slash}
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div
			class="bn-toolbar"
			style="left: {toolbar.x}px; top: {toolbar.y}px"
			onmousedown={(e) => {
				if (!(e.target as HTMLElement).closest('input')) e.preventDefault();
			}}
		>
			{#if linkEditing}
				<form
					class="flex items-center gap-1 px-1"
					onsubmit={(e) => {
						e.preventDefault();
						applyLink();
					}}
				>
					<i class="fa-solid fa-link text-xs text-surface-500 px-1"></i>
					<input
						class="bn-link-input"
						bind:value={linkValue}
						placeholder={m.blkLinkPlaceholder()}
						dir="ltr"
						onkeydown={(e) => {
							if (e.key === 'Escape') {
								linkEditing = false;
								editor?.commands.focus();
							}
						}}
					/>
					<button
						type="submit"
						class="bn-tool"
						title={m.blkLinkApply()}
						aria-label={m.blkLinkApply()}
					>
						<i class="fa-solid fa-check"></i>
					</button>
				</form>
			{:else}
				<div class="relative">
					<button
						type="button"
						class="bn-tool bn-tool-wide"
						onclick={() => (turnIntoOpen = !turnIntoOpen)}
						aria-haspopup="menu"
					>
						{#if iconIsText(currentBlock.icon)}
							<span class="bn-text-icon">{currentBlock.icon}</span>
						{:else}
							<i class="fa-solid {currentBlock.icon}"></i>
						{/if}
						<span>{currentBlock.label()}</span>
						<i class="fa-solid fa-chevron-down text-[9px] opacity-60"></i>
					</button>
					{#if turnIntoOpen}
						<div class="bn-menu bn-turn-menu" role="menu">
							{#each BLOCK_ITEMS.filter((i) => i.convertible) as item (item.key)}
								<button
									type="button"
									class="bn-menu-item"
									role="menuitem"
									onclick={() => {
										if (editor) item.run(editor);
										turnIntoOpen = false;
									}}
								>
									{#if iconIsText(item.icon)}
										<span class="bn-menu-icon bn-text-icon">{item.icon}</span>
									{:else}
										<i class="fa-solid {item.icon} bn-menu-icon"></i>
									{/if}
									<span class="flex-1 text-start">{item.label()}</span>
									{#if item.key === currentBlock.key}
										<i class="fa-solid fa-check text-[10px] text-primary-500"></i>
									{/if}
								</button>
							{/each}
						</div>
					{/if}
				</div>
				<span class="bn-tool-sep"></span>
				{#each MARKS as mark (mark.key)}
					<button
						type="button"
						class="bn-tool"
						class:bn-tool-active={isMark(mark.key)}
						title={`${mark.label()} (${mark.shortcut})`}
						aria-label={mark.label()}
						aria-pressed={isMark(mark.key)}
						onclick={() => toggleMark(mark.key)}
					>
						<i class="fa-solid {mark.icon}"></i>
					</button>
				{/each}
				<span class="bn-tool-sep"></span>
				<button
					type="button"
					class="bn-tool"
					class:bn-tool-active={isMark('link')}
					title={`${m.blkLink()} (Ctrl+K)`}
					aria-label={m.blkLink()}
					onclick={startLink}
				>
					<i class="fa-solid fa-link"></i>
				</button>
			{/if}
		</div>
	{/if}

	{#if selPanel && selectionTools && editable && !slash}
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div
			class="absolute z-30 w-[30rem] max-w-[calc(100%-1rem)]"
			style="left: {selPanel.x}px; top: {selPanel.y}px"
			bind:this={selPanelEl}
			data-testid="selection-tools"
			onmousedown={(e) => {
				// Keep the selection highlighted, except where text is typed.
				if (!(e.target as HTMLElement).closest('input, textarea')) e.preventDefault();
			}}
			onfocusout={(e) => {
				const next = e.relatedTarget as Node | null;
				if (!next || !host?.contains(next)) selPanel = null;
			}}
			onkeydown={(e) => e.key === 'Escape' && closeSelPanel()}
		>
			{@render selectionTools({
				text: selPanel.text,
				words: selPanel.text.split(/\s+/).filter(Boolean).length,
				from: selPanel.from,
				to: selPanel.to,
				close: closeSelPanel
			})}
		</div>
	{/if}

	<input
		type="file"
		accept="image/*"
		class="hidden"
		bind:this={fileInput}
		onchange={onFilePicked}
	/>
</div>

<style>
	.bn-container {
		--bn-gutter: 54px;
		padding-inline-start: var(--bn-gutter);
		padding-inline-end: 24px;
		padding-block: 16px;
	}
	.bn-readonly {
		--bn-gutter: 24px;
	}

	/* ---- Content ---------------------------------------------------------- */
	.bn-editor :global(.bn-content) {
		outline: none;
		min-height: var(--bn-min-height);
		font-size: 16px;
		line-height: 1.5;
		color: inherit;
		overflow-wrap: break-word;
	}
	.bn-editor :global(.bn-content > *) {
		margin: 0;
		padding-block: 3px;
	}
	.bn-editor :global(.bn-content h1) {
		font-size: 2.25em;
		font-weight: 700;
		line-height: 1.25;
		margin-top: 0.6em;
	}
	.bn-editor :global(.bn-content h2) {
		font-size: 1.6em;
		font-weight: 700;
		line-height: 1.3;
		margin-top: 0.5em;
	}
	.bn-editor :global(.bn-content h3) {
		font-size: 1.3em;
		font-weight: 600;
		margin-top: 0.4em;
	}
	.bn-editor :global(.bn-content h4) {
		font-size: 1.1em;
		font-weight: 600;
	}
	.bn-editor :global(.bn-content ul),
	.bn-editor :global(.bn-content ol) {
		padding-inline-start: 1.6em;
	}
	.bn-editor :global(.bn-content ul) {
		list-style: disc;
	}
	.bn-editor :global(.bn-content ul ul) {
		list-style: circle;
	}
	.bn-editor :global(.bn-content ol) {
		list-style: decimal;
	}
	.bn-editor :global(.bn-content li > p) {
		margin: 0;
		padding-block: 2px;
	}
	.bn-editor :global(.bn-content ul[data-type='taskList']) {
		list-style: none;
		padding-inline-start: 0.2em;
	}
	.bn-editor :global(.bn-content ul[data-type='taskList'] li) {
		display: flex;
		align-items: flex-start;
		gap: 0.5em;
	}
	.bn-editor :global(.bn-content ul[data-type='taskList'] li > label) {
		margin-top: 0.35em;
		user-select: none;
	}
	.bn-editor :global(.bn-content ul[data-type='taskList'] li > div) {
		flex: 1;
	}
	.bn-editor :global(.bn-content ul[data-type='taskList'] li[data-checked='true'] > div) {
		text-decoration: line-through;
		opacity: 0.6;
	}
	.bn-editor :global(.bn-content blockquote) {
		border-inline-start: 3px solid var(--color-surface-300);
		padding-inline-start: 1em;
		color: var(--color-surface-600);
	}
	.bn-editor :global(.bn-content pre) {
		background: var(--color-surface-900);
		color: var(--color-surface-50);
		border-radius: 6px;
		padding: 12px 16px;
		font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
		font-size: 0.875em;
		margin-block: 4px;
		white-space: pre-wrap;
	}
	.bn-editor :global(.bn-content code) {
		background: color-mix(in oklab, var(--color-surface-200) 70%, transparent);
		border-radius: 4px;
		padding: 0.1em 0.3em;
		font-size: 0.875em;
		font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
	}
	.bn-editor :global(.bn-content pre code) {
		background: none;
		padding: 0;
		color: inherit;
	}
	.bn-editor :global(.bn-content a) {
		color: var(--color-primary-600);
		text-decoration: underline;
		text-underline-offset: 2px;
		cursor: text;
	}
	.bn-editor :global(.bn-content hr) {
		border: none;
		border-top: 1px solid var(--color-surface-300);
		margin-block: 12px;
	}
	.bn-editor :global(.bn-content img) {
		max-width: 100%;
		border-radius: 4px;
		display: inline-block;
	}
	.bn-editor :global(.bn-content img.ProseMirror-selectednode) {
		outline: 2px solid var(--color-primary-500);
	}
	.bn-editor :global(.bn-content table) {
		border-collapse: collapse;
		width: 100%;
		margin-block: 6px;
		table-layout: fixed;
	}
	.bn-editor :global(.bn-content th),
	.bn-editor :global(.bn-content td) {
		border: 1px solid var(--color-surface-300);
		padding: 6px 10px;
		vertical-align: top;
		text-align: start;
		position: relative;
	}
	.bn-editor :global(.bn-content th) {
		background: var(--color-surface-100);
		font-weight: 600;
	}
	.bn-editor :global(.bn-content .selectedCell::after) {
		content: '';
		position: absolute;
		inset: 0;
		background: color-mix(in oklab, var(--color-primary-500) 15%, transparent);
		pointer-events: none;
	}
	.bn-editor :global(.bn-content > .ProseMirror-selectednode) {
		background: color-mix(in oklab, var(--color-primary-500) 8%, transparent);
		border-radius: 4px;
	}
	.bn-editor :global(.bn-content .is-empty::before) {
		content: attr(data-placeholder);
		float: inline-start;
		height: 0;
		pointer-events: none;
		color: var(--color-surface-400);
	}
	.bn-readonly .bn-editor :global(.bn-content .is-empty::before) {
		content: none;
	}

	/* ---- Draft under review ---------------------------------------------- */
	.bn-editor :global(.bn-review-mark) {
		background: rgb(79 59 216 / 0.05);
		border-inline-start: 3px solid rgb(79 59 216 / 0.45);
		padding-inline: 14px 12px;
	}
	.bn-editor :global(.bn-review-mark.is-first) {
		margin-top: 6px;
		padding-top: 8px;
		border-start-end-radius: 6px;
	}
	.bn-editor :global(.bn-review-mark.is-last) {
		padding-bottom: 8px;
		border-end-end-radius: 6px;
	}
	.bn-editor :global(.bn-review-source) {
		display: flex;
		align-items: center;
		gap: 6px;
		margin: 6px 0 4px;
		font-size: 13px;
		color: rgb(100 106 120);
		user-select: none;
	}
	.bn-editor :global(.bn-review-source i) {
		font-size: 12px;
	}
	.bn-editor :global(.bn-section-heading) {
		position: relative;
		padding-inline-end: 36px;
	}
	.bn-editor :global(.bn-review-more) {
		position: absolute;
		inset-inline-end: 0;
		top: 50%;
		transform: translateY(-50%);
		padding: 2px 8px;
		border-radius: 6px;
		font-size: 14px;
		font-weight: 400;
		color: var(--color-surface-500);
		line-height: 20px;
	}
	.bn-editor :global(.bn-review-more:hover) {
		background: var(--color-surface-100);
		color: var(--color-surface-900);
	}
	/* Accept / Reject on a drafted section: the suggestion card's buttons. */
	.bn-editor :global(.bn-review-actions) {
		margin-inline-start: auto;
		display: inline-flex;
		flex-shrink: 0;
		align-items: center;
		gap: 6px;
		padding-inline-start: 8px;
	}
	.bn-editor :global(.bn-review-accept),
	.bn-editor :global(.bn-review-reject) {
		font-size: 13px;
		font-weight: 500;
		line-height: 18px;
		padding: 4px 12px;
		border-radius: 8px;
		white-space: nowrap;
	}
	.bn-editor :global(.bn-review-accept) {
		background: #4f3bd8;
		color: white;
	}
	.bn-editor :global(.bn-review-accept:hover) {
		background: #3f2fc0;
	}
	.bn-editor :global(.bn-review-reject) {
		border: 1px solid var(--color-surface-300);
		background: white;
		color: var(--color-surface-700);
	}
	.bn-editor :global(.bn-review-reject:hover) {
		background: var(--color-surface-50);
		border-color: var(--color-surface-400);
	}
	.bn-editor :global(.bn-review-hidden) {
		display: none;
	}
	.bn-editor :global(.bn-review-empty) {
		display: flex;
		align-items: center;
		gap: 12px;
		margin: 8px 0;
		border: 1.5px dashed rgb(217 170 50 / 0.7);
		border-radius: 10px;
		background: rgb(255 251 235);
		padding: 12px 16px;
		user-select: none;
	}
	.bn-editor :global(.bn-review-empty-text) {
		flex: 1;
		margin: 0;
		font-size: 14px;
		line-height: 1.5;
		color: rgb(60 50 20);
	}
	.bn-editor :global(.bn-review-add) {
		flex-shrink: 0;
		border: 1px solid rgb(209 213 219);
		border-radius: 8px;
		background: white;
		padding: 6px 12px;
		font-size: 14px;
		font-weight: 500;
		color: rgb(17 24 39);
	}
	.bn-editor :global(.bn-review-add:hover) {
		background: rgb(249 250 251);
	}

	/* ---- Suggestions ------------------------------------------------------ */
	.bn-editor :global(.bn-suggestion) {
		border: 1.5px dashed rgb(79 59 216 / 0.55);
		border-radius: 10px;
		padding: 10px 14px;
		margin-block: 8px;
		background: rgb(79 59 216 / 0.03);
	}
	.bn-editor :global(.bn-suggestion.is-remove) {
		border-color: rgb(220 38 38 / 0.5);
		background: rgb(220 38 38 / 0.04);
	}
	.bn-editor :global(.bn-suggestion.is-remove .bn-suggestion-body) {
		text-decoration: line-through;
		text-decoration-color: rgb(220 38 38 / 0.7);
		color: var(--color-surface-500);
	}
	.bn-editor :global(.bn-suggestion-footer) {
		margin-top: 8px;
		user-select: none;
	}
	.bn-editor :global(.bn-suggestion-source) {
		font-size: 12px;
		color: var(--color-surface-500);
		border-top: 1px solid var(--color-surface-200);
		padding-top: 6px;
		margin-bottom: 8px;
	}
	.bn-editor :global(.bn-suggestion-actions) {
		display: flex;
		gap: 8px;
	}
	.bn-editor :global(.bn-suggestion-actions button) {
		font-size: 13px;
		padding: 4px 12px;
		border-radius: 8px;
	}
	.bn-editor :global(.bn-sg-accept) {
		background: #4f3bd8;
		color: white;
	}
	.bn-editor :global(.bn-sg-accept:hover) {
		background: #3f2fc0;
	}
	.bn-editor :global(.bn-sg-edit) {
		border: 1px solid var(--color-surface-300);
		background: white;
	}
	.bn-editor :global(.bn-sg-ignore) {
		color: var(--color-surface-600);
	}
	.bn-editor :global(.bn-sg-ignore:hover) {
		text-decoration: underline;
	}

	/* ---- Side menu -------------------------------------------------------- */
	.bn-side-menu {
		position: absolute;
		inset-inline-start: 4px;
		display: flex;
		align-items: center;
		gap: 1px;
		z-index: 20;
	}
	.bn-side-button {
		width: 22px;
		height: 24px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border-radius: 4px;
		font-size: 12px;
		color: var(--color-surface-400);
		transition: background-color 0.1s;
	}
	.bn-side-button:hover {
		background: color-mix(in oklab, var(--color-surface-200) 80%, transparent);
		color: var(--color-surface-700);
	}
	.bn-drag-handle {
		cursor: grab;
	}
	.bn-drag-handle:active {
		cursor: grabbing;
	}

	/* ---- Rendering loader --------------------------------------------------- */
	.bn-rendering {
		visibility: hidden;
	}
	.bn-loader {
		position: absolute;
		inset: 0;
		z-index: 25;
		padding: 24px 48px;
		display: flex;
		flex-direction: column;
		gap: 12px;
		pointer-events: none;
	}
	.bn-loader-badge {
		align-self: center;
		display: inline-flex;
		align-items: center;
		gap: 8px;
		margin-bottom: 8px;
		padding: 6px 12px;
		border-radius: 999px;
		border: 1px solid #d9dcf7;
		background: #f3f4fe;
		color: #3a2db0;
		font-size: 12px;
		font-weight: 600;
	}
	.bn-loader-spin {
		width: 14px;
		height: 14px;
		border-radius: 999px;
		border: 2px solid rgb(79 59 216 / 0.25);
		border-top-color: #4f3bd8;
		animation: bn-spin 0.8s linear infinite;
	}
	.bn-skel {
		height: 12px;
		border-radius: 6px;
		background: linear-gradient(
			90deg,
			var(--color-surface-100) 25%,
			var(--color-surface-200) 50%,
			var(--color-surface-100) 75%
		);
		background-size: 200% 100%;
		animation: bn-shimmer 1.4s ease-in-out infinite;
	}
	.bn-skel-h {
		height: 20px;
		width: 55%;
		margin-top: 8px;
	}
	.bn-skel-short {
		width: 70%;
	}
	@keyframes bn-spin {
		to {
			transform: rotate(360deg);
		}
	}
	@keyframes bn-shimmer {
		from {
			background-position: 200% 0;
		}
		to {
			background-position: -200% 0;
		}
	}

	/* ---- Menus ------------------------------------------------------------ */
	.bn-menu {
		position: absolute;
		z-index: 40;
		background: var(--color-surface-50);
		border: 1px solid var(--color-surface-200);
		border-radius: 8px;
		box-shadow:
			0 4px 12px rgb(0 0 0 / 0.08),
			0 1px 3px rgb(0 0 0 / 0.06);
		padding: 4px;
	}
	:global(.dark) .bn-menu,
	:global(.dark) .bn-toolbar {
		background: var(--color-surface-900);
		border-color: var(--color-surface-700);
	}
	.bn-block-menu {
		top: 28px;
		inset-inline-start: 0;
		min-width: 200px;
		max-height: 360px;
		overflow-y: auto;
	}
	.bn-turn-menu {
		top: 34px;
		inset-inline-start: 0;
		min-width: 190px;
	}
	.bn-menu-item {
		display: flex;
		align-items: center;
		gap: 10px;
		width: 100%;
		padding: 6px 8px;
		border-radius: 5px;
		font-size: 13px;
		text-align: start;
	}
	.bn-menu-item:hover {
		background: var(--color-surface-100);
	}
	:global(.dark) .bn-menu-item:hover,
	:global(.dark) .bn-slash-item[data-active='true'] {
		background: var(--color-surface-800);
	}
	.bn-menu-icon {
		width: 16px;
		text-align: center;
		color: var(--color-surface-500);
		font-size: 12px;
	}
	.bn-menu-label {
		padding: 8px 8px 4px;
		font-size: 11px;
		font-weight: 600;
		color: var(--color-surface-500);
	}
	.bn-menu-empty {
		padding: 10px 12px;
		font-size: 13px;
		color: var(--color-surface-500);
	}
	.bn-text-icon {
		font-weight: 700;
		font-size: 11px;
		letter-spacing: -0.02em;
	}

	.bn-slash-menu {
		width: 320px;
		max-height: 380px;
		overflow-y: auto;
	}
	.bn-slash-item {
		display: flex;
		align-items: center;
		gap: 10px;
		width: 100%;
		padding: 6px 8px;
		border-radius: 6px;
	}
	.bn-slash-item[data-active='true'] {
		background: var(--color-surface-100);
	}
	.bn-slash-icon {
		width: 40px;
		height: 40px;
		flex-shrink: 0;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border-radius: 6px;
		border: 1px solid var(--color-surface-200);
		background: var(--color-surface-50);
		color: var(--color-surface-600);
		font-size: 15px;
	}
	:global(.dark) .bn-slash-icon {
		background: var(--color-surface-800);
		border-color: var(--color-surface-700);
		color: var(--color-surface-300);
	}
	.bn-slash-icon .bn-text-icon {
		font-size: 14px;
	}
	.bn-slash-title {
		display: block;
		font-size: 14px;
		font-weight: 500;
		line-height: 1.3;
	}
	.bn-slash-hint {
		display: block;
		font-size: 12px;
		color: var(--color-surface-500);
		line-height: 1.3;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.bn-slash-badge {
		flex-shrink: 0;
		font-size: 10px;
		padding: 2px 6px;
		border-radius: 4px;
		background: var(--color-surface-100);
		color: var(--color-surface-500);
	}
	:global(.dark) .bn-slash-badge {
		background: var(--color-surface-800);
	}

	/* ---- Formatting toolbar ----------------------------------------------- */
	.bn-toolbar {
		position: absolute;
		z-index: 40;
		transform: translate(-50%, -100%);
		display: flex;
		align-items: center;
		gap: 2px;
		padding: 3px;
		background: var(--color-surface-50);
		border: 1px solid var(--color-surface-200);
		border-radius: 8px;
		box-shadow:
			0 4px 12px rgb(0 0 0 / 0.1),
			0 1px 3px rgb(0 0 0 / 0.06);
		white-space: nowrap;
	}
	.bn-tool {
		height: 28px;
		min-width: 28px;
		padding: 0 6px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: 6px;
		border-radius: 5px;
		font-size: 12px;
		color: var(--color-surface-700);
	}
	:global(.dark) .bn-tool {
		color: var(--color-surface-200);
	}
	.bn-tool-wide {
		font-size: 13px;
		padding: 0 8px;
	}
	.bn-tool:hover {
		background: var(--color-surface-100);
	}
	:global(.dark) .bn-tool:hover {
		background: var(--color-surface-800);
	}
	.bn-tool-active {
		background: color-mix(in oklab, var(--color-primary-500) 15%, transparent);
		color: var(--color-primary-700);
	}
	.bn-tool-sep {
		width: 1px;
		height: 18px;
		background: var(--color-surface-200);
		margin: 0 2px;
	}
	.bn-link-input {
		width: 220px;
		height: 28px;
		font-size: 13px;
		padding: 0 6px;
		border: 1px solid var(--color-surface-200);
		border-radius: 5px;
		background: transparent;
		outline: none;
	}
	.bn-link-input:focus {
		border-color: var(--color-primary-500);
	}
</style>
