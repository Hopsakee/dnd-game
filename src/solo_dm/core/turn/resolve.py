"""Resolution (plan 3.5 step 4-6): check an intent against state and adventure,
pick the rule, roll, and return events. Illegal actions are Blocked with a
reason and change nothing."""

from pydantic import BaseModel

from solo_dm.core.adventure.schema import (
    FORCING,
    PICKING,
    SEARCHING,
    Adventure,
    CheckConsequence,
)
from solo_dm.core.ports import DicePort
from solo_dm.core.rules.dice_expression import parse_dice
from solo_dm.core.rules.rules_attacks import character_attack, resolve_attack
from solo_dm.core.rules.rules_checks import ability_check
from solo_dm.core.rules.rules_defeat import dropped_to_zero
from solo_dm.core.rules.rules_difficulty import fallback_dc
from solo_dm.core.rules.rules_hazards import spring_hazards
from solo_dm.core.rules.rules_healing import heal
from solo_dm.core.state.apply import apply_events
from solo_dm.core.state.combatants import carried_by, is_up
from solo_dm.core.state.events import (
    AdventureLost,
    AdventureWon,
    AttitudeChanged,
    BodySearched,
    ChallengeFailed,
    CoinsSpent,
    CoinsTaken,
    CombatEnded,
    CreatureDrawn,
    CreatureNamed,
    DamageDealt,
    DoorUnlocked,
    Event,
    HiddenFound,
    ItemTaken,
    ItemUsed,
    LocationDiscovered,
    MovedTo,
    QuestFlagSet,
    UnforeseenTried,
    WeaponWielded,
)
from solo_dm.core.state.models import GameState, Weapon
from solo_dm.core.turn.combat import (
    active_combatant,
    end_party_turn,
    should_start_combat,
    start_combat,
)
from solo_dm.core.turn.intent import Intent
from solo_dm.core.turn.perception import notice_on_entering
from solo_dm.core.turn.scene import (
    COINS_ID,
    GUARDIAN_ID,
    build_scene,
    holds,
    open_challenges,
)


class Resolution(BaseModel):
    events: list[Event] = []
    blocked: str | None = None
    rule_missing: bool = False  # blocked because the engine has no rule, not the fiction


class Blocked(Exception):
    pass


class NoRule(Blocked):
    pass


def resolve_intent(
    state: GameState, adventure: Adventure, actor_id: str, intent: Intent, dice: DicePort
) -> Resolution:
    try:
        if state.outcome != "playing":
            raise Blocked("The adventure is over.")
        if state.in_combat and active_combatant(state) != actor_id:
            raise Blocked("It is not your turn.")
        if intent.target_id is not None and intent.target_id not in build_scene(
            state, adventure
        ).valid_ids():
            raise Blocked(f"There is no {intent.target_id.replace('_', ' ')} here.")
        events = _resolve(state, adventure, actor_id, intent, dice)
    except Blocked as blocked:
        return Resolution(blocked=str(blocked), rule_missing=isinstance(blocked, NoRule))
    return Resolution(events=events + _aftermath(actor_id, apply_events(state, events), dice))


def _resolve(state, adventure, actor_id, intent, dice) -> list[Event]:
    """A challenge as target goes before the rule for the action (M8.6): asking
    for what it holds is not plain talk. Words that do not earn it fall back to
    that rule, aimed at the challenge's creature."""
    aimed = next(((who, c) for who, c in open_challenges(state, adventure)
                  if c.id == intent.target_id), None)
    told = _told_unasked(state, adventure, intent, aimed)
    if told is not None:
        return _challenge_won(state, adventure, actor_id, told, dice)
    if aimed is not None:
        creature_id, challenge = aimed
        intent = intent.model_copy(update={"target_id": creature_id})
        if challenge.ability is not None and intent.action != "look":
            return _roll_challenge(state, adventure, actor_id, intent, challenge, dice)
        if challenge.by is not None and (intent.unforeseen or intent.action == "ability_check"):
            return _unforeseen(state, adventure, actor_id, intent, challenge, dice)
        if intent.action == challenge.by:
            return _challenge_won(state, adventure, actor_id, challenge, dice)
    return _ACTIONS.get(intent.action, _no_rule_yet)(state, adventure, actor_id, intent, dice)


