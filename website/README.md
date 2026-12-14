# SSH Vault website

[Live site](https://getsshvault.github.io/) · [Product evidence](docs/source-ledger.md) · [Implementation and verification](docs/implementation-report.md)

This directory holds the earlier Astro website. The public SSH Manager site uses a separate build. React components render to HTML at build time and share their markup with Storybook. The public page uses small local scripts for appearance, mobile navigation, verification links, and the hero animation controls. Theme tokens live in `src/styles/tokens.css`. The server, terminal, and transfer illustrations use synthetic hostnames under the reserved `.example` domain.

## Develop

Use Node.js 22.23.4 or newer. From the repository root, run the commands below.

```sh
cd website
npm ci --ignore-scripts
npm run dev
```

Open `http://localhost:4321/`. The same project path is used for the static preview and the deployed site.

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

## Publishing

[The live GitHub Pages repository](https://github.com/getsshvault/getsshvault.github.io) now serves the SSH Manager site, including the SSH Vault upgrade page, original downloads, configuration generator and Windows guides. Its root also contains the Search Console verification file. Preserve these files and routes when updating the live site.

This Astro project can still be built and tested independently with the instructions above. The Windows packages are hosted on [GitHub Releases](https://github.com/ahjshine/ssh-vault/releases/latest).

## Assets

The logo treatment, diagrams, social image, and dithered gradients were made for SSH Vault. The [artwork notes](docs/artwork.md) include the source image prompts. Inter is distributed under the SIL Open Font License. Its license is included in `public/inter-license.txt`.

## Hero motion

The 13-second sequence is authored in `src/styles/motion.css`. The headline and the three product examples are HTML elements. CSS animates opacity and transforms. The small script in `public/hero.js` handles play, pause, and the reduced-motion preference.
