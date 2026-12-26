import type { ArrChoice, ArrFound } from './api';

export function tidyUrl(typed?: string): string;
export function tidyCode(typed?: string): string;
export function separateFolders(a: string, b: string): boolean;
export function suggestChoice(found: Pick<ArrFound, 'root_folders' | 'profiles'>): ArrChoice;
export function choiceProblem(choice: ArrChoice): string;
