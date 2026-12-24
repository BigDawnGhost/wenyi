import { fireEvent, render, screen } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { configurePlatform, type PlatformServices } from "../../platform";
import { StageModelGrid } from "./StageModelGrid";

beforeAll(() => {
  configurePlatform({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
    capabilities: {},
  } as unknown as PlatformServices);
});

const items = [
  { operation: "translation.body", model: "ds/reasoner", thinking: "high" },
  { operation: "review.scan", model: "" },
];
const models = [
  { value: "ds/reasoner", label: "ds / reasoner" },
  { value: "ds/chat", label: "ds / chat" },
];

describe("StageModelGrid", () => {
  it("shows selections as text when read-only", () => {
    render(<StageModelGrid items={items} models={models} thinkingLevels={() => ["low", "high"]} emptyText="none" />);
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getAllByText("ds / reasoner").length).toBeGreaterThan(0);
    expect(screen.getAllByText("No model").length).toBeGreaterThan(0);
    expect(screen.getByText("Thinking · high")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Model assignment overview" })).toHaveTextContent("2 operations");
  });

  it("offers models and thinking levels when editable", () => {
    const onChoose = vi.fn();
    const onThinking = vi.fn();
    render(
      <StageModelGrid
        items={items}
        models={models}
        onChoose={onChoose}
        thinkingLevels={(model) => (model === "ds/reasoner" ? ["low", "high"] : [])}
        onThinking={onThinking}
        emptyText="none"
      />,
    );
    const model = screen.getByRole("combobox", { name: "Translate chapters in batches model" });
    fireEvent.click(model);
    fireEvent.click(screen.getByRole("option", { name: "ds / chat" }));
    expect(onChoose).toHaveBeenCalledWith("translation.body", "ds/chat");

    fireEvent.click(screen.getByRole("combobox", { name: "Thinking effort: Translate chapters in batches" }));
    fireEvent.click(screen.getByRole("option", { name: "low" }));
    expect(onThinking).toHaveBeenCalledWith("translation.body", "low");
    // A tile without a selection offers the empty state first and no thinking select.
    expect(screen.queryByRole("combobox", { name: /^Thinking effort: Review/ })).toBeNull();
  });

  it("disables every control and shows the empty text without items", () => {
    const { rerender } = render(<StageModelGrid items={items} models={models} onChoose={() => undefined} disabled emptyText="none" />);
    for (const select of screen.getAllByRole("combobox")) expect(select).toBeDisabled();
    rerender(<StageModelGrid items={[]} models={models} emptyText="Nothing to route." />);
    expect(screen.getByText("Nothing to route.")).toBeInTheDocument();
  });
});
