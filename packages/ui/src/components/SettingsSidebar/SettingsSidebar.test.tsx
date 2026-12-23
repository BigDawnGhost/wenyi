import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { createTranslator } from "../../i18n/catalog";
import { configurePlatform, type PlatformServices } from "../../platform";
import { availableSettingsSections, resolveSettingsSection } from "./sections";
import { SettingsSidebar } from "./SettingsSidebar";

const t = createTranslator("en");

// Platform services are configured once per module; each case swaps the host capabilities in place.
const capabilities: Record<string, unknown> = {};
configurePlatform({
  preferences: { get: () => null, set: () => {}, subscribe: () => () => {} },
  capabilities,
} as unknown as PlatformServices);

function host(next: Record<string, unknown>) {
  for (const key of Object.keys(capabilities)) delete capabilities[key];
  Object.assign(capabilities, next);
}

describe("settings sections", () => {
  it("lists host sections only where the host supplies them", () => {
    host({});
    const web = availableSettingsSections(t, "en").map((entry) => entry.id);
    expect(web).toEqual(["general", "providers", "defaults", "workflow", "pdf", "advanced"]);
    expect(resolveSettingsSection("updates", availableSettingsSections(t, "en"))).toBe("general");

    const section = () => null;
    host({ diagnostics: { label: () => "Diagnostics", Section: section }, updates: { label: () => "About & updates", Section: section } });
    const desktop = availableSettingsSections(t, "en");
    expect(desktop.map((entry) => entry.id).slice(-2)).toEqual(["diagnostics", "updates"]);
    expect(desktop.at(-1)?.label).toBe("About & updates");
    expect(resolveSettingsSection("updates", desktop)).toBe("updates");
  });

  it("links every section, marks the open one and goes back from the foot", () => {
    host({});
    const onBack = vi.fn();
    render(<SettingsSidebar sections={availableSettingsSections(t, "en")} active="pdf" onBack={onBack} />);
    const nav = screen.getByRole("navigation", { name: "Settings navigation" });
    expect(within(nav).getByRole("link", { name: "PDF" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "General" })).toHaveAttribute("href", "#/settings");
    expect(within(nav).getByRole("link", { name: "Advanced" })).toHaveAttribute("href", "#/settings/advanced");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(onBack).toHaveBeenCalledTimes(1);
  });
});
