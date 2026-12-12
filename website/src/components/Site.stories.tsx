import type { Meta, StoryObj } from "@storybook/react-vite";
import { release } from "../content/release";
import { ArtFrame, ServerWindow, TerminalWindow } from "./ProductArt";
import {
	DownloadSection,
	FAQ,
	FeatureChapter,
	SiteFooter,
	TrustSection,
} from "./Sections";
import { DownloadButton, SiteHeader } from "./SiteHeader";

const meta: Meta = { title: "SSH Vault" };
export default meta;
type Story = StoryObj;

export const Header: Story = { render: () => <SiteHeader release={release} /> };

export const DownloadCTA: Story = {
	parameters: { layout: "centered" },
	render: () => <DownloadButton release={release} />,
};

export const ProductWindow: Story = {
	render: () => (
		<div className="container">
			<ArtFrame caption="Illustrative UI · Example servers" variant="hero">
				<ServerWindow />
				<TerminalWindow overlay />
			</ArtFrame>
		</div>
	),
};

export const Feature: Story = {
	render: () => (
		<div className="container section">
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
				Keep sessions in tabs inside SSH Vault, or open them in Windows Terminal
				or PowerShell.
			</FeatureChapter>
		</div>
	),
};

export const Security: Story = { render: () => <TrustSection /> };
export const Download: Story = {
	render: () => <DownloadSection release={release} />,
};
export const InstallerUnavailable: Story = {
	render: () => <DownloadSection />,
};
export const Questions: Story = { render: () => <FAQ release={release} /> };
export const Footer: Story = { render: () => <SiteFooter release={release} /> };
