"""Regexes of the rules, evaluated in bounded time (C-008).

Python's re backtracks and holds the GIL: a pattern such as (a|a)+$ doubles its running time
with each character and freezes the whole server, and no thread can interrupt it. A pattern
that cannot backtrack much is given to re as before. The others are run by a small automaton
simulation (Program): it follows every possible path at once, so its time grows with the text
length times the pattern size, and it answers "does it match" exactly as re does (each
character and anchor test is still made by re). Back references and atomic or possessive
constructs cannot be simulated: with them, a pattern that could backtrack a lot is reported as
unsupported.

The parser is re's own (private module re._parser, present since Python 3.11): the pattern
is read the same way by both engines.
"""

import re
from functools import lru_cache
from re import _compiler, _constants as sre, _parser
from typing import Literal, Optional

MAX_REGEX_LENGTH = 200
_OPEN_ENDED_REPEAT = re.compile(r"\{\d*,\}")

# Fast path limits: alternatives and optional parts multiply into at most this many paths,
# and this many repeats may have a variable length (two where re is the only possible engine).
_MAX_PATHS = 16
_MAX_WIDE_REPEATS = 1
# Two such repeats cost re the cube of the text length: a few milliseconds up to this length.
# Bank labels are shorter, so ordinary patterns such as "^VIR\\s+.*SALAIRE" keep re's speed.
_SHORT_TEXT = 200
# Size limits of the simulation: states of the automaton, lookarounds inside lookarounds,
# and entries of its transition cache.
_MAX_STATES = 600
_MAX_LOOK_DEPTH = 2
_MAX_CACHE = 4000

_REPEATS = (sre.MAX_REPEAT, sre.MIN_REPEAT)
_LOOKAROUNDS = (sre.ASSERT, sre.ASSERT_NOT)
_CHARACTERS = (sre.LITERAL, sre.NOT_LITERAL, sre.IN, sre.ANY, sre.CATEGORY)

Problem = Literal["too_long", "complex", "unsupported"]


@lru_cache(maxsize=1024)
def regex_complexity_error(pattern: str) -> Optional[Literal["too_long", "complex"]]:
    """Refusal of the patterns that were already refused before the bounded engine.

    "too_long": over MAX_REGEX_LENGTH characters. "complex": a group whose
    content has an unbounded quantifier (+, *, {n,}) and which is itself
    followed by +, * or {. Some safe patterns are rejected on purpose.
    """
    if len(pattern) > MAX_REGEX_LENGTH:
        return "too_long"
    # One flag per open group: does its content contain an unbounded quantifier?
    stack: list[bool] = []
    index = 0
    size = len(pattern)
    while index < size:
        char = pattern[index]
        if char == "\\":
            index += 2
            continue
        if char == "[":
            index += 1
            if index < size and pattern[index] == "^":
                index += 1
            if index < size and pattern[index] == "]":
                index += 1
            while index < size and pattern[index] != "]":
                index += 2 if pattern[index] == "\\" else 1
            index += 1
            continue
        if char == "(":
            stack.append(False)
        elif char in "+*":
            if stack:
                stack[-1] = True
        elif char == "{":
            if _OPEN_ENDED_REPEAT.match(pattern, index) and stack:
                stack[-1] = True
        elif char == ")" and stack:
            inner_quantified = stack.pop()
            if index + 1 < size and pattern[index + 1] in "+*{":
                if inner_quantified:
                    return "complex"
                # A repeated group counts as a quantifier for its parent.
                inner_quantified = True
            if inner_quantified and stack:
                stack[-1] = True
        index += 1
    return None


def _children(op, value) -> list:
    """Sub-patterns of one parsed node."""
    if op is sre.BRANCH:
        return list(value[1])
    if op is sre.SUBPATTERN:
        return [value[3]]
    if op in _REPEATS or op is sre.POSSESSIVE_REPEAT:
        return [value[2]]
    if op in _LOOKAROUNDS:
        return [value[1]]
    if op is sre.ATOMIC_GROUP:
        return [value]
    if op is sre.GROUPREF_EXISTS:
        return [branch for branch in value[1:] if branch is not None]
    return []


def _backtracking(nodes) -> tuple[int, int, bool, bool]:
    """What makes re backtrack in parsed nodes.

    Returns (paths, wide, choice, nested): the product of the alternatives and optional parts,
    the number of repeats of variable length, whether there is any choice at all, and whether a
    choice is repeated (the exponential case).
    """
    paths, wide, choice, nested = 1, 0, False, False
    for op, value in nodes:
        inner_paths, inner_choice = 1, False
        for child in _children(op, value):
            child_paths, child_wide, child_choice, child_nested = _backtracking(child)
            inner_paths *= child_paths
            wide += child_wide
            inner_choice |= child_choice
            nested |= child_nested
        choice |= inner_choice
        if op is sre.BRANCH:
            paths *= inner_paths * len(value[1])
            choice = True
        elif op in _REPEATS or op is sre.POSSESSIVE_REPEAT:
            low, high = value[0], value[1]
            nested |= inner_choice and high > 1
            if high - low > 1:
                wide += 1
                choice = True
            elif high != low:
                paths *= 2
                choice = True
            # A fixed repeat of alternatives multiplies them: (a|a){20} is 2 ** 20 paths.
            paths *= inner_paths ** min(max(low, 1), 20)
        else:
            paths *= inner_paths
        paths = min(paths, _MAX_PATHS + 1)
    return paths, wide, choice, nested


