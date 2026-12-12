# SSH Vault website implementation and verification

## Design reference

The Sitepeel endpoint supplied a ZIP containing the original stylesheet, layout, 16 section files and both SVG drawings. The ZIP and assembled reference remained in a private workspace. The website ships original layout code and illustrations. Only Inter was sourced for redistribution, through Fontsource under the SIL Open Font License. The four reference font URLs responded, and their files were used only by the reference render.

Chrome captured and measured [Copy Haste](https://www.copyhaste.app/) at 1440 and 390 CSS pixels in light and dark. The reference rendered its desktop hero at 96px and feature titles at 56px. At 390px, these were 40px and 32px. The layout export was assembled separately and rendered at both widths. SSH Vault uses a centered headline at 96px on desktop, flexible 42px–96px sizing, compact navigation, a warm neutral canvas, dense layered product art, and numbered FAQ rows. The hero makes room for a Windows download and checksum link. Section positions, artwork and interactions were adapted to this product.

| Original sections | SSH Vault treatment |
| --- | --- |
| 01 header | SSH Vault mark, three anchors, accessible appearance control and installer CTA |
| 02 hero | Windows support, installer, product description and layered illustration |
| 03 panel bar and 04 history | Windows-style title bar, search and server library |
| 05 text and 06 code | Saved server metadata and tabbed SSH terminal |
| 07 links and 08 files | Named hosts, terminal actions and SFTP |
| 09 media and 10 colors | Connection illustration, environment colors and text labels |
| 11 core feature chapters | Terminal, organization, SFTP, forwards and jump hosts |
| 12 worthy mentions | Tray, Quick Connect and terminal aliases |
| 13 privacy | Local credentials, encryption model and its limits |
| 14 pricing | Windows release with installer, portable build and integrity details |
| 15 FAQ | Native disclosure rows and GitHub Issues support link |
| 16 footer | Project documentation, licensing and Pages data collection |

Real app screenshots require a Windows capture with synthetic data. The frames and diagrams on this site are labeled illustrations.

## Workflow and tools

| Tool or practice | Use and evidence |
| --- | --- |
| [100x Engineer Skill](https://github.com/DeadInternetStudios/100x-engineer-skill) | Reviewed the core skill. Used the evidence ledger and bounded checks for release integrity, menu/FAQ states, theme persistence, and restricted storage. |
| [Ponytail](https://github.com/DietrichGebert/ponytail) | Reviewed the core skill. Used static rendering, native anchor links, disclosure and select controls. |
| [Storybook](https://storybook.js.org/docs/get-started/frameworks/react-vite) | Installed React/Vite Storybook and its accessibility addon. The test opens nine built stories. |
| Accessibility and SEO skills | Used keyboard browser checks and axe, and checked canonical, metadata, crawler files and public response behavior. |
| Optional animation, analytics and automated security tools | Native CSS covers motion. The site has no analytics, third-party scripts, backend, account system, or payment flows. An independent reviewer was not used. |

## Website checks

- `npm run build`, `npm run typecheck`, `npm run lint`, `npm audit`, `npm run build:storybook`, `npm test`, and `npm run test:storybook` were exercised using the lockfile. The `css-what` override resolves the build-time SVGO dependency advisories and was tested with a local SVG stylesheet. Storybook's own bundle-size warning applies to the private workbench.
- Browser smoke tests cover five widths from 320 to 1440 pixels in both themes, keyboard navigation, disclosure states, storage denial, reduced motion, no-script use, public download and checksum markup, canonical metadata, and project-path routing. Axe covered the desktop and mobile page in both themes, including expanded controls. It also covered nine component stories. Automated checks cover a subset of WCAG.
- The public site serves rendered HTML, one stylesheet, one local Inter font and two small local scripts on the initial visit. The site does not send secrets or personal data. GitHub Pages logging is disclosed in the footer.
- The production page uses a content security policy meta element and a strict referrer policy. GitHub supplies the HTTPS endpoint and controls response headers and cache behavior. There is no site-managed TLS termination or custom header configuration in the branch deployment.
- Manual follow-up coverage consists of Windows installer UI and uninstall, real app screenshot capture, and independent assistive technology testing.

## Download verification

The initial Windows workflow passed its tests but produced only the portable ZIP. The build script was corrected to find Inno Setup 6 or 7 and Chocolatey's compiler shim. The corrected packaging fails CI if the installer is missing. The desktop application code and installer definition were not modified. The first successful setup build is recorded in [GitHub Actions run 48941147943](https://github.com/ahjshine/ssh-vault/actions/runs/48941147943).

The tag build ran 100 Windows tests and produced the installer, portable ZIP and checksum manifest. Its draft-release step searched for files at the archive root although they were under `dist/`. The three verified assets were uploaded to the draft before publication. The outer Actions artifact matched the GitHub SHA-256 digest. [Tagged Windows build](https://github.com/ahjshine/ssh-vault/actions/runs/48941643129)

| Public release asset | Evidence |
| --- | --- |
| [Installer](https://github.com/ahjshine/ssh-vault/releases/download/v2.3.0/SSHVault-Setup-2.3.0.exe) | HTTP 200 with attachment filename. The full 34,286,658-byte response matched the CI installer and manifest. The installer PE has no Authenticode certificate table. |
| [Portable ZIP](https://github.com/ahjshine/ssh-vault/releases/download/v2.3.0/SSHVault-2.3.0-portable.zip) | HTTP 206 for a byte-range request. GitHub's digest matched the entire 53,425,836-byte CI asset. The bundled GUI and CLI executables are x64 and unsigned. |
| [Checksums](https://github.com/ahjshine/ssh-vault/releases/download/v2.3.0/SHA256SUMS.txt) | HTTP 200. The public manifest matched the CI file byte for byte. |

Installer SHA-256

```text
b685f1a038183f8b18ee31324912bfbee212d2c200933fb1d0bd2a86c64a44fc
```

## Live Pages deployment

The repository homepage points to [ahjshine.github.io/ssh-vault](https://ahjshine.github.io/ssh-vault/). GitHub Pages publishes the root of `gh-pages` over HTTPS, with HTTP redirected to HTTPS. The final Pages build serves commit `03b34a5`. [Pages deployment](https://github.com/ahjshine/ssh-vault/actions/runs/48942244008)

The live Chromium check opened the home page in both themes at 1440 and 390 pixels, with no failed requests. A click on the Windows CTA started an attachment named `SSHVault-Setup-2.3.0.exe`. All seven site scenarios passed on the production URL. Storybook built and all nine stories passed the component smoke and axe checks. The staged site passed a pattern scan for common token and private-key formats and a filename check for vault, key, and executable files.

Lighthouse 13.8.0 on the final Pages deployment reported 100 performance, 100 accessibility, 100 best practices and 92 SEO in both mobile and desktop lab runs. LCP was 0.9 s on mobile and 0.5 s on desktop. CLS was 0.020 and 0.002 respectively. The SEO check requested robots.txt at the origin root, which returned a GitHub 404. The project-level robots.txt and sitemap returned HTTP 200. Custom response headers remain under GitHub Pages control. These are lab measurements.
