// Runs zeroAiDThreats from the mod over a fixed case matrix and prints the threat groups as JSON.
// The Python test compares the output to mod_threats.json, which was recorded from the linear scan
// the grid replaced: the grid must not change a single group, distance or tie-break.
//
//     node tests/fixtures/mod_threats.mjs src/zeroaid/mod/zeroaid/gui/session/zeroaid.js

import { readFileSync } from "node:fs";
import vm from "node:vm";

const RADIUS = 150;
const ME = { isEnemy: [false, false, true, true] };

const structure = (x, z, cls = "House") => ({
	position: { x, z },
	identity: { classes: ["Structure", cls] },
});
const unit = (x, z, player = 2, cls = "Infantry") => ({
	player,
	visibility: "visible",
	position: { x, z },
	identity: { classes: ["Unit", cls] },
});

const CASES = [
	["no structures", [], [unit(0, 0)]],
	["one in range", [structure(100, 0)], [unit(0, 0)]],
	["one out of range", [structure(200, 0)], [unit(0, 0)]],
	["exactly at the radius", [structure(RADIUS, 0)], [unit(0, 0)]],
	["just outside the radius", [structure(RADIUS + 0.001, 0)], [unit(0, 0)]],
	["negative coordinates", [structure(-100, -100)], [unit(-40, -40)]],
	["unit on a cell boundary", [structure(0, 0)], [unit(RADIUS, 0)]],
	["unit on a cell corner", [structure(0, 0)], [unit(RADIUS, RADIUS)]],
	["structure on a cell boundary", [structure(RADIUS, 0)], [unit(0, 0)]],
	["structure at minus the radius", [structure(-RADIUS, 0)], [unit(0, 0)]],
	["tie: later structure first", [structure(100, 0, "Barracks"), structure(-100, 0, "Tower")], [unit(0, 0)]],
	["tie: diagonal before axis", [structure(100, 100, "Barracks"), structure(100, 0, "Tower")], [unit(0, 0)]],
	["nearest wins over first", [structure(140, 0, "Barracks"), structure(20, 0, "Tower")], [unit(0, 0)]],
	["two players", [structure(50, 0)], [unit(0, 0, 2), unit(10, 0, 3)]],
	["two classes, one player", [structure(50, 0)], [unit(0, 0, 2, "Infantry"), unit(10, 0, 2, "Cavalry")]],
	["fogged units are dropped", [structure(50, 0)], [{ ...unit(0, 0), visibility: "fogged" }]],
];

function load(file, enemies) {
	const sandbox = {
		g_IsNetworked: true,
		g_ViewedPlayer: 1,
		g_CivData: {},
		g_WorkerTypes: [],
		g_MilitaryTypes: [],
		Engine: {
			ConfigDB_GetValue: () => "",
			GuiInterfaceCall: (name) => (name === "GetNonGaiaEntities" ? enemies : []),
		},
		GetEntityState: (entity) => entity,
		GetSimState: () => ({ timeElapsed: 0, players: [] }),
		GetTechnologyData: () => null,
		registerSimulationUpdateHandler: () => {},
		unregisterSimulationUpdateHandler: () => {},
		addChatMessage: () => {},
		warn: () => {},
		setTimeout: () => {},
	};
	vm.createContext(sandbox);
	vm.runInContext(readFileSync(file, "utf8"), sandbox, { filename: file });
	return sandbox;
}

const out = CASES.map(([name, structures, enemies]) => ({
	name,
	groups: load(process.argv[2], enemies).zeroAiDThreats(ME, structures),
}));
console.log(JSON.stringify(out, null, 1));
