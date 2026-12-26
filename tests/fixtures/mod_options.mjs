// Runs zeroAiDSnapshot from the mod twice over an unchanged world and once after a technology
// starts, counting GetTemplateData calls. The cached options must survive the unchanged repeat
// and must be recomputed once the started research changes, because a tech completing unlocks
// units without changing the phase or the building classes.
//
//     node tests/fixtures/mod_options.mjs src/zeroaid/mod/zeroaid/gui/session/zeroaid.js

import { readFileSync } from "node:fs";
import vm from "node:vm";

const OWN = [
	{
		id: 1,
		position: { x: 0, z: 0 },
		identity: { classes: ["Structure", "CivCentre"] },
		builder: { entities: ["unit_infantry"] },
		trainer: { entities: ["unit_infantry"] },
		production: { queue: [] },
	},
	// Houses and markets train too, and sit idle by design: they are no "idle building".
	{
		id: 3,
		position: { x: 10, z: 0 },
		identity: { classes: ["Structure", "House"] },
		trainer: { entities: ["unit_woman"] },
		production: { queue: [] },
	},
	{ id: 2, identity: { classes: ["Unit", "Infantry"] }, builder: { entities: ["unit_infantry"] } },
];

function load(file) {
	const state = { research: {}, buildable: ["unit_infantry"], templateCalls: 0 };
	const sandbox = {
		g_IsNetworked: true,
		// Player 2 is a hard, aggressive Petra; player 3 an ally bot the snapshot must leave out.
		g_InitAttributes: { settings: { PlayerData: [
			{},
			{ Name: "me" },
			{ AI: "petra", AIDiff: 4, AIBehavior: "aggressive" },
			{ AI: "petra", AIDiff: 2, AIBehavior: "random" },
		] } },
		g_ViewedPlayer: 1,
		g_CivData: {},
		g_WorkerTypes: [],
		g_MilitaryTypes: [],
		Engine: {
			ConfigDB_GetValue: () => "",
			GuiInterfaceCall: (name, arg) => {
				switch (name) {
					case "GetPlayerEntities":
						return OWN.map(e => e.id);
					case "GetNonGaiaEntities":
						return [];
					case "FindIdleUnits":
						return [];
					case "GetAllBuildableEntities":
						return state.buildable;
					case "GetStartedResearch":
						return state.research;
					case "GetTemplateData":
						++state.templateCalls;
						return { name: { generic: arg.templateName }, cost: { food: 50 } };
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
					civ: "athen",
					phase: "village",
					isEnemy: [false, false, true, false],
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

const { sandbox, state } = load(process.argv[2]);
const snap = () => {
	const snapshot = sandbox.zeroAiDSnapshot();
	return { calls: state.templateCalls, build: Object.keys(snapshot.options.build), enemies: snapshot.enemies, idleTrainers: snapshot.idleTrainers };
};

const first = snap();
const repeat = snap();
state.research = { tech_loom: { progress: 0.5 } };
state.buildable = ["unit_infantry", "unit_archer"];
const afterTech = snap();
console.log(JSON.stringify({ first, repeat, afterTech }, null, 1));
