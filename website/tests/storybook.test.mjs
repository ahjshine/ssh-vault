import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import axe from "axe-core";
import { chromium } from "playwright";

const host = process.env.STORYBOOK_URL ?? "http://127.0.0.1:6006/";
let browser;

before(async () => {
	const channel = process.env.PLAYWRIGHT_CHANNEL;
	browser = await chromium.launch(channel ? { channel } : {});
});
after(async () => browser?.close());

test("Storybook renders each component without browser errors or axe A/AA violations", async () => {
	const stories = [
		["header", "header"],
		["download-cta", "a.button"],
		["product-window", "figure"],
		["feature", "article"],
		["security", "section"],
		["download", "section"],
		["installer-unavailable", "section"],
		["questions", ".faq-list"],
		["footer", "footer"],
	];
	for (const [id, selector] of stories) {
		const page = await browser.newPage({
			viewport: { width: 390, height: 850 },
			colorScheme: "dark",
		});
		try {
			const pageErrors = [];
			page.on("pageerror", (error) => pageErrors.push(error.message));
			const story = new URL(
				`iframe.html?id=ssh-vault--${id}&viewMode=story`,
				host,
			);
			assert.equal((await page.goto(story.href))?.status(), 200);
			await page.locator(selector).first().waitFor();
			if (id === "installer-unavailable") {
				assert.ok(
					await page
						.getByText("A public installer is not listed yet.")
						.isVisible(),
				);
				assert.equal(await page.locator('a[href$=".exe"]').count(), 0);
			}
			if (id === "questions") {
				await page.getByText("What does the vault encrypt?").click();
				assert.ok(await page.getByText("See the security model.").isVisible());
			}
			await page.evaluate(axe.source);
			const results = await page.evaluate(() =>
				window.axe.run({
					runOnly: {
						type: "tag",
						values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"],
					},
				}),
			);
			assert.deepEqual(
				results.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
				[],
				id,
			);
			assert.deepEqual(pageErrors, [], id);
		} finally {
			await page.close();
		}
	}
});
