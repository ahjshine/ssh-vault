import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

const servers = [
	{
		name: "atlas-prod",
		host: "atlas.example",
		environment: "Production",
		tag: "Web",
		connected: true,
	},
	{
		name: "beacon-stage",
		host: "beacon.example",
		environment: "Staging",
		tag: "API",
		connected: false,
	},
	{
		name: "lunar-dev",
		host: "lunar.example",
		environment: "Development",
		tag: "Build",
		connected: false,
	},
	{
		name: "relay-edge",
		host: "relay.example",
		environment: "Production",
		tag: "Gateway",
		connected: false,
	},
] as const;

const desktopNav: [IconName, string][] = [
	["home", "Overview"],
	["server", "Servers"],
	["star", "Favorites"],
	["terminal", "Sessions"],
	["folder", "File transfers"],
	["forward", "Port forwarding"],
];

export function ArtFrame({
	children,
	caption,
	variant = "detail",
}: {
	children: ReactNode;
	caption: string;
	variant?: "hero" | "detail" | "vault";
}) {
	return (
		<figure className={`art-figure art-figure-${variant}`}>
			<div className={`art-stage art-stage-${variant}`} aria-hidden="true">
				{children}
			</div>
			<figcaption>{caption}</figcaption>
		</figure>
	);
}

function WindowBar({ title, icon }: { title: string; icon: IconName }) {
	return (
		<div className="window-bar">
			<span className="window-title">
				<Icon name={icon} />
				{title}
			</span>
			<span className="window-controls">
				<Icon name="minimize" />
				<Icon name="maximize" />
				<Icon name="close" />
			</span>
		</div>
	);
}

export function ServerWindow({ full = false }: { full?: boolean }) {
	return (
		<div className={`app-window${full ? " app-window-full" : ""}`}>
			<WindowBar title="SSH Vault" icon="vault" />
			<div className="app-columns">
				<div className="app-sidebar">
					<span className="app-sidebar-label">Workspace</span>
					{desktopNav.map(([icon, name]) => (
						<div
							className={
								name === "Servers" ? "app-nav-item is-selected" : "app-nav-item"
							}
							key={name}
						>
							<Icon name={icon} />
							<span>{name}</span>
						</div>
					))}
					<div className="app-nav-item app-lock">
						<Icon name="lock" />
						<span>Lock vault</span>
					</div>
				</div>
				<div className="app-main">
					<div className="app-heading">
						<div>
							<strong>Servers</strong>
							<p>Manage your saved connections</p>
						</div>
						<span className="app-add">
							<Icon name="plus" />
							Add server
						</span>
					</div>
					<div className="app-filters">
						<span className="app-search">
							<Icon name="search" />
							Search servers
						</span>
						<span className="app-filter">
							Environment <Icon name="chevron" />
						</span>
						<span className="app-filter app-tag-filter">
							Tags <Icon name="chevron" />
						</span>
					</div>
					<div className="app-table">
						<div className="app-row app-table-head">
							<span>Server</span>
							<span>Environment</span>
							<span>Tag</span>
						</div>
						{servers.map(({ name, host, environment, tag, connected }) => (
							<div
								className={connected ? "app-row app-row-selected" : "app-row"}
								key={name}
							>
								<span className="app-host">
									<span className="app-host-icon">
										<Icon name="server" />
									</span>
									<span>
										<strong>{name}</strong>
										<small>{host}</small>
									</span>
								</span>
								<span>
									<span className={`env env-${environment.toLowerCase()}`}>
										{environment}
									</span>
								</span>
								<span className="app-tag">{tag}</span>
							</div>
						))}
					</div>
				</div>
			</div>
			<div className="app-status">
				<span className="status-dot" />
				Vault unlocked <span>4 servers</span>
			</div>
		</div>
	);
}

export function TerminalWindow({ overlay = false }: { overlay?: boolean }) {
	return (
		<div
			className={
				overlay ? "terminal-window terminal-overlay" : "terminal-window"
			}
		>
			<WindowBar title="Sessions" icon="terminal" />
			<div className="terminal-tabs">
				<span>
					<span className="status-dot" />
					atlas-prod
				</span>
				<span>beacon-stage</span>
			</div>
			<div className="terminal-screen">
				<span className="terminal-note">Connected to atlas.example</span>
				<span>
					<b>ops@atlas</b> <i>~</i> $ pwd
				</span>
				<span>/home/ops</span>
				<span>
					<b>ops@atlas</b> <i>~</i> $ ls
				</span>
				<span className="terminal-files">
					logs&nbsp;&nbsp; releases&nbsp;&nbsp; shared
				</span>
				<span>
					<b>ops@atlas</b> <i>~</i> $ <span className="terminal-cursor" />
				</span>
			</div>
			<div className="terminal-status">
				<span className="status-dot" />
				Connected <span>SSH</span>
			</div>
		</div>
	);
}

export function TransferWindow() {
	return (
		<div className="transfer-window">
			<WindowBar title="File transfers" icon="folder" />
			<div className="transfer-panes">
				<div>
					<strong>This PC</strong>
					<span>Projects</span>
					<span>
						<Icon name="folder" />
						build
					</span>
					<span>
						<Icon name="file" />
						notes.txt
					</span>
					<span>
						<Icon name="file" />
						release.zip
					</span>
				</div>
				<div>
					<strong>atlas-prod</strong>
					<span>/srv/releases</span>
					<span>
						<Icon name="folder" />
						archive
					</span>
					<span>
						<Icon name="file" />
						manifest.json
					</span>
					<span>
						<Icon name="file" />
						release.zip
					</span>
				</div>
			</div>
			<div className="transfer-progress">
				<Icon name="check" />
				<span>release.zip</span>
				<strong>Complete</strong>
			</div>
		</div>
	);
}

export function TunnelDiagram() {
	return (
		<div className="tunnel-diagram">
			<div className="tunnel-nodes">
				<span>
					<Icon name="monitor" />
					This PC
				</span>
				<span>
					<Icon name="server" />
					Jump host
				</span>
				<span>
					<Icon name="server" />
					Target server
				</span>
			</div>
			<div className="tunnel-connection">
				<Icon name="lock" /> SSH connection
			</div>
			<div className="tunnel-types">
				<span>Local</span>
				<span>Remote</span>
				<span>Dynamic (SOCKS)</span>
			</div>
		</div>
	);
}

export function VaultDiagram() {
	return (
		<div className="vault-diagram">
			<div className="vault-plate">
				<div className="vault-plate-inner">
					<Icon name="lock" />
				</div>
			</div>
			<div className="vault-diagram-steps">
				<span>
					<Icon name="key" />
					<span>
						Master password<strong>Argon2id</strong>
					</span>
				</span>
				<span>
					<Icon name="shield" />
					<span>
						Stored credentials<strong>AES-256-GCM</strong>
					</span>
				</span>
			</div>
		</div>
	);
}
