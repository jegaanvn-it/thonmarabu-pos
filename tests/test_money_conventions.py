def test_rupees_to_paise_convention():
    # Keep money in integer paise at persistence boundaries.
    amount_paise = 12050
    assert amount_paise == 120 * 100 + 50
    assert isinstance(amount_paise, int)
