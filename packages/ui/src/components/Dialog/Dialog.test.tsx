import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef, useState } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { configurePlatform, type PlatformServices } from "../../platform";
import { Button } from "../Button/Button";
import { Dialog } from "./Dialog";

beforeAll(() => {
  configurePlatform({
    preferences: { get: () => null, set: () => {}, subscribe: () => () => {} },
    capabilities: {},
  } as unknown as PlatformServices);
});

function Opener({ closeDisabled = false }: { closeDisabled?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button onClick={() => setOpen(true)}>Open</Button>
      {open ? (
        <Dialog open title="Title" description="Details" closeDisabled={closeDisabled} onClose={() => setOpen(false)}>
          <input aria-label="Field" />
        </Dialog>
      ) : null}
    </>
  );
}

describe("Dialog", () => {
  it("returns focus to the control that opened it", async () => {
    const user = userEvent.setup();
    render(<Opener />);
    const opener = screen.getByRole("button", { name: "Open" });
    await user.click(opener);
    expect(screen.getByText("Details")).toHaveAttribute("id");
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByText("Details")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it("ignores the close key and Escape while closing is disabled", async () => {
    const user = userEvent.setup();
    render(<Opener closeDisabled />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
    fireEvent(document.querySelector("dialog")!, new Event("cancel", { cancelable: true }));
    expect(screen.getByText("Details")).toBeInTheDocument();
  });

  it("hands a button ref to the underlying element", () => {
    const ref = createRef<HTMLButtonElement>();
    const onClick = vi.fn();
    render(<Button ref={ref} onClick={onClick}>Go</Button>);
    expect(ref.current).toBe(screen.getByRole("button", { name: "Go" }));
  });
});
