import react from "@astrojs/react";
import { defineConfig } from "astro/config";

export default defineConfig({
	site: "https://ahjshine.github.io",
	base: "/ssh-vault",
	trailingSlash: "always",
	integrations: [react()],
	build: { inlineStylesheets: "never" },
});
