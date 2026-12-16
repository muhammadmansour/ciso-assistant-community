<script lang="ts">
	import Anchor from '$lib/components/Anchor/Anchor.svelte';
	import { m } from '$paraglide/messages';
	import { Popover } from '@skeletonlabs/skeleton-svelte';
	import type { PageData } from './$types';
	import type { DashboardRiskScenario, RecapDashboard } from './+page.server';

	interface Props { data: PageData; }
	let { data: pageData }: Props = $props();

	// The server streams the dashboard data; until it arrives the page shows a
	// skeleton with the same layout. `data` keeps its name so the template and
	// helpers below read exactly as before.
	let data = $state<RecapDashboard | null>(null);
	$effect(() => {
		const pending = pageData.dashboard;
		let current = true;
		data = null;
		Promise.resolve(pending).then((d) => {
			if (current) data = d;
		});
		return () => {
			current = false;
		};
	});

	// ─── Legislative Updates helpers ─────────────────────────────────────────
	function impactBadgeClass(level: string): string {
		switch (level) {
			case 'high':   return 'bg-rose-50 text-rose-700';
			case 'medium': return 'bg-amber-50 text-amber-700';
			case 'low':    return 'bg-emerald-50 text-emerald-700';
			default:       return 'bg-slate-100 text-slate-600';
		}
	}
	function impactDotClass(level: string): string {
		switch (level) {
			case 'high':   return 'bg-rose-500';
			case 'medium': return 'bg-amber-500';
			case 'low':    return 'bg-emerald-500';
			default:       return 'bg-gray-400';
		}
	}
	function statusBadgeClass(status: string): string {
		switch (status) {
			case 'new':            return 'bg-blue-50 text-blue-700';
			case 'under_analysis': return 'bg-amber-50 text-amber-700';
			case 'pending_review': return 'bg-orange-50 text-orange-700';
			case 'completed':      return 'bg-emerald-50 text-emerald-700';
			default:               return 'bg-slate-100 text-slate-600';
		}
	}
	function formatDate(dateStr: string | null | undefined): string {
		if (!dateStr) return '';
		try {
			return new Date(dateStr).toLocaleDateString('ar-SA', {
				year: 'numeric', month: 'short', day: 'numeric'
			});
		} catch { return dateStr; }
	}

	// ─── Risk heatmap ─────────────────────────────────────────────────────────
	type RiskScope = 'internal' | 'external';
	let riskScope = $state<RiskScope>('internal');
	const MATRIX = 5;

	function isExternalScenario(s: DashboardRiskScenario): boolean {
		for (const q of s.qualifications ?? []) {
			const name = typeof q === 'string' ? q : ((q as { str?: string })?.str ?? '');
			if (/third.?party|external|vendor|supplier|outsourc|خارج|طرف\s*ثالث|مورد/i.test(name)) {
				return true;
			}
		}
		return !!(s.name && /third.?party|external|vendor|supplier|outsourc|خارج|طرف\s*ثالث|مورد/i.test(s.name));
	}

	const scopedScenarios = $derived.by(() => {
		const all = (data?.scenarios ?? []) as DashboardRiskScenario[];
		return riskScope === 'external'
			? all.filter(isExternalScenario)
			: all.filter((s) => !isExternalScenario(s));
	});

	function getProbaImpact(s: DashboardRiskScenario): { p: number; imp: number } {
		const p = (s.residual_proba as { value?: number })?.value ?? -1;
		const imp = (s.residual_impact as { value?: number })?.value ?? -1;
		return { p, imp };
	}

	function scoreBucket(p: number, imp: number): 'low' | 'medium' | 'high' | null {
		if (p < 0 || imp < 0) return null;
		const score = (p + 1) * (imp + 1);
		if (score >= 12) return 'high';
		if (score >= 6) return 'medium';
		return 'low';
	}

	function cellBg(count: number, score: number): string {
		if (count === 0) return '#f3f5f8';
		if (score >= 20) return '#e5484d';
		if (score >= 12) return '#f08c4a';
		if (score >= 6)  return '#f5c451';
		if (score >= 2)  return '#4cb782';
		return '#a8e0c2';
	}
	function cellFg(count: number, score: number): string {
		if (count === 0) return '#94a3b8';
		return score >= 12 || (score >= 2 && score < 6) ? '#fff' : '#0a1628';
	}
	function cellStyle(count: number, score: number): string {
		return `background-color: ${cellBg(count, score)}; color: ${cellFg(count, score)};`;
	}

	const heatmapCellScenarios = $derived.by(() => {
		const grid: DashboardRiskScenario[][] = Array.from({ length: MATRIX }, () =>
			Array.from({ length: MATRIX }, () => [])
		);
		for (const s of scopedScenarios) {
			const { p, imp } = getProbaImpact(s);
			if (p >= 0 && imp >= 0 && p < MATRIX && imp < MATRIX) grid[p][imp].push(s);
		}
		return grid;
	});

	const heatmapGrid = $derived.by(() =>
		heatmapCellScenarios.map((row) => row.map((cell) => cell.length))
	);

	const totalRisks = $derived(scopedScenarios.length);

	const riskLevelCounts = $derived.by(() => {
		const counts = { low: 0, medium: 0, high: 0 };
		for (const s of scopedScenarios) {
			const { p, imp } = getProbaImpact(s);
			const bucket = scoreBucket(p, imp);
			if (bucket) counts[bucket]++;
		}
		return counts;
	});

	// ─── Max residual by category ─────────────────────────────────────────────
	type CategoryMax = { category: string; maxResidual: number; maxInherent: number };

	const categoryRiskMax = $derived.by((): CategoryMax[] => {
		const map = new Map<string, { maxResidual: number; maxInherent: number }>();
		for (const s of (data?.scenarios ?? []) as DashboardRiskScenario[]) {
			const rv  = (s.residual_level as any)?.value ?? -1;
			const iv  = (s.inherent_level as any)?.value ?? -1;
			const rScore = rv >= 0 ? (rv + 1) * 5 : 0;
			const iScore = iv >= 0 ? (iv + 1) * 5 : 0;
			for (const q of (s.qualifications ?? [])) {
				const name = typeof q === 'string' ? q : ((q as any)?.str ?? '');
				if (!name) continue;
				const cur = map.get(name) ?? { maxResidual: 0, maxInherent: 0 };
				cur.maxResidual = Math.max(cur.maxResidual, rScore);
				cur.maxInherent = Math.max(cur.maxInherent, iScore);
				map.set(name, cur);
			}
		}
		return Array.from(map.entries())
			.map(([category, v]) => ({ category, ...v }))
			.sort((a, b) => b.maxResidual - a.maxResidual);
	});

	function severityStyle(score: number): string {
		if (score >= 15) return 'bg-rose-50 text-rose-700';
		if (score >= 7)  return 'bg-amber-50 text-amber-700';
		return 'bg-emerald-50 text-emerald-700';
	}

	// ─── TPRM ─────────────────────────────────────────────────────────────────
	const tprmRows = $derived(
		(data?.tprmMetrics ?? [])
			.map((r) => ({
				...r,
				score: typeof r.review_progress === 'number' ? r.review_progress
				     : typeof r.completion       === 'number' ? r.completion : 0
			}))
			.sort((a, b) => b.score - a.score)
			.slice(0, 8)
	);

	function tprmBarColor(score: number): string {
		if (score >= 80) return 'bg-emerald-500';
		if (score >= 60) return 'bg-amber-400';
		return 'bg-rose-500';
	}

	// ─── Policy governance posture (5-row panel) ──────────────────────────────
	// Each row is computed server-side from native AppliedControl fields
	// (see PolicyViewSet.posture in backend/core/views.py) and click-throughs
	// to /policies with a matching filter so the user lands on the exact
	// subset.
	const postureRows = $derived.by(() => {
		if (!data) return [];
		const p = data.policyPosture;
		const todayISO = new Date().toISOString().split('T')[0];
		const in90 = new Date();
		in90.setDate(in90.getDate() + 90);
		const in90ISO = in90.toISOString().split('T')[0];
		return [
			{
				key: 'published_active',
				label: m.policyRowPublishedActive(),
				count: p.published_active,
				href: '/policies?is_published=true&status=active',
				accent: 'border-l-emerald-400',
				dot:    'bg-emerald-500'
			},
			{
				key: 'review_due_90d',
				label: m.policyRowReviewDue90d(),
				count: p.review_due_90d,
				href: `/policies?expiry_date__gte=${todayISO}&expiry_date__lte=${in90ISO}`,
				accent: 'border-l-amber-400',
				dot:    'bg-amber-500'
			},
			{
				key: 'expired',
				label: m.policyRowExpired(),
				count: p.expired,
				href: `/policies?expiry_date__lt=${todayISO}`,
				accent: 'border-l-rose-400',
				dot:    'bg-red-500'
			},
			{
				key: 'with_open_findings',
				label: m.policyRowOpenFindings(),
				count: p.with_open_findings,
				href: '/policies?has_open_findings=true',
				accent: 'border-l-rose-300',
				dot:    'bg-rose-500'
			},
			{
				key: 'unassigned',
				label: m.policyRowUnassigned(),
				count: p.unassigned,
				href: '/policies?is_assigned=false',
				accent: 'border-l-slate-300',
				dot:    'bg-slate-400'
			}
		];
	});

	// ─── Policies by open findings (horizontal bars) ──────────────────────────
	const policyFindingsRows = $derived(
		(data?.policyFindings ?? [])
			.filter((r) => r.count > 0)
			.sort((a, b) => b.count - a.count)
			.slice(0, 8)
	);

	const maxPolicyFindingsCount = $derived(
		policyFindingsRows.reduce((max, r) => Math.max(max, r.count), 0) || 1
	);

	function policyFindingsBarColor(count: number): string {
		if (count >= 5) return 'bg-rose-500';
		if (count >= 2) return 'bg-orange-400';
		return 'bg-amber-300';
	}

	// ─── Compliance donut ─────────────────────────────────────────────────────
	function donutParams(score: number, size = 72, sw = 7) {
		const r    = (size - sw) / 2;
		const circ = 2 * Math.PI * r;
		const fill = (score / 100) * circ;
		const cx   = size / 2;
		const cy   = size / 2;
		const color = score >= 75 ? '#10a36b' : score >= 50 ? '#e09b1a' : '#e5484d';
		const colorEnd = color;
		return { r, circ, fill, cx, cy, color, colorEnd, size, sw };
	}

	function frameworkAccentClass(score: number): string {
		if (score >= 75) return 'bg-emerald-500';
		if (score >= 50) return 'bg-amber-400';
		return 'bg-rose-500';
	}

	function categoryRowAccent(score: number): string {
		if (score >= 15) return 'bg-rose-500';
		if (score >= 7) return 'bg-amber-400';
		return 'bg-emerald-500';
	}

	// Cards fade and rise into view as the page scrolls. Cards that share a
	// row (e.g. the framework cards) come in one after another.
	function revealCards(node: HTMLElement) {
		const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		const cards = Array.from(node.querySelectorAll<HTMLElement>('.dashboard-card'));
		if (reduce || !('IntersectionObserver' in window)) return;
		for (const card of cards) card.classList.add('reveal');
		// Paint the hidden state before anything is revealed; otherwise cards
		// already on screen skip straight to the end and nothing animates.
		void node.offsetHeight;

		const STEP = 160; // ms between cards that come into view together
		const observer = new IntersectionObserver(
			(entries) => {
				const visible = entries
					.filter((e) => e.isIntersecting)
					.map((e) => e.target as HTMLElement)
					.sort((a, b) => cards.indexOf(a) - cards.indexOf(b));
				visible.forEach((card, i) => {
					card.style.setProperty('--reveal-delay', `${i * STEP}ms`);
					card.classList.add('revealed');
					observer.unobserve(card);
				});
			},
			{ rootMargin: '0px 0px -10% 0px', threshold: 0.12 }
		);
		cards.forEach((card) => observer.observe(card));
		return { destroy: () => observer.disconnect() };
	}

	function daysUntil(date: string | null | undefined): number | null {
		if (!date) return null;
		const d = new Date(date).getTime();
		if (Number.isNaN(d)) return null;
		return Math.ceil((d - Date.now()) / (1000 * 60 * 60 * 24));
	}
