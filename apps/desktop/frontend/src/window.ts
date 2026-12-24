import type { WindowServices } from "@wenyi/ui/platform";

/** How the native host framed the main window; published before the page runs (main.rs). */
export type WindowFrame = "translucent" | "frameless" | "native";

declare global {
  interface Window {
    __WENYI_DESKTOP_FRAME__?: WindowFrame;
  }
}

type Internals = {
  invoke: <T>(command: string, args?: Record<string, unknown>) => Promise<T>;
  transformCallback: (callback: (event: unknown) => void, once?: boolean) => number;
};
type EventInternals = { unregisterListener: (event: string, eventId: number) => void };

const RESIZED = "tauri://resize";
const LABEL = "main";

function native(): Internals {
  const internals = window.__TAURI_INTERNALS__ as unknown as Internals | undefined;
  if (!internals) throw new Error("Native window controls are unavailable.");
  return internals;
}

/** One Tauri window command on the calling window; the capability allows only these. */
function command<T = void>(name: string, args?: Record<string, unknown>): Promise<T> {
  try {
    return native().invoke<T>(`plugin:window|${name}`, args);
  } catch (error) {
    return Promise.reject(error);
  }
}

function onResized(listener: () => void): () => void {
  let internals: Internals;
  try {
    internals = native();
  } catch {
    return () => {};
  }
  let disposed = false;
  let eventId: number | undefined;
  const release = (id: number) => {
    const events = (window as unknown as { __TAURI_EVENT_PLUGIN_INTERNALS__?: EventInternals })
      .__TAURI_EVENT_PLUGIN_INTERNALS__;
    events?.unregisterListener(RESIZED, id);
    void internals.invoke("plugin:event|unlisten", { event: RESIZED, eventId: id }).catch(() => {});
  };
  const handler = internals.transformCallback(() => {
    if (!disposed) listener();
  });
  void internals
    .invoke<number>("plugin:event|listen", {
      event: RESIZED,
      target: { kind: "Window", label: LABEL },
      handler,
    })
    .then((id) => {
      if (disposed) release(id);
      else eventId = id;
    })
    .catch(() => {});
  return () => {
    disposed = true;
    if (eventId !== undefined) release(eventId);
  };
}

/** Keys for the self-drawn titlebar; absent where the host keeps the native frame (macOS). */
export function windowServices(frame = window.__WENYI_DESKTOP_FRAME__): WindowServices | undefined {
  if (frame !== "translucent" && frame !== "frameless") return undefined;
  return {
    minimize: () => command("minimize"),
    toggleMaximize: () => command("toggle_maximize"),
    // Same path as the native close key: the host decides between tray, hide and quit.
    close: () => command("close"),
    isMaximized: () => command<boolean>("is_maximized"),
    onResized,
    setBackgroundColor: (color) => command("set_background_color", { value: color }),
  };
}
