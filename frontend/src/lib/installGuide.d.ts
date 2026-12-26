export type Device = 'iphone' | 'ipad' | 'android' | 'tv' | 'computer';
export type AppleBrowser = 'safari' | 'chrome' | 'edge' | 'firefox' | 'in-app';
export type PromptState = 'available' | 'waiting' | 'none';
export type InstallMethod =
  | 'none'
  | 'android-prompt'
  | 'android-wait'
  | 'android-menu'
  | 'iphone-safari'
  | 'ipad-safari'
  | 'apple-browser'
  | 'apple-in-app';
export type StepIcon = 'share' | 'add' | 'more' | 'menu' | 'app';
export interface InstallStep { icon: StepIcon | null; text: string; arrow: 'bottom' | 'top-right' | null }
type Store = Pick<Storage, 'getItem' | 'setItem'> | null;

export function deviceOf(ua: string, touchPoints?: number): Device;
export function appleBrowser(ua: string): AppleBrowser;
export function safariVersion(ua: string): number;
export function isStandalone(win?: Window): boolean;
export function installMethod(env?: {
  ua?: string;
  touchPoints?: number;
  standalone?: boolean;
  prompt?: PromptState;
}): InstallMethod;
export function installSteps(method: InstallMethod, ua?: string): InstallStep[];
export function stepParts(text: string): { text: string; bold: boolean }[];
export function installSkipped(store?: Store): boolean;
export function skipInstall(store?: Store): void;
