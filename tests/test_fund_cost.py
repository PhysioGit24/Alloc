from app import fund_cost


def test_irish_s_and_p_beats_an_israeli_fund_abroad():
    assert fund_cost.cost("IE00B3YCGJ38") < fund_cost.cost("IL0011234567", fee=0.72, abroad=1.0)


def test_bonds_have_no_drag_and_unknowns_are_none():
    assert fund_cost.cost("IE00BF2GFJ42") == 0.06
    assert fund_cost.cost("IL0011234567", fee=0.5) == 0.5
    assert fund_cost.cost("IE0000000000") is None and fund_cost.cost("IL0011234567") is None and fund_cost.cost("") is None


def test_mixed_fund_gets_half_the_drag():
    assert fund_cost.cost("IL0011234567", fee=0.5, abroad=0.5) == 0.5 + 0.15
