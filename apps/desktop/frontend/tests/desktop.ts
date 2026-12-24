import type { Page } from "@playwright/test";
import { openApp, type OpenOptions } from "../../../../packages/ui/tests/e2e/app";
import type { FakeApi } from "../../../../packages/ui/sandbox/fixtures";
import type {} from "../src/runtime";
import type {} from "../src/window";

/** The local service origin the native bootstrap would publish; the fixtures answer it. */
export const origin = "http://127.0.0.1:19481";
export const token = "temporary-fixture-token";

/** One recorded native command. */
export type NativeCall = { command: string; args?: Record<string, unknown> };

type Answers = Record<string, unknown>;

/** Native answers by command. Overrides are plain JSON; a few commands echo their arguments. */
export const nativeDefaults: Answers = {
  "plugin:window|minimize": null,
  "plugin:window|toggle_maximize": null,
  "plugin:window|close": null,
  "plugin:window|is_maximized": false,
  "plugin:window|set_background_color": null,
  "plugin:event|listen": 7,
  "plugin:event|unlisten": null,
  desktop_interface_zoom: 100,
  desktop_notifications_permission: "granted",
  desktop_notifications_enabled: true,
  desktop_notifications_set_locale: null,
  desktop_update_status: {
    currentVersion: "0.9.0", mode: "automatic", phase: "idle", downloaded: 0,
  },
  desktop_diagnostics_status: {
    version: "0.9.0", directory: "/tmp/wenyi-fixture/logs", bytes: 2_097_152, foreignFiles: 0,
    foreignBytes: 0, degraded: false, dropped: 0, detailSeconds: 0, lastErrorId: null,
  },
  // The destination picker was dismissed.
  native_export_save: null,
  native_glossary_save: null,
  native_library_choose: null,
};

/** Desktop-only HTTP fixtures the shared table does not carry. */
export const desktopFixtures: Record<string, unknown> = {
  "/desktop/credentials": {
    deepseek: {
      mode: "manual", storage: "system", available: true, environment: null,
      system_storage_available: true, requires_key: true,
    },
  },
  "/desktop/external-credentials/mineru": {
    mode: "manual", storage: null, available: false, environment: "MINERU_API_KEY",
    system_storage_available: true, requires_key: true,
  },
  "/desktop/plugins/babeldoc": {
    enabled: false, installed: false, supported: true, phase: "disabled", version: null,
    downloaded: 0, total: null, error: null, latest_version: null, update_available: false,
    checking_update: false, updating: false, update_error: null,
  },
};

export interface DesktopOptions extends Omit<OpenOptions, "apiOrigin"> {
  /** How the host framed the window; "frameless" draws the shared titlebar keys. */
  frame?: "translucent" | "frameless" | "native";
  /** Native command answers on top of `nativeDefaults`. */
  native?: Answers;
  /** Leave the runtime pending: the bootstrap has not published the local service yet. */
  pending?: boolean;
}

/**
 * Install the native host a Desktop page sees before it runs: the bootstrap globals and a
 * recording `__TAURI_INTERNALS__` (read the calls back with `nativeCalls`).
 */
export async function installHost(page: Page, options: DesktopOptions = {}) {
  await page.addInitScript(({ origin, token, frame, answers, pending }) => {
    const calls: NativeCall[] = [];
    const callbacks = new Map<number, (event: unknown) => void>();
    let nextCallback = 1;
    Object.assign(window, {
      __nativeCalls: calls,
      __nativeAnswers: answers,
      __nativeCallbacks: callbacks,
      __WENYI_DESKTOP_PENDING__: true,
      ...(frame ? { __WENYI_DESKTOP_FRAME__: frame } : {}),
      ...(pending ? {} : { __WENYI_DESKTOP__: { apiBase: origin, token } }),
      __TAURI_INTERNALS__: {
        invoke: async (command: string, args?: Record<string, unknown>) => {
          calls.push({ command, ...(args === undefined ? {} : { args: structuredClone(args) }) });
          const table = (window as unknown as { __nativeAnswers: Answers }).__nativeAnswers;
          if (command === "desktop_notifications_set_enabled") return args?.enabled;
          if (command === "desktop_interface_zoom" && args?.percent !== undefined) return args.percent;
          if (!(command in table)) throw new Error(`Unexpected native command ${command}`);
          return table[command];
        },
        transformCallback: (callback: (event: unknown) => void) => {
          const id = nextCallback++;
          callbacks.set(id, callback);
          return id;
        },
      },
    });
  }, {
    origin,
    token,
    frame: options.frame,
    answers: { ...nativeDefaults, ...options.native },
    pending: options.pending ?? false,
  });
}

/** Open the shared app the way the Desktop host serves it: native globals, then the fixtures. */
export async function openDesktop(page: Page, options: DesktopOptions = {}): Promise<FakeApi> {
  await installHost(page, options);
  return openApp(page, {
    ...options,
    overrides: { ...desktopFixtures, ...options.overrides },
    apiOrigin: origin,
  });
}

/** The native commands the page has issued so far, optionally only those named `command`. */
export async function nativeCalls(page: Page, command?: string): Promise<NativeCall[]> {
  const calls = await page.evaluate(() => (window as unknown as { __nativeCalls: NativeCall[] }).__nativeCalls);
  return command ? calls.filter((call) => call.command === command) : calls;
}

/** Change what a native command answers from now on. */
export async function answerNative(page: Page, command: string, value: unknown) {
  await page.evaluate(([command, value]) => {
    (window as unknown as { __nativeAnswers: Answers }).__nativeAnswers[command as string] = value;
  }, [command, value] as const);
}