def _told_unasked(state, adventure, intent, aimed) -> CheckConsequence | None:
    """What a creature tells by itself goes before whatever else it is asked. Not
    before a roll the book sets, and not when it is hostile."""
    creature_id, challenge = aimed or (intent.target_id, None)
    if challenge is not None and challenge.unasked:
        return challenge if intent.action in ("talk", "ability_check") else None
    if intent.action != "talk" or (challenge is not None and challenge.by != "talk"):
        return None
    return next((c for who, c in open_challenges(state, adventure)
                 if c.unasked and who == creature_id
                 and state.creatures[who].attitude != "hostile"), None)


def _aftermath(actor_id: str, after: GameState, dice: DicePort) -> list[Event]:
    """Creature turns after a party turn in combat, the blow that started the fight
    included, or combat starting on arrival."""
    if after.outcome != "playing":
        return []
    if after.in_combat and active_combatant(after) == actor_id:
        return end_party_turn(after, dice)
    if not after.in_combat and should_start_combat(after):
        return start_combat(after, dice)
    return []


def _move(state, adventure, actor_id, intent, dice) -> list[Event]:
    exit_ = _require_exit(adventure, intent)
    if exit_.id in state.locked_exits:
        lock = adventure.lock(exit_.id)
        if lock is not None and lock.stuck:
            raise Blocked(f"The way {exit_.direction} is stuck; force it open.")
        raise Blocked(f"The way {exit_.direction} is locked.")
    return _enter(state, adventure, actor_id, exit_.to, dice)


def _enter(state, adventure, actor_id, location_id: str, dice) -> list[Event]:
    """Going somewhere: through an exit, or put there by a challenge (M8.5)."""
    events: list[Event] = []
    if state.in_combat:
        events.append(CombatEnded(reason="party_left"))
    events.append(MovedTo(actor_id=actor_id, location_id=location_id))
    if location_id not in state.discovered_locations:
        events.append(LocationDiscovered(actor_id=actor_id, location_id=location_id))
    events += notice_on_entering(state, adventure, location_id)
    events += spring_hazards(apply_events(state, events), adventure, location_id, dice)
    return events + _arrive(apply_events(state, events), adventure, actor_id, location_id)


def _arrive(state, adventure, actor_id, location_id: str) -> list[Event]:
    """What arriving here sets (M8.5), once its requirement holds."""
    if state.outcome != "playing":
        return []
    events: list[Event] = []
    for on_enter in adventure.location(location_id).on_enter:
        after = apply_events(state, events)
        if on_enter.set_flag not in after.quest_flags and holds(after, on_enter.requires):
            events += _flag_set(after, adventure, actor_id, on_enter.set_flag)
    return events


def _attack(state, adventure, actor_id, intent, dice) -> list[Event]:
    creature = state.creatures.get(intent.target_id or "")
    if creature is None or not creature.alive:
        raise Blocked("There is nothing there to attack.")
    events: list[Event] = [
        AttitudeChanged(actor_id=actor_id, target_id=c.creature_id, attitude="hostile")
        for c in [creature, *_group_mates(state, adventure, creature.creature_id)]
        if c.attitude != "hostile"
    ]
    if not state.in_combat:
        events += start_combat(apply_events(state, events), dice, party_strikes=True)
        state = apply_events(state, events)
        if not state.in_combat or active_combatant(state) != actor_id:
            return events
        if not is_up(state, creature.creature_id):
            return events  # it ran or gave up as he swung
    attack = character_attack(state.party[actor_id])
    return events + resolve_attack(state, actor_id, creature.creature_id, attack, dice)


def _taunt(state, adventure, actor_id, intent, dice) -> list[Event]:
    """Draw a creature off whoever it is fighting: it stays on one fighter until a
    player says otherwise (Jelle, 2027-01-01)."""
    creature = state.creatures.get(intent.target_id or "")
    if creature is None or not state.in_combat or not is_up(state, creature.creature_id):
        raise Blocked("Nobody here is fighting you.")
    if len(state.party) == 1 or state.fighting.get(creature.creature_id) == actor_id:
        raise Blocked(f"You already have {creature.in_a_sentence()}'s full attention.")
    return [CreatureDrawn(actor_id=actor_id, target_id=creature.creature_id)]


