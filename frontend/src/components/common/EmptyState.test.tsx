import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";

import EmptyState from "./EmptyState";

describe("EmptyState", () => {
  it("renders the title and description", () => {
    render(
      <EmptyState title="Nothing here" description="Upload a file to get started." />,
    );
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
    expect(screen.getByText("Upload a file to get started.")).toBeInTheDocument();
  });

  it("renders without a description", () => {
    render(<EmptyState title="Empty" />);
    expect(screen.getByText("Empty")).toBeInTheDocument();
  });
});
