import { describe, expect, it } from "vitest";

const english = import.meta.glob<{ default: Record<string, string> }>("./locales/en/*.ts", { eager: true });
const chinese = import.meta.glob<{ default: Record<string, string> }>("./locales/zh-CN/*.ts", { eager: true });
const areaOf = (path: string) => path.replace(/^.*\//, "").replace(/\.ts$/, "");
const params = (message: string) => [...message.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();

describe("message catalogs", () => {
  const areas = Object.entries(english).filter(([path]) => !path.endsWith("/index.ts"));

  it("never defines one key in two areas", () => {
    const owner = new Map<string, string>();
    for (const [path, module] of areas) {
      for (const key of Object.keys(module.default)) {
        expect(owner.get(key), `${key} is defined in ${owner.get(key)} and ${areaOf(path)}`).toBeUndefined();
        owner.set(key, areaOf(path));
      }
    }
  });

  it("prefixes every new area key with the area name", () => {
    for (const [path, module] of areas) {
      const area = areaOf(path);
      if (area === "legacy") continue;
      for (const key of Object.keys(module.default)) expect(key.startsWith(`${area}.`), key).toBe(true);
    }
  });

  it("translates every key with the same interpolation names", () => {
    for (const [path, module] of areas) {
      const translated = chinese[path.replace("/en/", "/zh-CN/")]?.default;
      expect(translated, `${areaOf(path)} has no zh-CN module`).toBeDefined();
      for (const [key, message] of Object.entries(module.default)) {
        expect(translated?.[key], `${key} is missing in zh-CN`).toBeTypeOf("string");
        expect(params(translated?.[key] ?? ""), key).toEqual(params(message));
      }
    }
  });
});
