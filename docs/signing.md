# Signing the Windows files (SignPath Foundation)

The steps for getting the Windows files of Armonico code-signed for free by the SignPath Foundation, and for switching signing on in the release workflow. Until the last step is done, releases are built and published unsigned, and the workflow skips its signing steps by itself.

Sources: [signpath.org](https://signpath.org/), the [conditions](https://signpath.org/terms), the [application form](https://signpath.org/apply), and the [GitHub integration](https://about.signpath.io/documentation/trusted-build-systems/github).

## 1. Before applying

The Foundation checks the project against its conditions. What it asks for, and where Armonico stands:

| Condition | Armonico |
|---|---|
| An OSI-approved license for all of it, no proprietary parts | MIT ([LICENSE](../LICENSE)). The third-party parts and their licenses are in [NOTICE](../NOTICE). No WebView2 SDK file is shipped: the lesson window loads the WebView2 Runtime, which is part of Windows, with its own open-source loader (`windows/EdgeView.vb`). The Visual C++ runtime is not shipped either |
| Already released, and maintained | At least one release with the Windows files published unsigned, from the release workflow |
| The download page describes what the program does | The README and [windows.md](windows.md) |
| A "Code signing policy" link on the home page and the download page, with the sentence "Free code signing provided by SignPath.io, certificate by SignPath Foundation", the team roles, and a privacy statement | [code-signing-policy.md](code-signing-policy.md), linked from the README. The release notes of each release can link to it too |
| Changes to the system are announced | The installer lists what it does (start with Windows, desktop shortcut, the WebView2 Runtime and the Visual C++ runtime when missing) |
| An uninstaller that removes the program | The installer's uninstaller, which removes everything ([windows.md](windows.md#uninstall)) |
| Multi-factor authentication for everyone with access | GitHub: Settings, Password and authentication. SignPath: set up after approval |
| Builds verifiable from the source, on GitHub-hosted runners | [windows-release.yml](../.github/workflows/windows-release.yml) runs on `ubuntu-latest` and `windows-latest` only |
| Product name and version in the file metadata, the same for every file of a release | "Armonico", "Vesta Core Labs" and the VERSION number, set by ArmonicoWin.vbproj and armonico.iss |

## 2. The application

At [signpath.org/apply](https://signpath.org/apply). What to enter:

- **Repository:** `https://github.com/vestacorelabs/armonico`
- **License:** MIT, with a link to the LICENSE file
- **Download page:** `https://github.com/vestacorelabs/armonico/releases`
- **Description**, for example:

  > Armonico connects a USB MIDI keyboard to a smart home: songs and an alarm played on the real keys, shortcuts made of a few notes, piano lessons, Home Assistant over MQTT and a Telegram bot. It runs on Linux and on Windows. The Windows build is a VB.NET (.NET 10) desktop program with an embedded Python lesson engine, published as an Inno Setup installer (x64 and arm64) and a portable ZIP. All of it is built by GitHub Actions from the public repository (.github/workflows/windows-release.yml). Files to sign: Armonico.exe and Armonico-Setup-<version>-<arch>.exe.

- **Contact:** an email address that is read, since the review continues by email.

The Foundation may come back with questions. After approval it sends the onboarding instructions.

## 3. Setting up SignPath after approval

In the SignPath web app ([app.signpath.io](https://app.signpath.io/)):

1. **Organization.** Note the organization ID (Settings of the organization).
2. **GitHub as a trusted build system.** Add the predefined "GitHub.com" trusted build system to the organization and link it to the project below. This is what lets SignPath accept artifacts from GitHub Actions and check where they came from.
3. **Project** with the slug `armonico`, linked to the repository `vestacorelabs/armonico`.
4. **Artifact configurations** (the names are what the workflow uses). GitHub hands every artifact over as a ZIP, so both start with `<zip-file>`:

   `exe`, for Armonico.exe:

   ```xml
   <?xml version="1.0" encoding="utf-8"?>
   <artifact-configuration xmlns="http://signpath.io/artifact-configuration/v1">
     <zip-file>
       <pe-file path="Armonico.exe" product-name="Armonico" product-version="${version}">
         <authenticode-sign />
       </pe-file>
     </zip-file>
   </artifact-configuration>
   ```

   `installer`, for the Inno Setup installer:

   ```xml
   <?xml version="1.0" encoding="utf-8"?>
   <artifact-configuration xmlns="http://signpath.io/artifact-configuration/v1">
     <zip-file>
       <pe-file path="Armonico-Setup-*.exe" product-name="Armonico">
         <authenticode-sign />
       </pe-file>
     </zip-file>
   </artifact-configuration>
   ```

   The Foundation requires the product name and version to be enforced as metadata restrictions; the onboarding says which form it wants (the attributes above, or a restriction in the policy). `${version}` is filled by a parameter of the signing request; until it is added to the workflow, the version restriction is set in the SignPath project instead.

5. **Signing policy** with the slug `release-signing`, using the Foundation's certificate, with manual approval by the approver for every request.
6. **API token.** A CI user (Users, Add CI user) with the Submitter role on the project and the policy. Its API token is the secret below.

## 4. Switching it on in GitHub

In the repository, Settings, Secrets and variables, Actions:

| Kind | Name | Value |
|---|---|---|
| Secret | `SIGNPATH_API_TOKEN` | The CI user's API token |
| Variable | `SIGNPATH_ORGANIZATION_ID` | The organization ID |

From the next release on, the workflow does this for each processor:

1. publishes Armonico.exe and uploads it as an artifact;
2. sends a signing request for it (`exe`) and waits; the approver approves it in SignPath (email or the web app);
3. builds the installer around the signed Armonico.exe, so the portable ZIP and the installer both carry it;
4. sends the installer (`installer`) and waits for the second approval.

The release then carries signed files, and `SHA256SUMS-windows.txt` describes the signed versions.

Two things the signature does not cover: the uninstaller (`unins000.exe`) that Inno Setup writes at install time is not signed, and the Python runtime inside the lesson engine keeps the signature Python's own release has.

## 5. After the first signed release

- The README and the release notes link to [code-signing-policy.md](code-signing-policy.md), which has to stay accurate: the team table changes when someone joins.
- SmartScreen still warns about a new certificate until enough people have run the signed files; the warning fades over days or weeks without anything to do.
- The section [SmartScreen and code signing](windows.md#smartscreen-and-code-signing) in windows.md is then updated to say the files are signed.
