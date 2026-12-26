export function firstControl<T extends { disabled?: boolean; classList?: { contains(c: string): boolean }; hasAttribute?(n: string): boolean }>(
  controls: T[],
): T | undefined;
export function closesByButton(el: { tagName: string } | null | undefined): boolean;
