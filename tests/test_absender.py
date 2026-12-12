from brainmanager.core.absender import distinctive_tokens, norm_key, similar


def test_norm_key_ignores_legal_form_and_punctuation():
    assert norm_key("WGV-Versicherung AG") == norm_key("wgv versicherung")
    assert norm_key("DRK-Kreisverband Stuttgart e.V.") == "drk kreisverband stuttgart"
    assert norm_key("Drs. Schreiber & Hausmann") == "drs schreiber und hausmann"


def test_distinctive_tokens_skip_generic_words():
    assert distinctive_tokens("Debeka Krankenversicherungsverein a. G.") == {"debeka"}
    assert distinctive_tokens("Finanzamt Stuttgart") == set()


def test_similar_finds_shared_name():
    assert similar("Versichern und Bausparen Debeka", "Debeka Krankenversicherungsverein a. G.")
    assert similar("WGV-Versicherung AG", "WGV Versicherung")


def test_similar_does_not_merge_different_insurers():
    assert not similar("WGV-Versicherung AG", "Nordlicht Versicherung AG")
    assert not similar("Finanzamt Stuttgart", "Stadt Stuttgart")
