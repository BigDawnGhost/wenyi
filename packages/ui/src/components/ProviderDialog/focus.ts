/** Focus the opener; if it is still disabled by the save that just finished, try once more next frame. */
export function restoreFocus(target: HTMLElement | null) {
  if (!target) return;
  target.focus();
  if (document.activeElement !== target) requestAnimationFrame(() => target.isConnected && target.focus());
}
