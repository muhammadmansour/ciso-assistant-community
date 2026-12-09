/** One step of a block diff: a block kept (`a` in the old list, `b` in the
 * new), deleted from the old list, or inserted from the new one. */
export type DiffOp =
	| { kind: 'same'; a: number; b: number }
	| { kind: 'del'; a: number }
	| { kind: 'ins'; b: number };

/**
 * Longest-common-subsequence diff of two lists of block keys. Deletions come
 * before insertions within a run of changes, so a deleted block followed by
 * an inserted one reads as a change.
 */
export function diffBlocks(a: string[], b: string[]): DiffOp[] {
	// Common head and tail first: an edit usually touches a few blocks.
	let start = 0;
	while (start < a.length && start < b.length && a[start] === b[start]) start++;
	let endA = a.length;
	let endB = b.length;
	while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
		endA--;
		endB--;
	}
	const midA = a.slice(start, endA);
	const midB = b.slice(start, endB);
	const n = midA.length;
	const m = midB.length;
	const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
	for (let i = n - 1; i >= 0; i--)
		for (let j = m - 1; j >= 0; j--)
			lcs[i][j] = midA[i] === midB[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);

	const ops: DiffOp[] = [];
	for (let k = 0; k < start; k++) ops.push({ kind: 'same', a: k, b: k });
	let i = 0;
	let j = 0;
	while (i < n || j < m) {
		if (i < n && j < m && midA[i] === midB[j]) {
			ops.push({ kind: 'same', a: start + i, b: start + j });
			i++;
			j++;
		} else if (i < n && (j >= m || lcs[i + 1][j] >= lcs[i][j + 1])) {
			ops.push({ kind: 'del', a: start + i });
			i++;
		} else {
			ops.push({ kind: 'ins', b: start + j });
			j++;
		}
	}
	for (let k = 0; k < a.length - endA; k++) ops.push({ kind: 'same', a: endA + k, b: endB + k });
	return ops;
}
