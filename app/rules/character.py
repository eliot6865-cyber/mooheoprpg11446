"""Character-creation rules with explicit D100 bands from GAME_RULEBOOK.md.

Random numbers are supplied by the caller; this module never rolls dice.
"""
from dataclasses import dataclass
from enum import Enum

from app.rules.calculations import CORE_STATS, apply_realm_advancement, validate_d100_roll
from app.rules.combat import WEAPON_AFFINITY_ROLL_FIELDS


class ConstitutionRarity(str, Enum):
    COMMON = "일반"
    RARE = "희귀"
    SPECIAL = "특수"
    EXTREMELY_RARE = "극희귀"
    LEGENDARY = "전설"


def classify_constitution_rarity_roll(roll: int) -> ConstitutionRarity:
    """Classify approved weighted D1000 rarity bands, not subtype or effect."""
    if isinstance(roll, bool) or not isinstance(roll, int) or not 1 <= roll <= 1000:
        raise ValueError("constitution rarity roll must be an integer from 1 to 1000")
    if roll <= 700:
        return ConstitutionRarity.COMMON
    if roll <= 900:
        return ConstitutionRarity.RARE
    if roll <= 980:
        return ConstitutionRarity.SPECIAL
    if roll <= 998:
        return ConstitutionRarity.EXTREMELY_RARE
    return ConstitutionRarity.LEGENDARY


def classify_constitution_subtype_roll(roll: int) -> str:
    """Resolve a constitution subtype from the approved D1000 creation roll."""
    if isinstance(roll, bool) or not isinstance(roll, int) or not 1 <= roll <= 1000:
        raise ValueError("constitution subtype roll must be an integer from 1 to 1000")
    bands = (
        (350, "평맥체"), (500, "음맥체"), (650, "양맥체"), (700, "강골체"),
        (760, "음맥체"), (820, "양맥체"), (860, "강골체"), (900, "유맥체"),
        (925, "한음체"), (950, "순양체"), (965, "금강체"), (980, "영맥체"),
        (986, "태음체"), (992, "태양체"), (996, "불괴체"), (998, "천맥체"),
        (1000, "음양조화체"),
    )
    return next(name for upper, name in bands if roll <= upper)


def constitution_attribute_for_subtype(subtype: str) -> str:
    if subtype in {"음맥체", "한음체", "태음체"}:
        return "음"
    if subtype in {"양맥체", "순양체", "태양체"}:
        return "양"
    if subtype in {
        "평맥체", "강골체", "유맥체", "금강체", "영맥체",
        "불괴체", "천맥체", "음양조화체",
    }:
        return "중성"
    raise ValueError(f"unknown constitution subtype: {subtype}")


def resolve_constitution_martial_affinity(
    *, martial_attribute: str | None, constitution: dict | None,
) -> dict[str, object]:
    """Resolve constitution compatibility with a martial art's yin/yang nature."""
    if martial_attribute is None or martial_attribute == "중성":
        return {"compatibility": "중성", "damage_multiplier": 1.0}
    if martial_attribute not in {"음", "양"}:
        raise ValueError("martial_attribute must be 음, 양, 중성, or None")
    if not isinstance(constitution, dict):
        return {"compatibility": "미확인", "damage_multiplier": 1.0}
    subtype = constitution.get("subtype")
    attribute = constitution.get("attribute")
    if not isinstance(subtype, str) or not isinstance(attribute, str):
        return {"compatibility": "미확인", "damage_multiplier": 1.0}
    if subtype == "음양조화체":
        return {"compatibility": "조화", "damage_multiplier": 1.05}
    if attribute == "중성":
        return {"compatibility": "중성", "damage_multiplier": 1.0}
    rarity = constitution.get("rarity")
    magnitude = {
        "일반": 0.05, "희귀": 0.07, "특수": 0.10,
        "극희귀": 0.12, "전설": 0.15,
    }.get(rarity)
    if magnitude is None:
        return {"compatibility": "미확인", "damage_multiplier": 1.0}
    if attribute == martial_attribute:
        return {"compatibility": "상응", "damage_multiplier": round(1.0 + magnitude, 2)}
    if attribute in {"음", "양"}:
        return {"compatibility": "상극", "damage_multiplier": round(1.0 - magnitude, 2)}
    return {"compatibility": "미확인", "damage_multiplier": 1.0}


class YinYangTendency(str, Enum):
    BALANCED = "중화"
    PARTIAL_YIN = "편음"
    PARTIAL_YANG = "편양"
    PURE_YIN = "순음"
    PURE_YANG = "순양"
    EXTREME_YIN = "극음"
    EXTREME_YANG = "극양"
    DUAL_HARMONY = "음양동체"


