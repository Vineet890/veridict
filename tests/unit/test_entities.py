from packages.core.contracts import ResolutionStatus
from packages.core.entities import resolve_entities, resolve_entities_detailed


def test_resolves_company():
    assert resolve_entities("Apple faces sanctions") == ["AAPL"]


def test_macro_event_hits_all_tickers():
    assert resolve_entities("Fed raises rates sharply") == ["AAPL", "TSLA"]


def test_expanded_registry_matches_major_issuers():
    assert resolve_entities("JPMorgan beats quarterly net interest income estimates") == ["JPM"]
    assert resolve_entities("Intel delays Ohio foundry expansion") == ["INTC"]
    assert resolve_entities("Boeing faces FAA delivery inspection") == ["BA"]
    assert resolve_entities("Delta Air Lines cuts summer capacity") == ["DAL"]
    assert resolve_entities("Caterpillar sees strong mining equipment backlog") == ["CAT"]


def test_common_word_false_positives_rejected():
    assert resolve_entities_detailed("Record apple harvest boosts Washington cider sales").status == ResolutionStatus.UNRESOLVED
    assert resolve_entities_detailed("Deforestation surges across the Amazon rainforest basin").status == ResolutionStatus.UNRESOLVED
    assert resolve_entities_detailed("Fed up customers demand refunds after outage").status == ResolutionStatus.UNRESOLVED
    assert resolve_entities_detailed("Well-fed cattle prices steady in Midwest auctions").status == ResolutionStatus.UNRESOLVED
    assert resolve_entities_detailed("Researchers report cat behavior study").status == ResolutionStatus.UNRESOLVED


def test_finance_context_overrides_collision_words():
    assert resolve_entities("Apple harvest fears aside, AAPL shares drop on tariff ruling") == ["AAPL"]
    assert resolve_entities("Amazon stock falls despite Amazon warehouse growth") == ["AMZN"]
    assert resolve_entities("Fed up customers boycott Tesla") == ["TSLA"]


def test_ambiguous_words_flagged_without_qualifier():
    assert resolve_entities_detailed("Delta hedging intensifies before expiry").status == ResolutionStatus.AMBIGUOUS
    assert resolve_entities_detailed("Meta announces sweeping strategy shift").status == ResolutionStatus.AMBIGUOUS
    assert resolve_entities_detailed("Target misses seasonal forecast").status == ResolutionStatus.AMBIGUOUS