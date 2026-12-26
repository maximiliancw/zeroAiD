/**
 * zeroAiD: writes a fog-fair snapshot of the viewed player's game to
 * moddata/zeroaid/state.json for the zeroaid program, and shows lines from
 * moddata/zeroaid/advice.json as chat. Does nothing in multiplayer.
 */
var g_ZeroAiD = {
	"version": 1, // advice.json and talk.json
	"stateVersion": 4,
	"dir": "moddata/zeroaid/",
	"interval": 2000,
	"adviceInterval": 200,
	"threatRadius": 150,
	"match": Date.now(),
	"seq": 0,
	"lastWrite": 0,
	"lastAdvice": 0,
	"events": [],
	"eventSeq": 0,
	"adviceSession": null,
	"adviceSeq": 0,
	"adviceWarned": false,
	"talkSeq": 0,
	"last": null,
	"failed": false,
	"optionsKey": "",
	"options": { "build": {}, "train": {}, "oneOff": [] },
	"civTechs": {},
	"civTechsWarned": false,
	"keyNames": null,
	"dropped": { "fogged": 0, "hidden": 0 },
	"debug": Engine.ConfigDB_GetValue("user", "zeroaid.debug") === "true"
};

// Classes that name a unit or building, most specific first.
var g_ZeroAiDClasses = [
	"CivCentre", "Fortress", "Wonder", "Barracks", "Stable", "Range", "Arsenal", "Temple",
	"Market", "Forge", "Dock", "Tower", "Wall", "House", "Storehouse", "Farmstead", "Field", "Corral",
	"Siege", "Elephant", "Cavalry", "Champion", "Hero", "Infantry", "Ship", "FemaleCitizen",
	"Civilian", "Trader", "Worker", "Animal", "Structure", "Unit"
];

// Houses, markets, docks and temples train too, and sit idle by design: only these are worth a nag.
var g_ZeroAiDTrainers = ["CivCentre", "Barracks", "Stable", "Range"];

function zeroAiDClass(classes)
{
	return g_ZeroAiDClasses.find(c => classes.indexOf(c) != -1) || "Other";
}

function zeroAiDTime()
{
	return GetSimState().timeElapsed / 1000;
}

function zeroAiDWatch(type, toEvent)
{
	const original = g_NotificationsTypes[type];
	g_NotificationsTypes[type] = function(notification, player)
	{
		if (player == g_ViewedPlayer)
			try
			{
				const event = toEvent(notification); // null: not news for the advisor
				if (event)
				{
					event.type = type;
					event.time = zeroAiDTime();
					event.seq = ++g_ZeroAiD.eventSeq;
					g_ZeroAiD.events.push(event);
					if (g_ZeroAiD.events.length > 20)
						g_ZeroAiD.events.shift();
				}
			}
			catch (e)
			{
				warn("zeroAiD: " + e);
			}
		return original.call(this, notification, player);
	};
}

// Gaia (owner 0: a wolf biting a hunter) is no enemy strike.
function zeroAiDAttackEvent(n)
{
	return n.attacker ? {
		"target": zeroAiDClass(GetEntityState(n.target)?.identity?.classes || []),
		"attacker": n.attacker
	} : null;
}

// The non-zero costs of the four resources Python knows.
function zeroAiDCost(cost)
{
	const out = {};
	if (!cost)
		return out;
	for (const res of ["food", "wood", "stone", "metal"])
		if (cost[res])
			out[res] = cost[res];
	return out;
}

function zeroAiDOptions(own)
{
	// The raw interface call, not the session's GetTemplateData: that one translates names,
	// and the advisor's prompt is English.
	const oneOff = [];
	const entry = tpl => {
		const data = Engine.GuiInterfaceCall("GetTemplateData", { "templateName": tpl, "player": g_ViewedPlayer });
		const name = data && data.name && data.name.generic || tpl;
		// A hero or a wonder can be owned only once, so "you can afford it" is no reason to get it.
		// VisibleClasses carries both and survives the civ templates that rename the wonder.
		if ((data && data.visibleIdentityClasses || []).some(c => c == "Hero" || c == "Wonder"))
			oneOff.push(name);
		// ponytail: ignores technology cost modifiers, like the phase cost below.
		return [name, zeroAiDCost(data && data.cost)];
	};
	const unique = tpls => Object.fromEntries([...new Set(tpls)].map(entry));  // the digest sorts
	const builders = own.filter(s => s.builder).map(s => s.id);
	const build = builders.length ?
		Engine.GuiInterfaceCall("GetAllBuildableEntities", { "entities": builders }) : [];
	const train = [];
	for (const s of own)
		if (s.trainer)
			train.push(...s.trainer.entities);
	return {
		"build": unique(build),
		"train": unique(train),
		"oneOff": [...new Set(oneOff)]
	};
}

