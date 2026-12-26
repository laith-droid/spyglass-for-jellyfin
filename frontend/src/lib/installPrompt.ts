// The browser's own install prompt (Android Chrome and friends). `beforeinstallprompt` can fire before the
// install screen mounts, so main.ts starts listening first and the screen reads these stores.
import { writable } from 'svelte/store';

interface BeforeInstallPromptEvent extends Event {
  prompt(): Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

/** The kept prompt event, or null when the browser has not offered one (or it was used). */
export const installPrompt = writable<BeforeInstallPromptEvent | null>(null);
/** True once the browser says Spyglass was installed. */
export const appInstalled = writable(false);

export function listenForInstallPrompt(): void {
  window.addEventListener('beforeinstallprompt', (event) => {
    // Keep it for the "Install Spyglass" button instead of the browser's own mini bar.
    event.preventDefault();
    installPrompt.set(event as BeforeInstallPromptEvent);
  });
  window.addEventListener('appinstalled', () => {
    installPrompt.set(null);
    appInstalled.set(true);
  });
}

/** Opens the browser's prompt (must run from a tap). A prompt can be used only once. */
export async function promptInstall(event: BeforeInstallPromptEvent): Promise<boolean> {
  installPrompt.set(null);
  await event.prompt();
  const { outcome } = await event.userChoice;
  return outcome === 'accepted';
}
