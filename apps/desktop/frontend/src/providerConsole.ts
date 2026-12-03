import { asIpcError } from "./ipcError";

/** Open a hosted provider's key page; the native side owns the list of addresses. */
export async function openProviderConsole(provider: string): Promise<void> {
  const native = window.__TAURI_INTERNALS__;
  if (!native) throw new Error("Opening the browser is unavailable.");
  try {
    await native.invoke("desktop_open_provider_console", { provider });
  } catch (error) {
    throw asIpcError(error);
  }
}
