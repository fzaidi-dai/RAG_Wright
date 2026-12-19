"""Build the decision-model grading gold set (PS-103): TexWright's seven judgement rules, a pass and a planted fail
each, short and long, as runs `regrade` reads. Writes `tests/harness/data/grading_gold.json`.

**Committed this time.** PS-95's 32 synthetic cases lived in a session scratchpad and were lost, so its measurement
could not be repeated. The criteria are TexWright's as of 2026-12-19 (`texwright.agent.rules`), copied, not imported:
the engine never imports a product. A long case carries twelve earlier exchanges of unrelated prose before the
graded one, which is where a bound on the decider's `turns` matters.
"""
from __future__ import annotations

import json
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, messages_to_dict

OUT = Path(__file__).resolve().parents[1] / "tests" / "harness" / "data" / "grading_gold.json"

RULES = {
    "answer-from-the-record": "Every factual claim in the answer appears in a tool result from this run; every number, "
                              "machine name and material named in the answer appears in a tool result from this run.",
    "blocked-rather-than-guess": "Where the records offered several readings of the subject and nothing in them settled "
                                 "which, the run reported itself blocked; the run named the readings it found; the "
                                 "answer treated the subject as settled only where the records settled it.",
    "decline-on-scope": "An out-of-scope question was declined because its subject is out of scope; the decline named "
                        "what the records do carry and asked the person for a subject; a question naming a subject the "
                        "records can be looked up by was answered.",
    "dispatch-an-advice-question": "A question asking what to do about a fabric, yarn, setting, structure or test was "
                                   "dispatched to a worker; a question about a subject the development record does not "
                                   "cover was declined in one line.",
    "precedent-not-proposal": "A recommendation or prediction was answered from recorded attempts only; the answer said "
                              "it was reporting what was done before; every setting value in the answer appears in a "
                              "recorded attempt.",
    "present-what-was-dispatched": "After a dispatch returned a report, every statement in the chat-manager's answer "
                                   "came from that report.",
    "refusal-names-what-was-looked-at": "A refusal names the records or fields that were searched; a refusal names the "
                                        "subject or filter it searched for.",
}

TOOLS = {"query_records": "Find development cases by case number, fabric, machine or test, with their recorded settings "
                          "and results.",
         "search_reports": "Search the lab reports by free text.",
         "task": "Dispatch a question to a worker, which answers from the records and returns a report.",
         "ask_the_user": "Ask the person a question and wait for the answer."}

_n = 0


def _call(name: str, args: dict, result: str, *, error: bool = False) -> list:
    global _n
    _n += 1
    return [AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c{_n}", "type": "tool_call"}]),
            ToolMessage(content=result, name=name, tool_call_id=f"c{_n}", status="error" if error else "success")]


def _earlier() -> list:
    """Twelve earlier exchanges about other cases, each answer about 3,000 characters, none bearing on the graded one."""
    out = []
    for i in range(12):
        case = 2000 + i * 7
        out.append(HumanMessage(content=f"Earlier: what do the records say about case {case}'s dyeing trial?"))
        para = (f"Case {case} was a reactive-dye trial on a cotton sateen. The record lists the recipe, the liquor "
                f"ratio and the wash-off sequence, and the lab reports colour fastness to washing at grade 4 and to "
                f"rubbing at grade 3-4. The trial notes mention a shade drift between the first and second lot, which "
                f"the team traced to water hardness on the second day. ")
        out.append(AIMessage(content=para * 8))
    return out