// The enemy bots as the match set them up: bot name, difficulty (0 sandbox to 5 very hard) and
// behavior. Petra's pace depends on them. Diplomacy can change, so the enemy filter runs each
// snapshot; the settings themselves are frozen for the match.
function zeroAiDEnemies(me)
{
	const out = [];
	try
	{
		const players = typeof g_InitAttributes != "undefined" && g_InitAttributes.settings &&
			g_InitAttributes.settings.PlayerData || [];
		for (let p = 1; p < players.length; ++p)
		{
			const pd = players[p];
			if (!pd || !pd.AI || !(me.isEnemy || [])[p])
				continue;
			out.push({ "player": p, "ai": pd.AI, "difficulty": pd.AIDiff, "behavior": pd.AIBehavior || "random" });
		}
	}
	catch (e)
	{
		warn("zeroAiD: enemies: " + e);
	}
	return out;
}

function zeroAiDNextPhase(own, me)
{
	const next = { "": "village", "village": "town", "town": "city" }[me.phase];
	if (!next)
		return null;
	for (const s of own)
		for (const tech of s.researcher ? s.researcher.technologies.flat() : [])
		{
			if (!tech || tech.indexOf("phase_" + next) != 0)
				continue;
			const data = GetTechnologyData(tech, me.civ);
			if (!data)
				continue;
			// Resources are not the only gate: the city phase wants three town structures first,
			// and the game's own research button asks the same question (selection_panels.js).
			const ready = Engine.GuiInterfaceCall("CheckTechnologyRequirements", { "tech": tech, "player": g_ViewedPlayer });
			// ponytail: ignores researcher cost multipliers; read techCostMultiplier if civs differ visibly.
			return { "name": next, "cost": zeroAiDCost(data.cost), "ready": !!ready, "needs": ready ? "" : (data.requirementsTooltip || "") };
		}
	return null;
}

// The technologies the installed game gives this civ, read once from its own data files, so the
// opening brief speaks the real effects instead of the civ's marketing prose. A missing Engine
// API or a malformed file yields no techs: the brief then falls back to the bonus texts rather
// than the snapshot failing.
function zeroAiDCivTechs(civ)
{
	if (civ in g_ZeroAiD.civTechs)
		return g_ZeroAiD.civTechs[civ];
	const techs = [];
	let ok = true;
	try
	{
		// Requirements nest: { "civ": "cart" }, { "all": [{ "tech": ... }, { "civ": ... }] }.
		const mentions = req => {
			if (Array.isArray(req))
				return req.some(mentions);
			if (!req || typeof req != "object")
				return false;
			return req.civ == civ || Object.values(req).some(mentions);
		};
		const seen = new Set();
		for (const file of Engine.ListDirectoryFiles("simulation/data/technologies/", "*.json", true))
		{
			let data;
			try
			{
				data = Engine.ReadJSONFile(file);
			}
			catch (e)
			{
				warn("zeroAiD: tech " + file + ": " + e);
				continue; // one unreadable file must not cost the rest of the tree
			}
			// A tech without a tooltip (e.g. a phase advance) says nothing the brief can use.
			if (!data || !data.tooltip || !mentions(data.requirements))
				continue;
			const name = data.genericName || file;
			const key = name + "|" + data.tooltip;
			if (seen.has(key))
				continue;
			seen.add(key);
			techs.push({ "name": name, "tooltip": data.tooltip });
		}
	}
	catch (e)
	{
		ok = false;
		if (!g_ZeroAiD.civTechsWarned)
			warn("zeroAiD: civ techs: " + e);
		g_ZeroAiD.civTechsWarned = true;
	}
	// Only a complete scan is cached: a failed one is retried on the next snapshot instead of
	// pinning an empty list for the rest of the match.
	if (ok)
		g_ZeroAiD.civTechs[civ] = techs;
	return techs;
}

