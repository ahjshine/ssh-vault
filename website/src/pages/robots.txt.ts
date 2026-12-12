import type { APIContext } from "astro";

export function GET({ site }: APIContext) {
	const siteUrl = new URL(import.meta.env.BASE_URL, site);
	return new Response(
		`User-agent: *
Allow: /
Sitemap: ${new URL("sitemap.xml", siteUrl)}
`,
		{ headers: { "Content-Type": "text/plain; charset=utf-8" } },
	);
}
