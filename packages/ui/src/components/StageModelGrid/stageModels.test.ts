import { describe, expect, it } from "vitest";
import { operationGroup, routeThinking, routeWithModel, thinkingLevels } from "./stageModels";

const registered = {
  "ds/reasoner": { provider: "ds", model: "reasoner", thinking_levels: ["high", "custom", "off", "low"], thinking_value: "high" },
  "ds/chat": { provider: "ds", model: "chat", thinking_levels: [], thinking_value: null },
};

describe("stage model helpers", () => {
  it("groups operations by book phase", () => {
    expect(operationGroup("synopsis.book")).toBe("prepare");
    expect(operationGroup("glossary.align_history")).toBe("prepare");
    expect(operationGroup("glossary.extract")).toBe("translation");
    expect(operationGroup("autofix.fix")).toBe("review");
  });

  it("orders thinking levels and reads the effective level", () => {
    expect(thinkingLevels(registered, "ds/reasoner")).toEqual(["off", "low", "high", "custom"]);
    expect(thinkingLevels(registered, "ds/chat")).toEqual([]);
    expect(thinkingLevels(undefined, "ds/chat")).toEqual([]);
    expect(routeThinking({ model: "ds/reasoner" }, registered)).toBe("high");
    expect(routeThinking({ model: "ds/reasoner", thinking: "low" }, registered)).toBe("low");
  });

  it("promotes a fallback and clears a thinking override the new model cannot use", () => {
    const route = { model: "ds/reasoner", fallbacks: ["ds/chat", "x/y"], thinking: "high" };
    expect(routeWithModel(route, "ds/chat", [])).toEqual({ model: "ds/chat", fallbacks: ["x/y"], thinking: null });
    expect(routeWithModel({ model: "ds/chat", thinking: "low" }, "ds/reasoner", ["low", "high"])).toEqual({ model: "ds/reasoner", thinking: "low" });
  });
});
