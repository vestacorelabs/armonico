# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

This page applies once the SignPath Foundation application is approved. Until then the Windows files are published unsigned; [windows.md](windows.md#smartscreen-and-code-signing) describes what that means.

## What is signed

Only the files built from this repository by its release workflow, [windows-release.yml](../.github/workflows/windows-release.yml), on GitHub-hosted runners:

- `Armonico.exe`, the Windows program, inside the installer and the portable ZIP
- `Armonico-Setup-<version>-x64.exe` and `Armonico-Setup-<version>-arm64.exe`, the installers

Every signed file carries the product name Armonico, the company name Vesta Core Labs and the version of the release, which is the version in the [VERSION](../VERSION) file.

Third-party parts included in the program, such as the Python runtime of the lesson engine, are included as their authors released them and are not signed by this project. [NOTICE](../NOTICE) lists them.

Two Microsoft runtimes are used but not included: the Microsoft Visual C++ runtime, which the lesson engine's Python takes from Windows, and the Microsoft Edge WebView2 Runtime, which shows the lesson window. When either is missing, the installer downloads Microsoft's own installer for it from Microsoft and runs it.

## Team and roles

| Role | Who |
|---|---|
| Authors (may change the source without further review) | [Vesta Core Labs](https://github.com/vestacorelabs) |
| Reviewers (review changes from anyone else, such as pull requests) | [Vesta Core Labs](https://github.com/vestacorelabs) |
| Approvers (approve every signing request) | [Vesta Core Labs](https://github.com/vestacorelabs) |

Every member uses multi-factor authentication for GitHub and for SignPath. Each release is signed only after a manual approval in SignPath.

## Privacy

Armonico sends information over the network only in the cases below, and only as configured:

- **Update check:** once a day, a request to the GitHub API for the latest release of vestacorelabs/armonico. It carries the request itself and the program name and version (User-Agent). It can be turned off (`update_auto=0`, see [windows.md](windows.md#updates)).
- **WebView2 Runtime and Visual C++ runtime:** when one is missing, the installer downloads Microsoft's installer for it from Microsoft.
- **MQTT, Home Assistant and Telegram:** only to the broker, the Home Assistant and the Telegram bot the user sets up.
- **Song search:** only when the user searches, to the archives listed in [sources.md](sources.md).

Telegram, Home Assistant, GitHub and Microsoft handle that traffic under their own privacy policies.

## Reporting

A signed file that does not come from this repository, or that behaves differently from what is described here, is reported as described in [SECURITY.md](../SECURITY.md).
