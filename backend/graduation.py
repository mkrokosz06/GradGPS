"""
On-time graduation and full-time load: the timeline's last scheduling pass. Pure.

Both timeline paths pack credits, then the entrance hold, prerequisite order,
minors and pins each move classes. Nothing before this knew when senior spring
is, or that a student must carry 12 credits. `fit()` re-schedules the plan when
it runs past the target term or leaves a semester under full-time, and keeps the
original when nothing better exists. It never breaks a prerequisite, the entrance
hold, the 18-credit cap or a pin.

When the target can't be met, `explain()` says why and looks for summer classes
that would fix it. Those are only ever offered, never scheduled.
"""

from collections import Counter
from itertools import combinations, product

FULL_TIME = 12.0
CAP = 18.0
SUMMER_CAP = 9.0           # credits we will suggest for one summer
MAX_SUMMER_CLASSES = 3
_MAX_TRIALS = 200
# How far past an even split a semester may fill. The last try packs big classes first:
# a 9-credit block needs its room before 3-credit classes take it.
_BIG_FIRST = CAP + 1
_PADS = (0.0, 1.5, 3.0, CAP, _BIG_FIRST)
_SEASONS = ("SP", "SU", "FA")


# ── Terms as integers (chronological) ────────────────────────────────────────

def t_num(term: str) -> int:
    season, year = term.split()
    return int(year) * 3 + _SEASONS.index(season)


def t_str(n: int) -> str:
    return f"{_SEASONS[n % 3]} {n // 3}"


def is_summer(n: int) -> bool:
    return n % 3 == 1


def next_regular(n: int) -> int:
    n += 1
    return n + 1 if is_summer(n) else n


def add_regular(n: int, k: int) -> int:
    """The k-th Fall/Spring term after n."""
    for _ in range(k):
        n = next_regular(n)
    return n


# ── Target: senior spring ────────────────────────────────────────────────────

def target_term(courses: list[dict], base_term: str, plan_terms: int = 8,
                ends_in_summer: bool = False) -> tuple[str | None, bool]:
    """(the term the student should graduate by, whether it is an estimate).

    The plan's length in Fall/Spring terms counted from the first one on the
    transcript. A term with no classes between two that have them is time off and
    does not count. (None, _) when we can't tell or the date has already passed: a
    wrong "you're late" is worse than none.

    Transfer students: under a year of transfer credit is usually dual enrollment,
    so it is ignored; a year or more moves the target up by whole years. AP credit
    never does. Rows saved before `test_credit` was recorded can't be told apart,
    so a year or more of those means we can't tell."""
    base = t_num(base_term)
    enrolled = set()
    for c in courses:
        term = c.get("term") or ""
        if c.get("status") == "transfer" or len(term.split()) != 2 or term[:2] not in _SEASONS:
            continue
        n = t_num(term)
        if not is_summer(n):
            enrolled.add(n)
    if not enrolled:
        # Nothing but summer classes (or nothing at all): the plan starts next term.
        used = 0
    else:
        last = max(enrolled)
        used = len(enrolled)
        while last < base:                    # stale transcript: terms since then
            last = next_regular(last)
            used += last <= base

    transfer = [c for c in courses if c.get("status") == "transfer"]
    credit = lambda rows: sum(float(c.get("credits_earned") or 0) for c in rows)
    estimated = False
    if credit([c for c in transfer if "test_credit" not in c]) >= 24:
        return None, True
    college = credit([c for c in transfer if not c.get("test_credit")])
    if college >= 24:
        used += 2 * round(college / 30)
        estimated = True

    left = plan_terms - used
    if left < 0 or (left == 0 and estimated):
        return None, estimated
    target = add_regular(base, left) if left else base
    if ends_in_summer and target % 3 == 0:
        target += 1
    return t_str(target), estimated


# ── Scheduling ───────────────────────────────────────────────────────────────

