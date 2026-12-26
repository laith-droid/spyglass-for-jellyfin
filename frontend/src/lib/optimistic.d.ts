export const FAILED_REQUEST: string;
export function requestOptimistically<T>(targets: { state: string }[], send: () => Promise<T>): Promise<T>;
