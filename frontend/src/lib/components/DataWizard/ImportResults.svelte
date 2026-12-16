<script lang="ts">
	import { m } from '$paraglide/messages';

	interface Props {
		success: boolean;
		/** Translated headline error, when the upload itself failed. */
		errorLabel?: string;
		message?: string;
		results?: any;
	}

	let { success, errorLabel, message, results }: Props = $props();

	const COUNTER_KEYS = ['successful', 'created', 'updated', 'skipped', 'failed'];
	const ISSUE_PREVIEW = 5;

	type Issue = { row?: number; text: string; record?: string };
	type Section = {
		key: string;
		title: string;
		counts: Record<string, number>;
		errors: Issue[];
		warnings: Issue[];
		details: [string, string][];
		stopped: boolean;
	};

	const isObject = (v: unknown): v is Record<string, any> =>
		!!v && typeof v === 'object' && !Array.isArray(v);
	const hasCounters = (v: unknown) => isObject(v) && COUNTER_KEYS.some((k) => typeof v[k] === 'number');

	function humanize(key: string): string {
		const translated = (m as any)[key];
		if (typeof translated === 'function') {
			try {
				return translated();
			} catch {
				/* message needs parameters */
			}
		}
		const text = key.replace(/[_-]+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').trim();
		return text.charAt(0).toUpperCase() + text.slice(1);
	}

	function translateCode(text: string): string {
		const fn = (m as any)[text];
		return typeof fn === 'function' ? fn() : text;
	}

	/** A short label for the spreadsheet row an issue is about. */
	function recordLabel(record: unknown): string | undefined {
		if (!isObject(record)) return undefined;
		const name = record.name ?? record.title ?? record.email ?? record.requirement;
		const ref = record.ref_id ?? record.urn;
		const parts = [ref, name].filter((p) => p !== undefined && p !== null && String(p).trim());
		return parts.length ? parts.map(String).join(' · ') : undefined;
	}

	function toIssues(list: unknown): Issue[] {
		if (!Array.isArray(list)) return [];
		return list.map((item) => {
			if (typeof item === 'string') return { text: translateCode(item) };
			if (isObject(item)) {
				const raw = item.error ?? item.message ?? item.detail ?? JSON.stringify(item);
				return {
					row: typeof item.row === 'number' ? item.row : undefined,
					text: translateCode(typeof raw === 'string' ? raw : JSON.stringify(raw)),
					record: recordLabel(item.record)
				};
			}
			return { text: String(item) };
		});
	}

	function detailValue(v: unknown): string | undefined {
		if (v === null || v === undefined || v === '') return undefined;
		if (typeof v === 'boolean') return v ? '✓' : '—';
		if (typeof v === 'number' || typeof v === 'string') return String(v);
		if (Array.isArray(v) && v.every((x) => typeof x !== 'object')) return v.join(', ');
		return undefined;
	}

	function toSection(key: string, title: string, src: Record<string, any>): Section {
		const counts: Record<string, number> = {};
		for (const k of COUNTER_KEYS) if (typeof src[k] === 'number') counts[k] = src[k];
		const details: [string, string][] = [];
		const addDetails = (obj: Record<string, any>) => {
			for (const [k, v] of Object.entries(obj)) {
				const value = detailValue(v);
				if (value !== undefined) details.push([humanize(k), value]);
			}
		};
		if (isObject(src.details)) addDetails(src.details);
		for (const [k, v] of Object.entries(src)) {
			if (COUNTER_KEYS.includes(k) || ['errors', 'warnings', 'details', 'stopped'].includes(k))
				continue;
			if (hasCounters(v)) continue; // rendered as its own section
			const value = detailValue(v);
			if (value !== undefined) details.push([humanize(k), value]);
		}
		return {
			key,
			title,
			counts,
			errors: toIssues(src.errors),
			warnings: toIssues(src.warnings),
			details,
			stopped: src.stopped === true
		};
	}

	let sections: Section[] = $derived.by(() => {
		if (!isObject(results)) return [];
		const out: Section[] = [];
		const top = toSection('summary', m.summary(), results);
		const hasTop =
			Object.keys(top.counts).length || top.errors.length || top.warnings.length || top.details.length;
		if (hasTop) out.push(top);
		for (const [k, v] of Object.entries(results)) {
			if (hasCounters(v)) out.push(toSection(k, humanize(k), v));
		}
		return out;
	});

	let totals = $derived.by(() => {
		const sum = (k: string) => sections.reduce((n, s) => n + (s.counts[k] ?? 0), 0);
		const created = sum('created');
		const updated = sum('updated');
		const successful = sum('successful') || created + updated;
		return {
			successful,
			failed: sum('failed') || sections.reduce((n, s) => n + s.errors.length, 0),
			warnings: sections.reduce((n, s) => n + s.warnings.length, 0),
			stopped: sections.some((s) => s.stopped)
		};
	});

	type Tone = 'success' | 'warning' | 'danger';
	let outcome: { tone: Tone; icon: string; title: string } = $derived.by(() => {
		if (!success) return { tone: 'danger', icon: 'fa-circle-xmark', title: errorLabel || m.dwrImportFailed() };
		if (totals.stopped)
			return { tone: 'danger', icon: 'fa-hand', title: m.dwrImportStopped() };
		if (totals.failed > 0 && totals.successful === 0)
			return { tone: 'danger', icon: 'fa-circle-xmark', title: m.dwrNothingImported() };
		if (totals.failed > 0 || totals.warnings > 0)
			return { tone: 'warning', icon: 'fa-triangle-exclamation', title: m.dwrImportWithIssues() };
		return { tone: 'success', icon: 'fa-circle-check', title: m.dwrImportDone() };
	});

	const COUNTER_STYLE: Record<string, { icon: string; tone: string }> = {
		successful: { icon: 'fa-check', tone: 'success' },
		created: { icon: 'fa-plus', tone: 'success' },
		updated: { icon: 'fa-arrows-rotate', tone: 'info' },
		skipped: { icon: 'fa-forward', tone: 'neutral' },
		failed: { icon: 'fa-xmark', tone: 'danger' }
	};
	function counterLabel(k: string): string {
		return (
			{
				successful: m.dwrSuccessful(),
				created: m.created(),
				updated: m.updated(),
				skipped: m.dwrSkipped(),
				failed: m.failed()
			} as Record<string, string>
		)[k];
	}
	/** "successful" is created + updated: shown only when those aren't. */
	function visibleCounters(s: Section): string[] {
		const ks = Object.keys(s.counts);
		const split = ks.includes('created') || ks.includes('updated');
		return COUNTER_KEYS.filter((k) => ks.includes(k) && !(k === 'successful' && split));
	}

	let expanded: Record<string, boolean> = $state({});
	let showRaw = $state(false);
</script>

<div class="space-y-4">
	<!-- Outcome -->
	<div class="dwr-banner dwr-{outcome.tone}">
		<span class="dwr-banner-icon"><i class="fa-solid {outcome.icon}"></i></span>
		<div class="min-w-0">
			<p class="text-sm font-bold">{outcome.title}</p>
			{#if message && !success}
				<p class="mt-0.5 text-xs opacity-90">{message}</p>
			{/if}
			{#if success && sections.length}
				<p class="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs font-medium">
					<span><i class="fa-solid fa-check me-1"></i>{m.dwrRowsImported({ count: totals.successful })}</span>
					{#if totals.failed}<span><i class="fa-solid fa-xmark me-1"></i>{m.dwrRowsFailed({ count: totals.failed })}</span>{/if}
					{#if totals.warnings}<span><i class="fa-solid fa-triangle-exclamation me-1"></i>{m.dwrRowsWarned({ count: totals.warnings })}</span>{/if}
				</p>
			{/if}
		</div>
	</div>

	{#each sections as section (section.key)}
		<section class="space-y-3" class:dwr-subsection={sections.length > 1}>
			{#if sections.length > 1}
				<h3 class="text-sm font-bold text-[var(--text-primary)]">{section.title}</h3>
			{/if}

			{#if visibleCounters(section).length}
				<div class="grid grid-cols-2 gap-2 sm:grid-cols-4">
					{#each visibleCounters(section) as k (k)}
						<div class="dwr-stat">
							<span class="dwr-stat-icon dwr-tone-{COUNTER_STYLE[k].tone}">
								<i class="fa-solid {COUNTER_STYLE[k].icon}"></i>
							</span>
							<div class="min-w-0">
								<p class="dwr-stat-number" class:dwr-zero={!section.counts[k]}>{section.counts[k]}</p>
								<p class="wgrc-help">{counterLabel(k)}</p>
							</div>
						</div>
					{/each}
				</div>
			{/if}

			{#if section.details.length}
				<dl class="dwr-details">
					{#each section.details as [label, value], i (i)}
						<div>
							<dt>{label}</dt>
							<dd>{value}</dd>
						</div>
					{/each}
				</dl>
			{/if}

			{#each [{ kind: 'errors', items: section.errors, tone: 'danger', icon: 'fa-circle-xmark', label: m.errors() }, { kind: 'warnings', items: section.warnings, tone: 'warning', icon: 'fa-triangle-exclamation', label: m.warnings() }] as group (group.kind)}
				{#if group.items.length}
					{@const id = `${section.key}:${group.kind}`}
					{@const list = expanded[id] ? group.items : group.items.slice(0, ISSUE_PREVIEW)}
					<div class="dwr-issues">
						<div class="dwr-issues-head dwr-tone-{group.tone}">
							<i class="fa-solid {group.icon}"></i>
							<span>{group.label}</span>
							<span class="dwr-count">{group.items.length}</span>
						</div>
						<ul>
							{#each list as issue, i (i)}
								<li>
									{#if issue.row}
										<span class="dwr-row">{m.dwrRow({ row: issue.row })}</span>
									{/if}
									<div class="min-w-0 flex-1">
										{#if issue.record}
											<p class="truncate text-xs font-semibold text-[var(--text-primary)]">{issue.record}</p>
										{/if}
										<p class="text-sm text-[var(--text-secondary)] break-words">{issue.text}</p>
									</div>
								</li>
							{/each}
						</ul>
						{#if group.items.length > ISSUE_PREVIEW}
							<button
								type="button"
								class="dwr-more"
								onclick={() => (expanded[id] = !expanded[id])}
							>
								{expanded[id]
									? m.dwrShowFewer()
									: m.dwrShowAll({ count: group.items.length })}
								<i class="fa-solid fa-chevron-down text-[10px] transition-transform" class:rotate-180={expanded[id]}></i>
							</button>
						{/if}
					</div>
				{/if}
			{/each}
		</section>
	{/each}

	{#if results !== undefined && results !== null}
		<div class="border-t border-[var(--border-subtle)] pt-3">
			<button type="button" class="dwr-more !px-0" onclick={() => (showRaw = !showRaw)}>
				<i class="fa-solid fa-code text-[10px]"></i>{m.dwrRawResponse()}
				<i class="fa-solid fa-chevron-down text-[10px] transition-transform" class:rotate-180={showRaw}></i>
			</button>
			{#if showRaw}
				<pre class="dwr-raw">{JSON.stringify(results, null, 2)}</pre>
			{/if}
		</div>
	{/if}
</div>

<style>
	.dwr-banner {
		display: flex;
		gap: var(--space-3);
		border-radius: var(--radius-card);
		padding: var(--space-4);
	}
	.dwr-banner-icon {
		display: inline-flex;
		height: 2.25rem;
		width: 2.25rem;
		flex-shrink: 0;
		align-items: center;
		justify-content: center;
		border-radius: var(--radius-pill);
		background: var(--surface-card);
		font-size: 1rem;
	}
	.dwr-success {
		background: var(--status-success-bg);
		color: var(--status-success-text);
	}
	.dwr-warning {
		background: var(--status-warning-bg);
		color: var(--status-warning-text);
	}
	.dwr-danger {
		background: var(--status-danger-bg);
		color: var(--status-danger-text);
	}

	.dwr-subsection {
		border-top: 1px solid var(--border-subtle);
		padding-top: var(--space-4);
	}

	.dwr-stat {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-3);
		border: 1px solid var(--border-default);
		border-radius: var(--radius-card);
		background: var(--surface-card);
		padding: var(--space-3);
	}
	.dwr-stat-icon {
		display: inline-flex;
		height: 2rem;
		width: 2rem;
		flex-shrink: 0;
		align-items: center;
		justify-content: center;
		border-radius: var(--radius-control);
		font-size: 0.8rem;
	}
	.dwr-stat-number {
		font-size: 22px;
		line-height: 28px;
		font-weight: 700;
		color: var(--brand-navy-900);
		font-variant-numeric: tabular-nums;
	}
	.dwr-zero {
		color: var(--text-disabled);
	}
	.dwr-tone-success {
		background: var(--status-success-bg);
		color: var(--status-success-text);
	}
	.dwr-tone-info {
		background: var(--status-info-bg);
		color: var(--status-info-text);
	}
	.dwr-tone-neutral {
		background: var(--status-neutral-bg);
		color: var(--status-neutral-text);
	}
	.dwr-tone-danger {
		background: var(--status-danger-bg);
		color: var(--status-danger-text);
	}
	.dwr-tone-warning {
		background: var(--status-warning-bg);
		color: var(--status-warning-text);
	}

	.dwr-details {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(10rem, 1fr));
		gap: var(--space-2);
	}
	.dwr-details > div {
		border-radius: var(--radius-control);
		background: var(--surface-sunken);
		padding: var(--space-2) var(--space-3);
	}
	.dwr-details dt {
		font-size: 12px;
		line-height: 16px;
		color: var(--text-muted);
	}
	.dwr-details dd {
		font-size: 14px;
		line-height: 20px;
		font-weight: 600;
		color: var(--text-primary);
		overflow-wrap: anywhere;
	}

	.dwr-issues {
		overflow: hidden;
		border: 1px solid var(--border-default);
		border-radius: var(--radius-card);
	}
	.dwr-issues-head {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-2) var(--space-3);
		font-size: 13px;
		font-weight: 700;
	}
	.dwr-count {
		margin-inline-start: auto;
		border-radius: var(--radius-pill);
		background: var(--surface-card);
		padding: 0 var(--space-2);
		font-size: 12px;
		line-height: 18px;
	}
	.dwr-issues ul {
		max-height: 22rem;
		overflow-y: auto;
	}
	.dwr-issues li {
		display: flex;
		align-items: flex-start;
		gap: var(--space-3);
		border-top: 1px solid var(--border-subtle);
		padding: var(--space-2) var(--space-3);
	}
	.dwr-row {
		flex-shrink: 0;
		margin-top: 1px;
		border-radius: var(--radius-chip);
		background: var(--surface-sunken);
		padding: 1px 6px;
		font-size: 11px;
		font-weight: 600;
		color: var(--text-secondary);
		font-variant-numeric: tabular-nums;
		box-shadow: inset 0 0 0 1px var(--border-default);
	}
	.dwr-more {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: var(--space-2) var(--space-3);
		font-size: 12px;
		font-weight: 600;
		color: var(--text-link);
	}
	.dwr-more:hover {
		color: var(--text-link-hover);
	}
	.dwr-raw {
		margin-top: var(--space-2);
		max-height: 24rem;
		overflow: auto;
		border: 1px solid var(--border-default);
		border-radius: var(--radius-control);
		background: var(--surface-sunken);
		padding: var(--space-3);
		font-size: 12px;
		line-height: 18px;
		color: var(--text-secondary);
		white-space: pre-wrap;
		word-break: break-word;
		direction: ltr;
		text-align: left;
	}
</style>
