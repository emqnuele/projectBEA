"""What hurt her, in words: the mod's `combat` packet as a line she reads.

The mod says what the game says: who did it (`by`), what struck her when that
is something else (`direct`: an arrow, a trident), and the kind of damage
(`cause.id`, such as `minecraft:fall`). This turns that into a sentence that
leaves her nothing to guess. A blow the game did not explain is said to be
unexplained, never pinned on anyone: she used to blame whoever stood nearest.
"""

from typing import Any, Dict, Optional

# damage nobody dealt: what happened to her, in her own terms
_ENVIRONMENT = {
    "fall": "you fell",
    "fly_into_wall": "you flew into a wall",
    "stalagmite": "you fell onto a pointed dripstone",
    "in_fire": "you are standing in fire",
    "on_fire": "you are on fire",
    "campfire": "you stepped on a campfire",
    "lava": "you are in lava",
    "hot_floor": "you are standing on a magma block",
    "drown": "you are drowning, out of air",
    "starve": "you are starving: your food bar is empty",
    "cactus": "you touched a cactus",
    "sweet_berry_bush": "you are walking through a sweet berry bush",
    "in_wall": "you are suffocating inside a block",
    "cramming": "too many mobs are crammed into your spot",
    "freeze": "you are freezing in powder snow",
    "lightning_bolt": "lightning struck you",
    "magic": "a potion or effect (instant damage)",
    "indirect_magic": "a thrown potion",
    "wither": "the Wither effect",
    "dragon_breath": "dragon's breath",
    "out_of_world": "you fell out of the world",
    "outside_border": "you are outside the world border",
    "falling_block": "a falling block landed on you",
    "falling_anvil": "a falling anvil landed on you",
    "falling_stalactite": "a falling stalactite landed on you",
    "explosion": "an explosion",
    "bad_respawn_point": "a bed or respawn anchor exploded",
    "ender_pearl": "the landing of an ender pearl",
    "fireworks": "a firework exploded",
    "unattributed_fireball": "a fireball",
    "generic_kill": "a command killed you",
    "generic": "damage the game gave no name to",
}

# how somebody or something hurt her, after "hit you"
_WEAPON = {
    "arrow": "with an arrow",
    "trident": "with a trident",
    "mob_projectile": "with a projectile",
    "spit": "by spitting at you",
    "fireball": "with a fireball",
    "wither_skull": "with a wither skull",
    "thrown": "with something thrown",
    "wind_charge": "with a wind charge",
    "player_explosion": "with an explosion",
    "explosion": "with an explosion",
    "fireworks": "with fireworks",
    "sting": "with a sting",
    "sonic_boom": "with a sonic boom",
    "indirect_magic": "with a thrown potion",
    "magic": "with magic",
    "mace_smash": "with a mace smash",
}

_MELEE = {"player_attack", "mob_attack", "mob_attack_no_aggro"}


def _num(value: Any) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return "?"


def cause_id(data: Dict[str, Any]) -> str:
    """The damage type without its namespace: `fall`, `arrow`, `player_attack`; "" when not given."""
    cause = data.get("cause") or {}
    raw = str(cause.get("id") or cause.get("msg_id") or "")
    return raw.split(":", 1)[-1]


def _how(kind: str, data: Dict[str, Any]) -> str:
    """How an attacker hurt her, after "hit you": "" for a plain melee blow."""
    if kind in _MELEE:
        return ""
    if kind in _WEAPON:
        return " " + _WEAPON[kind]
    direct = data.get("direct") or {}
    name = direct.get("type") or direct.get("name")
    if name:
        return f" with {str(name).lower()}"
    return ""


def _who(by: Dict[str, Any]) -> str:
    """A mob as she would name it: "a Zombie", or "Steve (a Wolf)" when it has a name of its own."""
    kind = str(by.get("type") or by.get("name") or "mob")
    name = str(by.get("name") or "")
    if name and name != kind:
        return f"{name} (a {kind})"
    return f"a {kind}"


def describe(data: Dict[str, Any]) -> str:
    """The packet as one line: who or what hurt her, how, and what it cost."""
    source = str(data.get("source") or "environment")
    by = data.get("by") or {}
    kind = cause_id(data)
    text = str((data.get("cause") or {}).get("text") or "")
    damage, health = data.get("damage", 0), data.get("health")
    cost = (f"{_num(damage)} damage, {_num(health)} health left"
            if float(damage or 0) > 0 else f"no health lost, {_num(health)} health left")

    if source == "player":
        name = str(by.get("name") or "someone")
        if kind == "thorns":
            return f"The Thorns on {name}'s armor hurt you because you hit them ({cost})."
        return f"{name} just hit you{_how(kind, data)} ({cost})."

    if source == "mob":
        who = _who(by)
        if kind == "thorns":
            return f"The Thorns on {who}'s armor hurt you because you hit it ({cost})."
        return f"{who[0].upper()}{who[1:]} hit you{_how(kind, data)} ({cost})."

    if source == "unknown":
        return (f"You lost health and the game did not say why ({cost}). "
                "Nobody is known to have hit you: do not assume anyone did.")

    # nobody dealt it
    if kind:
        what = _ENVIRONMENT.get(kind) or text or kind.replace("_", " ")
        return f"You took damage: {what} ({cost}). Nobody hit you."
    # a mod older than 3.2 sends no cause: it only knew nobody was named
    return f"You took damage and the cause was not reported ({cost}). Nobody is known to have hit you."


def death_cause(details: Dict[str, Any]) -> Optional[str]:
    """What the death screen said, when the mod passed it on."""
    message = str(details.get("message") or "").strip()
    return message or None
