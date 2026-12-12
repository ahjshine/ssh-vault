import { product, type WindowsRelease } from "../content/product";
import { Icon } from "./Icon";

const navigation = [
	["Features", "#features"],
	["Security", "#security"],
	["FAQ", "#faq"],
] as const;

export function Brand({ href = "#top" }: { href?: string }) {
	return (
		<a className="brand" href={href}>
			<span className="brand-mark">
				<Icon name="vault" />
			</span>
			<span>{product.name}</span>
		</a>
	);
}

export function DownloadButton({
	release,
	compact = false,
	fallback = "#download",
}: {
	release?: WindowsRelease;
	compact?: boolean;
	fallback?: string;
}) {
	return (
		<a
			className={
				compact
					? "button button-primary button-compact"
					: "button button-primary"
			}
			href={release?.installer.url ?? fallback}
		>
			{!compact && <Icon name={release ? "windows" : "right"} />}
			{release
				? compact
					? "Download"
					: "Download for Windows"
				: "View releases"}
			{compact && <Icon name={release ? "download" : "right"} />}
		</a>
	);
}

export function SiteHeader({
	release,
	home = "",
}: {
	release?: WindowsRelease;
	home?: string;
}) {
	return (
		<header className="site-header">
			<div className="container header-inner">
				<Brand href={`${home}#top`} />
				<nav className="desktop-nav" aria-label="Main">
					{navigation.map(([label, hash]) => (
						<a key={hash} href={`${home}${hash}`}>
							{label}
						</a>
					))}
				</nav>
				<div className="header-actions">
					<label className="appearance" data-theme-control hidden>
						<Icon name="monitor" />
						<select
							aria-label="Appearance"
							data-theme-select
							defaultValue="system"
						>
							<option value="system">System</option>
							<option value="light">Light</option>
							<option value="dark">Dark</option>
						</select>
						<Icon name="chevron" />
					</label>
					<DownloadButton
						release={release}
						compact
						fallback={`${home}#download`}
					/>
					<details className="mobile-menu" data-mobile-menu>
						<summary className="icon-button">
							<span className="menu-open-icon">
								<Icon name="menu" />
							</span>
							<span className="menu-close-icon">
								<Icon name="close" />
							</span>
							<span className="visually-hidden">Menu</span>
						</summary>
						<nav aria-label="Mobile">
							{navigation.map(([label, hash]) => (
								<a key={hash} href={`${home}${hash}`}>
									{label}
								</a>
							))}
							<a href={`${home}#download`}>Download and checksums</a>
						</nav>
					</details>
				</div>
			</div>
		</header>
	);
}
