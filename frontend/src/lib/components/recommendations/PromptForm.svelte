<script lang="ts">
	import { PROMPT_MAX_LENGTH, textLength, validatePrompt } from '#lib/api/limits.ts';
	import Icon from '../icons/Icon.svelte';
	import Spinner from '../Spinner.svelte';

	interface Props {
		loading: boolean;
		onSubmit: (prompt: string) => void;
		onCancel: () => void;
	}

	let { loading, onSubmit, onCancel }: Props = $props();

	let prompt = $state('');
	let validationError = $state<string | null>(null);
	const length = $derived(textLength(prompt.trim()));
	const tooLong = $derived(length > PROMPT_MAX_LENGTH);

	function submit(event?: SubmitEvent) {
		event?.preventDefault();
		validationError = validatePrompt(prompt);
		if (!validationError) onSubmit(prompt);
	}

	function onkeydown(event: KeyboardEvent) {
		// Enter submits, also while a request is still running. Shift + Enter adds a new line.
		if (event.key === 'Enter' && !event.shiftKey) {
			event.preventDefault();
			submit();
		}
	}
</script>

<form class="space-y-2" onsubmit={submit} novalidate>
	<label for="prompt" class="block text-sm font-medium text-slate-700">
		What would you like to eat?
	</label>
	<textarea
		bind:value={prompt}
		oninput={() => (validationError = null)}
		{onkeydown}
		id="prompt"
		name="prompt"
		rows="3"
		class="input w-[468px] resize-y"
		placeholder="e.g. Spaghetti bolognese for four people tonight"
		aria-invalid={validationError || tooLong ? 'true' : undefined}
		aria-describedby="prompt-hint{validationError ? ' prompt-error' : ''}"></textarea>

	<div class="flex items-center justify-between gap-2 text-xs text-slate-500">
		<span id="prompt-hint">Enter to send</span>
		<span class="ml-auto tabular-nums" class:text-red-700={tooLong}>
			{length} / {PROMPT_MAX_LENGTH}
		</span>
	</div>

	{#if validationError}
		<p id="prompt-error" class="text-sm text-red-700">{validationError}</p>
	{/if}

	<div class="flex gap-2">
		<button type="submit" class="btn-primary w-[160px]" disabled={loading}>
			{#if loading}
				<Spinner />
				Loading…
			{:else}
				<Icon name="plus" class="size-4" />
				Add ingredients
			{/if}
		</button>
		{#if loading}
			<button type="button" class="btn-secondary" onclick={onCancel}>Cancel</button>
		{/if}
	</div>
</form>
