// Scoped assessment exports: forwards the `nodes` / `max_depth` query
// parameters to the backend and names the downloaded file after the scope.

const SCOPE_PARAMS = ['nodes', 'max_depth'] as const;

/** `?nodes=…&max_depth=…` taken from the incoming URL, or '' for a full export. */
export function scopeQuery(url: URL): string {
	const forwarded = new URLSearchParams();
	for (const key of SCOPE_PARAMS) {
		const value = url.searchParams.get(key);
		if (value) forwarded.set(key, value);
	}
	const query = forwarded.toString();
	return query ? `?${query}` : '';
}

/**
 * File name suffix for a scoped export, e.g. `-7.1.1` or `-7.1.1-7.2-depth2`.
 * Kept ASCII so it is safe in a plain Content-Disposition filename.
 */
export function scopeFileSuffix(url: URL): string {
	const hasNodes = Boolean(url.searchParams.get('nodes'));
	const depth = url.searchParams.get('max_depth');
	if (!hasNodes && !depth) return '';

	const label = (url.searchParams.get('scope_label') ?? '')
		.replace(/[^A-Za-z0-9._-]+/g, '-')
		.replace(/-+/g, '-')
		.replace(/^-|-$/g, '')
		.substring(0, 60);
	const parts = [label || (hasNodes ? 'sections' : ''), depth ? `depth${depth}` : ''].filter(
		Boolean
	);
	return `-${parts.join('-')}`;
}
