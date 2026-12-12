import { siteUrl } from "../content/product";

export function GET() {
  return new Response(`User-agent: *
Allow: /
Sitemap: ${new URL("sitemap.xml", siteUrl)}
`, { headers: { "Content-Type": "text/plain; charset=utf-8" } });
}
