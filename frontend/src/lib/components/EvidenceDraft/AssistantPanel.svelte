<script lang="ts" module>
	/** One step of a task the assistant ran (Plan it, Write a draft). */
	export interface SessionStep {
		text: string;
		state: 'running' | 'done' | 'failed';
	}

	export interface SessionMessage {
		role: 'user' | 'assistant';
		content: string;
		/** A task's progress, shown as a checklist above the reply. */
		steps?: SessionStep[];
		error?: boolean;
		/** The assistant changed the draft; "previous" is what Undo restores. */
		edit?: { previous: string; undone: boolean };
		/** The library items the reply or edit is based on. */
		sources?: string[];
	}
</script>

<script lang="ts">
	import { m } from '$paraglide/messages';
	import MarkdownRenderer from '$lib/components/MarkdownRenderer.svelte';

	interface Props {
		aiAvailable: boolean;
		folder: string;
		/** The session's name, e.g. "Drafting the procedure". */
		title: string;
		/** What the session sees, shown as chips. */
		libraryCount: number;
		hasGuidance: boolean;
		/** The conversation; kept by the page so tasks can post into it. */
		messages: SessionMessage[];
		/** Called at send time, so the assistant always sees the latest draft. */
		getContext: () => Record<string, unknown>;
		/** Insert a reply into the draft; absent until there is a draft. */
		onInsert?: (text: string, sources: string[]) => void;
		/** Propose an edit the assistant made (or, with `restore`, put a draft
		 * back); returns the draft as it was before. */
		onEditDraft?: (markdown: string, restore?: boolean, sources?: string[]) => string;
		/** Before a draft: the assistant's changed outline (structure requests). */
		onEditOutline?: (sections: { title: string; purpose: string }[]) => void;
		onOpenLibrary?: () => void;
		/** Text to start the next question with (e.g. "About <file>: "); cleared once used. */
		prefill?: string;
		/** The session sees only chosen library items. */
		scoped?: boolean;
		/** A summary of an earlier session was carried over. */
		hasSummary?: boolean;
		/** Open the page's "New session" dialog (otherwise the button just clears). */
		onNewSession?: () => void;
	}

	let {
		aiAvailable,
		folder,
		title,
		libraryCount,
		hasGuidance,
		messages = $bindable(),
		getContext,
		onInsert,
		onEditDraft,
		onEditOutline,
		onOpenLibrary,
		prefill = $bindable(''),
		scoped = false,
		hasSummary = false,
		onNewSession
	}: Props = $props();

	let input = $state('');
	let busy = $state(false);
	let inputEl: HTMLInputElement | undefined = $state();
	let listEl: HTMLDivElement | undefined = $state();

	$effect(() => {
		if (!prefill || !inputEl) return;
		input = prefill;
		prefill = '';
		const el = inputEl;
		requestAnimationFrame(() => {
			el.focus();
			el.setSelectionRange(el.value.length, el.value.length);
		});
	});

	// Follow the conversation as it grows.
	$effect(() => {
		void messages.length;
		void messages.at(-1)?.steps?.length;
		requestAnimationFrame(() => listEl?.scrollTo({ top: listEl.scrollHeight, behavior: 'smooth' }));
	});

	const running = $derived(messages.some((msg) => msg.steps?.some((s) => s.state === 'running')));

	async function send(text = input) {
		const content = text.trim();
		if (!content || busy) return;
		messages = [...messages, { role: 'user', content }];
		input = '';
		busy = true;
		try {
			const res = await fetch('/documents/new-evidence/assist', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					folder,
					mode: 'chat',
					// Task progress is for the reader; the model gets the words only.
					messages: messages
						.filter((msg) => !msg.error && msg.content)
						.map(({ role, content }) => ({ role, content })),
					context: getContext()
				})
			});
			const data = await res.json().catch(() => ({}));
			messages = [
				...messages,
				res.ok ? reply(data) : { role: 'assistant', content: data.error ?? m.error(), error: true }
			];
		} catch {
			messages = [...messages, { role: 'assistant', content: m.error(), error: true }];
		} finally {
			busy = false;
		}
	}

	/** A reply; when it carries an edited document, the draft takes it at once. */
	function reply(data: {
		reply?: string;
		draft?: string;
		sources?: string[];
		outline?: { title: string; purpose: string }[];
	}): SessionMessage {
		const content = data.reply ?? '';
		const sources = Array.isArray(data.sources) ? data.sources.map(String).filter(Boolean) : [];
		if (Array.isArray(data.outline) && data.outline.length && onEditOutline)
			onEditOutline(data.outline);
		if (data.draft && onEditDraft) {
			const previous = onEditDraft(data.draft, false, sources);
			return { role: 'assistant', content, sources, edit: { previous, undone: false } };
		}
		return { role: 'assistant', content, sources };
	}

	function undo(index: number) {
		const msg = messages[index];
		if (!msg?.edit || !onEditDraft) return;
		onEditDraft(msg.edit.previous, true);
		messages = messages.map((x, i) =>
			i === index && x.edit ? { ...x, edit: { ...x.edit, undone: true } } : x
		);
	}

	let copied: number | null = $state(null);
	async function copy(text: string, index: number) {
		try {
			await navigator.clipboard.writeText(text);
			copied = index;
			setTimeout(() => {
				if (copied === index) copied = null;
			}, 1500);
		} catch {
			// The browser refused the clipboard; nothing to show.
		}
	}

	function newSession() {
		if (onNewSession) return onNewSession();
		if (messages.length && !confirm(m.evdNewSessionConfirm())) return;
		messages = [];
		input = '';
	}

	const suggestions = [m.evdSuggestScope, m.evdWhatEvidence, m.evdReviewDraft];