</script>

<div class="brand-dashboard font-cairo space-y-6 p-5 md:p-6" aria-busy={!data}>
{#if !data}
	<!-- Skeleton: same cards, grids and sizes as the loaded dashboard -->
	<div class="recap-skeleton space-y-6" data-testid="recap-skeleton" role="status" aria-label={m.loading()}>
		<!-- Latest updates -->
		<div class="dashboard-card">
			<div class="dashboard-card-header flex items-center justify-between px-5 py-4">
				<div class="flex items-center gap-2.5"><span class="sk h-4 w-4 rounded"></span><span class="sk h-5 w-40"></span></div>
				<span class="sk h-4 w-24"></span>
			</div>
			<div class="divide-y divide-slate-100">
				{#each Array(5) as _}
					<div class="flex items-center gap-4 px-5 py-5">
						<div class="flex-1 min-w-0 space-y-2">
							<span class="sk block h-3 w-32"></span>
							<span class="sk block h-4 w-3/4"></span>
							<span class="sk block h-3 w-1/2"></span>
						</div>
						<div class="flex items-center gap-2.5 shrink-0">
							<span class="sk h-8 w-20 rounded-lg"></span>
							<span class="sk h-8 w-20 rounded-lg"></span>
						</div>
					</div>
				{/each}
			</div>
		</div>

		<!-- Framework score cards -->
		<div class="grid grid-cols-2 lg:grid-cols-4 gap-5">
			{#each Array(4) as _}
				<div class="dashboard-card p-5 min-h-[148px]">
					<div class="flex items-start justify-between gap-3">
						<div class="flex-1 min-w-0 space-y-2.5">
							<span class="sk block h-4 w-3/4"></span>
							<span class="sk block h-3 w-1/2"></span>
							<span class="sk block h-3 w-2/3"></span>
							<span class="sk block h-6 w-24 rounded-full"></span>
						</div>
						<span class="sk h-24 w-24 shrink-0 rounded-full"></span>
					</div>
				</div>
			{/each}
		</div>

		<!-- Risk heatmap -->
		<div class="dashboard-card">
			<div class="dashboard-card-header flex items-center justify-between px-5 py-4 gap-3 flex-wrap">
				<div class="flex items-center gap-2.5"><span class="sk h-4 w-4 rounded"></span><span class="sk h-4 w-32"></span></div>
				<div class="flex items-center gap-3"><span class="sk h-8 w-32 rounded-lg"></span><span class="sk h-8 w-48 rounded-lg"></span></div>
			</div>
			<div class="p-4">
				<div class="grid grid-cols-5 gap-1.5 ms-4">
					{#each Array(25) as _}
						<span class="sk h-12 rounded-lg"></span>
					{/each}
				</div>
			</div>
		</div>

		<!-- Highest residual risk by category -->
		<div class="dashboard-card">
			<div class="dashboard-card-header px-5 py-4">
				<div class="flex items-center gap-2.5"><span class="sk h-4 w-4 rounded"></span><span class="sk h-4 w-56"></span></div>
			</div>
			<div class="divide-y divide-slate-100">
				{#each Array(4) as _}
					<div class="flex items-center justify-between px-5 py-4">
						<span class="sk h-4 w-1/3"></span>
						<span class="sk h-9 w-10 rounded-lg"></span>
					</div>
				{/each}
			</div>
		</div>

		<!-- Policy posture + third-party results -->
		<div class="grid grid-cols-1 sm:grid-cols-2 gap-5">
			<div class="dashboard-card">
				<div class="dashboard-card-header px-5 py-4">
					<div class="flex items-center gap-2.5"><span class="sk h-4 w-4 rounded"></span><span class="sk h-4 w-44"></span></div>
				</div>
				<div class="divide-y divide-slate-100">
					{#each Array(5) as _}
						<div class="flex items-center justify-between px-5 py-3.5">
							<span class="sk h-4 w-1/2"></span>
							<span class="sk h-4 w-8"></span>
						</div>
					{/each}
				</div>
			</div>
			<div class="dashboard-card">
				<div class="dashboard-card-header px-5 py-4">
					<div class="flex items-center gap-2.5"><span class="sk h-4 w-4 rounded"></span><span class="sk h-4 w-44"></span></div>
				</div>
				<div class="px-5 py-5 space-y-5">
					{#each Array(4) as _}
						<div class="space-y-2.5">
							<div class="flex items-center justify-between"><span class="sk h-4 w-1/3"></span><span class="sk h-4 w-10"></span></div>
							<span class="sk block h-2 w-full rounded-full"></span>
						</div>
					{/each}
				</div>
			</div>
		</div>

		<!-- Policies by open findings -->
		<div class="dashboard-card">
			<div class="dashboard-card-header px-5 py-4">
				<div class="flex items-center gap-2.5"><span class="sk h-4 w-4 rounded"></span><span class="sk h-4 w-48"></span></div>
			</div>
			<div class="px-5 py-5 space-y-5">
				{#each Array(3) as _}
					<div class="space-y-2.5">
						<div class="flex items-center justify-between"><span class="sk h-4 w-1/3"></span><span class="sk h-4 w-6"></span></div>
						<span class="sk block h-2 w-full rounded-full"></span>
					</div>
				{/each}
			</div>
		</div>
	</div>
{:else}
<div class="space-y-6" use:revealCards>

	<!-- ══════════════════ Legislative Updates — unified list ══════════════════ -->
	<div class="dashboard-card">
		<div class="dashboard-card-header flex items-center justify-between px-5 py-4">
			<h2 class="dashboard-title-lg flex items-center gap-2.5">
				<i class="dashboard-title-icon fa-solid fa-scale-balanced"></i>
				{m.latestUpdates()}
			</h2>
			<a href="/legislative-updates"
				class="dashboard-link text-sm font-semibold flex items-center gap-1.5">
				{m.viewAllUpdates()}
				<i class="fa-solid fa-chevron-right rtl:rotate-180 text-xs"></i>
			</a>
		</div>

		{#if data.legislative.items.length === 0}
			<div class="flex flex-col items-center justify-center py-12 text-slate-400">
				<i class="fa-solid fa-inbox text-xl text-slate-300 mb-2.5"></i>
				<p class="text-sm font-medium">لا توجد مستجدات</p>
			</div>
		{:else}
			<div class="divide-y divide-slate-100">
				{#each data.legislative.items.slice(0, 5) as item (item.id)}
					<a href="/legislative-updates/{item.id}"
						class="dashboard-list-row flex items-center gap-4 px-5 py-5 group">
						<!-- Content: source · date · title · description -->
						<div class="flex-1 min-w-0">
							<div class="flex items-center gap-2 mb-1.5">
								{#if item.source}
									<span class="text-sm text-slate-500 font-normal">({item.source})</span>
								{/if}
								{#if item.published_at}
									<span class="text-sm text-slate-500 font-normal">{formatDate(item.published_at)}</span>
								{/if}
							</div>
							<p class="text-base font-semibold text-[#0a1628] leading-snug line-clamp-1 group-hover:text-[#0064B0] transition-colors tracking-tight">
								{item.title}
							</p>
							{#if item.description}
								<p class="text-sm text-slate-500 mt-1.5 line-clamp-1 leading-relaxed">{item.description}</p>
							{/if}
						</div>
						<!-- Badges: status · impact · link -->
						<div class="flex items-center gap-2.5 shrink-0">
							{#if item.status}
								<span class="dashboard-badge text-xs px-2.5 py-1 rounded-full font-medium {statusBadgeClass(item.status)}">
									{item.status_label || item.status}
								</span>
							{/if}
							{#if item.impact_level}
								<span class="dashboard-badge text-xs px-2.5 py-1 rounded-full font-medium flex items-center gap-1.5 {impactBadgeClass(item.impact_level)}">
									<span class="w-1.5 h-1.5 rounded-full {impactDotClass(item.impact_level)}"></span>
									{item.impact_label || item.impact_level}
								</span>
							{/if}
							<i class="fa-solid fa-arrow-up-right-from-square text-xs text-slate-300 group-hover:text-[#0077CC] transition-colors ms-1"></i>
						</div>
					</a>
				{/each}
			</div>
		{/if}
	</div>

	<!-- ══════════════════ Framework Score Cards (4 donuts) ════════════════════ -->
	{#if data.frameworks.length > 0}
		<div class="grid grid-cols-2 lg:grid-cols-4 gap-5">
			{#each data.frameworks.slice(0, 4) as fwk, i}
				{@const dp   = donutParams(fwk.progress, 88, 6)}
				{@const days = daysUntil(fwk.due_date)}
				{@const href = fwk.assessmentId
					? `/compliance-assessments/${fwk.assessmentId}`
					: '/compliance-assessments'}
				<a href={href}
					class="dashboard-card dashboard-card-hover p-5 min-h-[148px] text-start block">
					<div class="flex items-start justify-between gap-3">
						<div class="flex-1 min-w-0">
							<h4 class="flex items-center gap-2 text-[15px] font-semibold text-[#0a1628] tracking-tight">
								<span class="h-1.5 w-1.5 shrink-0 rounded-full {frameworkAccentClass(fwk.progress)}"></span>
								<span class="truncate">{fwk.name}</span>
							</h4>
							<p class="text-sm text-slate-500 mt-1 font-medium tabular-nums">
								{fwk.assessmentsCount}
								{fwk.assessmentsCount === 1 ? m.assessmentSingular() : m.assessmentPlural()}
							</p>
							<div class="flex items-center gap-1.5 mt-2">
								<i class="fa-solid fa-arrow-trend-up text-[10px] text-slate-400"></i>
								<span class="text-xs text-slate-500">+0% مقارنة بالشهر الماضي</span>
							</div>
							{#if days !== null && days >= 0}
								<div class="mt-2.5">
									<span class="inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full
										{days <= 14 ? 'bg-amber-50 text-amber-700' : 'bg-slate-100 text-slate-600'}">
										<i class="fa-regular fa-calendar text-[10px]"></i>
										{m.auditInDays({ count: days })}
									</span>
								</div>
							{/if}
						</div>
						<svg width={dp.size} height={dp.size} viewBox="0 0 {dp.size} {dp.size}" class="shrink-0">
							<defs>
								<linearGradient id="donutGrad-{i}" x1="0%" y1="0%" x2="100%" y2="100%">
									<stop offset="0%" stop-color={dp.color} />
									<stop offset="100%" stop-color={dp.colorEnd} />
								</linearGradient>
							</defs>
							<circle cx={dp.cx} cy={dp.cy} r={dp.r} fill="none" stroke="#f1f4f8" stroke-width={dp.sw} />
							<circle cx={dp.cx} cy={dp.cy} r={dp.r} fill="none" stroke="url(#donutGrad-{i})"
								stroke-width={dp.sw} stroke-dasharray="{dp.fill} {dp.circ}"
								stroke-linecap="round" transform="rotate(-90 {dp.cx} {dp.cy})" />
							<text x={dp.cx} y={dp.cy + 1} text-anchor="middle" dominant-baseline="central"
								font-size="18" font-weight="700" fill="#0a1628" font-family="Cairo, sans-serif">{fwk.progress}<tspan font-size="11" font-weight="600" fill="#94a3b8">%</tspan></text>
						</svg>
					</div>
				</a>
			{/each}
		</div>
	{/if}

	<!-- ══════════════════ Heatmap — full width ════════════════════════════════ -->
	<div class="dashboard-card">
		<div class="dashboard-card-header flex items-center justify-between px-5 py-4 gap-3 flex-wrap">
			<h3 class="dashboard-title flex items-center gap-2.5">
				<i class="dashboard-title-icon fa-solid fa-table-cells"></i>
				{m.riskMap()}
			</h3>
			<div class="flex items-center gap-3 flex-wrap">
				<div class="dashboard-toggle-group flex rounded-full bg-slate-100 p-1">
					<button type="button" onclick={() => (riskScope = 'internal')}
						class="rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all
							{riskScope === 'internal' ? 'bg-white text-[#0a1628] shadow-sm' : 'bg-transparent text-slate-500 hover:text-[#0a1628]'}">
						{m.internal()}
					</button>
					<button type="button" onclick={() => (riskScope = 'external')}
						class="rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all
							{riskScope === 'external' ? 'bg-white text-[#0a1628] shadow-sm' : 'bg-transparent text-slate-500 hover:text-[#0a1628]'}">
						{m.external()}
					</button>
				</div>
				<div class="flex items-center gap-4 px-1">
					<span class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500">
						<span class="w-2 h-2 rounded-full bg-emerald-500"></span>
						{m.low()}
						<span class="font-semibold text-[#0a1628] tabular-nums">{riskLevelCounts.low}</span>
					</span>
					<span class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500">
						<span class="w-2 h-2 rounded-full bg-amber-400"></span>
						{m.medium()}
						<span class="font-semibold text-[#0a1628] tabular-nums">{riskLevelCounts.medium}</span>
					</span>
					<span class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500">
						<span class="w-2 h-2 rounded-full bg-rose-500"></span>
						{m.high()}
						<span class="font-semibold text-[#0a1628] tabular-nums">{riskLevelCounts.high}</span>
					</span>
				</div>
			</div>
		</div>

		{#if totalRisks === 0}
			<div class="flex flex-col items-center justify-center py-12 text-slate-400">
				<i class="fa-solid fa-inbox text-xl text-slate-300 mb-2.5"></i>
				<p class="text-sm font-medium">{m.noRiskScenarios()}</p>
			</div>
		{:else}
			<div class="p-4" dir="ltr">
				<div class="flex">
					<div class="flex flex-col gap-0.5 mr-1.5">
						{#each [5, 4, 3, 2, 1] as l}
							<div class="h-10 flex items-center justify-center">
								<span class="text-[10px] font-medium text-slate-400 w-3 text-center tabular-nums">{l}</span>
							</div>
						{/each}
					</div>
					<div class="flex-1">
						<div class="grid grid-cols-5 gap-1.5">
							{#each [5, 4, 3, 2, 1] as l}
								{#each [1, 2, 3, 4, 5] as imp}
									{@const count = heatmapGrid[l - 1][imp - 1]}
									{@const scenarios = heatmapCellScenarios[l - 1][imp - 1]}
									{@const score = l * imp}
									{@const cellClass =
										'heat-cell h-12 rounded-lg flex items-center justify-center text-sm font-semibold tabular-nums'}
									{#if count === 1}
										<Anchor
											href="/risk-scenarios/{scenarios[0].id}"
											class="{cellClass} cursor-pointer hover:ring-2 hover:ring-[#0077CC]/30"
											style={cellStyle(count, score)}
										>
											{count}
										</Anchor>
									{:else if count > 1}
										<Popover triggerBase="w-full" positioning={{ placement: 'top' }}>
											{#snippet trigger()}
												<div
													class="{cellClass} w-full cursor-pointer hover:ring-2 hover:ring-[#0077CC]/30"
													style={cellStyle(count, score)}
												>
													{count}
												</div>
											{/snippet}
											{#snippet content()}
												<div class="card bg-white border border-slate-200/80 shadow-lg rounded-xl p-1.5 min-w-[10rem]">
													{#each scenarios as scenario (scenario.id)}
														<Anchor
															href="/risk-scenarios/{scenario.id}"
															class="block px-2.5 py-1.5 text-sm text-slate-700 hover:bg-slate-50 hover:text-[#0064b0] rounded-lg"
														>
															{scenario.ref_id ?? scenario.name ?? scenario.id}
														</Anchor>
													{/each}
												</div>
											{/snippet}
										</Popover>
									{:else}
										<div class={cellClass} style={cellStyle(count, score)}></div>
									{/if}
								{/each}
							{/each}
						</div>
						<div class="flex justify-between mt-2 px-1">
							{#each [1, 2, 3, 4, 5] as i}
								<span class="text-[10px] font-medium text-slate-400 tabular-nums">{i}</span>
							{/each}
						</div>
						<div class="text-center mt-1">
							<span class="text-[10px] font-medium text-slate-500 uppercase tracking-wider">{m.impactISO()}</span>
						</div>
					</div>
				</div>
				<p class="text-[10px] font-semibold text-slate-400 mt-2 uppercase tracking-wider">{m.likelihood()}</p>
			</div>
		{/if}
	</div>

	<!-- ══════════════════ Highest residual risk by category — full width ═══════ -->
	<div class="dashboard-card">
		<div class="dashboard-card-header px-5 py-4">
			<h3 class="dashboard-title flex items-center gap-2.5">
				<i class="dashboard-title-icon fa-solid fa-layer-group"></i>
				{m.highestResidualRiskByCategory()}
			</h3>
		</div>
		{#if categoryRiskMax.length === 0}
			<div class="flex flex-col items-center justify-center py-12 text-slate-400">
				<i class="fa-solid fa-inbox text-xl text-slate-300 mb-2.5"></i>
				<p class="text-sm font-medium">{m.noQualificationsYet()}</p>
			</div>
		{:else}
			<div class="divide-y divide-slate-100">
				{#each categoryRiskMax as cat}
					<div class="dashboard-list-row flex items-center justify-between px-5 py-3.5">
						<span class="flex items-center gap-2.5 text-sm font-medium text-slate-700 flex-1 min-w-0 tracking-tight">
							<span class="h-1.5 w-1.5 shrink-0 rounded-full {categoryRowAccent(cat.maxResidual)}"></span>
							<span class="truncate">{cat.category}</span>
						</span>
						<div class="flex items-center gap-3 shrink-0">
							<span class="text-xs font-medium text-slate-400 tabular-nums">مقابل {cat.maxInherent}</span>
							<span class="inline-flex items-center justify-center min-w-[36px] h-7 rounded-full text-xs font-semibold px-2.5 tabular-nums {severityStyle(cat.maxResidual)}">
								{cat.maxResidual}
							</span>
						</div>
					</div>
				{/each}
			</div>
		{/if}
	</div>

	<!-- ══════════════════ Policy governance posture (left) + TPRM (right) ═══════ -->
	<div class="grid grid-cols-1 sm:grid-cols-2 gap-5">

		<!-- Policy governance posture (replaces the old "Policy violations by policy" card) -->
		<div class="dashboard-card">
			<div class="dashboard-card-header px-5 py-4">
				<h3 class="dashboard-title flex items-center gap-2.5">
					<i class="dashboard-title-icon fa-solid fa-shield-check"></i>
					{m.policyGovernancePosture()}
					<span class="ms-auto text-xs font-medium text-slate-400 tabular-nums">
						{data.policyPosture.total}
					</span>
				</h3>
			</div>
			{#if data.policyPosture.total === 0}
				<div class="flex flex-col items-center justify-center py-12 text-slate-400">
					<i class="fa-solid fa-inbox text-xl text-slate-300 mb-2.5"></i>
					<p class="text-sm font-medium">{m.policyPostureNoPolicies()}</p>
				</div>
			{:else}
				<div class="divide-y divide-slate-100">
					{#each postureRows as row (row.key)}
						<a href={row.href}
							class="dashboard-list-row flex items-center justify-between px-5 py-3.5 group">
							<span class="flex items-center gap-2.5 text-sm font-medium text-slate-700 tracking-tight">
								<span class="w-1.5 h-1.5 rounded-full {row.dot}"></span>
								{row.label}
							</span>
							<span class="flex items-center gap-2.5 shrink-0">
								<span class="text-sm font-semibold text-[#0a1628] tabular-nums">{row.count}</span>
								<i class="fa-solid fa-chevron-right rtl:rotate-180 text-[10px] text-slate-300 group-hover:text-[#0077CC] transition-all group-hover:translate-x-0.5 rtl:group-hover:-translate-x-0.5"></i>
							</span>
						</a>
					{/each}
				</div>
			{/if}
		</div>

		<!-- TPRM -->
		<div class="dashboard-card">
			<div class="dashboard-card-header px-5 py-4">
				<h3 class="dashboard-title flex items-center gap-2.5">
					<i class="dashboard-title-icon fa-solid fa-building-shield"></i>
					{m.thirdPartyAssessmentResults()}
				</h3>
			</div>
			{#if tprmRows.length === 0}
				<div class="flex flex-col items-center justify-center py-12 text-slate-400">
					<i class="fa-solid fa-inbox text-xl text-slate-300 mb-2.5"></i>
					<p class="text-sm font-medium">{m.noEntityAssessments()}</p>
				</div>
			{:else}
				<div class="px-5 py-5 space-y-5">
					{#each tprmRows as row}
						<div>
							<div class="flex items-center justify-between mb-2">
								<span class="text-sm font-medium text-slate-800 truncate flex-1 tracking-tight">{row.provider}</span>
								<div class="flex items-center gap-2.5 shrink-0 ml-3">
									{#if row.due_date}
										<span class="text-xs font-medium text-slate-400">{formatDate(row.due_date)}</span>
									{/if}
									<span class="text-sm font-semibold tabular-nums {row.score >= 80 ? 'text-emerald-700' : row.score >= 60 ? 'text-amber-700' : 'text-rose-600'}">
										{row.score}%
									</span>
								</div>
							</div>
							<div class="dashboard-progress-track h-2 rounded-full overflow-hidden" dir="ltr">
								<div class="h-full rounded-full transition-all duration-500 {tprmBarColor(row.score)}"
									style:width="{row.score}%"></div>
							</div>
						</div>
					{/each}
				</div>
			{/if}
		</div>
	</div>

	<!-- ══════════════════ Policies by open findings — full width bar chart ═════ -->
	<!-- Replaces the old "Compliance trend (6 months)" card.
	     Same horizontal-bar component as the TPRM card, bound to per-policy
	     open-findings counts from /api/policies/findings_metrics/. -->
	<div class="dashboard-card">
		<div class="dashboard-card-header px-5 py-4">
			<h3 class="dashboard-title flex items-center gap-2.5">
				<i class="dashboard-title-icon fa-solid fa-bug"></i>
				{m.policiesByOpenFindings()}
			</h3>
		</div>
		{#if policyFindingsRows.length === 0}
			<div class="flex flex-col items-center justify-center py-12 text-slate-400">
				<i class="fa-solid fa-circle-check text-xl text-slate-300 mb-2.5"></i>
				<p class="text-sm font-medium">{m.policiesByOpenFindingsEmpty()}</p>
			</div>
		{:else}
			<div class="px-5 py-5 space-y-5">
				{#each policyFindingsRows as row (row.policy_id)}
					<a href="/policies/{row.policy_id}" class="block group">
						<div class="flex items-center justify-between mb-2">
							<span class="text-sm font-medium text-slate-800 truncate flex-1 tracking-tight group-hover:text-[#0064B0] transition-colors">
								{row.name}
							</span>
							<span class="text-sm font-semibold text-rose-600 shrink-0 ml-3 tabular-nums">{row.count}</span>
						</div>
						<div class="dashboard-progress-track h-2 rounded-full overflow-hidden" dir="ltr">
							<div
								class="h-full rounded-full transition-all duration-500 {policyFindingsBarColor(row.count)}"
								style:width="{(row.count / maxPolicyFindingsCount) * 100}%"
							></div>
						</div>
					</a>
				{/each}
			</div>
		{/if}
	</div>

</div>
{/if}
</div>

<style>
	/* Muhkam v2, modern minimal: hairline cards, quiet headers, colour only for data */
	.brand-dashboard {
		background: #f6f8fb;
		min-height: 100%;
		font-family: 'Cairo', sans-serif;
		color: #334155;
		-webkit-font-smoothing: antialiased;
	}

	.brand-dashboard :global(svg text) {
		font-family: 'Cairo', sans-serif;
	}

	.dashboard-card {
		background: #ffffff;
		border-radius: 14px;
		border: 1px solid #e9edf2;
		overflow: hidden;
	}

	.dashboard-card-hover {
		transition:
			border-color 0.2s ease,
			box-shadow 0.2s ease,
			transform 0.2s ease;
	}

	.dashboard-card-hover:hover {
		border-color: #cfe0f0;
		box-shadow: 0 8px 24px -12px rgba(10, 22, 40, 0.18);
	}

	/* Headers read as part of the card: no divider, no fill */
	.dashboard-card-header {
		background: transparent;
		padding-bottom: 0.5rem;
	}

	.dashboard-title-lg {
		font-size: 1.0625rem;
		font-weight: 700;
		color: #0a1628;
		letter-spacing: -0.01em;
	}

	.dashboard-title {
		font-size: 0.9375rem;
		font-weight: 600;
		color: #0a1628;
		letter-spacing: -0.005em;
	}

	.dashboard-title-icon {
		font-size: 0.8125rem;
		color: #0077cc;
		opacity: 0.85;
	}

	.dashboard-link {
		color: #0064b0;
		font-weight: 600;
		transition: color 0.15s ease;
	}

	.dashboard-link:hover {
		color: #004f8c;
	}

	/* Rows: hairline separators inset from the edges, soft hover */
	.brand-dashboard :global(.divide-y > *) {
		border-color: #f1f4f8;
	}

	.dashboard-list-row {
		transition: background-color 0.15s ease;
	}

	.dashboard-list-row:hover {
		background: #f8fafc;
	}

	.dashboard-badge {
		white-space: nowrap;
	}

	.dashboard-progress-track {
		background: #f1f4f8;
	}

	/* Heatmap cells: flat fills, a quiet lift on hover */
	.brand-dashboard :global(.heat-cell) {
		transition:
			transform 0.15s ease,
			box-shadow 0.15s ease;
	}
	.brand-dashboard :global(a.heat-cell:hover),
	.brand-dashboard :global(div.heat-cell.cursor-pointer:hover) {
		transform: translateY(-1px);
		box-shadow: 0 6px 14px -6px rgba(15, 23, 42, 0.3);
	}

	/* Skeleton blocks: soft grey with a slow shimmer */
	.sk {
		display: inline-block;
		border-radius: 6px;
		background: linear-gradient(90deg, #e3e8ee 0%, #eef2f6 40%, #f8fafc 50%, #eef2f6 60%, #e3e8ee 100%);
		background-size: 200% 100%;
		animation: sk-shimmer 1.2s linear infinite;
	}
	@keyframes sk-shimmer {
		0% { background-position: 100% 0; }
		100% { background-position: -100% 0; }
	}
	@media (prefers-reduced-motion: reduce) {
		.sk { animation: none; }
	}

	/* Scroll reveal (classes added by revealCards) */
	.brand-dashboard :global(.dashboard-card.reveal) {
		opacity: 0;
		transform: translateY(48px) scale(0.96);
		filter: blur(3px);
		transition:
			opacity 1s ease,
			transform 1.2s cubic-bezier(0.16, 1, 0.3, 1),
			filter 1s ease,
			box-shadow 0.2s ease,
			border-color 0.2s ease;
		transition-delay: var(--reveal-delay, 0ms), var(--reveal-delay, 0ms), var(--reveal-delay, 0ms), 0ms, 0ms;
	}
	.brand-dashboard :global(.dashboard-card.reveal.revealed) {
		opacity: 1;
		transform: none;
		filter: none;
	}

	.dashboard-trend-chart {
		display: block;
	}

	:global(.brand-dashboard .dashboard-toggle-group button) {
		border: none;
		cursor: pointer;
	}
</style>