def _group_mates(state, adventure, creature_id: str) -> list:
    """Living creatures of the same group in the same place: they fight together."""
    group = adventure.entity(creature_id).group
    here = state.creatures[creature_id].location
    return [c for c in state.creatures.values()
            if group and c.creature_id != creature_id and c.alive and c.location == here
            and adventure.entity(c.creature_id).group == group]


def _take(state, adventure, actor_id, intent, dice) -> list[Event]:
    if intent.target_id not in state.items_on_floor:
        raise Blocked("You cannot take that.")
    item = adventure.item(intent.target_id)
    events: list[Event] = [
        CoinsTaken(actor_id=actor_id, item_id=item.id, name=item.name, coins=item.coins)
        if item.coins else ItemTaken(actor_id=actor_id, item_id=item.id,
                                     weapon=_found_weapon(item))]
    if item.on_take:
        events.append(QuestFlagSet(actor_id=actor_id, flag=item.on_take.set_flag))
        if item.on_take.set_flag == adventure.win_condition.flag:
            events.append(AdventureWon(actor_id=actor_id))
    return events


def _found_weapon(item) -> Weapon | None:
    if item.weapon is None:
        return None
    return Weapon(weapon_id=item.id, name=item.name, **item.weapon.model_dump())


def _wield(state, adventure, actor_id, intent, dice) -> list[Event]:
    """Taking another carried weapon in hand; attacks then use it."""
    hero = state.party[actor_id]
    weapon = next((w for w in hero.weapons if w.weapon_id == intent.item_id), None)
    if weapon is None:
        raise Blocked("You are not carrying that weapon.")
    if weapon == hero.weapon_in_hand():
        raise Blocked(f"You already wield the {weapon.name}.")
    return [WeaponWielded(actor_id=actor_id, weapon_id=weapon.weapon_id, name=weapon.name)]


def _unlock(state, adventure, actor_id, intent, dice) -> list[Event]:
    exit_ = _require_exit(adventure, intent)
    lock = adventure.lock(exit_.id)
    if lock is None or exit_.id not in state.locked_exits:
        raise Blocked("It is not locked.")
    if lock.stuck:
        raise Blocked("It is not locked but stuck; force it open.")
    if lock.key is None and lock.pick_dc is None:
        raise Blocked("There is no keyhole; something else must open it.")
    if lock.key is not None and lock.key in state.party[actor_id].inventory:
        return [DoorUnlocked(actor_id=actor_id, exit_id=exit_.id, method="key",
                         other_side=adventure.other_side(exit_.id))]
    if lock.pick_dc is None:
        raise Blocked("You need the key for this lock.")
    check = ability_check(state.party[actor_id], *PICKING, lock.pick_dc, dice)
    if not check.success:
        return [check]
    return [check, DoorUnlocked(actor_id=actor_id, exit_id=exit_.id, method="picked",
                         other_side=adventure.other_side(exit_.id))]


def _open(state, adventure, actor_id, intent, dice) -> list[Event]:
    """Opening a stuck door means forcing it: Strength (Athletics) vs its DC."""
    exit_ = _require_exit(adventure, intent)
    if exit_.id not in state.locked_exits:
        raise Blocked(f"The way {exit_.direction} is already open.")
    lock = adventure.lock(exit_.id)
    if lock is None or lock.force_dc is None:
        raise Blocked(f"The way {exit_.direction} is locked.")
    check = ability_check(state.party[actor_id], *FORCING, lock.force_dc, dice)
    if not check.success:
        return [check]
    return [check, DoorUnlocked(actor_id=actor_id, exit_id=exit_.id, method="forced",
                         other_side=adventure.other_side(exit_.id))]


# Still roll when nothing is hidden, so a search never gives away that a room is empty.
SEARCH_DC_WHEN_NOTHING_IS_HIDDEN = 10


def _search(state, adventure, actor_id, intent, dice) -> list[Event]:
    if intent.target_id is None:
        return _search_room(state, adventure, actor_id, dice)
    creature = state.creatures.get(intent.target_id)
    if creature is None:
        raise Blocked("You cannot search that.")
    if creature.alive:
        raise Blocked(f"You cannot search {creature.in_a_sentence()}, who is still alive.")
    return [BodySearched(actor_id=actor_id, target_id=creature.creature_id,
                         item_ids=carried_by(state, creature.creature_id))]


