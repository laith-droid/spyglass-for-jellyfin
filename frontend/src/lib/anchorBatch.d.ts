import type { AnchorState } from './api';

export const BATCH_MAX: number;
export function createAnchorBatch(
  fetchMany: (keys: string[]) => Promise<Record<string, AnchorState>>,
): (key: string) => Promise<AnchorState>;
export function anchorChanged(key: string, state: AnchorState): void;
export function onAnchorChange(listener: (key: string, state: AnchorState) => void): () => void;
