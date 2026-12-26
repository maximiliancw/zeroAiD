"""Petra's own rules, ported from the AI shipped with 0 A.D. 0.28, as the yardstick for "am I
as good as Petra?": its pace at the match's difficulty, and what it would have built by now.

Every number cites its line in simulation/ai/petra/*.js inside the game's public.zip. Petra has
no build order: it reacts to its population, its phase and what it owns, so the same rules
applied to our snapshot say what Petra would already have in our place.
"""

import math
from collections import Counter
from dataclasses import dataclass

DEFAULT_POP_MAX = 300  # the game's standard setting; every snapshot carries popMax anyway
SANDBOX, VERY_EASY, EASY, MEDIUM, HARD, VERY_HARD = range(6)  # difficultyLevel.js
NAMES = ("sandbox", "very easy", "easy", "medium", "hard", "very hard")
# config.js:325-337 (Config.Cheat): gather and trade rate, and build/train/research time.
RATE = (0.42, 0.56, 0.75, 1.00, 1.25, 1.56)
TIME = (1.40, 1.25, 1.10, 1.00, 1.00, 1.00)
# The aggressive personality value drawn for each behavior the player can pick (config.js:210-214);
# "random" also stands for a bot whose behavior the snapshot does not carry.
AGGRESSION = {
    "random": (0.0, 1.0),
    "defensive": (0.0, 0.27),
    "balanced": (0.37, 0.63),
    "aggressive": (0.73, 1.0),
}
# The first real attack: 16 ranged + 16 melee infantry + 6 cavalry (attackPlan.js:170-178).
ATTACK = (16, 16, 6)
# A rush: 16-24 infantry by aggression (attackManager.js:45-61) plus 4 cavalry (attackPlan.js:131),
# only when the map holds more than 8500 wood (startingStrategy.js:499-510).
RUSH_INFANTRY = {
    "random": (16, 24),
    "defensive": None,
    "balanced": (18, 22),
    "aggressive": (16, 24),
}
RUSH_CAVALRY = 4
# Game seconds before the first sentry tower: fortStartTime (headquarters.js:57) plus the lapse
# (config.js:19, scaled by personality at :243, tested at headquarters.js:1623).
TOWER_START = 180
TOWER_LAPSE = 360
# startingStrategy.js:488-491: below 6000 wood on the map Petra cuts popPhase2 by a quarter. The
# snapshot carries no map wood, so the digest names the rule instead of guessing the map.
# ponytail: the base figure is the wood-rich one; read the map's wood into the snapshot to be exact.
WOOD_POOR = "about a quarter fewer on a wood-poor map"
SUPPORT_ALPHA = 0.85  # headquarters.js:471: how fast the women quota fills at the start
# Units that gather or build. Champion cavalry falls under Cavalry in the mod's class list, so this
# counts a few fighters as workers; Petra's own count is of its units' roles, which we cannot see.
WORKER_CLASSES = ("FemaleCitizen", "Civilian", "Worker", "Trader", "Infantry", "Cavalry")
SUPPORT_CLASSES = ("FemaleCitizen", "Civilian")  # 0 A.D. 0.28 renamed the women
# The classes that fight on land. Ships are keyed "Ship" and left out on purpose: Petra's
# first wave is a land wave, and a harbour full of warships does not defend the civic centre.
MILITARY_CLASSES = ("Infantry", "Cavalry", "Champion", "Siege", "Hero", "Elephant")


def _count(snap: dict, classes: tuple[str, ...]) -> int:
    units = snap.get("own", {}).get("units", {})
    return sum(n for cls, n in units.items() if cls in classes)


def workers(snap: dict) -> int:
    return _count(snap, WORKER_CLASSES)


def soldiers(snap: dict) -> int:
    """How many units can meet Petra's first wave. Citizen-soldiers count: in the village phase
    they are the whole army."""
    return _count(snap, MILITARY_CLASSES)


def phasing(snap: dict) -> bool:
    """A phase advance is being researched."""
    return any(r.startswith("phase_") for r in snap.get("researching", []))


def pop_max(snap: dict) -> int:
    """The match's population ceiling, or the game default when a snapshot omits it."""
    return snap.get("popMax") or DEFAULT_POP_MAX


def _span(bounds: tuple[int, int]) -> str:
    low, high = bounds
    return str(low) if low == high else f"{low}-{high}"


