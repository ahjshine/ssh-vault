import type { ReactNode } from "react";
import {
	product,
	releaseListUrl,
	type WindowsRelease,
} from "../content/product";
import { Icon, type IconName } from "./Icon";
import { DownloadButton, Brand } from "./SiteHeader";
import {
	ArtFrame,
	ServerWindow,
	TerminalWindow,
	TransferWindow,
	TunnelDiagram,
	VaultDiagram,
} from "./ProductArt";

export function Hero({ release }: { release?: WindowsRelease }) {
	return (
		<section className="hero container" aria-labelledby="hero-title">
			<div className="hero-intro">
				<div className="hero-motion" data-hero-motion>
					<h1 id="hero-title" className="hero-motion-title">
						Your servers.
						<br />
						One local vault.
					</h1>
					<div className="hero-motion-scenes" aria-hidden="true">
						<div className="hero-motion-scene">
							<span className="hero-motion-label">Saved connection</span>
							<span className="hero-motion-sample">atlas-prod</span>
							<span className="hero-motion-detail">atlas.example</span>
						</div>
						<div className="hero-motion-scene">
							<span className="hero-motion-label">SSH session connected</span>
							<code className="hero-motion-sample hero-motion-command">
								<b>ops@atlas</b>:~$
							</code>
							<span className="hero-motion-detail">SSH · port 22</span>
						</div>
						<div className="hero-motion-scene">
							<span className="hero-motion-label">SFTP transfer complete</span>
							<span className="hero-motion-sample">release.zip</span>
							<span className="hero-motion-detail">This PC → atlas-prod</span>
						</div>
					</div>
					<button
						type="button"
						className="hero-motion-toggle"
						aria-label="Play hero animation"
						data-hero-toggle
						hidden
					>
						<span className="hero-play-icon">
							<Icon name="play" />
						</span>
						<span className="hero-pause-icon">
							<Icon name="pause" />
						</span>
					</button>
				</div>
				<p>
					An SSH client for Windows with saved servers, a tabbed terminal, and
					an encrypted vault on your PC.
				</p>
				<div className="hero-actions">
					<DownloadButton release={release} />
					<a className="button button-quiet" href="#features">
						Explore features <Icon name="down" />
					</a>
				</div>
				{release && (
					<p className="hero-verify">
						Unsigned installer. <a href="#verify-download">Verify SHA-256</a>
					</p>
				)}
			</div>
			<ArtFrame caption="Illustrative UI · Example servers" variant="hero">
				<ServerWindow />
				<TerminalWindow overlay />
			</ArtFrame>
		</section>
	);
}

export function FeatureChapter({
	icon,
	label,
	title,
	children,
	media,
	className = "",
}: {
	icon: IconName;
	label: string;
	title: string;
	children: ReactNode;
	media: ReactNode;
	className?: string;
}) {
	return (
		<article className={`feature-chapter ${className}`}>
			<div className="chapter-copy">
				<span className="chapter-label">
					<Icon name={icon} />
					{label}
				</span>
				<h3>{title}</h3>
				<p>{children}</p>
			</div>
			{media}
		</article>
	);
}

export function Features() {
	return (
		<section className="container section features" aria-labelledby="features">
			<div className="section-intro">
				<h2 id="features" tabIndex={-1}>
					From saved server to shell.
				</h2>
				<p>Keep the tools you use on every SSH connection together.</p>
			</div>
			<FeatureChapter
				icon="terminal"
				label="Terminal"
				title="Pick a server. Open a shell."
				className="chapter-split"
				media={
					<ArtFrame caption="Illustrative UI · Integrated terminal">
						<TerminalWindow />
					</ArtFrame>
				}
			>
				Double-click a saved server to connect. Keep sessions in tabs inside SSH
				Vault, or open them in Windows Terminal or PowerShell with the Windows
				OpenSSH Client.
			</FeatureChapter>
			<FeatureChapter
				icon="server"
				label="Server library"
				title="Find the right host."
				className="chapter-wide"
				media={
					<ArtFrame caption="Illustrative UI · Server library">
						<ServerWindow full />
					</ArtFrame>
				}
			>
				Group servers by environment, filter by tag, and mark favorites. Bring
				in existing entries from CSV, TXT, JSON, or your SSH config, then edit
				several at once.
			</FeatureChapter>
			<div className="chapter-pair">
				<FeatureChapter
					icon="folder"
					label="SFTP"
					title="Move files both ways."
					media={
						<ArtFrame caption="Illustrative UI · File transfers">
							<TransferWindow />
						</ArtFrame>
					}
				>
					Browse files on your PC and the server side by side. Drag to upload or
					download and follow each transfer’s progress.
				</FeatureChapter>
				<FeatureChapter
					icon="forward"
					label="Port forwarding"
					title="Reach the next host."
					media={
						<ArtFrame caption="Illustration · Connection through a jump host">
							<TunnelDiagram />
						</ArtFrame>
					}
				>
					Save local, remote, or dynamic SOCKS forwards. Use a saved server as a
					jump host to reach a target behind it.
				</FeatureChapter>
			</div>
			<div className="quick-access">
				<h3>Quick access</h3>
				<div>
					<Icon name="bolt" />
					<strong>Global shortcut</strong>
					<p>
						Open Quick Connect with <kbd>Ctrl</kbd> + <kbd>Alt</kbd> +{" "}
						<kbd>S</kbd>.
					</p>
				</div>
				<div>
					<Icon name="star" />
					<strong>Windows tray</strong>
					<p>Reach favorite, recent, and active connections from the tray.</p>
				</div>
				<div>
					<Icon name="terminal" />
					<strong>Terminal aliases</strong>
					<p>
						Enable commands like <code>atlas-prod</code> to connect from a
						terminal.
					</p>
				</div>
			</div>
		</section>
	);
}

