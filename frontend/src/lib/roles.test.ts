import { describe, it, expect } from "vitest";

import { homeForRole, postLoginPath, workspaceForRole } from "./roles";

describe("roles", () => {
  it("maps each role to its workspace (strict match only)", () => {
    expect(homeForRole("platform_super_admin")).toBe("/admin");
    expect(homeForRole("support_coordination_admin")).toBe("/admin");
    expect(homeForRole("supplier_owner_admin")).toBe("/supplier");
    expect(homeForRole("supplier_quotation_user")).toBe("/supplier");
    expect(homeForRole("buyer_owner_admin")).toBe("/dashboard");
    expect(homeForRole("procurement_officer")).toBe("/dashboard");
    expect(homeForRole("buyer_approver")).toBe("/dashboard");
    expect(homeForRole(undefined)).toBe("/dashboard"); // V1 session
    expect(workspaceForRole("PLATFORM_SUPER_ADMIN")).toBe("buyer");
    expect(workspaceForRole("platform_super_admin ")).toBe("buyer");
  });

  it("returns to the original page only inside the user's own workspace", () => {
    expect(postLoginPath("procurement_officer", "/projects/abc")).toBe("/projects/abc");
    expect(postLoginPath("procurement_officer", "/admin/users")).toBe("/dashboard");
    expect(postLoginPath("platform_super_admin", "/admin/users")).toBe("/admin/users");
    expect(postLoginPath("platform_super_admin", "/projects")).toBe("/admin");
    expect(postLoginPath("supplier_owner_admin", "/dashboard")).toBe("/supplier");
    expect(postLoginPath("buyer_owner_admin", "/administrator")).toBe("/administrator");
  });

  it("never follows an off-site or auth-page redirect", () => {
    expect(postLoginPath("buyer_owner_admin", "//evil.example")).toBe("/dashboard");
    expect(postLoginPath("buyer_owner_admin", "/\\evil.example")).toBe("/dashboard");
    expect(postLoginPath("buyer_owner_admin", "https://evil.example")).toBe("/dashboard");
    expect(postLoginPath("buyer_owner_admin", "/login")).toBe("/dashboard");
    expect(postLoginPath("buyer_owner_admin", "/register/submitted")).toBe("/dashboard");
    expect(postLoginPath("buyer_owner_admin", null)).toBe("/dashboard");
  });
});
