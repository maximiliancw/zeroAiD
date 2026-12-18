"""Petra's own pace, ported from the AI source: the yardstick for "am I behind?".

Numbers from the Petra shipped with 0 A.D. 0.28 (simulation/ai/petra/config.js).
MEDIUM has no cheat (config.js:325-337: gather rate 1.00, build time 1.00) and popScaling
stays 1, since only the difficulties below MEDIUM lower it (config.js:247-257).
"""

DEFAULT_POP_MAX = 300  # the game's standard setting; every snapshot carries popMax anyway

# Petra's first real attack: 16 ranged + 16 melee + 6 cavalry, each category scaled by a
# random 0.8-1.2 and rounded up (attackPlan.js:170-180, :203-209) -> 31 to 48 units.
FIRST_WAVE = (31, 48)
# Before that, a rush, when the map holds enough wood (startingStrategy.js:499-510) and the
# personality is aggressive enough (attackManager.js:45-61): 16-24 infantry, the first one 16-20,
# plus up to 4 cavalry (attackPlan.js:110-115), as soon as a barracks stands (attackManager.js:366).
RUSH = (16, 24)
BARRACKS_POP = 25  # config.js:21, clamped to min(max(25*popScaling, 12), popMax/5) at :299
AGGRESSIVE_TOWN_POP = 50  # config.js:275: an aggressive Petra ages at 50 pop, not 150


def town_phase_pop(pop_max: int) -> int:
    """Population at which Petra stops growing and researches town phase (config.js:35, :302)."""
    # The source scales by sqrt(pop_max/300) below 300 pop, but the floor(pop_max/2) clamp
    # always binds first (150*sqrt(x) >= 150x for x in (0,1)), so the factor drops out.
    return min(max(150, 20), pop_max // 2)


def target_workers(pop_max: int) -> int:
    """Workers Petra aims for (config.js:286, :306)."""
    return max(1, min(120, pop_max // 3), town_phase_pop(pop_max))


def pop_max(snap: dict) -> int:
    """The match's population ceiling, or the game default when a snapshot omits it."""
    return snap.get("popMax") or DEFAULT_POP_MAX


def summary(pop_max: int) -> str:
    """Petra's growth in one clause, for the digest and the post-match review."""
    return (
        f"{town_phase_pop(pop_max)} units before it researches town phase,"
        f" {target_workers(pop_max)} workers, first barracks at {BARRACKS_POP} pop"
        f" (an aggressive Petra ages at {AGGRESSIVE_TOWN_POP} pop)"
    )


def attacks() -> str:
    """Petra's attacks in one clause: the same words in the prompt, the digest and the review."""
    return (
        f"a rush of {RUSH[0]}-{RUSH[1]} infantry plus cavalry as soon as its barracks stands"
        f" (on a wood-rich map, if its personality allows), then waves of"
        f" {FIRST_WAVE[0]}-{FIRST_WAVE[1]} units"
    )