class Problem:
    """The remaining plan as a scheduling problem.

    items      course dicts, in plan order
    at         their current terms (ints)
    cr         their credits
    needs      per item, [(provider item indexes, strictly earlier)]
    fixed      {item: term} that may not move (pins, a term under way, summer work)
    interns    internship items: placed in a summer after everything else
    floor      {item: earliest term} beyond what `needs` implies
    first      first Fall/Spring term classes may be placed in
    base       last term already taken or under way
    """

    def __init__(self, items, at, cr, needs, fixed, interns, floor, first, base):
        self.items, self.at, self.cr, self.needs = items, at, cr, needs
        self.fixed, self.interns, self.floor = fixed, interns, floor
        self.first, self.base = first, base

    def _met(self, i, pos, t) -> bool:
        return all(any(pos[j] < t if st else pos[j] <= t for j in js if j in pos)
                   for js, st in self.needs[i] if any(j in pos for j in js))

    def bounds(self, regs, fixed, skip):
        """(earliest, latest, binding predecessor) per item within `regs`."""
        up = lambda t: next((r for r in regs if r >= t), regs[-1] + 1000)
        down = lambda t: next((r for r in reversed(regs) if r <= t), -1)
        ids = [i for i in range(len(self.items)) if i not in skip]
        early = {i: fixed.get(i, up(self.floor.get(i, regs[0]))) for i in ids}
        why: dict[int, int] = {}
        for _ in ids:
            changed = False
            for i in ids:
                if i in fixed:
                    continue
                for js, st in self.needs[i]:
                    js = [j for j in js if j in early]
                    if not js:
                        continue
                    j = min(js, key=early.get)
                    e = up(early[j] + (1 if st else 0))
                    if e > early[i]:
                        early[i], why[i], changed = e, j, True
            if not changed or max(early.values()) > regs[-1] + 5000:
                break
        late = {i: fixed.get(i, regs[-1]) for i in ids}
        for _ in ids:
            changed = False
            for i in ids:
                for js, st in self.needs[i]:
                    if len(js) != 1:
                        continue              # any one of several: checked on placement
                    j = next(iter(js))
                    if j not in late or j in fixed:
                        continue
                    # A pin already ahead of its prerequisite is the student's call.
                    if i in self.fixed and not self._was_met(i, js, st):
                        continue
                    v = down(late[i] - (1 if st else 0))
                    if v < late[j]:
                        late[j], changed = v, True
            if not changed:
                break
        return early, late, why

    def _was_met(self, i, js, st) -> bool:
        return any(self.at[j] < self.at[i] if st else self.at[j] <= self.at[i] for j in js)

    def schedule(self, end, summer=None, fixed=None, skip=frozenset(), pad=0.0):
        """Place everything by `end` (a Fall/Spring term), or None. `summer` maps
        items to a summer term being tried out."""
        summer = summer or {}
        fixed = {i: t for i, t in {**(self.fixed if fixed is None else fixed), **summer}.items()
                 if i not in skip}
        skip = set(skip) | {i for i in self.interns if i not in fixed}
        regs, t = [], self.first
        while t <= end:
            regs.append(t)
            t = next_regular(t)
        if not regs or any(t > end for t in fixed.values()):
            return None
        early, late, _ = self.bounds(regs, fixed, skip)
        self.tight = any(early[i] > late[i] for i in early)
        if self.tight:                        # a chain too long: no packing helps
            return None

        pos = dict(fixed)
        todo = [i for i in early if i not in fixed]
        load = {r: sum(self.cr[i] for i, t in fixed.items() if t == r) for r in regs}

        def bundle(i, t, have):
            """i plus the corequisites that must come with it in term t, or None."""
            out = have | {i}
            for js, st in self.needs[i]:
                js = [j for j in js if j not in skip]
                if not js or any(j in pos and (pos[j] < t if st else pos[j] <= t) for j in js):
                    continue
                if st:
                    return None
                if out & set(js):
                    continue
                for j in js:
                    got = bundle(j, t, out) if j in todo and early[j] <= t else None
                    if got:
                        out = got
                        break
                else:
                    return None
            return out

        for k, r in enumerate(regs):
            left = sum(self.cr[i] for i in todo)
            room = left + sum(load[x] for x in regs[k:])
            goal = min(CAP, max(FULL_TIME, room / (len(regs) - k)) + pad)
            for urgent in (True, False):
                big = (lambda i: -self.cr[i]) if pad == _BIG_FIRST else (lambda i: 0)
                for i in sorted(todo, key=lambda i: (late[i], big(i), self.at[i] > r, self.at[i], i)
                                if urgent else (big(i), self.at[i] > r, late[i], self.at[i], i)):
                    if i not in todo or early[i] > r or (urgent and late[i] > r):
                        continue
                    if not urgent and load[r] >= FULL_TIME and load[r] + self.cr[i] / 2 > goal:
                        continue
                    group = bundle(i, r, set())
                    if group is None:
                        continue
                    add = sum(self.cr[j] for j in group)
                    if load[r] + add > CAP:
                        continue
                    for j in group:
                        pos[j] = r
                        todo.remove(j)
                    load[r] += add
            if any(late[i] <= r for i in todo):
                return None
        if todo:
            return None
        if not self._place_interns(pos, max(pos.values(), default=self.first)):
            return None
        # Last check, over everything: no requisite broken that wasn't already (a pin
        # placed ahead of its prerequisite is the student's call).
        for i, t in pos.items():
            for js, st in self.needs[i]:
                js = {j for j in js if j in pos}
                if js and not any(pos[j] < t if st else pos[j] <= t for j in js) and (
                        i in summer or i not in self.fixed or self._was_met(i, js, st)):
                    return None
        return pos

    def _place_interns(self, pos, end) -> bool:
        """The summer that opens senior year; else any summer left; else the latest
        term with room. False when its prerequisites or the cap allow none."""
        for i in self.interns:
            if i in pos:
                continue
            last_fall = end if end % 3 == 2 else end - 1 if end % 3 == 0 else end + 1
            summers = [s for s in range(self.base + 1, end) if is_summer(s)]
            summers.sort(key=lambda s: (s != last_fall - 1, -s))
            keep = [self.at[i]] if self.base < self.at[i] <= end else []
            load = self.loads(pos)
            regs = [t for t in range(end, self.first - 1, -1) if not is_summer(t)]
            roomy = [t for t in regs if load.get(t, 0.0) + self.cr[i] <= CAP]
            at = next((s for s in keep + summers + roomy if self._met(i, pos, s)), None)
            if at is None:
                return False
            pos[i] = at
        return True

    # ── Judging a plan ───────────────────────────────────────────────────────

    def loads(self, pos) -> dict[int, float]:
        out: dict[int, float] = {}
        for i, t in pos.items():
            if not is_summer(t):
                out[t] = out.get(t, 0.0) + self.cr[i]
        return out

    def score(self, pos, target):
        load = self.loads(pos)
        open_ = {t: c for t, c in load.items() if t >= self.first}
        last = max(open_, default=0)
        return (max(0, max(pos.values(), default=0) - target) if target else 0,
                sum(c > CAP for c in open_.values()),
                sum(c < FULL_TIME for t, c in open_.items() if t != last),
                max(0.0, FULL_TIME - open_.get(last, FULL_TIME)),
                sum(t != self.at[i] for i, t in pos.items()))

    def best(self, target, ends, **kw):
        found = [p for end in ends for pad in _PADS
                 if (p := self.schedule(end, pad=pad, **kw)) is not None]
        return min(found, key=lambda p: self.score(p, target), default=None)

    def feasible(self, target, **kw):
        """The first schedule that finishes by `target`, or None."""
        end = target - 1 if is_summer(target) else target
        for pad in _PADS:
            self.tight = False
            got = self.schedule(end, pad=pad, **kw)
            if got is not None and max(got.values(), default=0) <= target:
                return got
            if self.tight:
                return None
        return None


