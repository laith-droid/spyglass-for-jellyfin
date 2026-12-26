export interface BackSteps {
  leaving(): boolean;
  closeDialog(): boolean;
  inRail(): boolean;
  historyBack(): boolean;
  pressBack(): boolean;
  openRail(): boolean;
  askClose(): void;
}
export function handleBack(ui: BackSteps): boolean;
