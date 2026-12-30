# Changelog

All notable changes to zeroAiD. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.1] - 2026-12-30

### Added

- `zeroaid -v` / `--version` prints the installed version.

## [0.2.0] - 2026-12-30

### Changed

- The talk key defaults to `Shift+S`. The default lives in the mod's `config/zeroaid.cfg`, so the game never writes it to `user.cfg`.
- `zeroaid init` asks on a terminal where the language model runs, for the model names, the API key's variable and whether to use voice, then validates the answers before writing the config. `--defaults` writes the template unchanged.
- The README is written for players; the installation guide has a "Providers and cost" section with one player's DeepSeek numbers.
### Fixed

- Version 0.1.0 set the talk key from JavaScript into the game's user namespace, which leaked `hotkey.zeroaid.talk = "Quote"` into `user.cfg` whenever the options page saved. `zeroaid install` now removes that line.

### Added

- Code of conduct, issue forms, a pull request template, and links to the 0 A.D. forum, source and lobby terms.

## [0.1.0] - 2026-12-29

First release: the 0 A.D. GUI mod, the file bridge, the strategic advisor with spoken and chat answers, the civ brief, the post-match review and the analytics hub.

[0.2.1]: https://github.com/maximiliancw/zeroAiD/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/maximiliancw/zeroAiD/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/maximiliancw/zeroAiD/releases/tag/v0.1.0
