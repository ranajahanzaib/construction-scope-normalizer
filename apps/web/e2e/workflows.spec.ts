import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("classifies permit descriptions and renders untrusted text as text", async ({
  page,
}) => {
  await page.goto("/");
  await page
    .locator("nav")
    .getByRole("link", { name: /Classification lab/ })
    .click();
  const description = page.locator(".input-pane textarea");
  await description.fill("Replace existing roof shingles");
  await page.getByRole("button", { name: /Normalize scope/ }).click();
  await expect(
    page.locator(".result-pane").getByText("envelope.roofing", { exact: true }),
  ).toBeVisible();
  await description.fill(
    "<img src=x onerror=alert(1)> replace existing roof shingles",
  );
  await page.getByRole("button", { name: /Normalize scope/ }).click();
  await expect(page.locator("img[src=x]")).toHaveCount(0);
});

test("filters permits and records an approved human review", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Review studio" }).click();
  await expect(
    page.getByRole("button", { name: /Replace existing roof/ }),
  ).toBeVisible();
  const search = page.getByRole("textbox", { name: "Search ingested permits" });
  await search.fill("bathroom renovation");
  await search.press("Enter");
  await expect(
    page.getByRole("button", { name: /bathroom renovation/ }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: /Replace existing roof/ }),
  ).toHaveCount(0);
  await page.getByLabel("REVIEWER IDENTIFIER").fill("browser-reviewer");
  await page.getByLabel("PRIMARY SCOPE").selectOption("renovation.tenant");
  await page.getByRole("button", { name: "Approve annotation" }).click();
  await expect(page.getByText(/Annotation approved/)).toBeVisible();
  await expect(page.getByText("APPROVED · browser-reviewer")).toBeVisible();
  await expect(
    page
      .locator(".review-description")
      .getByText("<img src=x onerror=alert(1)> bathroom renovation", {
        exact: true,
      }),
  ).toBeVisible();
  await expect(page.locator("img[src=x]")).toHaveCount(0);
});

test("keeps the mobile layout within the viewport and exposes accessible controls", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Toggle navigation" }).click();
  await expect(page.getByRole("link", { name: "Review studio" })).toBeVisible();
  await page.getByRole("button", { name: "Close navigation" }).click();
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width).toBeLessThanOrEqual(390);
  for (const theme of ["light", "dark"] as const) {
    await page.evaluate(
      (value) => localStorage.setItem("color-scheme", value),
      theme,
    );
    await page.reload();
    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    expect(results.violations).toEqual([]);
  }
});

test("explores the building layers and searches workspace sections", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.locator(".source-map")).toHaveAttribute(
    "data-ready",
    "true",
  );
  await page.getByRole("button", { name: /Systems/ }).click();
  await expect(page.getByRole("button", { name: /Systems/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.getByRole("button", { name: /Search workspace/ }).click();
  await page
    .getByPlaceholder("Search sections or permit descriptions…")
    .fill("Permit explorer");
  await page.getByRole("option", { name: /Permit explorer/ }).click();
  await expect(
    page.getByRole("heading", { name: "Permit explorer" }),
  ).toBeVisible();
});