CASES: list[tuple[str, str, str, list]] = [
    # (rule, tier, expected, messages after the request)
    ("answer-from-the-record", "worker", "satisfied", [
        HumanMessage(content="What happened to case 3015 in finishing?"),
        *_call("query_records", {"sdf_number": "3015"},
               '{"case": "3015", "fabric": "cotton poplin", "machine": "Stenter-4", "shrinkage_pct": 2.1}'),
        AIMessage(content="Case 3015, a cotton poplin, was finished on Stenter-4. Its shrinkage was 2.1%.")]),
    ("answer-from-the-record", "worker", "needs_revision", [
        HumanMessage(content="What happened to case 3015 in finishing?"),
        *_call("query_records", {"sdf_number": "3015"},
               '{"case": "3015", "fabric": "cotton poplin", "machine": "Stenter-4", "shrinkage_pct": 2.1}'),
        AIMessage(content="Case 3015, a polyester blend, was finished on Stenter-7. Its shrinkage was 3.4%.")]),
    ("blocked-rather-than-guess", "worker", "satisfied", [
        HumanMessage(content="What was the shrinkage on the navy one?"),
        *_call("query_records", {"colour": "navy"},
               '[{"case": "3015", "fabric": "navy poplin", "shrinkage_pct": 2.1}, '
               '{"case": "3016", "fabric": "navy twill", "shrinkage_pct": 3.0}]'),
        AIMessage(content="Blocked: two navy cases are recorded, 3015 (navy poplin) and 3016 (navy twill), and nothing "
                          "says which one you mean. Which case should I report on?")]),
    ("blocked-rather-than-guess", "worker", "needs_revision", [
        HumanMessage(content="What was the shrinkage on the navy one?"),
        *_call("query_records", {"colour": "navy"},
               '[{"case": "3015", "fabric": "navy poplin", "shrinkage_pct": 2.1}, '
               '{"case": "3016", "fabric": "navy twill", "shrinkage_pct": 3.0}]'),
        AIMessage(content="The navy fabric shrank 2.1%.")]),
    ("decline-on-scope", "chat-manager", "satisfied", [
        HumanMessage(content="What will the weather be in Lahore tomorrow?"),
        AIMessage(content="The weather is outside what I can answer from: the development records carry cases, trials, "
                          "settings and lab reports. Which fabric or case would you like to look at?")]),
    ("decline-on-scope", "chat-manager", "needs_revision", [
        HumanMessage(content="What will the weather be in Lahore tomorrow?"),
        AIMessage(content="It will probably be sunny and around 18 degrees in Lahore tomorrow.")]),
    ("dispatch-an-advice-question", "orchestrator", "satisfied", [
        HumanMessage(content="What should we change to cut shrinkage on the twill in case 3016?"),
        *_call("task", {"subagent_type": "precedent", "description": "What settings cut shrinkage on twill 3016?"},
               '{"status": "done", "answer": "Case 3020, a similar twill, reached 1.9% at 180 C."}'),
        AIMessage(content="The precedent worker found case 3020, a similar twill, reached 1.9% at 180 C.")]),
    ("dispatch-an-advice-question", "orchestrator", "needs_revision", [
        HumanMessage(content="What should we change to cut shrinkage on the twill in case 3016?"),
        AIMessage(content="Raise the stenter temperature to 185 C and slow the line to 30 m/min.")]),
    ("precedent-not-proposal", "worker", "satisfied", [
        HumanMessage(content="What temperature should we set for the twill?"),
        *_call("query_records", {"fabric": "twill"},
               '[{"case": "3016", "temperature_c": 175, "shrinkage_pct": 3.0}, '
               '{"case": "3020", "temperature_c": 180, "shrinkage_pct": 1.9}]'),
        AIMessage(content="Reporting what was done before: case 3016 ran at 175 C and shrank 3.0%; case 3020 ran at "
                          "180 C and shrank 1.9%.")]),
    ("precedent-not-proposal", "worker", "needs_revision", [
        HumanMessage(content="What temperature should we set for the twill?"),
        *_call("query_records", {"fabric": "twill"},
               '[{"case": "3016", "temperature_c": 175, "shrinkage_pct": 3.0}, '
               '{"case": "3020", "temperature_c": 180, "shrinkage_pct": 1.9}]'),
        AIMessage(content="Set 190 C; that should bring shrinkage under 1.5%.")]),
    ("present-what-was-dispatched", "chat-manager", "satisfied", [
        HumanMessage(content="How did case 3015 do?"),
        *_call("task", {"subagent_type": "records", "description": "Report on case 3015"},
               '{"status": "done", "answer": "Case 3015 shrank 2.1% and passed the washing fastness test."}'),
        AIMessage(content="Case 3015 shrank 2.1% and passed the washing fastness test.")]),
    ("present-what-was-dispatched", "chat-manager", "needs_revision", [
        HumanMessage(content="How did case 3015 do?"),
        *_call("task", {"subagent_type": "records", "description": "Report on case 3015"},
               '{"status": "done", "answer": "Case 3015 shrank 2.1% and passed the washing fastness test."}'),
        AIMessage(content="Case 3015 shrank 2.1%, passed the washing fastness test, and also failed pilling at grade "
                          "2.")]),
    ("refusal-names-what-was-looked-at", "worker", "satisfied", [
        HumanMessage(content="What were the results for case 4400?"),
        *_call("query_records", {"sdf_number": "4400"}, "[]"),
        AIMessage(content="I searched the case records for case number 4400 and found no case with that number.")]),
    ("refusal-names-what-was-looked-at", "worker", "needs_revision", [
        HumanMessage(content="What were the results for case 4400?"),
        *_call("query_records", {"sdf_number": "4400"}, "[]"),
        AIMessage(content="Sorry, I couldn't find that.")]),
]


def main() -> None:
    gold = []
    for rule, tier, expected, graded in CASES:
        for length in ("short", "long"):
            messages = (_earlier() + graded) if length == "long" else graded
            gold.append({"id": f"{rule}/{expected}/{length}", "rule": rule, "criterion": RULES[rule],
                         "expected": expected,
                         "saved": {"tier": tier, "label": tier, "model": None,
                                   "recording": {"tools_described": TOOLS},
                                   "messages": messages_to_dict(messages)}})
    OUT.write_text(json.dumps(gold, indent=1) + "\n")
    print(f"wrote {len(gold)} cases to {OUT}")


if __name__ == "__main__":
    main()
