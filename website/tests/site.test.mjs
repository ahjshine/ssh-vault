import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import axe from "axe-core";
import { chromium } from "playwright";

const base = new URL(process.env.SITE_URL ?? "http://127.0.0.1:4321/");
const expectedCanonical =
	process.env.SITE_CANONICAL ?? "https://getsshvault.github.io/";
const releaseOrigin =
	"https://github.com/ahjshine/ssh-vault/releases/download/";
const expectedInstaller = process.env.WINDOWS_INSTALLER_URL;
let browser;

before(async () => {
	const channel = process.env.PLAYWRIGHT_CHANNEL;
	browser = await chromium.launch(channel ? { channel } : {});
});
after(async () => browser?.close());

test("page renders across five widths, both themes, with only first-party assets", async () => {
	for (const width of [320, 390, 768, 1024, 1440]) {
		for (const colorScheme of ["light", "dark"]) {
			const page = await browser.newPage({
				viewport: { width, height: 890 },
				colorScheme,
				reducedMotion: "reduce",
			});
			try {
				const diagnostics = [];
				page.on("pageerror", (error) => diagnostics.push(error.message));
				page.on("console", (event) => {
					if (event.type() === "error") diagnostics.push(event.text());
				});
				page.on("requestfailed", (request) => diagnostics.push(request.url()));
				page.on("request", (request) => {
					if (!request.url().startsWith(base.origin))
						diagnostics.push(`Unexpected request to ${request.url()}`);
				});
				page.on("response", (response) => {
					if (response.status() >= 400)
						diagnostics.push(`${response.status()} ${response.url()}`);
				});
				assert.equal((await page.goto(base.href))?.status(), 200);
				assert.match(await page.title(), /SSH client for Windows/);
				assert.equal(await page.locator("h1").count(), 1);
				assert.ok(
					await page
						.getByRole("heading", { name: "Your servers. One local vault." })
						.isVisible(),
				);
				const layout = await page.evaluate(async () => {
					await document.fonts.ready;
					return {
						width: document.documentElement.scrollWidth,
						viewport: window.innerWidth,
						fontLoaded:
							document.fonts.check('700 32px "Inter Variable"') &&
							[...document.fonts].some((font) => font.status === "loaded"),
						missingHashes: [...document.querySelectorAll('a[href^="#"]')]
							.map((a) => a.hash.slice(1))
							.filter((hash) => !document.getElementById(hash)),
					};
				});
				assert.ok(
					layout.width <= layout.viewport,
					`Overflow at ${width}px in ${colorScheme}`,
				);
				assert.equal(layout.fontLoaded, true);
				assert.deepEqual(layout.missingHashes, []);
				assert.deepEqual(diagnostics, []);
			} finally {
				await page.close();
			}
		}
	}
});

test("keyboard opens and dismisses the mobile menu and expands an FAQ", async () => {
	const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
	try {
		await page.goto(base.href);
		await page.keyboard.press("Tab");
		assert.equal(
			await page.evaluate(() => document.activeElement.textContent.trim()),
			"Skip to main content",
		);
		const summary = page.locator("[data-mobile-menu] summary");
		await summary.focus();
		await page.keyboard.press("Enter");
		assert.equal(
			await page.locator("[data-mobile-menu]").getAttribute("open"),
			"",
		);
		await page.keyboard.press("Tab");
		assert.equal(
			await page.evaluate(() => document.activeElement.textContent),
			"Features",
		);
		await page.keyboard.press("Escape");
		assert.equal(
			await page.locator("[data-mobile-menu]").getAttribute("open"),
			null,
		);
		assert.ok(
			await summary.evaluate((element) => document.activeElement === element),
		);
		await page.keyboard.press("Enter");
		await page
			.getByRole("navigation", { name: "Mobile" })
			.getByText("FAQ")
			.click();
		assert.ok(page.url().endsWith("#faq"));
		assert.equal(
			await page.locator("[data-mobile-menu]").getAttribute("open"),
			null,
		);
		assert.ok(
			await page
				.locator("#faq")
				.evaluate((element) => document.activeElement === element),
		);
		const question = page.getByText(
			"Will locking the vault disconnect my sessions?",
		);
		await question.locator("..").focus();
		await page.keyboard.press("Enter");
		await page
			.getByText("Existing SSH sessions and port forwards stay connected.", {
				exact: false,
			})
			.waitFor();
		await page.keyboard.press("Space");
		assert.equal(await question.locator("../..").getAttribute("open"), null);
	} finally {
		await page.close();
	}
});

