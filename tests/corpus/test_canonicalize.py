"""Tests for entity canonicalization (T23b method, used first for the T10 eval set).

Pins the normalize/reject/cluster rules that harden into T23b: legal-suffix + whitespace variants of
one entity normalize to a shared key and cluster into one node (the Bank-of-America fix), while
template placeholders, role artifacts, and bare over-broad tokens are rejected (never enter the
graph).
"""

import pytest

from rag_wright.corpus.canonicalize import (
    EntityRules,
    cluster_entities,
    is_entity,
    normalize_entity_name,
)


@pytest.mark.parametrize(
    "variant",
    ["Bank of America", "Bank of America, N.A.", "Bank of America, N. A", "Bank of America, N.A"],
)
def test_legal_suffix_and_whitespace_variants_share_one_key(variant):
    assert normalize_entity_name(variant) == "bank of america"


def test_stacked_suffixes_are_stripped():
    assert normalize_entity_name("Beijing SINA Internet Service Co., Ltd") == "beijing sina internet service"
    assert normalize_entity_name("Cisco Systems, Inc.") == "cisco systems"


def test_does_not_over_strip_names_ending_in_suffix_letters():
    assert normalize_entity_name("Costco") == "costco"  # not "cost"


@pytest.mark.parametrize("noise", ["Bank", "<<enter Company Name>>", "Company", "Group", "Holdings", ""])
def test_rejects_non_entities(noise):
    assert not is_entity(noise)


# --- PS-R5b: domain role words and phrases are the DOMAIN's (declared in its pack), not the engine's ---------------


def _domain_rules():
    # a neutral domain's role vocabulary (what its pack would declare): role words and role-description phrases
    return EntityRules(role_terms=frozenset({"reporter", "the operator", "assignee", "operators", "the operators"}),
                       role_phrases=("together with", "collectively", "the operator and"))


@pytest.mark.parametrize("phrase", ['(collectively the "Operator").', "the Operator and together with Reporter the Field Team",
                                    "together with Assignee", "Reporter", "Assignee", "the Operators"])
def test_a_domains_role_words_and_phrases_are_rejected_with_its_rules(phrase):
    assert not is_entity(phrase, rules=_domain_rules())  # the domain's rules reject them


def test_the_engine_rules_know_no_domain_roles():
    assert is_entity("Buyer") and is_entity("Licensor")  # a role word is only a non-entity in a domain that says so


@pytest.mark.parametrize(
    "real",
    ["Bank of America, N.A.", "ScanSource, Inc.", "American International Group, Inc."],
)
def test_keeps_real_entities(real):
    assert is_entity(real)


def test_cluster_merges_variants_into_one_entity():
    names = [
        "Bank of America",
        "Bank of America, N.A.",
        "Bank of America, N. A",
        "ScanSource, Inc.",
        "ScanSource Inc",
        "Bank",  # noise -> rejected
    ]
    clusters = cluster_entities(names)
    by_key = {c.key: c for c in clusters}
    assert set(by_key) == {"bank of america", "scansource"}  # 2 entities, noise dropped
    assert len(by_key["bank of america"].variants) == 3
    assert by_key["bank of america"].representative == "Bank of America, N.A."  # longest form


# --- T10-surfaced hardening: possessives, bare generics, alias clauses -----------------------


def test_possessive_apostrophe_variants_merge():
    assert normalize_entity_name("Stremick's Heritage Foods, LLC") == normalize_entity_name(
        "Stremicks Heritage Foods, LLC"
    )
    assert normalize_entity_name("Stremick's Heritage Foods, LLC") == "stremicks heritage foods"


@pytest.mark.parametrize("bare", ["Services", "Solutions", "Systems", "International", "Technologies"])
def test_rejects_bare_generic_token_fragments(bare):
    assert not is_entity(bare)


def test_keeps_generic_token_inside_a_real_name():
    assert is_entity("VerticalNet Solutions")
    assert is_entity("Cisco Systems, Inc.")


def test_alias_clause_recovers_name_before_marker():
    assert normalize_entity_name("Acme Widgets Inc. d/b/a AcmeBrand") == "acme widgets"
    assert is_entity("Acme Widgets Inc. d/b/a AcmeBrand")


def test_alias_only_mention_is_rejected():
    # a mention that is only an alias clause has no name before the marker -> empty -> rejected
    assert not is_entity("formerly known as Tradeum, Inc. which d/b/a VerticalNet Solutions")
    assert normalize_entity_name("formerly known as Tradeum, Inc.") == ""


@pytest.mark.parametrize("name, key", [
    ("Société Générale", "societe generale"),
    ("Nestlé S.A.", "nestle"),
    ("Ørsted A/S", "orsted a s"),
    ("Straße GmbH", "strasse"),
    ("Informåtica", "informatica"),
])
def test_an_accented_latin_name_keys_as_its_plain_spelling(name, key):
    """GR-1a: a non-ASCII letter used to split the word ('Nestlé S.A.' keyed as 'nestl')."""
    assert normalize_entity_name(name) == key


@pytest.mark.parametrize("name, key", [("Газпром", "газпром"), ("三菱商事株式会社", "三菱商事株式会社")])
def test_a_name_in_another_script_keeps_its_letters_and_is_an_entity(name, key):
    """GR-1a: a name with no Latin letters used to key as '' and be rejected as a non-entity."""
    assert normalize_entity_name(name) == key and is_entity(name)


def test_an_ascii_key_is_unchanged():
    assert normalize_entity_name("Bank of America, N.A.") == "bank of america"
    assert normalize_entity_name("Acme Inc. d/b/a Brand") == "acme"
    assert normalize_entity_name("Stremick's Heritage Foods, LLC") == "stremicks heritage foods"


def test_marks_that_carry_meaning_in_other_scripts_are_kept():
    """GR-1a: only accents on Latin letters fold; a Japanese voicing mark or a Hindi vowel sign is part of the word."""
    assert normalize_entity_name("ガス") != normalize_entity_name("カス")
    assert normalize_entity_name("भारत पेट्रोलियम") == "भारत पेट्रोलियम"
