// Push notifications on this device: request ready, ticket updated, title promoted, new announcement.
// On iPhone/iPad Web Push works only in the installed app (Add to Home Screen, iOS 16.4 or later),
// so the switch is offered only where the browser has the Push API.
import { deletePushSubscription, getPushKey, savePushSubscription } from './api';
import { deviceOf, isStandalone } from './installGuide.js';

export type PushState = 'unsupported' | 'off-server' | 'blocked' | 'off' | 'on';

export function pushSupported(): boolean {
  return 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
}

/** True on iPhone/iPad (including iPadOS Safari, which calls itself a Mac) when not running as the installed app. */
export function needsInstall(): boolean {
  const device = deviceOf(navigator.userAgent, navigator.maxTouchPoints ?? 0);
  return (device === 'iphone' || device === 'ipad') && !isStandalone();
}

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const padded = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4))
    .replace(/-/g, '+')
    .replace(/_/g, '/');
  const raw = atob(padded);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

async function currentSubscription(): Promise<PushSubscription | null> {
  const reg = await navigator.serviceWorker.getRegistration();
  return reg ? reg.pushManager.getSubscription() : null;
}

export async function pushState(): Promise<PushState> {
  // No service worker registered (e.g. `npm run dev`): nothing could receive a push.
  if (!pushSupported() || !(await navigator.serviceWorker.getRegistration())) return 'unsupported';
  const key = await getPushKey();
  if (!key.enabled) return 'off-server';
  if (Notification.permission === 'denied') return 'blocked';
  return (await currentSubscription()) ? 'on' : 'off';
}

/** Asks for permission (must run from a tap), subscribes and tells the server. */
export async function enablePush(): Promise<PushState> {
  const key = await getPushKey();
  if (!key.enabled) return 'off-server';
  if ((await Notification.requestPermission()) !== 'granted') return 'blocked';
  const reg = await navigator.serviceWorker.getRegistration();
  if (!reg) return 'unsupported';
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key.public_key) }));
  await savePushSubscription(sub.toJSON());
  return 'on';
}

/** Stops notifications on this device (server first, so nothing more is sent to it). */
export async function disablePush(): Promise<PushState> {
  const sub = pushSupported() ? await currentSubscription() : null;
  if (sub) {
    await deletePushSubscription(sub.endpoint);
    await sub.unsubscribe();
  }
  return 'off';
}