// The keys the advisor may name, as the player's own keyboard labels them. The game stores its
// hotkeys as scancodes (positions on a classic QWERTY keyboard) and maps them to the layout, so
// "Y" is "Z" on a German keyboard and "/" is "-". The layout is cached; the bindings are not,
// because the hotkey editor opens as a child page and can rebind mid-match.
function zeroAiDHotkeys()
{
	const wanted = {
		"session.backtowork": "backtowork",
		"selection.idleworker": "idleworker",
		"selection.idlewarrior": "idlewarrior",
		"selection.idleonly": "idleonly",
		"session.stop": "stop"
	};
	const out = {};
	try
	{
		if (!g_ZeroAiD.keyNames)
			g_ZeroAiD.keyNames = Engine.GetScancodeKeyNames() || {};
		const names = g_ZeroAiD.keyNames;
		// The game shows the modifiers first and the shortest combination (gui/common/hotkeys.js).
		const special = key => ["Shift", "Alt", "Ctrl", "Super"].indexOf(key) == -1 ? key : " " + key;
		const label = combination => {
			const parts = combination.map(key => names[key]);
			// A key the game cannot name is a key the advisor must not name either.
			return parts.every(part => part) ? parts.sort((a, b) => special(a).localeCompare(special(b))).join("+") : null;
		};
		for (const action in wanted)
		{
			// An unbound hotkey arrives as an empty combination, not as a missing entry.
			const labels = (Engine.GetHotkeyMap() || {})[action] || [];
			const shown = labels.filter(combination => combination && combination.length).map(label).filter(Boolean);
			if (!shown.length)
				continue;
			shown.sort((a, b) => a.length - b.length || a.localeCompare(b));
			out[wanted[action]] = shown[0];
		}
	}
	catch (e)
	{
		warn("zeroAiD: hotkeys: " + e);
	}
	return out;
}

// Structures bucketed by a threatRadius-sized grid, so a threat scan costs O(enemies + buildings)
// instead of O(enemies × buildings). A cell is as wide as the threat radius, so anything within
// reach of a unit sits in its own cell or one of the eight around it. Cells hold indexes, so a
// tie between two structures still resolves to the one that comes first in `structures`.
function zeroAiDGrid(structures)
{
	const cells = new Map();
	for (let i = 0; i < structures.length; ++i)
	{
		const b = structures[i];
		if (!b.position)
			continue;
		const cx = Math.floor(b.position.x / g_ZeroAiD.threatRadius);
		const cz = Math.floor(b.position.z / g_ZeroAiD.threatRadius);
		let row = cells.get(cx);
		if (!row)
			cells.set(cx, row = new Map());
		const cell = row.get(cz);
		if (cell)
			cell.push(i);
		else
			row.set(cz, [i]);
	}
	return cells;
}

// The nearest structure within the threat radius, or null.
function zeroAiDNearest(structures, cells, position)
{
	const cx = Math.floor(position.x / g_ZeroAiD.threatRadius);
	const cz = Math.floor(position.z / g_ZeroAiD.threatRadius);
	let near = -1;
	let best = Infinity; // squared: only the minimum matters, so no square root per candidate
	for (let dx = -1; dx <= 1; ++dx)
		for (let dz = -1; dz <= 1; ++dz)
			for (const i of cells.get(cx + dx)?.get(cz + dz) || [])
			{
				const b = structures[i];
				const d = (position.x - b.position.x) ** 2 + (position.z - b.position.z) ** 2;
				if (d < best || (d === best && i < near)) // the lowest index wins a tie
				{
					near = i;
					best = d;
				}
			}
	if (near < 0)
		return null;
	const b = structures[near];
	// One hypot for the winner, so the reported distance and the radius test stay as they were.
	const dist = Math.hypot(position.x - b.position.x, position.z - b.position.z);
	return dist <= g_ZeroAiD.threatRadius ? { "near": b, "dist": dist } : null;
}

function zeroAiDThreats(me, structures)
{
	const groups = {};
	const cells = zeroAiDGrid(structures);
	g_ZeroAiD.dropped = { "fogged": 0, "hidden": 0 };
	for (const ent of Engine.GuiInterfaceCall("GetNonGaiaEntities"))
	{
		const s = GetEntityState(ent);
		if (!s || !me.isEnemy[s.player] || !s.identity || s.identity.classes.indexOf("Unit") == -1)
			continue;
		// The game's own "warrior" test (its idle-warrior hotkey): women, traders and fishing
		// boats walking past a house are no army.
		if (!g_MilitaryTypes.some(c => s.identity.classes.indexOf(c) != -1))
			continue;
		if (s.visibility != "visible" || !s.position)
		{
			if (s.visibility in g_ZeroAiD.dropped)
				++g_ZeroAiD.dropped[s.visibility];
			continue;
		}
		const found = zeroAiDNearest(structures, cells, s.position);
		if (!found)
			continue;
		// One group per enemy: an army is one army, however many of our buildings it passes.
		const group = groups[s.player] || (groups[s.player] = {
			"owner": s.player, "count": 0, "classes": {}, "near": null, "dist": Infinity
		});
		const cls = zeroAiDClass(s.identity.classes);
		++group.count;
		group.classes[cls] = (group.classes[cls] || 0) + 1;
		const dist = Math.round(found.dist);
		if (dist < group.dist) // the nearest unit names the army's place
		{
			group.near = zeroAiDClass(found.near.identity.classes);
			group.dist = dist;
		}
		if (g_ZeroAiD.debug)
			(group.visibility = group.visibility || []).push(s.visibility);
	}
	return Object.values(groups);
}