def regular_range(first: int, last: int) -> list[int]:
    out = []
    while first <= last:
        out.append(first)
        first = next_regular(first)
    return out


def fit(p: Problem, target: int | None) -> dict[int, int]:
    """The plan to show: item -> term. The current one unless a better one exists."""
    now = dict(enumerate(p.at))
    current = p.score(now, target)
    if not any(current[:4]):
        return now
    last = max((t for t in p.at if not is_summer(t)), default=p.first)
    if target:
        last = max(last, min(target, max(p.at)))
    better = p.best(target, regular_range(p.first, last))
    return better if better is not None and p.score(better, target) < current else now


def explain(p: Problem, target: int, summer_after: int) -> dict:
    """Why the plan runs past `target`, and the summer classes (if any) that would
    fix it. `summer_after`: only summers later than this can still be planned."""
    end = target if not is_summer(target) else target - 1
    tries = lambda **kw: end >= p.first and p.feasible(target, **kw) is not None

    # A class the student moved themselves: the fix is to move it back.
    pins = [i for i in p.fixed if p.items[i].get("pinned")]
    if pins:
        without = lambda out: {i: t for i, t in p.fixed.items() if i not in out}
        for i in sorted(pins, key=lambda i: -p.fixed[i]):
            if tries(fixed=without({i})):
                return {"kind": "pinned", "items": [i], "summer": None}

    # Unless a chain or a minor is to blame: the classes left don't fit the terms left.
    reason = {"kind": "credits", "items": [], "summer": None}
    regs = regular_range(p.first, end)
    creds = {i for i, c in enumerate(p.items) if c.get("credential")}
    total = sum(p.cr[i] for i in range(len(p.items)) if i not in p.interns and i not in p.fixed)
    room = sum(max(0.0, CAP - sum(p.cr[i] for i, t in p.fixed.items() if t == r)) for r in regs)
    critical: list[int] = []
    if regs:
        skip = set(p.interns)
        early, late, why = p.bounds(regs, {i: t for i, t in p.fixed.items() if i not in skip}, skip)
        critical = [i for i in early if early[i] > late[i]]
        ends_late = [i for i in critical if early[i] > regs[-1]]
        if ends_late:
            chains: list[list[int]] = []
            for i in sorted(ends_late, key=lambda i: (-early[i], i)):
                chain = [i]
                while chain[-1] in why and why[chain[-1]] not in chain:
                    chain.append(why[chain[-1]])
                if not any(set(chain) & set(c) for c in chains):
                    chains.append(chain[::-1])
            reason.update(kind="chain", items=chains[0], chains=chains)
    if creds and tries(skip=frozenset(creds)):
        reason.update(kind="credential", items=sorted(creds)[:1])

    # Summer classes. Only classes that matter: the ones on a chain that is too long,
    # or (too many credits) anything, blank gen-ed / elective slots first.
    summers = [s for s in range(max(summer_after, p.base) + 1, target) if is_summer(s)]
    # A suggestion is saved against the slot's key, so a slot without one, or sharing
    # one (two "GQ" gen eds), can't be moved on its own.
    keys = Counter(c.get("slot_key") for c in p.items)
    free = [i for i, c in enumerate(p.items) if i not in p.fixed and i not in p.interns
            and c.get("slot_key") and keys[c["slot_key"]] == 1]
    pool = [i for i in critical if i in free]
    if total > room or not pool:
        # Gen eds and electives are the likeliest to run in a summer.
        ease = lambda i: (0 if p.items[i].get("is_pool") and
                          p.items[i].get("slot_kind") in ("gen_ed", "elective")
                          else 1 if p.items[i].get("is_pool") else 2)
        pool += [i for i in sorted(free, key=lambda i: (ease(i), i))
                 if i not in pool]
    pool = pool[:14]

    def fixes(plan: dict[int, int]) -> bool:
        got = p.feasible(target, summer=plan)
        if got is None:
            return False
        used = sorted(set(plan.values()))
        reason["summer"] = {"items": plan, "graduates": max(got.values()),
                            "internship": any(got[i] in used for i in p.interns)}
        return True

    if total > room:
        # Too many credits: move the first few out, filling the nearest summer first.
        plan: dict[int, int] = {}
        for i in pool:
            s = next((s for s in summers if p.cr[i] + sum(
                p.cr[j] for j, t in plan.items() if t == s) <= SUMMER_CAP), None)
            if s is None:
                continue
            plan[i] = s
            if sum(p.cr[j] for j in plan) >= total - room and fixes(dict(plan)):
                return reason
    trials = 0
    for size in range(1, MAX_SUMMER_CLASSES + 1):
        for group in combinations(pool, size):
            for spread in product(summers, repeat=size):
                plan = dict(zip(group, spread))
                if any(sum(p.cr[i] for i, t in plan.items() if t == s) > SUMMER_CAP
                       for s in summers):
                    continue
                trials += 1
                if trials > _MAX_TRIALS:
                    return reason
                if fixes(plan):
                    return reason
    return reason
