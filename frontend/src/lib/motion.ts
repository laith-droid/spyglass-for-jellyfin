// The porthole simulation and flare cleanup share CSS's clock. Read the root
// duration tokens once per motion, not each frame. CSS times may be s or ms.
export function motionTime(token: string): number {
  const value = getComputedStyle(document.documentElement).getPropertyValue(token).trim();
  return parseFloat(value) * (value.endsWith('ms') ? 1 : 1000);
}
