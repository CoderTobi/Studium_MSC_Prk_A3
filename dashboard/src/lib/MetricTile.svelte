<script lang="ts">
	interface Props {
		label: string;
		value: string;
		/** What the value covers. */
		note: string;
		alarm?: boolean;
	}

	let { label, value, note, alarm = false }: Props = $props();
</script>

<div
	class={[
		'rounded-xl border bg-white p-4 shadow-sm',
		alarm ? 'border-red-500 ring-1 ring-red-500' : 'border-slate-200'
	]}
>
	<div class="flex items-center justify-between gap-2 text-sm text-slate-600">
		<h2>{label}</h2>
		{#if alarm}
			<span class="rounded bg-red-600 px-2 py-0.5 text-xs font-semibold text-white">Alarm</span>
		{/if}
	</div>
	<p class="mt-1 text-2xl font-semibold">{value}</p>
	<p class="mt-1 text-xs text-slate-500">{note}</p>
</div>
