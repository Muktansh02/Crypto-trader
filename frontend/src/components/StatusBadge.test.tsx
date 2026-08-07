import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  it("renders the label text", () => {
    render(<StatusBadge label="connected" />);
    expect(screen.getByText("connected")).toBeTruthy();
  });

  it.each(["connected", "live", "true"])("treats %s as a good tone", (label) => {
    render(<StatusBadge label={label} />);
    const el = screen.getByText(label);
    expect(el.className).toContain("emerald");
  });

  it.each(["disconnected", "false", "invalid"])("treats %s as a bad tone", (label) => {
    render(<StatusBadge label={label} />);
    const el = screen.getByText(label);
    expect(el.className).toContain("rose");
  });

  it("treats stale as a warn tone", () => {
    render(<StatusBadge label="stale" />);
    const el = screen.getByText("stale");
    expect(el.className).toContain("amber");
  });

  it("falls back to neutral for unrecognized labels", () => {
    render(<StatusBadge label="unknown" />);
    const el = screen.getByText("unknown");
    expect(el.className).toContain("slate");
  });
});
