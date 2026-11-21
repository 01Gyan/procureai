import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";

import MetricCard from "./MetricCard";

describe("MetricCard", () => {
  it("shows em-dash and 'No data yet' when value is absent", () => {
    render(<MetricCard label="Active projects" />);
    expect(screen.getByText("Active projects")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText("No data yet")).toBeInTheDocument();
  });

  it("renders the provided value and caption when present", () => {
    render(<MetricCard label="Active projects" value={3} caption="in flight" />);
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("in flight")).toBeInTheDocument();
  });
});