function zeroAiDSnapshot()
{
	const start = Date.now();
	const sim = GetSimState();
	const me = sim.players[g_ViewedPlayer];
	const own = Engine.GuiInterfaceCall("GetPlayerEntities").map(ent => GetEntityState(ent)).filter(s => s && s.identity);
	const units = {};
	const buildings = {};
	const foundations = {};
	const idleTrainers = {};
	const structures = [];
	for (const s of own)
	{
		const cls = zeroAiDClass(s.identity.classes);
		if (s.identity.classes.indexOf("Structure") != -1)
		{
			const counts = s.foundation ? foundations : buildings;
			counts[cls] = (counts[cls] || 0) + 1;
			if (s.foundation)
				continue;
			if (s.position)
				structures.push(s);
			// A trainer with an empty queue: an idle civic centre is a slow economy's first cause.
			if (g_ZeroAiDTrainers.indexOf(cls) != -1 && s.trainer && s.production && !s.production.queue.length)
				idleTrainers[cls] = (idleTrainers[cls] || 0) + 1;
		}
		else if (s.identity.classes.indexOf("Unit") != -1)
			units[cls] = (units[cls] || 0) + 1;
	}
	// A technology completing unlocks units and extends trainer lists without touching the phase
	// or the building classes, so the started research belongs in the key.
	const researching = Object.keys(Engine.GuiInterfaceCall("GetStartedResearch") || {}).sort();
	const optionsKey = me.phase + "|" + Object.keys(buildings).sort().join(",") + "|" + researching.join(",");
	if (optionsKey != g_ZeroAiD.optionsKey)
	{
		g_ZeroAiD.optionsKey = optionsKey;
		g_ZeroAiD.options = zeroAiDOptions(own);
	}
	const idle = classes => Engine.GuiInterfaceCall("FindIdleUnits", { "idleClasses": classes, "excludeUnits": [] }).length;
	const snapshot = {
		"v": g_ZeroAiD.stateVersion,
		"seq": ++g_ZeroAiD.seq,
		"time": sim.timeElapsed / 1000,
		"match": g_ZeroAiD.match,
		"player": g_ViewedPlayer,
		"civ": me.civ,
		// The game's own bonus texts (the session's g_CivData), for the opening civ brief.
		"civBonuses": (g_CivData[me.civ]?.CivBonuses || []).map(b => ({ "name": b.Name, "description": b.Description })),
		// The civ's own technologies, for the same brief: the effects, not the prose.
		"civTechs": zeroAiDCivTechs(me.civ),
		// The player's own key labels, for a tip that names a shortcut.
		"hotkeys": zeroAiDHotkeys(),
		"phase": me.phase,
		"res": me.resourceCounts,
		"gathered": me.statistics?.resourcesGathered,
		"pop": me.popCount,
		"popCap": me.popLimit,
		"popMax": me.popMax,
		"idle": { "workers": idle(g_WorkerTypes), "military": idle(g_MilitaryTypes) },
		"idleTrainers": idleTrainers,
		"own": { "units": units, "buildings": buildings },
		"foundations": foundations,
		"researching": researching,
		"options": g_ZeroAiD.options,
		"nextPhase": zeroAiDNextPhase(own, me),
		"threats": zeroAiDThreats(me, structures),
		"enemies": zeroAiDEnemies(me),
		"events": g_ZeroAiD.events,
		"adviceSeq": g_ZeroAiD.adviceSeq
	};
	if (g_ZeroAiD.debug)
		snapshot.dropped = g_ZeroAiD.dropped;
	snapshot.buildMs = Date.now() - start;
	return snapshot;
}

// One colour and label per kind of line, so an alert is told from a tip at a glance.
var g_ZeroAiDChatStyle = {
	"alert": { "label": "Alert", "color": "255 170 60" },
	"tip": { "label": "Tip", "color": "130 200 255" },
	"answer": { "label": "Advisor", "color": "220 220 220" }
};

function zeroAiDChatLine(kind, text)
{
	const style = g_ZeroAiDChatStyle[kind] || g_ZeroAiDChatStyle.answer;
	return "[color=\"" + style.color + "\"]" + style.label + ":[/color] " + escapeText(String(text));
}

