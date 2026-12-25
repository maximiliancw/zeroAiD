// Runs zeroAiDChatLine on one line of each kind: the label and colour per kind, and the
// player's own brackets escaped rather than read as tags.
//
//     node tests/fixtures/mod_chat.mjs src/zeroaid/mod/zeroaid/gui/session/zeroaid.js

import { readFileSync } from "node:fs";
import vm from "node:vm";

const sandbox = {
	g_IsNetworked: true, // the mod registers nothing, the functions still load
	Engine: { ConfigDB_GetValue: () => "" },
	registerSimulationUpdateHandler: () => {},
	unregisterSimulationUpdateHandler: () => {},
	addChatMessage: () => {},
	// The game's escapeText: a backslash before "[" keeps it from opening a tag.
	escapeText: text => text.replace(/\\/g, "\\\\").replace(/\[/g, "\\["),
};
vm.createContext(sandbox);
vm.runInContext(readFileSync(process.argv[2], "utf8"), sandbox, { filename: process.argv[2] });

console.log(
	JSON.stringify({
		alert: sandbox.zeroAiDChatLine("alert", "Raiders at the farms."),
		tip: sandbox.zeroAiDChatLine("tip", "Build a Market now."),
		answer: sandbox.zeroAiDChatLine("answer", "Yes [sic], Your Highness."),
		unknown: sandbox.zeroAiDChatLine("brief", "Hail."),
	})
);
