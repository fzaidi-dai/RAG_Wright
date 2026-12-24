"""Which member of a route takes a task, declared by kind of task and checked in code (model routing, MR-6).

A `Route`'s own function can choose by any rule. `RoutePolicy` is the choice most products need, declared: what kinds of
task there are, which members each kind prefers, what it needs of a model, and how well each member was measured to do it.
**What a model can do is a fact, so code checks it** against the model's profile: a member that cannot take the task's
images, cannot hold it, or is below the quality floor is never chosen. **What is not known is not read as able**: a
profile that does not say, or a member nobody measured, does not qualify where the task needs it.

**When no member qualifies the task is refused**, with the reason, because a poor answer that looks like a good one costs
more than none; `when_none_fits="default"` runs the default instead. Nothing here learns or predicts: the preferences are
the product's, from its own measurements.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages.utils import count_tokens_approximately

logger = logging.getLogger(__name__)

#: What the decision model is asked when a policy has no function of its own.
WHICH_KIND = "Which kind of task is this?"


@dataclass(frozen=True, slots=True)
class Refused:
    """No member takes the task, and why. The worker ends without running one."""

    why: str


@dataclass(frozen=True, slots=True)
class TaskKind:
    """One kind of task."""

    #: What makes a task this kind, in a sentence: the decision model tells kinds apart by it.
    when: str = ""
    #: The members to use, best first; the default and then the others follow them.
    prefer: tuple[str, ...] = ()
    #: What the model must read, beyond what the task itself carries (its tools may return images): of "text", "image",
    #: "audio", "video", "file".
    input_kinds: frozenset[str] = frozenset()
    #: The context the work takes, tool results included, in tokens.
    context_tokens: int = 0
    #: The share of this kind each member was measured to get right, 0 to 1; a cascade's stronger member may be named too.
    quality: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Needs:
    """What a task itself carries: the kinds of its content, and about how many tokens."""

    input_kinds: frozenset[str]
    context_tokens: int


def carried_by(messages: list) -> Needs:
    """Read off the messages a worker is given, whatever the task's kind says."""
    kinds = {block["type"] for message in messages for block in message.content_blocks}
    return Needs(frozenset(kinds & {"text", "image", "audio", "video", "file"}), count_tokens_approximately(messages))


#: A policy's function: the kind of a task, or `None` when it is none of them.
KindOf = Callable[[Any], "str | None | Awaitable[str | None]"]


@dataclass(frozen=True, slots=True)
class RoutePolicy:
    """A `Route`'s `choose`, declared: `Route(members, default=, choose=RoutePolicy(kinds={...}))`.

    A task runs on the first member its kind prefers that qualifies, then the default, then the others in order. A task
    of no known kind starts at the default. As the first member of a `Cascade`, it hands a task no cheap member
    qualifies for to the stronger one, and moves nothing up to a stronger one that does not qualify.
    """

    kinds: Mapping[str, TaskKind]
    #: Without one, the decision model tells the kind from each kind's `when`; less sure than the route's `threshold`,
    #: or unavailable, the task has no kind. It is given the `RouteTask`.
    kind_of: KindOf | None = None
    #: The least measured quality a member needs for a task whose kind is known.
    floor: float | None = None
    when_none_fits: Literal["refuse", "default"] = "refuse"

    def __post_init__(self) -> None:
        if not self.kinds:
            raise ValueError("a policy needs at least one kind of task")
        if self.kind_of is None and (len(self.kinds) < 2 or not all(kind.when for kind in self.kinds.values())):
            raise ValueError("with no `kind_of`, the decision model tells kinds apart: give at least two, each with a `when`")
        if self.floor is not None and not 0.0 <= self.floor <= 1.0:
            raise ValueError(f"floor={self.floor!r} is not a share between 0 and 1")
        if self.when_none_fits not in ("refuse", "default"):
            raise ValueError(f"when_none_fits={self.when_none_fits!r} is neither 'refuse' nor 'default'")

    def check_members(self, members: Iterable[str]) -> None:
        """Refuse a preference for a member the route does not have."""
        preferred = {name for kind in self.kinds.values() for name in kind.prefer}
        if unknown := preferred - set(members):
            raise ValueError(f"the policy prefers {sorted(unknown)}, which are not members of its route")

    async def kind_for(self, task: Any, decider: Any, threshold: float) -> tuple[str | None, str]:
        """The task's kind, and how it was told, or why it was not."""
        if self.kind_of is None:
            told = await decider.choose(task.run, task.brief, WHICH_KIND, {name: k.when for name, k in self.kinds.items()})
            if told is None:
                return None, "no kind: the decision model was unavailable"
            if told.confidence < threshold:
                return None, f"no kind: the decision model said {told.choice} at only {told.confidence:.2f}"
            return told.choice, f"a {told.choice} task ({told.confidence:.2f})"
        try:
            kind = self.kind_of(task)
            if inspect.isawaitable(kind):
                kind = await kind
        except Exception as error:  # noqa: BLE001 - the task is still done, by the default
            logger.warning("route_policy_kind_failed worker=%s", task.worker, exc_info=True)
            return None, f"no kind: telling it failed ({type(error).__name__})"
        if kind is None:
            return None, "no kind"
        if kind not in self.kinds:
            logger.warning("route_policy_unknown_kind worker=%s kind=%r", task.worker, kind)
            return None, f"no kind: {kind!r} is not one of the policy's"
        return kind, f"a {kind} task"

    def unfit(self, kind: str | None, carried: Needs, member: str, profile: Any) -> str:
        """Why `member`, on a model with this `profile` (`None`: unknown), does not qualify; empty when it does."""
        of = self.kinds.get(kind, TaskKind())
        needed = carried.input_kinds | of.input_kinds
        # every model reads text, so only what goes beyond it has to be known of a profile
        missing = needed - {"text"} - (getattr(profile, "input_kinds", None) or frozenset())
        if missing:
            return f"{member} is not known to read {', '.join(sorted(missing))}"
        tokens, holds = max(carried.context_tokens, of.context_tokens), getattr(profile, "context_tokens", None)
        # a size the kind declares must be known to fit; what the task carries is only an estimate of its start
        if (of.context_tokens > 0) if holds is None else (tokens > holds):
            return f"{member} is not known to hold {tokens} tokens"
        if self.floor is not None and kind is not None:
            measured = of.quality.get(member)
            if measured is None:
                return f"{member} is not measured on it"
            if measured < self.floor:
                return f"{member} got {measured:.2f} of them right, under {self.floor:.2f}"
        return ""

    def first_fit(self, kind: str | None, carried: Needs, profiles: Mapping[str, Any], default: str,
                  no_money: Mapping[str, str]) -> tuple[str | None, str]:
        """The first member that qualifies, in the order this kind prefers them, and why those before it do not.
        `no_money` says why a member's next call would pass a spend cap; empty for one that has room."""
        prefer = self.kinds[kind].prefer if kind is not None else ()
        passed: list[str] = []
        for member in dict.fromkeys((*prefer, default, *profiles)):
            why = self.unfit(kind, carried, member, profiles[member]) or no_money[member]
            if not why:
                return member, "; ".join(passed)
            passed.append(why)
        return None, "; ".join(passed)
