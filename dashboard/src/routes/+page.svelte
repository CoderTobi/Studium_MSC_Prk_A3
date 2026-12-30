<script lang="ts">
	import { onMount } from 'svelte';
	import { findAlarms } from '#lib/alarms.ts';
	import type { Health } from '#lib/health.ts';
	import MetricTile from '#lib/MetricTile.svelte';
	import { StatusMonitor } from '#lib/status.svelte.ts';

	const monitor = new StatusMonitor();
	onMount(() => monitor.start());

	const health = $derived(monitor.health);
	const alarms = $derived(health ? findAlarms(health) : {});
	const outdated = $derived(monitor.connection !== 'ok');

	/** Everything the red banner lists. */
	const problems = $derived.by(() => {
		if (monitor.connection === 'loading') return [];
		if (monitor.connection === 'backend-down') return ['The backend is unreachable.'];
		if (monitor.connection === 'dashboard-down') {
			return ['The dashboard server does not answer. The state of the backend is unknown.'];
		}
		return Object.values(alarms);
	});

	const NO_DATA = 'No data yet';
	const number = new Intl.NumberFormat('en');

	const formatSeconds = (ms: number | null) =>
		ms === null ? NO_DATA : `${(ms / 1000).toFixed(1)} s`;
	const formatPercent = (rate: number | null) =>
		rate === null ? NO_DATA : `${(rate * 100).toFixed(1)} %`;
	function formatService({ enabled, available }: Health['ai']): string {
		if (!enabled) return 'Disabled';
		if (available === null) return 'Unknown';
		return available ? 'Available' : 'Not available';
	}

	function formatUptime(seconds: number): string {
		const minutes = Math.floor(seconds / 60);
		const hours = Math.floor(minutes / 60);
		const days = Math.floor(hours / 24);
		if (days > 0) return `${days} d ${hours % 24} h`;
		if (hours > 0) return `${hours} h ${minutes % 60} min`;
		return `${minutes} min`;
	}
</script>

<svelte:head>
	<title>{problems.length ? '⚠ Alarm · ' : ''}Shopping List Monitoring</title>
</svelte:head>

<main class="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:py-8">
	<header class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
		<h1 class="text-xl font-semibold">Shopping List Monitoring</h1>
		{#if monitor.updatedAt}
			<p class="text-sm text-slate-600">
				Last updated: {monitor.updatedAt.toLocaleString()}
			</p>
		{/if}
	</header>

	{#if monitor.connection === 'loading'}
		<p class="rounded-xl border border-slate-200 bg-white p-4 text-slate-600">Loading…</p>
	{:else if problems.length}
		<div role="alert" class="rounded-xl bg-red-600 p-4 text-white">
			<p class="font-semibold">Alarm</p>
			<ul class="list-disc pl-5">
				{#each problems as problem (problem)}
					<li>{problem}</li>
				{/each}
			</ul>
		</div>
	{:else}
		<p role="status" class="rounded-xl bg-emerald-700 p-4 font-semibold text-white">
			All systems OK
		</p>
	{/if}

	{#if health}
		{#if outdated}
			<p class="text-sm font-medium text-red-700">The values below are outdated.</p>
		{/if}
		<div class={['grid gap-4 sm:grid-cols-2 lg:grid-cols-3', outdated && 'opacity-60']}>
			<MetricTile
				label="AI suggestion service"
				value={formatService(health.ai)}
				note={health.ai.enabled
					? 'Checks Ollama and the configured model'
					: 'Turned off in the backend (AI_DISABLED)'}
				alarm={!!alarms.available}
			/>
			<MetricTile
				label="Average AI latency"
				value={formatSeconds(health.ai.latencyMs.average)}
				note="Last 100 AI calls"
				alarm={!!alarms.averageLatency}
			/>
			<MetricTile
				label="AI error rate"
				value={formatPercent(health.ai.errorRate)}
				note="Last 100 AI calls"
				alarm={!!alarms.errorRate}
			/>
			<MetricTile
				label="Last AI latency"
				value={formatSeconds(health.ai.latencyMs.last)}
				note="Most recent AI call"
			/>
			<MetricTile
				label="AI tokens used"
				value={number.format(health.ai.tokens.total)}
				note="Prompt {number.format(health.ai.tokens.prompt)}, output {number.format(
					health.ai.tokens.output
				)}, since backend start"
			/>
			<MetricTile
				label="Backend uptime"
				value={formatUptime(health.uptimeSeconds)}
				note="Since the last restart"
			/>
		</div>
	{/if}
</main>
