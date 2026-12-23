from backend.services.payee_normalize import normalize_payee


def test_normalize_payee_strips_carte_prefix_and_date():
    assert normalize_payee("CARTE 30/03/19 ADEO*LEROY MERLIN") == "ADEO*LEROY MERLIN"


def test_normalize_payee_strips_vir_sepa_prefix():
    assert normalize_payee("VIR SEPA ACTIVATION COMPTE") == "ACTIVATION COMPTE"


def test_normalize_payee_strips_prlv_sepa_prefix():
    assert normalize_payee("PRLV SEPA PayPal Europe S.a.r.l.") == "PAYPAL EUROPE S.A.R.L."


def test_normalize_payee_strips_card_reference():
    assert normalize_payee("PRLV CB*1234 SOMESHOP") == "SOMESHOP"


def test_normalize_payee_uppercases_and_collapses_whitespace():
    assert normalize_payee("  Parrainage   ami  ") == "PARRAINAGE AMI"


def test_normalize_payee_leaves_plain_payee_untouched_apart_from_case():
    assert normalize_payee("Netflix") == "NETFLIX"