export function TrustSection() {
	return (
		<section className="security section" aria-labelledby="security">
			<div className="container">
				<div className="trust-layout">
					<div className="trust-copy">
						<span className="chapter-label">
							<Icon name="lock" />
							Local vault
						</span>
						<h2 id="security" tabIndex={-1}>
							Your credentials stay on your PC.
						</h2>
						<p>
							The desktop app runs without an account, cloud sync, or app
							telemetry. It encrypts saved passwords, private keys, and other
							sensitive fields. Connection metadata such as hostnames and tags
							can remain readable while locked.
						</p>
						<a className="text-link" href={product.security}>
							Read the security model <Icon name="external" />
						</a>
					</div>
					<ArtFrame
						caption="Illustration · Simplified vault encryption"
						variant="vault"
					>
						<VaultDiagram />
					</ArtFrame>
				</div>
				<div className="trust-points">
					<div>
						<Icon name="shield" />
						<h3>SSH host keys</h3>
						<p>Confirm new server keys and get warned when one changes.</p>
					</div>
					<div>
						<Icon name="lock" />
						<h3>Auto-lock</h3>
						<p>
							Lock the vault after inactivity or when Windows locks. Active
							connections stay open.
						</p>
					</div>
					<div>
						<Icon name="file" />
						<h3>Encrypted backups</h3>
						<p>
							Export a backup protected by a separate password. The activity log
							can flag edits within its chain.
						</p>
					</div>
				</div>
			</div>
		</section>
	);
}

export function DownloadSection({ release }: { release?: WindowsRelease }) {
	return (
		<section
			className="container section download-section"
			aria-labelledby="download"
		>
			<div className="download-panel">
				<div className="download-copy">
					<span className="download-mark">
						<Icon name="vault" />
					</span>
					<h2 id="download" tabIndex={-1}>
						Get SSH Vault.
					</h2>
					<p>{product.platform}</p>
					<a className="text-link" href={product.guide}>
						Read the user guide <Icon name="external" />
					</a>
				</div>
				<div className="release-panel">
					{release ? (
						<>
							<div className="release-heading">
								<h3>Windows installer</h3>
								<a href={release.page} className="version-label">
									v{release.version}
								</a>
							</div>
							<p className="release-metadata">
								{release.installer.name} · {release.installer.size}
							</p>
							<DownloadButton release={release} />
							<div className="release-links">
								{release.portable && (
									<a href={release.portable.url}>
										<Icon name="download" />
										Portable ZIP <span>({release.portable.size})</span>
									</a>
								)}
								<a href={release.checksumUrl}>
									<Icon name="file" />
									SHA256SUMS.txt
								</a>
							</div>
							<details className="verification" id="verify-download">
								<summary>
									Verify this download <Icon name="chevron" />
								</summary>
								<p>
									The installer is unsigned, so Windows SmartScreen may warn.
									Use the official GitHub release and compare the installer’s
									SHA-256 before running it.
								</p>
								<code className="verify-command">{`Get-FileHash .\\${release.installer.name} -Algorithm SHA256`}</code>
								<p>Expected SHA-256</p>
								<code className="verify-hash">{release.installer.sha256}</code>
							</details>
						</>
					) : (
						<>
							<h3>Windows releases</h3>
							<p>A public installer is not listed yet.</p>
							<a className="button button-primary" href={releaseListUrl}>
								View GitHub releases <Icon name="external" />
							</a>
						</>
					)}
				</div>
			</div>
		</section>
	);
}