def _uses(nodes, ops) -> bool:
    """Whether any node, at any depth, has one of the given opcodes."""
    return any(
        op in ops or any(_uses(child, ops) for child in _children(op, value))
        for op, value in nodes
    )


def _one_node(op, value, flags: int) -> re.Pattern:
    """re's own matcher for one node (a character or an anchor) under exactly these flags.

    The parser state is a new one: compile() adds the flags of the state to the given ones,
    which would bring back a flag that a (?-i:...) group removed.
    """
    return _compiler.compile(_parser.SubPattern(_parser.State(), [(op, value)]), flags)


class _TooBig(Exception):
    """The pattern cannot be turned into an automaton (too big, or a construct it cannot follow)."""


class _Automaton:
    """One automaton of a Program: the pattern itself, or the inside of a lookaround."""

    def __init__(self) -> None:
        self.entry = 0
        self.accept = 0
        # Zero width tests met on the way: anchors and lookarounds, in no particular order.
        self.tests: list = []


class Program:
    """A regex compiled to an automaton that is simulated without backtracking.

    States are numbers. epsilon[s] lists the (test index or None, next state) moves that read
    nothing; reads[s] is the (character test, next state) move of a state that reads one.
    """

    def __init__(self) -> None:
        self.epsilon: list[list] = []
        self.reads: list = []
        self.main = _Automaton()
        # (automaton, frozenset of states, results of its tests) -> (reading states, accepted)
        self._closures: dict = {}
        # (frozenset of reading states, character) -> states reached
        self._steps: dict = {}

    @classmethod
    def build(cls, pattern: str, flags: int = re.IGNORECASE) -> Optional["Program"]:
        """The automaton of a pattern, or None when it cannot be simulated. Raises re.error."""
        parsed = _parser.parse(pattern, flags)
        program = cls()
        try:
            program.main = program._automaton(parsed, parsed.state.flags | flags, 0)
        except _TooBig:
            return None
        return program

    # ---- Construction ----

    def _state(self) -> int:
        """A new state; _TooBig over the size limit."""
        if len(self.epsilon) >= _MAX_STATES:
            raise _TooBig
        self.epsilon.append([])
        self.reads.append(None)
        return len(self.epsilon) - 1

    def _automaton(self, nodes, flags: int, depth: int) -> _Automaton:
        """An automaton for a list of parsed nodes, with its own entry, accept state and tests."""
        automaton = _Automaton()
        automaton.entry = self._state()
        automaton.accept = self._sequence(nodes, automaton.entry, flags, depth, automaton)
        return automaton

    def _sequence(self, nodes, state: int, flags: int, depth: int, automaton) -> int:
        """Add the nodes one after the other from state; return the state reached."""
        for op, value in nodes:
            state = self._node(op, value, state, flags, depth, automaton)
        return state

    def _node(self, op, value, state: int, flags: int, depth: int, automaton) -> int:
        """Add one parsed node from state; return the state reached."""
        if op in _CHARACTERS:
            end = self._state()
            # A node of one character: re itself says whether a character fits it.
            single = _one_node(op, value, flags)
            self.reads[state] = (single.match, end)
            return end
        if op is sre.AT:
            anchor = _one_node(op, value, flags)
            return self._test(state, automaton, ("anchor", anchor))
        if op is sre.SUBPATTERN:
            _, added, removed, inner = value
            # Same rule as re: a type flag (ASCII, UNICODE) added here replaces the current one.
            if added & _parser.TYPE_FLAGS:
                flags &= ~_parser.TYPE_FLAGS
            return self._sequence(inner, state, (flags | added) & ~removed, depth, automaton)
        if op is sre.BRANCH:
            end = self._state()
            for branch in value[1]:
                start = self._state()
                self.epsilon[state].append((None, start))
                last = self._sequence(branch, start, flags, depth, automaton)
                self.epsilon[last].append((None, end))
            return end
        if op in _REPEATS:
            return self._repeat(value, state, flags, depth, automaton)
        if op in _LOOKAROUNDS:
            if depth >= _MAX_LOOK_DEPTH:
                raise _TooBig
            direction, inner = value
            width = inner.getwidth()[0] if direction < 0 else 0
            look = self._automaton(inner, flags, depth + 1)
            return self._test(state, automaton, ("look", look, width, op is sre.ASSERT_NOT))
        raise _TooBig

    def _test(self, state: int, automaton: _Automaton, test: tuple) -> int:
        """A move that reads nothing and is allowed only where the test holds."""
        end = self._state()
        self.epsilon[state].append((len(automaton.tests), end))
        automaton.tests.append(test)
        return end

    def _repeat(self, value, state: int, flags: int, depth: int, automaton) -> int:
        """A repeat: the minimum number of copies, then optional copies or a loop."""
        low, high, inner = value
        unbounded = high == sre.MAXREPEAT
        if low > _MAX_STATES or (not unbounded and high > _MAX_STATES):
            raise _TooBig

        def copy(start: int) -> int:
            """One more copy of the repeated nodes; each takes a state, so that the limit holds."""
            fresh = self._state()
            self.epsilon[start].append((None, fresh))
            return self._sequence(inner, fresh, flags, depth, automaton)

        for _ in range(low):
            state = copy(state)
        end = self._state()
        if unbounded:
            loop = self._state()
            self.epsilon[state].append((None, loop))
            self.epsilon[copy(loop)].append((None, loop))
            self.epsilon[loop].append((None, end))
            return end
        for _ in range(high - low):
            self.epsilon[state].append((None, end))
            state = copy(state)
        self.epsilon[state].append((None, end))
        return end

    # ---- Simulation ----

    def search(self, text: str) -> bool:
        """Whether the pattern matches somewhere in text, as re.search would say."""
        return self._run(self.main, text, 0, anywhere=True)

    def _holds(self, test: tuple, text: str, position: int) -> bool:
        """Whether an anchor or a lookaround holds at this position."""
        if test[0] == "anchor":
            return test[1].match(text, position) is not None
        _, look, width, negated = test
        found = position >= width and self._run(look, text, position - width, anywhere=False)
        return found != negated

    def _closure(self, automaton: _Automaton, states: frozenset, results: tuple) -> tuple[frozenset, bool]:
        """(states that read a character, accept state reached) from the given states."""
        key = (automaton, states, results)
        known = self._closures.get(key)
        if known is not None:
            return known
        seen = set(states)
        todo = list(states)
        while todo:
            for test, end in self.epsilon[todo.pop()]:
                if end not in seen and (test is None or results[test]):
                    seen.add(end)
                    todo.append(end)
        known = (frozenset(s for s in seen if self.reads[s] is not None), automaton.accept in seen)
        if len(self._closures) >= _MAX_CACHE:
            self._closures.clear()
        self._closures[key] = known
        return known

    def _run(self, automaton: _Automaton, text: str, start: int, anywhere: bool) -> bool:
        """Follow every path from start (or from every later position too when anywhere)."""
        states: frozenset = frozenset()
        for position in range(start, len(text) + 1):
            if anywhere or position == start:
                states = states | {automaton.entry}
            if not states:
                return False
            results = tuple(self._holds(test, text, position) for test in automaton.tests)
            reading, accepted = self._closure(automaton, states, results)
            if accepted:
                return True
            if position == len(text):
                break
            key = (reading, text[position])
            states = self._steps.get(key)
            if states is None:
                states = frozenset(
                    self.reads[s][1] for s in reading if self.reads[s][0](text[position])
                )
                if len(self._steps) >= _MAX_CACHE:
                    self._steps.clear()
                self._steps[key] = states
        return False


