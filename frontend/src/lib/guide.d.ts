export type Connection = 'tailscale' | 'web';
export function connectionOf(host?: string): { kind: Connection; device: string };
export function addressProblem(url?: string): string;
export function pieces(text?: string): { text: string; bold: boolean }[];
export function handOver(nav: Pick<Navigator, 'canShare'>, touch: boolean, file: File): 'share' | 'download';