YIN_YANG_RARITY = {
    YinYangTendency.BALANCED: "일반",
    YinYangTendency.PARTIAL_YIN: "일반~희귀",
    YinYangTendency.PARTIAL_YANG: "일반~희귀",
    YinYangTendency.PURE_YIN: "희귀~특수",
    YinYangTendency.PURE_YANG: "희귀~특수",
    YinYangTendency.EXTREME_YIN: "극희귀",
    YinYangTendency.EXTREME_YANG: "극희귀",
    YinYangTendency.DUAL_HARMONY: "전설",
}


def classify_yin_yang_roll(roll: int) -> YinYangTendency:
    """Classify D100 tendency using a symmetric, rarity-weighted distribution."""
    validate_d100_roll(roll)
    if roll <= 49:
        return YinYangTendency.BALANCED
    if roll <= 67:
        return YinYangTendency.PARTIAL_YIN
    if roll <= 85:
        return YinYangTendency.PARTIAL_YANG
    if roll <= 91:
        return YinYangTendency.PURE_YIN
    if roll <= 97:
        return YinYangTendency.PURE_YANG
    if roll == 98:
        return YinYangTendency.EXTREME_YIN
    if roll == 99:
        return YinYangTendency.EXTREME_YANG
    return YinYangTendency.DUAL_HARMONY


YIN_YANG_DAMAGE_AFFINITY = {
    "중화": {"음": 1.00, "양": 1.00},
    "편음": {"음": 1.02, "양": 0.99},
    "편양": {"음": 0.99, "양": 1.02},
    "순음": {"음": 1.04, "양": 0.97},
    "순양": {"음": 0.97, "양": 1.04},
    "극음": {"음": 1.06, "양": 0.94},
    "극양": {"음": 0.94, "양": 1.06},
    "음양동체": {"음": 1.05, "양": 1.05},
}


def resolve_yin_yang_martial_affinity(
    *, martial_attribute: str | None, yin_yang: dict | None,
) -> dict[str, object]:
    """Resolve a fighter's own yin-yang tendency against a technique attribute.

    The modifier affects damage only. It does not change MP costs, recovery,
    mastery gain, or learning speed.
    """
    if martial_attribute is None or martial_attribute == "중성":
        return {"compatibility": "중성", "damage_multiplier": 1.0}
    if martial_attribute not in {"음", "양"}:
        raise ValueError("martial_attribute must be 음, 양, 중성, or None")
    if not isinstance(yin_yang, dict):
        return {"compatibility": "미확인", "damage_multiplier": 1.0}
    tendency = yin_yang.get("type")
    modifiers = YIN_YANG_DAMAGE_AFFINITY.get(tendency)
    if modifiers is None:
        return {"compatibility": "미확인", "damage_multiplier": 1.0}
    multiplier = modifiers[martial_attribute]
    if tendency == "음양동체":
        compatibility = "조화"
    elif multiplier > 1.0:
        compatibility = "상응"
    elif multiplier < 1.0:
        compatibility = "상극"
    else:
        compatibility = "중화"
    return {
        "compatibility": compatibility,
        "damage_multiplier": multiplier,
        "tendency": tendency,
        "martial_attribute": martial_attribute,
    }


class TalentGrade(str, Enum):
    COMMON = "범부"
    GIFTED = "수재"
    GENIUS = "천재"
    PEERLESS_GENIUS = "절세천재"
    MARTIAL_PRODIGY = "무학의 기재"


TALENT_METHOD_LIMITS = {
    TalentGrade.COMMON: 1,
    TalentGrade.GIFTED: 2,
    TalentGrade.GENIUS: 2,
    TalentGrade.PEERLESS_GENIUS: 3,
    TalentGrade.MARTIAL_PRODIGY: 4,
}


def classify_talent_roll(roll: int) -> TalentGrade:
    """Classify a supplied D100 roll using the canonical five talent bands."""
    validate_d100_roll(roll)
    if roll <= 55:
        return TalentGrade.COMMON
    if roll <= 85:
        return TalentGrade.GIFTED
    if roll <= 96:
        return TalentGrade.GENIUS
    if roll <= 99:
        return TalentGrade.PEERLESS_GENIUS
    return TalentGrade.MARTIAL_PRODIGY


CHARACTER_ROLL_FIELD_DICE = {
    "talent_roll": 100,
    "STR": 100,
    "AGI": 100,
    "STA": 100,
    "DUR": 100,
    "SENSE": 100,
    "weapon_affinity_roll": 100,  # legacy alias for old drafts and save compatibility
    **{field: 100 for field in WEAPON_AFFINITY_ROLL_FIELDS.values()},
    "constitution_roll": 1000,
    "yin_yang_roll": 100,
}


