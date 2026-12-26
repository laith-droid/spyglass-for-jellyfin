export type Connection = 'tailscale' | 'web';
export function connectionOf(host?: string): { kind: Connection; device: string };
export function guideSteps(kind: Connection): string[];
export function addressProblem(url?: string): string;
