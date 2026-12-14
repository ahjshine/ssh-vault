import { releaseListUrl, type WindowsRelease } from "./product";

const version = "2.4.0";
const tag = `v${version}`;
const assetBase = `${releaseListUrl}/download/${tag}`;
const installerName = "SSHVault-Setup-2.4.0.exe";
const portableName = "SSHVault-2.4.0-portable.zip";

export const release: WindowsRelease | undefined = {
	version,
	page: `${releaseListUrl}/tag/${tag}`,
	installer: {
		url: `${assetBase}/${installerName}`,
		name: installerName,
		size: "32.7 MiB",
		sha256: "bbd11c727c5b51faacd071d0b0c174355b48f6352f9ee1a7a1302b7383a73cf7",
	},
	portable: {
		url: `${assetBase}/${portableName}`,
		name: portableName,
		size: "51.0 MiB",
	},
	checksumUrl: `${assetBase}/SHA256SUMS.txt`,
};
