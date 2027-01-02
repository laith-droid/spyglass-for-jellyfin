export const READY: number;
export type TypeBox = HTMLInputElement | HTMLTextAreaElement;
export function isTypeBox(el: Element | null | undefined): el is TypeBox;
export function rest(box: TypeBox): void;
export function wake(box: TypeBox, isFocused?: () => boolean): void;
export function enter(box: TypeBox, code: string): void;