</script>

<div class="-m-3 flex h-[calc(100%+1.5rem)] flex-col" data-testid="assistant-panel">
	<div class="flex items-center justify-between gap-2 border-b border-gray-200 px-3 py-2.5">
		<p class="flex min-w-0 items-center gap-2 text-sm font-semibold text-gray-900">
			<i class="fa-solid fa-list-ul text-xs text-gray-600"></i>
			<span class="truncate">{title}</span>
		</p>
		<button
			type="button"
			class="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-2.5 py-1 text-xs font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50"
			disabled={busy || running}
			onclick={newSession}
			data-testid="assistant-new-session"
		>
			<i class="fa-solid fa-plus text-[10px]"></i>{m.evdNewSession()}
		</button>
	</div>

	<div
		class="flex flex-wrap items-center gap-1.5 border-b border-gray-200 px-3 py-2 text-xs text-gray-600"
	>
		<span>{m.evdSessionSees()}</span>
		<button
			type="button"
			class="rounded-full bg-[#EEF1FF] px-2 py-0.5 font-medium text-[#3B2DB0] hover:bg-[#E2E6FF]"
			onclick={() => onOpenLibrary?.()}
			>{scoped
				? m.evdSessionChosenItems({ count: libraryCount })
				: m.evdSessionLibraryItems({ count: libraryCount })}</button
		>
		{#if hasSummary}
			<span class="rounded-full bg-gray-100 px-2 py-0.5 font-medium text-gray-700"
				>{m.evdEarlierSessionChip()}</span
			>
		{/if}
		{#if hasGuidance}
			<span class="rounded-full bg-[#FFF4D6] px-2 py-0.5 font-medium text-[#8A5A00]"
				>{m.evdEvidenceGuidance()}</span
			>
		{/if}
	</div>

	<div bind:this={listEl} class="flex-1 space-y-2.5 overflow-y-auto px-3 py-3">
		{#if !aiAvailable}
			<aside class="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
				<i class="fa-solid fa-triangle-exclamation mr-1"></i>{m.evdAiNotConfigured()}
			</aside>
		{:else if !messages.length}
			<p class="text-xs text-gray-500">{m.evdAssistantIntro()}</p>
			<div class="flex flex-col gap-1">
				{#each suggestions as suggestion}
					<button
						type="button"
						class="rounded-lg border border-gray-200 bg-white px-3 py-2 text-start text-xs hover:border-[#1D53DA]/40 hover:bg-[#EAF1FF]"
						onclick={() => send(suggestion())}>{suggestion()}</button
					>
				{/each}
			</div>
		{/if}

		{#each messages as msg, i (i)}
			{#if msg.role === 'user'}
				<div class="flex justify-end">
					<p class="max-w-[85%] rounded-xl bg-[#0A1628] px-3 py-2 text-sm text-white">
						{msg.content}
					</p>
				</div>
			{:else}
				{#if msg.steps?.length}
					<ul
						class="space-y-1.5 rounded-xl border border-gray-200 bg-gray-50 px-3 py-2.5 text-sm text-gray-800"
					>
						{#each msg.steps as step}
							<li class="flex items-start gap-2">
								{#if step.state === 'running'}
									<i class="fa-solid fa-spinner fa-spin mt-1 text-xs text-[#4F3BD8]"></i>
								{:else if step.state === 'done'}
									<i class="fa-solid fa-check mt-1 text-xs text-green-600"></i>
								{:else}
									<i class="fa-solid fa-xmark mt-1 text-xs text-red-600"></i>
								{/if}
								<span class={step.state === 'failed' ? 'text-red-700' : ''}>{step.text}</span>
							</li>
						{/each}
					</ul>
				{/if}
				{#if msg.content}
					<div
						class="rounded-xl px-3 py-2 text-sm {msg.error
							? 'border border-red-200 bg-red-50 text-red-800'
							: 'border border-gray-200 bg-gray-50 text-gray-800'}"
					>
						{#if msg.error}
							{msg.content}
						{:else}
							<div class="prose prose-sm max-w-none text-sm">
								<MarkdownRenderer content={msg.content} />
							</div>
							{#if msg.edit}
								<p class="mt-1.5 flex items-center gap-2 text-xs">
									{#if msg.edit.undone}
										<span class="text-gray-500"
											><i class="fa-solid fa-rotate-left me-1"></i>{m.evdEditUndone()}</span
										>
									{:else}
										<span class="text-green-700"
											><i class="fa-solid fa-check me-1"></i>{m.evdDraftUpdated()}</span
										>
										{#if onEditDraft}
											<button
												type="button"
												class="text-[#1D53DA] hover:underline"
												onclick={() => undo(i)}>{m.undo()}</button
											>
										{/if}
									{/if}
								</p>
							{:else if !msg.steps}
								<div class="mt-2.5 flex items-center gap-1.5">
									<!-- Only what a library item backs can go into the document. -->
									{#if onInsert && msg.sources?.length}
										<button
											type="button"
											class="rounded-lg bg-[#4F3BD8] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#4331C4]"
											onclick={() => onInsert(msg.content, msg.sources ?? [])}
											>{m.evdInsert()}</button
										>
									{/if}
									<button
										type="button"
										class="rounded-lg px-3 py-1.5 text-xs font-medium text-gray-800 hover:bg-gray-200/70"
										onclick={() => copy(msg.content, i)}
										>{copied === i ? m.evdCopied() : m.evdCopy()}</button
									>
								</div>
							{/if}
						{/if}
					</div>
				{/if}
			{/if}
		{/each}
		{#if busy}
			<p class="text-xs text-gray-500">
				<i class="fa-solid fa-spinner fa-spin mr-1"></i>{m.evdThinking()}
			</p>
		{/if}
	</div>

	<form
		class="flex items-center gap-2 border-t border-gray-200 px-3 py-3"
		onsubmit={(e) => {
			e.preventDefault();
			send();
		}}
	>
		<input
			bind:this={inputEl}
			class="h-10 min-w-0 flex-1 rounded-lg border border-gray-300 bg-white px-3 text-sm placeholder:text-gray-400 focus:border-[#4F3BD8] focus:ring-0 disabled:bg-gray-50"
			bind:value={input}
			placeholder={m.evdMessageAssistant()}
			disabled={!aiAvailable || busy}
			dir="auto"
			data-testid="assistant-input"
		/>
		<button
			type="submit"
			class="h-10 shrink-0 rounded-lg bg-[#4F3BD8] px-4 text-sm font-semibold text-white hover:bg-[#4331C4] disabled:opacity-50"
			disabled={!aiAvailable || busy || !input.trim()}>{m.send()}</button
		>
	</form>
</div>
