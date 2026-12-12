import react from "@astrojs/react";
import { defineConfig } from "astro/config";

const publicUrl = new URL(
	process.env.SSH_VAULT_SITE_URL ?? "https://getsshvault.github.io/",
);

export default defineConfig({
	site: publicUrl.origin,
	base: publicUrl.pathname,
	trailingSlash: "always",
	integrations: [react()],
	build: { inlineStylesheets: "never" },
});
