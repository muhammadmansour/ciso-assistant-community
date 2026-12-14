<script lang="ts">
	import { formFieldProxy, type SuperForm } from 'sveltekit-superforms';
	import type { CacheLock } from '$lib/utils/types';

	interface Props {
		possibleOptions: { id: string; label: string }[];
		classes?: string;
		colorMap?: { [key: string]: string };
		label?: string;
		helpText?: string;
		form?: SuperForm<Record<string, any>>;
		disabled?: boolean;
		initialValue?: any;
		onChange?: (value: string) => void;
		cacheLock?: CacheLock;
		cachedValue?: any;
		field: string;
		valuePath?: string;
		key: string;
		labelKey: string;
	}
	let {
		possibleOptions,
		classes = '',
		colorMap = {},
		label,
		helpText,
		form,
		disabled = false,
		initialValue,
		onChange = () => {},
		cacheLock = {
			promise: new Promise((res) => res(null)),
			resolve: (x) => x
		},
		cachedValue = $bindable(),
		field,
		valuePath = field,
		key = 'value',
		labelKey = 'label'
	}: Props = $props();

	const { value, errors } = form ? formFieldProxy(form, valuePath) : {};

	let internalValue = $state(value ? $value : initialValue);
	let lastExternalValue = $state(value ? $value : undefined);

	$effect(() => {
		if (initialValue) {
			internalValue = initialValue;
		}
	});

	// React to external changes to $value (avoid circular updates)
	$effect(() => {
		if (value && $value !== undefined && $value !== lastExternalValue) {
			lastExternalValue = $value;
			internalValue = $value;
		}
	});

	// Sync internalValue back to form and update radio button state
	$effect(() => {
		if (value && internalValue !== lastExternalValue) {
			$value = internalValue;
			lastExternalValue = internalValue;
		}
		const input = radioInputs[internalValue];
		if (input) input.checked = true;
	});

	$effect(() => {
		cacheLock.promise.then((cacheResult) => {
			if (cacheResult) $value = cacheResult;
		});
	});

	$effect(() => (cachedValue = $value));

	let disabledClasses = $derived(disabled ? 'opacity-50 cursor-not-allowed' : '');
	let labeledOptions = $derived(possibleOptions.filter((option) => option[labelKey]));
	let radioInputs: { [key: string]: HTMLInputElement } = {};
</script>

<div class="control overflow-x-clip grow">
	{#if label}
		<label class="wgrc-label" for={field}>{label}</label><br />
	{/if}
	{#if $errors}
		<div>
			{#each $errors as error}
				<p class="text-error-500 text-xs font-medium">{error}</p>
			{/each}
		</div>
	{/if}
	<!-- v2 result selector: separate segments; the selection is always action blue
	     (result colours are for charts, not for the control). -->
	<div class="wgrc-segment grow {classes} {disabledClasses}" role="radiogroup">
		{#each labeledOptions as option}
			{@const selected = option[key] === internalValue}
			<label class="wgrc-segment-option" data-selected={selected ? 'true' : undefined}>
				<input
					type="radio"
					name={field}
					class="sr-only"
					id={option.id}
					bind:this={radioInputs[option[key]]}
					onchange={(e) => {
						internalValue = option[key];
						onChange(internalValue);
					}}
					value={option[key]}
					{disabled}
				/>
				{#if selected}
					<i class="fa-solid fa-check text-[13px]" aria-hidden="true"></i>
				{/if}
				{option[labelKey]}
			</label>
		{/each}
	</div>
	{#if helpText}
		<p class="wgrc-help">{helpText}</p>
	{/if}
</div>
