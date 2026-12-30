import type { AnchorState } from './api';

export const BATCH_MAX: number;
export function createAnchorBatch(
  fetchMany: (keys: string[]) => Promise<Record<string, AnchorState>>,
): (key: string) => Promise<AnchorState>;
export function createAnchorPresses<A extends Omit<AnchorState, 'own'>>(
  send: (key: string, on: boolean) => Promise<A>,
): (
  key: string,
  on: boolean,
  before: Omit<AnchorState, 'own'>,
) => Promise<{ state: Omit<AnchorState, 'own'>; answer: A | null; error: unknown } | null>;
export function anchorChanged(key: string, state: Omit<AnchorState, 'own'>): void;
export function onAnchorChange(listener: (key: string, state: AnchorState) => void): () => void;
