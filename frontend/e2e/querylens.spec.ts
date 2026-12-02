import { expect, test } from "@playwright/test";

test.describe.serial("QueryLens Phase 5 End-to-End Verification", () => {
  test("full auth, workspace isolation, RBAC, SQL analysis, and benchmarking flows", async ({
    browser,
    page,
  }) => {
    const runTag = `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    const userAEmail = `e2e.owner.${runTag}@example.com`;
    const userBEmail = `e2e.collab.${runTag}@example.com`;
    const password = "Strong!E2EPassword2026#";

    // 1. Protected routes must redirect unauthenticated users cleanly without flashing protected UI
    for (const protectedPath of [
      "/",
      "/workspace",
      "/history",
      "/saved-queries",
      "/benchmarks",
      "/connections",
      "/settings",
    ]) {
      await page.goto(protectedPath);
      await expect(page).toHaveURL(/\/login$/);
      await expect(page.getByRole("button", { name: /Sign In to QueryLens/i })).toBeVisible();
      await expect(page.getByText("Overview Dashboard")).not.toBeVisible();
    }

    // 2. Invalid login attempt displays consistent error without authenticating
    await page.getByPlaceholder("developer@company.com").fill(userAEmail);
    await page.getByPlaceholder("••••••••••••").fill("Wrong!Password999");
    await page.getByRole("button", { name: /Sign In to QueryLens/i }).click();
    await expect(page.getByRole("alert")).toContainText(/Invalid email or password/i);
    await expect(page).toHaveURL(/\/login$/);

    // 3. Register User A cleanly and land on Overview Dashboard
    await page.getByRole("link", { name: "Create Account" }).click();
    await expect(page).toHaveURL(/\/register$/);
    await page.getByPlaceholder("Alex Rivera").fill("Alice Owner");
    await page.getByPlaceholder("developer@company.com").fill(userAEmail);
    await page.getByPlaceholder("••••••••••••").fill(password);
    await page.getByRole("button", { name: /Create Account & Workspace/i }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByText("Overview Dashboard")).toBeVisible();
    await expect(page.getByText("All Systems Ready")).toBeVisible();
    await expect(page.getByLabel("Active Workspace")).toBeVisible();

    // 4. Logout revokes session and redirects to /login; protected route access is blocked
    await page.getByRole("button", { name: "Sign Out" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await page.goto("/workspace");
    await expect(page).toHaveURL(/\/login$/);

    // 5. Log back in as User A -> verify in-memory session survives reload via HttpOnly cookie refresh
    await page.getByPlaceholder("developer@company.com").fill(userAEmail);
    await page.getByPlaceholder("••••••••••••").fill(password);
    await page.getByRole("button", { name: /Sign In to QueryLens/i }).click();
    await expect(page).toHaveURL(/\/workspace$/);
    await expect(page.getByRole("heading", { name: "SQL Workspace" })).toBeVisible();

    await page.reload();
    await expect(page).toHaveURL(/\/workspace$/);
    await expect(page.getByRole("heading", { name: "SQL Workspace" })).toBeVisible();

    // 6. Create and switch to a dedicated workspace in Header
    const wsSelect = page.getByLabel("Active Workspace");
    const personalWsId = await wsSelect.inputValue();
    const teamWsName = `Platform Eng ${runTag}`;
    await page.getByRole("button", { name: "New Workspace" }).click();
    await page.getByLabel("New Workspace Name").fill(teamWsName);
    await page.getByRole("button", { name: "Create", exact: true }).click();
    await expect(wsSelect).toContainText(`${teamWsName} (OWNER)`);
    await expect(wsSelect).not.toHaveValue(personalWsId);
    const teamWsId = await wsSelect.inputValue();

    // 7. SQL Validation + PostgreSQL EXPLAIN Execution Plan + Recommendations
    await page.getByRole("button", { name: "Seq Scan + Sort" }).click();
    await page.getByRole("button", { name: "Validate" }).click();
    await expect(page.getByText("Valid PostgreSQL SELECT statement")).toBeVisible();

    await page.getByRole("button", { name: "Analyze" }).click();
    await expect(page.getByText("COMPLETED")).toBeVisible({ timeout: 25_000 });
    await expect(page.locator(".react-flow__node").first()).toBeVisible({ timeout: 15_000 });

    // Switch to Recommendations tab in SQL Workspace
    await page.getByRole("button", { name: /Recommendations \(/i }).click();
    await expect(page.getByText(/Index Scan|Sequential Scan|R1|R2/i).first()).toBeVisible();

    // Visit dedicated Execution Plan & Recommendations pages
    await page.getByRole("link", { name: "Execution Plan" }).click();
    await expect(page).toHaveURL(/\/plans$/);
    await expect(page.locator(".react-flow__node").first()).toBeVisible();

    await page.getByRole("link", { name: "Recommendations" }).click();
    await expect(page).toHaveURL(/\/recommendations$/);
    await expect(page.getByText(/R1|R2/).first()).toBeVisible();

    // 8. Query History displays analyzed query & Top-K ranking
    await page.getByRole("link", { name: "Query History" }).click();
    await expect(page).toHaveURL(/\/history$/);
    await expect(page.getByText(/Top-K Most Expensive Fingerprints/)).toBeVisible();
    await expect(
      page.getByText(/SELECT id, customer_id, total_cents, ordered_at FROM orders/i).first(),
    ).toBeVisible();

    // 9. Connections page tests live PostgreSQL readiness cleanly
    await page.getByRole("link", { name: "Connections" }).click();
    await expect(page).toHaveURL(/\/connections$/);
    await expect(page.getByText("Controlled Demo DB (querylens_demo)")).toBeVisible();
    await page.getByRole("button", { name: /Test Connection/i }).click();
    await expect(page.getByText("Status: healthy")).toBeVisible();

    // 10. Saved Queries create + edit + persistence
    await page.getByRole("link", { name: "Saved Queries" }).click();
    await expect(page).toHaveURL(/\/saved-queries$/);
    await page.getByRole("button", { name: /New Saved Query/i }).click();
    await page.getByPlaceholder(/Query title/i).fill("Confidential Query Alpha");
    await page.getByRole("button", { name: /Save Query/i }).click();
    await expect(page.getByText("Confidential Query Alpha")).toBeVisible();

    await page.getByRole("button", { name: "Edit", exact: true }).first().click();
    await page.getByLabel("Edit saved query title").fill("Confidential Query Alpha Edited");
    await page.getByRole("button", { name: /Update Query/i }).click();
    await expect(page.getByText("Confidential Query Alpha Edited")).toBeVisible();

    // 11. Benchmarks create + Planner Estimate display
    await page.getByRole("link", { name: "Benchmarks" }).click();
    await expect(page).toHaveURL(/\/benchmarks$/);
    await page.getByRole("button", { name: /New Benchmark/i }).click();
    await page.getByRole("button", { name: /Compare Plans/i }).click();
    await expect(page.getByText("Planner Estimate Only").first()).toBeVisible({ timeout: 20_000 });

    // 12. Second browser context for User B tests cross-workspace isolation & RBAC
    const contextB = await browser.newContext();
    const pageB = await contextB.newPage();
    try {
      await pageB.goto("/register");
      await pageB.getByPlaceholder("Alex Rivera").fill("Bob Colleague");
      await pageB.getByPlaceholder("developer@company.com").fill(userBEmail);
      await pageB.getByPlaceholder("••••••••••••").fill(password);
      await pageB.getByRole("button", { name: /Create Account & Workspace/i }).click();
      await expect(pageB).toHaveURL(/\/$/);

      // User B must NOT see User A's workspace or saved queries
      await expect(pageB.getByLabel("Active Workspace")).not.toContainText(teamWsName);
      await pageB.getByRole("link", { name: "Saved Queries" }).click();
      await expect(pageB.getByText("Confidential Query Alpha Edited")).not.toBeVisible();

      // Cross-workspace X-Workspace-Id API probe via browser refresh -> token rejected (403)
      const spoofStatus = await pageB.evaluate(async (targetWsId) => {
        const refreshRes = await fetch("/api/v1/auth/refresh", {
          method: "POST",
          credentials: "include",
        });
        const refreshJson = (await refreshRes.json()) as { access_token: string };
        const probeRes = await fetch("/api/v1/saved-queries", {
          credentials: "include",
          headers: {
            Authorization: `Bearer ${refreshJson.access_token}`,
            "X-Workspace-Id": targetWsId,
          },
        });
        return probeRes.status;
      }, teamWsId);
      expect(spoofStatus).toBe(403);

      // 13. User A invites User B as VIEWER via Settings -> Members UI
      await page.getByRole("link", { name: "Settings" }).click();
      await expect(page).toHaveURL(/\/settings$/);
      await page.getByPlaceholder("teammate@company.com").fill(userBEmail);
      await page.getByLabel("Invite Role").selectOption("viewer");
      await page.getByRole("button", { name: /Add Member/i }).click();
      await expect(page.getByText("Member added to workspace.")).toBeVisible();
      await expect(page.getByText(userBEmail)).toBeVisible();

      // 14. User B switches to shared workspace and hits VIEWER read-only UI restrictions
      await pageB.reload();
      const wsSelectB = pageB.getByLabel("Active Workspace");
      await expect(wsSelectB).toContainText(`${teamWsName} (VIEWER)`);
      await wsSelectB.selectOption(teamWsId);

      // Viewer sees User A's saved query but cannot create/edit/delete
      await expect(pageB.getByText("Confidential Query Alpha Edited")).toBeVisible();
      await expect(pageB.getByRole("button", { name: /New Saved Query/i })).toBeDisabled();
      await expect(pageB.getByRole("button", { name: "Edit", exact: true })).toHaveCount(0);

      // Viewer cannot submit analysis jobs in SQL Workspace
      await pageB.getByRole("link", { name: "SQL Workspace" }).click();
      await expect(pageB.getByRole("button", { name: "Analyze" })).toBeDisabled();
      await expect(pageB.getByRole("button", { name: "Validate" })).toBeEnabled();

      // Viewer sees read-only notice on Settings
      await pageB.getByRole("link", { name: "Settings" }).click();
      await expect(pageB.getByText(/Read-only settings view/i)).toBeVisible();
      await expect(pageB.getByRole("button", { name: /Add Member/i })).toHaveCount(0);

      // 15. User A promotes User B to MEMBER -> User B gains write access cleanly
      await page.getByLabel(`Role for ${userBEmail}`).selectOption("member");
      await expect(page.getByText("Member role updated.")).toBeVisible();

      await pageB.reload();
      await pageB.getByLabel("Active Workspace").selectOption(teamWsId);
      await expect(pageB.getByLabel("Active Workspace")).toContainText(`${teamWsName} (MEMBER)`);
      await pageB.getByRole("link", { name: "SQL Workspace" }).click();
      await expect(pageB.getByRole("button", { name: "Analyze" })).toBeEnabled();
    } finally {
      await contextB.close();
    }
  });
});
