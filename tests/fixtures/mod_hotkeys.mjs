// Runs zeroAiDSnapshot against a fake game whose hotkeys are stored as scancodes (QWERTY
// positions) and whose keyboard is German. The mod must report the labels the player sees, so
// "Y" comes out as "Z" and "/" as "-", an unbound action is omitted, and a missing Engine API
// must not break the snapshot.
//
//     node tests/fixtures/mod_hotkeys.mjs src/zeroaid/mod/zeroaid/gui/session/zeroaid.js [broken]

import { readFileSync } from "node:fs";
import vm from "node:vm";

// A German QWERTZ keyboard: the scancode names stay QWERTY, the labels do not.
const GERMAN = {
	Y: "Z",
	Z: "Y",
	Slash: "-",
	Period: ".",
	NumDecimal: "Keypad .",
	Comma: ",",
	I: "I",
	H: "H",
	Ctrl: "Ctrl",
};
const HOTKEYS = {
	"session.backtowork": [["Y"]],
	// Two bindings: the game shows the shortest, so "." wins over "Keypad .".
	"selection.idleworker": [["Period"], ["NumDecimal"]],
	"selection.idlewarrior": [["Slash"]],
	// The game pushes the primary key first and the modifiers after: "Ctrl+H", not "H+Ctrl".
	"selection.idleonly": [["H", "Ctrl"]],
	// Unbound: the game reports an empty combination, not a missing entry.
	"session.stop": [[]],
	// Not one the advisor may name, and unbound as a missing entry.
	"session.kill": [],
};

const OWN = [{ id: 1, position: { x: 0, z: 0 }, identity: { classes: ["Structure", "CivCentre"] } }];

function load(file, broken) {
	const state = { broken };
	const sandbox = {
		g_IsNetworked: true,
		g_ViewedPlayer: 1,
		g_CivData: {},
		g_WorkerTypes: [],
		g_MilitaryTypes: [],
		Engine: {
			ConfigDB_GetValue: () => "",
			GetHotkeyMap: () => {
				if (state.broken)
					throw new Error("no such API");
				return HOTKEYS;
			},
			GetScancodeKeyNames: () => GERMAN,
			GuiInterfaceCall: (name, arg) => {
				switch (name) {
					case "GetPlayerEntities":
						return OWN.map(e => e.id);
					case "GetNonGaiaEntities":
					case "FindIdleUnits":
					case "GetAllBuildableEntities":
					case "GetStartedResearch":
						return [];
					case "GetTemplateData":
						return { name: { generic: arg.templateName }, cost: {} };
				}
				return [];
			},
			WriteJSONFile: () => {},
		},
		GetEntityState: id => OWN.find(e => e.id === id),
		GetSimState: () => ({
			timeElapsed: 0,
			players: {
				1: {
					civ: "germ",
					phase: "village",
					isEnemy: [],
					resourceCounts: {},
					popCount: 0,
					popLimit: 0,
					popMax: 0,
				},
			},
		}),
		GetTechnologyData: () => null,
		registerSimulationUpdateHandler: () => {},
		unregisterSimulationUpdateHandler: () => {},
		addChatMessage: () => {},
		warn: () => {},
		setTimeout: () => {},
	};
	vm.createContext(sandbox);
	vm.runInContext(readFileSync(file, "utf8"), sandbox, { filename: file });
	return { sandbox, state };
}

const { sandbox } = load(process.argv[2], process.argv[3] === "broken");
const first = sandbox.zeroAiDSnapshot();
// The hotkey editor is a child page: a rebind mid-match must show up on the next snapshot.
HOTKEYS["session.backtowork"] = [["Z"]];
const rebound = sandbox.zeroAiDSnapshot();
console.log(
	JSON.stringify({
		hotkeys: first.hotkeys,
		rebound: rebound.hotkeys,
		civ: first.civ,
	})
);