@dataclass(frozen=True)
class Petra:
    """One Petra as the match set it up: difficulty, behavior and the population ceiling."""

    difficulty: int = MEDIUM
    behavior: str = "random"
    pop_max: int = DEFAULT_POP_MAX

    @classmethod
    def from_snapshot(cls, snap: dict) -> "Petra":
        """The hardest enemy bot of the match; a snapshot without bots gets a medium Petra."""
        bots = [e for e in snap.get("enemies") or () if e.get("ai")]
        if not bots:
            return cls(pop_max=pop_max(snap))

        def level(bot: dict) -> int:
            raw = bot.get("difficulty", MEDIUM)  # the game stores it as a string
            try:
                value = int(raw)
            except (TypeError, ValueError, OverflowError):
                return MEDIUM
            return value if SANDBOX <= value <= VERY_HARD else MEDIUM

        bot = max(bots, key=level)
        return cls(level(bot), bot.get("behavior") or "random", pop_max(snap))

    @property
    def name(self) -> str:
        return NAMES[self.difficulty]

    @property
    def label(self) -> str:
        return f"Petra ({self.name}, {self.behavior})"

    @property
    def attacks(self) -> bool:
        """A sandbox Petra neither attacks nor expands (headquarters.js:2327,
        startingStrategy.js:40)."""
        return self.difficulty > SANDBOX

    def _tier(self, low, mid, high):
        """Petra's three difficulty tiers: below easy, easy, medium and up (config.js:247-262)."""
        return low if self.difficulty < EASY else mid if self.difficulty < MEDIUM else high

    @property
    def pop_scaling(self) -> float:
        """config.js:247-257 by difficulty, :296-297 below 300 max population."""
        scaling = self._tier(0.5, 0.7, 1.0)
        if self.pop_max < 300:
            scaling *= math.sqrt(self.pop_max / 300)
        return scaling

    def _scaled(self, base: int, low: int, high: int) -> int:
        return min(max(math.floor(base * self.pop_scaling), low), high)

    @property
    def aggression(self) -> tuple[float, float]:
        return AGGRESSION.get(self.behavior, AGGRESSION["random"])

    @property
    def aggressive(self) -> bool:
        """The whole band lies above the strong cut (config.js:232, :273), and the overrides it
        unlocks exist only from medium up (:261-278)."""
        return self.difficulty >= MEDIUM and self.aggression[0] > 0.7

    @property
    def sentry_towers(self) -> int:
        """Sentry towers in the village phase: below medium only a surely defensive bot builds
        one (config.js:252, :258); from medium up one, above it two, plus one for a surely
        defensive bot and minus one for a surely weak one (:262-270). The defensive value is
        drawn as 1 minus the aggressive band (:221-224)."""
        defensive = 1 - self.aggression[1] > 0.7
        weak = 1 - self.aggression[0] < 0.3
        if self.difficulty < MEDIUM:
            return int(defensive)
        return (1 if self.difficulty == MEDIUM else 2) + defensive - weak

    @property
    def barracks_pop(self) -> int:
        """config.js:21 (12 for an aggressive bot, :274), clamped at :299."""
        return self._scaled(12 if self.aggressive else 25, 12, self.pop_max // 5)

    @property
    def barracks2_pop(self) -> int:
        return self._scaled(55, 45, self.pop_max * 2 // 3)  # config.js:22, :300

    @property
    def forge_pop(self) -> int:
        return self._scaled(65, 30, self.pop_max // 2)  # config.js:23, :301

    @property
    def town_pop(self) -> int:
        """Population at which Petra stops growing and researches the town phase (config.js:35,
        :275 for an aggressive bot, :302; researchManager.js:30)."""
        return self._scaled(50 if self.aggressive else 150, 20, self.pop_max // 2)

    @property
    def target_workers(self) -> int:
        """Workers Petra aims for (config.js:281-286, :306)."""
        target = self._tier(
            min(40, self.pop_max), min(60, self.pop_max // 2), min(120, self.pop_max // 3)
        )
        return max(1, target, self.town_pop)

    @property
    def city_workers(self) -> int | None:
        """Workers past which Petra researches the city phase (config.js:36, :303, :307), never
        below easy (:310)."""
        if self.difficulty < EASY:
            return None
        return min(self._scaled(180, 40, self.pop_max * 2 // 3), self.target_workers)

    @property
    def support_ratio(self) -> float:
        """Women among the workforce (config.js:42, :250, :257)."""
        return self._tier(0.5, 0.4, 0.3)

    def support_target(self, total_workers: int) -> int:
        """Women Petra keeps among that many workers: the quota fills fast at the start and
        saturates at support_ratio of the worker target (headquarters.js:466-481)."""
        most = self.support_ratio * self.target_workers
        return round(most * (1 - math.exp(-SUPPORT_ALPHA * total_workers / most)))

    @property
    def traders(self) -> int:
        return round((2 + self.difficulty) * self.pop_scaling)  # config.js:287, :305

    @property
    def expansion_units(self) -> int:
        """Units past which Petra founds its second civic centre (headquarters.js:1545-1547),
        for the middle of its aggression band."""
        # Petra tests numUnits > threshold on a real number: for whole units that is > floor().
        return math.floor(65 + 10 * (1 - sum(self.aggression) / 2))

    @property
    def tower_after(self) -> int:
        """Game seconds at which Petra queues its first sentry tower. The defensive value is
        drawn as 1 minus the aggressive band, so its mean is 1 minus the mean aggression."""
        defensive = 1 - sum(self.aggression) / 2
        return TOWER_START + math.floor(TOWER_LAPSE * (1.1 - 0.2 * defensive) + 0.5)  # JS round

    def _army(self, sizes: tuple[int, ...], variation: float) -> int:
        """An attack of those category sizes at that random factor: each category is shrunk on
        the easy levels, then scaled by popScaling, rounding up each time (attackPlan.js:183-194,
        :203-209, :215-216). A sandbox Petra fields none."""
        if not self.attacks:
            return 0
        shrink = self._tier(0.2, 0.6, 1.0)
        return sum(math.ceil(self.pop_scaling * math.ceil(variation * shrink * n)) for n in sizes)

    @property
    def first_wave(self) -> tuple[int, int]:
        """Smallest and largest first attack: the random factor runs from 0.8 to 1.2."""
        return self._army(ATTACK, 0.8), self._army(ATTACK, 1.2)

    @property
    def rush(self) -> tuple[int, int] | None:
        """The rush's size range, or None for a bot that never rushes."""
        infantry = RUSH_INFANTRY.get(self.behavior, RUSH_INFANTRY["random"])
        if infantry is None or not self.attacks:
            return None
        low, high = infantry
        return self._army((low, RUSH_CAVALRY), 0.8), self._army((high, RUSH_CAVALRY), 1.2)

    def army_short(self, snap: dict) -> int:
        """Soldiers still missing to meet Petra's smallest first wave; 0 when we can."""
        return max(0, self.first_wave[0] - soldiers(snap))

    def summary(self) -> str:
        """Petra's growth in one clause, for the digest and the post-match review."""
        rate, time = RATE[self.difficulty], TIME[self.difficulty]
        city = self.city_workers
        city_clause = f"the city phase past {city} workers" if city else "never the city phase"
        return (
            f"gathers and trades at {rate:.2f}x"
            + (f" and builds at {1 / time:.2f}x speed" if time != 1 else "")
            + f"; researches the town phase at {self.town_pop} units ({WOOD_POOR}) and"
            f" {city_clause}; aims at"
            f" {self.target_workers} workers, {self.support_ratio:.0%} of them women and the rest"
            f" citizen soldiers who gather; first barracks past {self.barracks_pop} pop, a second"
            f" past {self.barracks2_pop}, a forge at {self.forge_pop}"
        )

    def attack_summary(self) -> str:
        """Petra's attacks in one clause: the same words in the digest and the review."""
        if not self.attacks:
            return "none: a sandbox Petra never attacks or expands"
        rush = self.rush
        first = (
            f"a rush of {_span(rush)} units as soon as its barracks stands (on a wood-rich map),"
            " then "
            if rush
            else "no rush (a defensive Petra never rushes), "
        )
        return f"{first}waves of {_span(self.first_wave)} units, whatever our phase"

    def shadow(self, snap: dict) -> list[str]:
        """What Petra's rules would already have given it in our place, and we lack: each entry
        names the thing and the rule, for the advisor to turn into a tip."""
        own = snap.get("own", {})
        have = Counter(own.get("buildings", {})) + Counter(snap.get("foundations", {}))
        units = own.get("units", {})
        pop, now = snap.get("pop", 0), snap.get("time", 0.0)
        phase = snap.get("phase") or "village"
        aging = phasing(snap)
        total_workers = workers(snap)
        gaps = []
        military = have["Barracks"] + have["Range"]
        if pop > self.barracks_pop and not military:
            gaps.append(f"a barracks (it builds one past {self.barracks_pop} pop)")
        elif pop > self.barracks2_pop and military < 2:
            gaps.append(f"a second barracks (past {self.barracks2_pop} pop)")
        if phase == "village" and pop >= self.town_pop and not aging:
            gaps.append(f"the town phase under research (at {self.town_pop} units, {WOOD_POOR})")
        if phase != "village" and not have["Market"]:
            gaps.append("a market (its first building of the town phase)")
        if have["Market"] and pop >= self.forge_pop and not have["Forge"]:
            gaps.append(f"a forge (at {self.forge_pop} pop, once a market stands)")
        city = self.city_workers
        if phase == "town" and city and total_workers > city and not aging:
            gaps.append(f"the city phase under research (past {city} workers)")
        women, want = _count(snap, SUPPORT_CLASSES), self.support_target(total_workers)
        if women > want + 5:
            gaps.append(
                f"only {want} women among {total_workers} workers, the rest citizen soldiers who"
                f" gather and fight (we have {women})"
            )
        expand = self.attacks and phase != "village" and have["CivCentre"] < 2
        if expand and sum(units.values()) > self.expansion_units:
            gaps.append(f"a second civic centre (past {self.expansion_units} units)")
        tower_after = self.tower_after
        if phase == "village" and self.sentry_towers and now >= tower_after and not have["Tower"]:
            gaps.append(f"a sentry tower (its first at about {round(tower_after / 60)} minutes)")
        # headquarters.js:1604: fortresses stay below floor(pop / 25), so the first needs 25 pop.
        if phase == "city" and pop >= 25 and not have["Fortress"]:
            gaps.append("a fortress (its first in the city phase)")
        if have["Market"] >= 2 and (traders := units.get("Trader", 0)) < self.traders:
            gaps.append(f"{self.traders} traders on a route (we have {traders})")
        return gaps
