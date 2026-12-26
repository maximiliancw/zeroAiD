# Security policy

## Supported versions

Only the latest release gets security fixes. If you run an older one, update first and check whether the problem is still there.

## Reporting a vulnerability

Please report it privately. Do not open a public issue.

Use GitHub's private vulnerability reporting: on the repository page open **Security**, then **Report a vulnerability**. This creates a private security advisory that only you and the maintainer can see.

Include what you found, the steps to reproduce it, the version and your operating system. Leave real API keys and personal data out of the report.

## What counts

zeroAiD is a local program with no server of its own. The parts that matter for security are:

- **Files from the game folder.** The advisor reads `state.json` and `talk.json` from the game's user-writable `moddata` folder. Any program running as the same user can write there. A crafted file that makes the advisor crash, run code or write outside its folders is in scope.
- **Data sent to endpoints you configure.** The advisor sends match text to the LLM endpoint and recorded audio to the speech-to-text endpoint, and it sends text to the text-to-speech endpoint. It sends nothing anywhere else. A bug that leaks data to another destination, or that leaks an API key into logs or files, is in scope. What an endpoint you chose does with the data is not.
- **The analytics hub.** `zeroaid hub` listens on `127.0.0.1` and has no authentication. It is meant for the local user only. A way to reach it from another machine or from a web page, or to make it write files, is in scope. Another local user of the same machine reaching it is a known limit.
- **The login service and config edits.** The files `zeroaid install` writes, and its edit of the game's `user.cfg`.

Out of scope: problems in 0 A.D. itself, in the LLM or speech services, or in a dependency (report those upstream), and attacks that need an attacker who already controls your account.

## What to expect

This is a hobby project with one maintainer. I will read your report and answer as soon as I can, but I do not promise a deadline. When a fix is ready, I will release it and credit you in the advisory if you want that.