export function FAQ({ release }: { release?: WindowsRelease }) {
	const questions = [
		[
			"Which versions of Windows are supported?",
			"SSH Vault is a desktop app for 64-bit Windows 10 and Windows 11.",
		],
		[
			"Do I need an account or an internet connection?",
			"There’s no SSH Vault account or cloud sync. Your vault is local. Connecting to a server still requires network access to that server.",
		],
		[
			"What does the vault encrypt?",
			<>
				The app uses Argon2id to derive a key from your master password.
				AES-256-GCM encrypts credentials and other sensitive fields. Hostnames,
				usernames, tags, and some settings remain readable. Memory wiping is
				best effort, and malware running as your Windows user may access secrets
				while the vault is unlocked.{" "}
				<a href={product.security}>See the security model.</a>
			</>,
		],
		[
			"Can I recover a forgotten master password?",
			"There’s no recovery for the vault password. You need it to unlock the vault. Windows Hello and the Windows PIN cannot unlock it. An exported backup can be restored with its own backup password.",
		],
		[
			"Will locking the vault disconnect my sessions?",
			"Existing SSH sessions and port forwards stay connected. Locking blocks new access to saved credentials until you unlock the vault.",
		],
		[
			"How can I verify the installer?",
			release ? (
				<>
					Download from <a href={release.page}>the GitHub release</a> and
					compare the installer’s SHA-256 with the published checksum. The
					installer is unsigned, so Windows may show a SmartScreen warning.{" "}
					<a href="#verify-download">See the verification command.</a>
				</>
			) : (
				<>
					Check the <a href={releaseListUrl}>GitHub releases page</a> for
					installer details and checksums.
				</>
			),
		],
		[
			"Can I run SSH Vault without installing it?",
			<>
				The portable build runs from an extracted folder and keeps its vault in
				a <code>data</code> folder next to <code>SSHVault.exe</code>.{" "}
				{release?.portable && (
					<a href={release.portable.url}>Download the portable ZIP.</a>
				)}
			</>,
		],
		[
			"What can I import?",
			"You can import CSV, TXT, JSON, OpenSSH config entries, or an SSH Vault backup. The app shows a preview before you import.",
		],
		[
			"When do I need the Windows OpenSSH Client?",
			"You need it for the optional external-terminal and command-alias flows. The integrated terminal uses the SSH client bundled with SSH Vault.",
		],
	] satisfies [string, ReactNode][];

	return (
		<section className="container section faq-section" aria-labelledby="faq">
			<div className="faq-intro">
				<h2 id="faq" tabIndex={-1}>
					FAQ
				</h2>
				<p>Have a bug to report or a feature to suggest?</p>
				<a className="text-link" href={product.issues}>
					Open a GitHub issue <Icon name="external" />
				</a>
			</div>
			<div className="faq-list">
				{questions.map(([question, answer], index) => (
					<details key={question}>
						<summary>
							<span className="faq-number" aria-hidden="true">
								{String(index + 1).padStart(2, "0")}
							</span>
							<span>{question}</span>
							<Icon name="plus" />
						</summary>
						<p>{answer}</p>
					</details>
				))}
			</div>
		</section>
	);
}

export function SiteFooter({
	home = "",
	release,
}: {
	home?: string;
	release?: WindowsRelease;
}) {
	return (
		<footer className="site-footer">
			<div className="container">
				<div className="footer-top">
					<div>
						<Brand href={`${home}#top`} />
						<p>A local-first SSH client for Windows.</p>
					</div>
					<nav aria-label="Product links">
						<a href={`${home}#features`}>Features</a>
						<a href={`${home}#security`}>Security</a>
						<a href={release?.page ?? releaseListUrl}>
							Releases <Icon name="external" />
						</a>
					</nav>
					<nav aria-label="Project links">
						<a href={product.source}>
							Source <Icon name="external" />
						</a>
						<a href={product.guide}>
							User guide <Icon name="external" />
						</a>
						<a href={product.license}>
							MIT license <Icon name="external" />
						</a>
					</nav>
				</div>
				<p className="footer-privacy">
					This site uses no analytics. Appearance is stored in your browser.
					GitHub Pages logs visitor IP addresses for security.{" "}
					<a href="https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection">
						GitHub Pages data collection
					</a>
				</p>
			</div>
		</footer>
	);
}
