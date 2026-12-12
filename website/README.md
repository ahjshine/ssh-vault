# SSH Vault website

[Live site](https://ahjshine.github.io/ssh-vault/) · [Product evidence](docs/source-ledger.md) · [Implementation and verification](docs/implementation-report.md)

The website is an Astro static site. React components render to HTML at build time and share their markup with Storybook. The public page loads two small scripts for appearance, mobile navigation, and deep links to verification instructions. Theme tokens live in `src/styles/tokens.css`. The server, terminal, and transfer illustrations use synthetic hostnames under the reserved `.example` domain.

## Develop

Use Node.js 22.23.4 or newer. From the repository root, run the commands below.

```sh
cd website
npm ci --ignore-scripts
npm run dev
```

Open `http://localhost:4321/ssh-vault/`. The same project path is used for the static preview and the deployed site.

```sh
npm run typecheck
npm run lint
npm run build
npm audit
npm run preview
```

Install Playwright Chromium with `npx playwright install chromium`. Keep the preview running and run `npm test` in a second terminal. Set `PLAYWRIGHT_CHANNEL=chrome` to use an existing Chrome installation.

```sh
npm run storybook
npm run build:storybook
npm run test:storybook
```

The Storybook test expects the development server at port 6006. It also works against the static Storybook output served at that port. Storybook is for development and stays outside the Pages branch.

## Update release links

Update `src/content/release.ts` after the installer and checksum file are public on GitHub Releases. Verify the published SHA-256 against the actual setup executable and confirm the public URLs work without signing in. Keep the unsigned-build disclosure accurate. Set `release` to `undefined` if you need to show the release-status state without a download link.

To verify that a build uses the exact public asset, run the website tests with `WINDOWS_INSTALLER_URL` set to its direct release URL.

## Publish to GitHub Pages

GitHub Pages serves the root of the `gh-pages` branch at `https://ahjshine.github.io/ssh-vault/`. Build from the website directory, then sync `dist/` to a dedicated checkout of the publishing branch. The sync command replaces old generated site files in that checkout.

```sh
npm run build
git clone --branch gh-pages --single-branch https://github.com/ahjshine/ssh-vault.git ../ssh-vault-pages
rsync -a --delete --exclude='/.git' dist/ ../ssh-vault-pages/
git -C ../ssh-vault-pages status --short
git -C ../ssh-vault-pages add -A
git -C ../ssh-vault-pages commit -m "Update SSH Vault website"
git -C ../ssh-vault-pages push origin gh-pages
```

For later publishes, reuse the dedicated checkout and pull the current publishing branch before syncing. Check **Actions → pages build and deployment**, then open the site and test the download button once the deployment succeeds. The Pages hostname and base path are configured in `astro.config.mjs` and `src/content/product.ts`.

## Assets

The logo treatment, diagrams, and social image were made for SSH Vault. Inter is distributed under the SIL Open Font License. Its license is included in `public/inter-license.txt`.