@lru_cache(maxsize=1024)
def _engine(pattern: str) -> tuple[Optional[Problem], object]:
    """(problem, search function) of a pattern; exactly one is set. Raises re.error."""
    problem = regex_complexity_error(pattern)
    if problem is not None:
        return problem, None
    compiled = re.compile(pattern, re.IGNORECASE)
    parsed = _parser.parse(pattern, re.IGNORECASE)
    paths, wide, _, nested = _backtracking(parsed)
    re_only = _uses(parsed, (sre.GROUPREF, sre.GROUPREF_EXISTS, sre.ATOMIC_GROUP, sre.POSSESSIVE_REPEAT))
    cheap = not nested and paths <= _MAX_PATHS
    # With back references or atomic groups re is the only engine there is: two wide repeats pass.
    if cheap and wide <= _MAX_WIDE_REPEATS + re_only:
        return None, compiled.search
    program = None if re_only else Program.build(pattern)
    if program is None:
        return "unsupported", None
    if cheap and wide == _MAX_WIDE_REPEATS + 1:
        return None, lambda text: (compiled.search if len(text) <= _SHORT_TEXT else program.search)(text)
    return None, program.search


def problem(pattern: str) -> Optional[Problem]:
    """Why a rule pattern is never evaluated, or None when it is (an invalid regex gives None)."""
    try:
        return _engine(pattern)[0]
    except re.error:
        return None


def search(pattern: str, text: str) -> bool:
    """Case-insensitive re.search in bounded time; False for a pattern with a problem.

    Raises re.error for an invalid pattern.
    """
    function = _engine(pattern)[1]
    return function is not None and bool(function(text))