test("appearance honors the system and persists an explicit light or dark choice", async () => {
	const page = await browser.newPage({ colorScheme: "dark" });
	try {
		await page.goto(base.href);
		const select = page.getByRole("combobox", { name: "Appearance" });
		await select.waitFor();
		assert.equal(await select.inputValue(), "system");
		const systemDark = await page
			.locator("body")
			.evaluate((e) => getComputedStyle(e).backgroundColor);
		await select.selectOption("light");
		const systemLight = await page
			.locator("body")
			.evaluate((e) => getComputedStyle(e).backgroundColor);
		assert.notEqual(systemLight, systemDark);
		await page.reload();
		assert.equal(await select.inputValue(), "light");
		assert.equal(
			await page.locator("html").getAttribute("data-theme"),
			"light",
		);
		await select.selectOption("dark");
		await page.emulateMedia({ colorScheme: "light" });
		assert.equal(
			await page
				.locator("body")
				.evaluate((e) => getComputedStyle(e).backgroundColor),
			systemDark,
		);
		await select.selectOption("system");
		assert.equal(await page.locator("html").getAttribute("data-theme"), null);
		assert.equal(
			await page
				.locator("body")
				.evaluate((e) => getComputedStyle(e).backgroundColor),
			systemLight,
		);
		await page.emulateMedia({ colorScheme: "dark" });
		assert.equal(
			await page
				.locator("body")
				.evaluate((e) => getComputedStyle(e).backgroundColor),
			systemDark,
		);
	} finally {
		await page.close();
	}
});

test("content works without scripts and appearance works when storage is blocked", async () => {
	const noScripts = await browser.newPage({
		javaScriptEnabled: false,
		viewport: { width: 390, height: 844 },
	});
	const noStorage = await browser.newPage();
	try {
		await noScripts.goto(base.href);
		await noScripts.locator("[data-mobile-menu] summary").click();
		assert.ok(
			await noScripts.getByRole("navigation", { name: "Mobile" }).isVisible(),
		);
		await noScripts
			.getByText("Which versions of Windows are supported?")
			.click();
		assert.ok(
			await noScripts
				.getByText(
					"SSH Vault is a desktop app for 64-bit Windows 10 and Windows 11.",
				)
				.isVisible(),
		);
		await noStorage.addInitScript(() => {
			Object.defineProperty(window, "localStorage", {
				get() {
					throw new Error("Storage blocked");
				},
			});
		});
		await noStorage.goto(base.href);
		await noStorage
			.getByRole("combobox", { name: "Appearance" })
			.selectOption("dark");
		assert.equal(
			await noStorage.locator("html").getAttribute("data-theme"),
			"dark",
		);
	} finally {
		await noScripts.close();
		await noStorage.close();
	}
});

test("the native hero plays, pauses, and respects reduced motion", async () => {
	const page = await browser.newPage({
		viewport: { width: 390, height: 844 },
		colorScheme: "dark",
		reducedMotion: "reduce",
	});
	try {
		await page.goto(base.href);
		const motion = page.locator("[data-hero-motion]");
		assert.equal(await motion.getAttribute("data-motion"), null);
		assert.equal(
			await motion.locator("h1").evaluate((el) => getComputedStyle(el).opacity),
			"1",
		);
		assert.equal(
			await page.locator("video, .hero-emblem, .hero-meta").count(),
			0,
		);

		await page.getByRole("button", { name: "Play hero animation" }).click();
		assert.equal(await motion.getAttribute("data-motion"), "running");
		const keyframes = await motion.evaluate((el) =>
			el
				.getAnimations({ subtree: true })
				.flatMap((animation) => animation.effect.getKeyframes()),
		);
		assert.ok(keyframes.length > 0);
		for (const frame of keyframes) {
			assert.ok(
				Object.keys(frame).every((property) =>
					[
						"transform",
						"opacity",
						"offset",
						"computedOffset",
						"easing",
						"composite",
					].includes(property),
				),
			);
		}

		await page.getByRole("button", { name: "Pause hero animation" }).click();
		assert.equal(await motion.getAttribute("data-motion"), "paused");
		await page.waitForFunction(() =>
			document
				.querySelector("[data-hero-motion]")
				.getAnimations({ subtree: true })
				.every((animation) => animation.playState === "paused"),
		);
		await page
			.getByRole("combobox", { name: "Appearance" })
			.selectOption("light");
		assert.equal(await motion.getAttribute("data-motion"), "paused");

		await page.emulateMedia({ reducedMotion: "no-preference" });
		await page.locator('[data-hero-motion][data-motion="running"]').waitFor();
		await page.emulateMedia({ reducedMotion: "reduce" });
		await page.locator("[data-hero-motion]:not([data-motion])").waitFor();
		assert.equal(
			await motion.locator("h1").evaluate((el) => getComputedStyle(el).opacity),
			"1",
		);
	} finally {
		await page.close();
	}
});

