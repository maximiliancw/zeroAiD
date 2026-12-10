// Runs zeroAiDSnapshot against a fake game data directory and prints the civTechs it reports.
// The filter must keep a tech whose requirements name the civ, at any nesting depth; drop one
// for another civ, one that names the civ only under "notciv", one without a tooltip and a
// duplicate; read the files once, from the technologies directory, recursively; and retry a
// scan that failed instead of pinning an empty list.
//
//     node tests/fixtures/mod_civtechs.mjs src/zeroaid/mod/zeroaid/gui/session/zeroaid.js [broken]

import { readFileSync } from "node:fs";
import vm from "node:vm";

const TECHS = {
	"simulation/data/technologies/civbonuses/cart_walls.json": {
		genericName: "Triple Walls",
		tooltip: "City Walls +200% health, but +100% build time and stone cost.",
		requirements: { civ: "cart" },
	},
	"simulation/data/technologies/civbonuses/cart_stone_01.json": {
		genericName: "Servants",
		tooltip: "Workers +25% stone gather rate.",
		requirements: { civ: "cart" },
	},
	"simulation/data/technologies/civbonuses/cart_stone_02.json": {
		genericName: "Servants",
		tooltip: "Workers +25% stone gather rate.",
		requirements: { civ: "cart" },
	},
	"simulation/data/technologies/colonization.json": {
		genericName: "Colonization",
		tooltip: "Civic Structures −25% build time and resource costs.",
		requirements: { all: [{ tech: "phase_town" }, { civ: "cart" }] },
	},
	"simulation/data/technologies/civbonuses/han_walls.json": {
		genericName: "Great Wall",
		tooltip: "City Walls +50% health.",
		requirements: { civ: "han" },
	},
	// The dominant real shape: "everyone but this civ". Must not match.
	"simulation/data/technologies/siege_attack.json": {
		genericName: "Siege Attack",
		tooltip: "Siege Weapons +20% attack damage.",
		requirements: { all: [{ tech: "phase_city" }, { notciv: "cart" }] },
	},
	"simulation/data/technologies/iron_plow.json": {
		genericName: "Iron Plow",
		tooltip: "Workers +20% grain gather rate.",
		requirements: { any: [{ notciv: "cart" }, { tech: "phase_city" }] },
	},
	// A phase advance has no tooltip, so the brief cannot use it.
	"simulation/data/technologies/phase_town_cart.json": {
		genericName: "Town Phase",
		requirements: { civ: "cart" },
	},
	"simulation/data/technologies/gather_farming_01.json": {
		genericName: "Farming",
		tooltip: "Workers +20% grain gather rate.",
		requirements: { tech: "phase_town" },
	},
};

const OWN = [{ id: 1, position: { x: 0, z: 0 }, identity: { classes: ["Structure", "CivCentre"] } }];

function load(file, broken) {
	const state = { reads: 0, listArgs: null, broken };
	const sandbox = {
		g_IsNetworked: true,
		g_ViewedPlayer: 1,
		g_CivData: { cart: { CivBonuses: [{ Name: "Triple Walls", Description: "prose" }] } },
		g_WorkerTypes: [],
		g_MilitaryTypes: [],
		Engine: {
			ConfigDB_GetValue: () => "",
			ListDirectoryFiles: (...args) => {
				state.listArgs = args;
				if (state.broken)
					throw new Error("no such API");
				return Object.keys(TECHS);
			},
			ReadJSONFile: path => {
				++state.reads;
				if (state.broken)
					return undefined;
				return TECHS[path];
			},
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
					civ: "cart",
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

const { sandbox, state } = load(process.argv[2], process.argv[3] === "broken");
const first = sandbox.zeroAiDSnapshot();
const afterFirst = state.reads;
// The engine recovers: a failed scan must be retried, not cached as "this civ has no techs".
state.broken = false;
const second = sandbox.zeroAiDSnapshot();
const afterSecond = state.reads;
const third = sandbox.zeroAiDSnapshot();
console.log(
	JSON.stringify({
		techs: first.civTechs,
		bonuses: first.civBonuses,
		civ: first.civ,
		time: first.time,
		listArgs: state.listArgs,
		reads: afterFirst,
		readsAfterRepeat: afterSecond,
		retried: second.civTechs,
		repeat: third.civTechs,
		readsAfterThird: state.reads,
	})
);
