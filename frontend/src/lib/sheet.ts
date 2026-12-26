// Keep the native modal (including its backdrop and focus handling) until the exit finishes.
export function showSheet(dialog: HTMLDialogElement) {
  const opener = document.activeElement;
  if (opener && opener !== document.body) {
    // Wide sheets are centred; scale them toward the control that opened them.
    const rect = opener.getBoundingClientRect();
    dialog.style.setProperty('--origin-x', `${rect.left + rect.width / 2 - window.innerWidth / 2}px`);
    dialog.style.setProperty('--origin-y', `${rect.top + rect.height / 2 - window.innerHeight / 2}px`);
  }
  function cancel(event: Event) {
    event.preventDefault();
    closeSheet(dialog);
  }
  dialog.addEventListener('cancel', cancel);
  dialog.showModal();
  return () => dialog.removeEventListener('cancel', cancel);
}

export async function closeSheet(dialog: HTMLDialogElement) {
  if (!dialog.open || dialog.inert) return;
  dialog.inert = true;
  // No timeout to keep in sync. Reduced motion has no transitions to wait for.
  const transitions = dialog.getAnimations();
  if (transitions.length) await Promise.allSettled(transitions.map((a) => a.finished));
  if (dialog.isConnected) dialog.close();
}