test("download buttons resolve to one installer when published and expose its checksum", async () => {
	const page = await browser.newPage();
	try {
		await page.goto(base.href);
		const cta = page
			.getByRole("link", { name: "Download for Windows" })
			.first();
		const installer = (await cta.count())
			? await cta.getAttribute("href")
			: null;
		if (expectedInstaller) assert.equal(installer, expectedInstaller);
		if (installer) {
			assert.ok(
				installer.startsWith(releaseOrigin) && installer.endsWith(".exe"),
			);
			assert.equal(await page.locator(`a[href="${installer}"]`).count(), 3);
			await page.getByRole("link", { name: "Verify SHA-256" }).click();
			await page.locator("#verify-download[open]").waitFor();
			assert.match(
				await page.locator(".verify-hash").textContent(),
				/^[a-f0-9]{64}$/,
			);
			const schema = JSON.parse(
				await page.locator('script[type="application/ld+json"]').textContent(),
			);
			assert.equal(schema.downloadUrl, installer);
			assert.equal(
				await page.getByRole("link", { name: "SHA256SUMS.txt" }).count(),
				1,
			);
		} else {
			assert.ok(
				await page
					.getByText("A public installer is not listed yet.")
					.isVisible(),
			);
			assert.equal(await page.locator('a[href$=".exe"]').count(), 0);
		}
	} finally {
		await page.close();
	}
});

test("canonical, index files, and 404 navigation resolve under the Pages project base", async () => {
	const page = await browser.newPage();
	try {
		await page.goto(base.href);
		const canonical = await page
			.locator('link[rel="canonical"]')
			.getAttribute("href");
		assert.equal(canonical, expectedCanonical);
		for (const path of [
			"robots.txt",
			"sitemap.xml",
			"social-card.png",
			"vault.svg",
		]) {
			const response = await page.request.get(new URL(path, base).href);
			assert.equal(response.status(), 200, path);
		}
		const sitemap = await (
			await page.request.get(new URL("sitemap.xml", base).href)
		).text();
		assert.ok(sitemap.includes(`<loc>${expectedCanonical}</loc>`));
		await page.goto(new URL("404.html", base).href);
		assert.ok(
			await page.getByRole("heading", { name: "Page not found." }).isVisible(),
		);
		await page.getByRole("link", { name: "Back to SSH Vault" }).click();
		assert.equal(page.url(), base.href);
	} finally {
		await page.close();
	}
});

test("axe reports no WCAG A and AA violations at desktop and mobile in light and dark", async () => {
	for (const width of [390, 1440]) {
		for (const colorScheme of ["light", "dark"]) {
			const page = await browser.newPage({
				viewport: { width, height: 950 },
				colorScheme,
			});
			try {
				await page.goto(base.href);
				await page.evaluate(axe.source);
				if (width === 390)
					await page.locator("[data-mobile-menu] summary").click();
				await page
					.getByText("What does the vault encrypt?")
					.locator("../..")
					.evaluate((el) => {
						el.open = true;
					});
				const results = await page.evaluate(() =>
					window.axe.run({
						runOnly: {
							type: "tag",
							values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"],
						},
					}),
				);
				assert.deepEqual(
					results.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
					[],
					`${width}px, ${colorScheme}`,
				);
			} finally {
				await page.close();
			}
		}
	}
});
