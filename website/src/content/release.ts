import { releaseListUrl, type WindowsRelease } from "./product";

const version = "2.3.0";
const tag = `v${version}`;
const assetBase = `${releaseListUrl}/download/${tag}`;
const installerName = "SSHVault-Setup-2.3.0.exe";
const portableName = "SSHVault-2.3.0-portable.zip";

export const release: WindowsRelease | undefined = {
	version,
	page: `${releaseListUrl}/tag/${tag}`,
	installer: {
		url: `${assetBase}/${installerName}`,
		name: installerName,
		size: "32.7 MiB",
		sha256: "b685f1a038183f8b18ee31324912bfbee212d2c200933fb1d0bd2a86c64a44fc",
	},
	portable: {
		url: `${assetBase}/${portableName}`,
		name: portableName,
		size: "51.0 MiB",
	},
	checksumUrl: `${assetBase}/SHA256SUMS.txt`,
};