def apply_character_reroll(
    current_rolls: dict[str, int],
    *,
    field: str,
    new_roll: int,
    rerolled_fields: tuple[str, ...] | list[str] | set[str] | frozenset[str] = (),
) -> tuple[dict[str, int], frozenset[str]]:
    """Replace one eligible character roll under the approved two-reroll limit.

    Each field can be rerolled once, and no more than two distinct fields may
    be rerolled for one character. The caller owns draft persistence.
    """
    if not isinstance(current_rolls, dict):
        raise ValueError("current_rolls must be a dictionary")
    if not isinstance(field, str) or field not in CHARACTER_ROLL_FIELD_DICE:
        raise ValueError("field is not an eligible character roll")
    if field not in current_rolls:
        raise ValueError("the original roll for this field is missing")
    if not isinstance(rerolled_fields, (tuple, list, set, frozenset)):
        raise ValueError("rerolled_fields must be a collection of field names")
    used = tuple(rerolled_fields)
    if any(not isinstance(item, str) for item in used):
        raise ValueError("rerolled_fields must contain field-name strings")
    if len(used) != len(set(used)) or any(item not in CHARACTER_ROLL_FIELD_DICE for item in used):
        raise ValueError("rerolled_fields must contain unique eligible field names")
    if len(used) > 2:
        raise ValueError("no more than two character rerolls are allowed")
    if field in used:
        raise ValueError("each character field may be rerolled only once")
    if len(used) >= 2:
        raise ValueError("the character reroll allowance has been exhausted")
    die_size = CHARACTER_ROLL_FIELD_DICE[field]
    if (
        isinstance(new_roll, bool)
        or not isinstance(new_roll, int)
        or not 1 <= new_roll <= die_size
    ):
        raise ValueError(f"{field} reroll must be an integer from 1 to {die_size}")
    updated = dict(current_rolls)
    updated[field] = new_roll
    return updated, frozenset((*used, field))


def simultaneous_meditation_method_limit(talent: TalentGrade | str) -> int:
    """Return the canonical concurrent cultivation-method limit for talent."""
    try:
        grade = talent if isinstance(talent, TalentGrade) else TalentGrade(talent)
    except ValueError as exc:
        raise ValueError(f"unknown talent grade: {talent}") from exc
    return TALENT_METHOD_LIMITS[grade]



def resolve_initial_core_stats(rolls: dict[str, int]) -> dict[str, int]:
    """Resolve the five independent initial D100 core-stat rolls without rerolling."""
    if not isinstance(rolls, dict) or set(rolls) != set(CORE_STATS):
        raise ValueError("exactly STR, AGI, STA, DUR, and SENSE rolls are required")
    return {stat: validate_d100_roll(rolls[stat]) for stat in CORE_STATS}


CULTIVATION_REALMS = (
    "삼류", "이류", "일류", "절정", "초절정", "화경", "현경", "생사경"
)


@dataclass(frozen=True)
class RealmBreakthroughResult:
    realm: str
    substage: str
    core_stats: dict[str, int]
    advanced: bool


def resolve_realm_breakthrough(
    *,
    realm: str,
    substage: str,
    core_stats: dict[str, int],
    breakthrough_basis_confirmed: bool,
    succeeded: bool,
) -> RealmBreakthroughResult:
    """Apply only the canonical breakthrough gate and supplied outcome.

    This function does not invent a success probability, roll dice, consume an
    item, or determine what qualifies as breakthrough evidence. Those facts
    must be established by the caller from the current game state.
    """
    if realm not in CULTIVATION_REALMS:
        raise ValueError("unknown cultivation realm")
    if substage not in ("초입", "완숙", "극의"):
        raise ValueError("unknown cultivation substage")
    if substage != "극의":
        raise ValueError("major-realm breakthrough requires the current realm's 극의 stage")
    if breakthrough_basis_confirmed is not True:
        raise ValueError("a special pill or equivalent verified insight/opportunity is required")
    if not isinstance(succeeded, bool):
        raise ValueError("breakthrough outcome must be boolean")
    validated_stats = apply_realm_advancement(core_stats)
    if not succeeded:
        return RealmBreakthroughResult(
            realm=realm,
            substage=substage,
            core_stats=validated_stats,
            advanced=False,
        )
    index = CULTIVATION_REALMS.index(realm)
    if index == len(CULTIVATION_REALMS) - 1:
        raise ValueError("there is no cultivation realm beyond 생사경")
    next_realm = CULTIVATION_REALMS[index + 1]
    next_stats = apply_realm_advancement(
        core_stats,
        major_realm_advancements=1,
    )
    return RealmBreakthroughResult(
        realm=next_realm,
        substage="초입",
        core_stats=next_stats,
        advanced=True,
    )
