
from services.loader import load_scenario

from services.recover import (
    disconnected_population,
    marginal_benefit,
    conventional_strategy,
    optimized_strategy
)


def test_disconnected_population():

    s = load_scenario()

    assert disconnected_population(
        s["towers"], s["population_zones"]
    ) == 3000


def test_marginal_benefit():

    s = load_scenario()

    assert marginal_benefit(
        s["towers"][0],
        s["towers"],
        s["population_zones"]
    ) == 3000

    assert marginal_benefit(
        s["towers"][1],
        s["towers"],
        s["population_zones"]
    ) == 2000


def test_conventional_strategy():

    s = load_scenario()

    assert conventional_strategy(
        s["towers"]
    ) == ["T1", "T2"]


def test_optimized_strategy():

    s = load_scenario()

    assert optimized_strategy(
        s["towers"],
        s["population_zones"]
    ) == ["T2", "T1"]


def test_original_data_unchanged():

    s = load_scenario()

    optimized_strategy(
        s["towers"],
        s["population_zones"]
    )

    assert s["towers"][0].status == "damaged"
    assert s["towers"][1].status == "damaged"