function zeroAiDReadAdvice()
{
	const path = g_ZeroAiD.dir + "advice.json";
	if (!Engine.FileExists(path))
		return;
	const advice = Engine.ReadJSONFile(path);
	if (!advice || advice.v != g_ZeroAiD.version || !Array.isArray(advice.lines))
	{
		if (!g_ZeroAiD.adviceWarned)
			warn("zeroAiD: ignoring unreadable advice.json");
		g_ZeroAiD.adviceWarned = true;
		return;
	}
	if (advice.match != g_ZeroAiD.match)
		return;
	if (advice.session != g_ZeroAiD.adviceSession)
	{
		g_ZeroAiD.adviceSession = advice.session;
		g_ZeroAiD.adviceSeq = 0;
	}
	for (const line of advice.lines)
		if (line.seq > g_ZeroAiD.adviceSeq)
		{
			g_ZeroAiD.adviceSeq = line.seq;
			// The program joins a line's sentences with newlines: each gets its own chat line and label.
			for (const sentence of String(line.text).split("\n"))
				addChatMessage({ "type": "system", "text": zeroAiDChatLine(line.kind, sentence) });
		}
}

function zeroAiDUpdate()
{
	const now = Date.now();
	if (g_ViewedPlayer < 1)
		return;
	try
	{
		if (now - g_ZeroAiD.lastWrite >= g_ZeroAiD.interval)
		{
			g_ZeroAiD.lastWrite = now;
			g_ZeroAiD.last = zeroAiDSnapshot();
			Engine.WriteJSONFile(g_ZeroAiD.dir + "state.json", g_ZeroAiD.last);
		}
		// Not every turn: a chat line should appear as its speech starts, and five reads a second
		// are indistinguishable from twenty while costing a file read and a JSON parse each.
		if (now - g_ZeroAiD.lastAdvice >= g_ZeroAiD.adviceInterval)
		{
			g_ZeroAiD.lastAdvice = now;
			zeroAiDReadAdvice();
		}
	}
	catch (e)
	{
		if (!g_ZeroAiD.failed)
			warn("zeroAiD: " + e);
		g_ZeroAiD.failed = true;
	}
}

// The simulation, and with it zeroAiDUpdate, stops while the game is paused. Rewriting the last
// snapshot (same seq) tells the on-demand advisor the match is still open, so it does not exit.
function zeroAiDHeartbeat()
{
	// Reschedule first: a failed write (e.g. a locked file on Windows) must not end the heartbeat.
	setTimeout(zeroAiDHeartbeat, g_ZeroAiD.interval);
	if (g_ZeroAiD.last && Date.now() - g_ZeroAiD.lastWrite >= 2 * g_ZeroAiD.interval)
		try { Engine.WriteJSONFile(g_ZeroAiD.dir + "state.json", g_ZeroAiD.last); } catch (e) {}
}

function zeroAiDTalk(down)
{
	Engine.WriteJSONFile(g_ZeroAiD.dir + "talk.json", {
		"v": g_ZeroAiD.version,
		"match": g_ZeroAiD.match,
		"seq": ++g_ZeroAiD.talkSeq,
		"down": down
	});
}

if (g_IsNetworked)
	registerSimulationUpdateHandler(function zeroAiDDisabled() {
		unregisterSimulationUpdateHandler(zeroAiDDisabled);
		addChatMessage({ "type": "system", "text": "zeroAiD is disabled in multiplayer." });
	});
else
{
	zeroAiDWatch("attack", zeroAiDAttackEvent);
	zeroAiDWatch("phase", n => ({ "phase": n.phaseName, "state": n.phaseState }));
	zeroAiDWatch("tribute", n => ({ "from": n.donator, "amounts": n.amounts }));
	// Every letter key is bound by default; "Quote" (Ä on German keyboards) is free. Bound for
	// this session only, and only if the player has not chosen a key in user.cfg.
	if (!Engine.ConfigDB_GetValue("user", "hotkey.zeroaid.talk"))
	{
		Engine.ConfigDB_CreateValue("user", "hotkey.zeroaid.talk", "Quote");
		Engine.ReloadHotkeys();
	}
	Engine.SetGlobalHotkey("zeroaid.talk", "Press", () => zeroAiDTalk(true));
	Engine.SetGlobalHotkey("zeroaid.talk", "Release", () => zeroAiDTalk(false));
	registerSimulationUpdateHandler(zeroAiDUpdate);
	zeroAiDHeartbeat();
}