def _search_room(state, adventure, actor_id, dice) -> list[Event]:
    """One Wisdom (Perception) check; it finds every unfound hidden thing here
    whose DC the total meets. A failed search can be tried again next turn."""
    unfound = [(i, dc) for i, dc in adventure.hidden_in(state.party_location)
               if i in state.hidden_unfound]
    dc = min((dc for _, dc in unfound), default=SEARCH_DC_WHEN_NOTHING_IS_HIDDEN)
    check = ability_check(state.party[actor_id], *SEARCHING, dc, dice)
    found = [HiddenFound(actor_id=actor_id, target_id=i, method="search")
             for i, thing_dc in unfound if check.total >= thing_dc]
    return [check, *found]


def _fallback_dc(state, intent) -> int:
    """From the task category and the attitude of the creature aimed at (plan 3.7)."""
    creature = state.creatures.get(intent.target_id or "")
    return fallback_dc(intent.task_category, creature.attitude if creature else None)


def _ability_check(state, adventure, actor_id, intent, dice) -> list[Event]:
    """The fallback (plan 3.7): a roll at no challenge changes nothing."""
    if intent.ability is None:
        raise Blocked("Which ability do you use for that?")
    return [ability_check(state.party[actor_id], intent.ability, intent.skill,
                          _fallback_dc(state, intent), dice)]


def _roll_challenge(state, adventure, actor_id, intent, challenge: CheckConsequence, dice
                    ) -> list[Event]:
    """Any attempt at a challenge with a roll is the book's check for it. Python
    sets a DC the book does not state, as for the fallback."""
    dc = challenge.dc or _fallback_dc(state, intent)
    if challenge.retry_dc is not None and challenge.id in state.failed_challenges:
        dc = challenge.retry_dc
    check = ability_check(state.party[actor_id], challenge.ability, challenge.skill, dc, dice)
    after = apply_events(state, [check])
    if not check.success:
        return [check, *_challenge_failed(after, actor_id, challenge, dice)]
    return [check, *_challenge_won(after, adventure, actor_id, challenge, dice)]


def _unforeseen(state, adventure, actor_id, intent, challenge: CheckConsequence, dice
                ) -> list[Event]:
    """Another way to what the book gives for an action (plan 8.3): the model said
    it could work, Python rolls, and success gives what the challenge gives. Once
    per challenge; the book's own way stays open."""
    if challenge.id in state.unforeseen_tried:
        raise Blocked("You have already pushed your luck with that; it will not work now.")
    [check] = _ability_check(state, adventure, actor_id, intent, dice)
    events: list[Event] = [check, UnforeseenTried(actor_id=actor_id, challenge_id=challenge.id)]
    if not check.success:
        return events
    return events + _challenge_won(apply_events(state, events), adventure, actor_id, challenge,
                                   dice)


def _challenge_won(state, adventure, actor_id, challenge: CheckConsequence, dice) -> list[Event]:
    """What success sets, and where it puts the party. The text it earns is read
    from the adventure by this flag."""
    events = _flag_set(state, adventure, actor_id, challenge.on_success.set_flag)
    if challenge.on_success.tells_name:
        teller = next(e for e in adventure.entities if challenge in e.checks)
        events.append(CreatureNamed(actor_id=teller.id, target_id=teller.id, name=teller.name))
    after = apply_events(state, events)
    if challenge.on_success.move_to is not None and after.outcome == "playing":
        events += _enter(after, adventure, actor_id, challenge.on_success.move_to, dice)
    return events


