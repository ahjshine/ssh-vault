export const siteUrl = "https://ahjshine.github.io/ssh-vault/";
export const githubUrl = "https://github.com/ahjshine/ssh-vault";
export const releaseListUrl = `${githubUrl}/releases`;
const docs = `${githubUrl}/blob/main/docs`;

export const product = {
	name: "SSH Vault",
	platform: "Windows 10 & 11 · x64",
	description:
		"SSH Vault is a Windows SSH client with saved connections, a tabbed terminal, SFTP and an encrypted credential vault on your PC.",
	source: githubUrl,
	guide: `${docs}/USER_GUIDE.md`,
	security: `${docs}/SECURITY.md`,
	limitations: `${docs}/KNOWN_LIMITATIONS.md`,
	issues: `${githubUrl}/issues`,
	license: `${githubUrl}/blob/main/LICENSE`,
} as const;

export type WindowsRelease = {
	version: string;
	page: string;
	installer: { url: string; name: string; size: string; sha256: string };
	portable?: { url: string; name: string; size: string };
	checksumUrl: string;
};