def _challenge_failed(state, actor_id, challenge, dice) -> list[Event]:
    """A failed attempt: noted when a retry DC needs it, and its cost paid (M8.5)."""
    events: list[Event] = []
    if challenge.retry_dc is not None and challenge.id not in state.failed_challenges:
        events.append(ChallengeFailed(actor_id=actor_id, challenge_id=challenge.id))
    if challenge.on_failure is None:
        return events
    damage = parse_dice(challenge.on_failure.damage_dice)
    rolls = dice.roll(f"{damage.count}d{damage.sides}").rolls
    amount = max(0, sum(rolls) + damage.modifier)
    events.append(DamageDealt(target_id=actor_id, rolls=rolls, modifier=damage.modifier,
                              amount=amount, damage_type=challenge.on_failure.damage_type))
    if state.party[actor_id].hp - amount <= 0:
        events.append(dropped_to_zero(apply_events(state, events), actor_id, None))
        if all(m.defeated for m in apply_events(state, events).party.values()):
            events.append(AdventureLost(reason="every party member fell"))
    return events


def _use_item(state, adventure, actor_id, intent, dice) -> list[Event]:
    """Using a carried item, or paying coins: what the location says it does here (M7)."""
    uses = adventure.location(state.party_location).uses
    if intent.item_id == COINS_ID:
        purse = state.party[actor_id].coins
        if purse.count() == 0:
            raise Blocked("You have no coins.")
        use = next((u for u in uses if u.pay is not None and holds(state, u.requires)), None)
        if use is None:
            raise Blocked("Nothing here to spend coins on.")
        if purse.count() < use.pay:
            raise Blocked("You do not have enough coins.")
        paid = CoinsSpent(actor_id=actor_id, coins=purse.cheapest(use.pay))
        return [paid, *_flag_set(state, adventure, actor_id, use.set_flag)]
    if intent.item_id not in state.party[actor_id].inventory:
        raise Blocked("You are not carrying that.")
    item = adventure.item(intent.item_id)
    if item.effect is not None:
        return [ItemUsed(actor_id=actor_id, item_id=item.id, name=item.name, used_up=True),
                heal(state.party[actor_id], item.effect.heal, dice)]
    use = next((u for u in uses if u.item == item.id and holds(state, u.requires)), None)
    if use is None:
        raise Blocked(f"Nothing here to use the {item.name} on.")
    used = ItemUsed(actor_id=actor_id, item_id=item.id, name=item.name, used_up=use.used_up)
    return [used, *_flag_set(state, adventure, actor_id, use.set_flag)]


def _flag_set(state, adventure, actor_id, flag: str) -> list[Event]:
    """The flag, every door that opens on it, and the win if it is the win flag."""
    events: list[Event] = [QuestFlagSet(actor_id=actor_id, flag=flag)]
    opened: set[str] = set()  # a door locked on both sides opens once
    for lock in adventure.locks:
        if (lock.opens_on_flag == flag and lock.exit in state.locked_exits
                and lock.exit not in opened):
            other_side = adventure.other_side(lock.exit)
            opened |= {lock.exit, other_side}
            events.append(DoorUnlocked(actor_id=actor_id, exit_id=lock.exit,
                                       method="mechanism", other_side=other_side))
    if flag == adventure.win_condition.flag:
        events.append(AdventureWon(actor_id=actor_id))
    return events


def _look(state, adventure, actor_id, intent, dice) -> list[Event]:
    """Looking around, or examining one thing: the narrator answers from the scene."""
    return []


def _talk(state, adventure, actor_id, intent, dice) -> list[Event]:
    """Plain conversation needs no roll and changes nothing; the narrator voices
    the reply. Changing a creature's mind is an ability check instead."""
    talkable = {*state.creatures, *([GUARDIAN_ID] if state.rescues_left > 0 else [])}
    if intent.target_id is not None and intent.target_id not in talkable:
        raise Blocked("You can only talk to someone who is here.")
    return []


def _no_rule_yet(state, adventure, actor_id, intent, dice) -> list[Event]:
    raise NoRule(f"The game has no rule for that yet ({intent.action}).")


def _require_exit(adventure: Adventure, intent: Intent):
    exits = {e.id for loc in adventure.locations for e in loc.exits}
    if intent.target_id not in exits:
        raise Blocked("Which way?")
    return adventure.exit(intent.target_id)


_ACTIONS = {
    "move": _move,
    "attack": _attack,
    "taunt": _taunt,
    "take": _take,
    "unlock": _unlock,
    "open": _open,
    "look": _look,
    "examine": _look,
    "talk": _talk,
    "search": _search,
    "use_item": _use_item,
    "wield": _wield,
    "ability_check": _ability_check,
}
