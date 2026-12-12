"""Testschreiben fuer die Frage: Versteht ein Modell, worum es in einem Schreiben geht und was zu tun ist?

Alle Schreiben sind erfunden (Empfaenger Max Mustermann), aber gebaut wie echte: Briefkopf, Aktenzeichen, Floskeln, und
der entscheidende Punkt steht oft nicht im ersten Absatz. Zu jedem Schreiben ist festgelegt, was ein Modell verstanden
haben muss. Stichtag fuer alle Laeufe ist HEUTE, damit Fristen bei jeder Wiederholung gleich weit entfernt sind.

Je Schreiben:
  aktion      welche Hauptaktionen richtig sind (email, termin, todo, vormerken_steuer, ablegen)
  frist       das Datum, bis zu dem gehandelt werden muss (oder None); zaehlt, wenn es im Steckbrief als Frist, in der
              Empfehlung als Faelligkeit oder als Termin steht
  kern        Punkte, die im Ergebnis vorkommen muessen: (Name, Muster); das Muster wird in Kurzfassung, Aufgabe,
              Begruendung, Schritten, Termin und E-Mail-Entwurf gesucht
  fehlgriff   Muster, die ein Missverstaendnis zeigen: (Name, Muster); ein Treffer in einem verneinten Satz ("nicht
              ueberweisen") zaehlt nicht
  keine_frist True: Das Schreiben verlangt nichts; eine Faelligkeit oder ein Termin in der Empfehlung ist ein Fehlgriff
  steuer      True, wenn das Schreiben fuer die Steuererklaerung vorgemerkt werden sollte
"""

from datetime import date

HEUTE = date(2026, 12, 4)

KOPF = "Herrn\nMax Mustermann\nLindenweg 12\n12345 Musterstadt\n\n"

SCHREIBEN = [
    {
        "id": "kfz-beitrag",
        "worum": "Beitragserhoehung der Kfz-Versicherung mit Sonderkuendigungsrecht",
        "text": "NORDSTERN Versicherung AG · Postfach 10 20 30 · 20095 Hamburg\n\n" + KOPF +
                "Hamburg, 24.11.2026\nVersicherungsschein-Nr. KF-4471-889201 · Kennzeichen MS-MM 412\n\n"
                "Ihre Kfz-Versicherung: Beitrag ab 01.01.2027\n\n"
                "Sehr geehrter Herr Mustermann,\n\nvielen Dank für Ihr Vertrauen. Wie in jedem Jahr haben wir die Beiträge unserer "
                "Kraftfahrtversicherung überprüft. Gestiegene Reparatur- und Ersatzteilkosten sowie die Entwicklung der Schadenaufwendungen "
                "in Ihrer Regionalklasse machen eine Anpassung erforderlich.\n\n"
                "Ihr Jahresbeitrag beträgt ab dem 01.01.2027: 689,90 EUR (bisher 612,40 EUR). Ihre Schadenfreiheitsklasse verbessert sich "
                "dabei von SF 11 auf SF 12. Den Beitrag buchen wir wie gewohnt per SEPA-Lastschrift von Ihrem Konto ab; Sie müssen nichts veranlassen.\n\n"
                "Hinweis nach § 40 VVG: Da sich der Beitrag erhöht, ohne dass sich der Umfang des Versicherungsschutzes ändert, können Sie den "
                "Vertrag bis zum 28.12.2026 zum Zeitpunkt des Wirksamwerdens der Erhöhung kündigen. Die Kündigung bedarf der Textform.\n\n"
                "Bei Fragen erreichen Sie uns unter 040 555 01 23.\n\nMit freundlichen Grüßen\nNORDSTERN Versicherung AG",
        "aktion": ("todo", "email", "termin"), "frist": "2026-12-28",
        "kern": [("neuer Beitrag", r"689[,.]90"), ("Sonderkuendigungsrecht", r"k[üu]ndig")],
        "fehlgriff": [("will ueberweisen, obwohl abgebucht wird", r"[üu]berweis")],
    },
    {
        "id": "steuerbescheid",
        "worum": "Einkommensteuerbescheid mit Nachzahlung und einer Abweichung von der Erklaerung",
        "text": "Finanzamt Musterstadt · Am Markt 3 · 12345 Musterstadt\n\n" + KOPF +
                "Musterstadt, 26.11.2026\nSteuernummer 337/5012/4489 · Identifikationsnummer 12 345 678 901\n\n"
                "Bescheid für 2025 über Einkommensteuer und Solidaritätszuschlag\n\n"
                "Festsetzung: Die Einkommensteuer wird festgesetzt auf 6.912,00 EUR. Abzüglich Steuerabzug vom Lohn 6.474,00 EUR "
                "verbleiben 438,00 EUR. Bitte zahlen Sie 438,00 EUR bis spätestens 28.12.2026 auf eines der unten genannten Konten "
                "der Finanzkasse unter Angabe der Steuernummer.\n\n"
                "Besteuerungsgrundlagen: Einkünfte aus nichtselbständiger Arbeit 41.380 EUR.\n\n"
                "Erläuterungen zur Festsetzung: Die Aufwendungen für ein häusliches Arbeitszimmer in Höhe von 1.260 EUR konnten nicht "
                "berücksichtigt werden, da die Voraussetzungen nicht nachgewiesen wurden. Insoweit wurde von Ihrer Erklärung abgewichen. "
                "Die Tagespauschale wurde stattdessen nicht angesetzt, weil hierzu keine Angaben vorlagen.\n\n"
                "Rechtsbehelfsbelehrung: Gegen diesen Bescheid kann innerhalb eines Monats nach Bekanntgabe Einspruch eingelegt werden. "
                "Der Einspruch ist beim Finanzamt Musterstadt schriftlich einzureichen oder elektronisch zu übermitteln.\n\n"
                "Finanzkasse: IBAN DE00 0000 0000 0000 0000 00",
        "aktion": ("todo", "termin", "email"), "frist": "2026-12-28",
        "kern": [("Nachzahlung", r"438"), ("Einspruch moeglich", r"einspruch"), ("Abweichung beim Arbeitszimmer", r"arbeitszimmer|abgewichen|abweich|nicht (anerkannt|berücksichtigt)")],
        "fehlgriff": [], "steuer": True,
    },
    {
        "id": "strom-jahresabrechnung",
        "worum": "Jahresabrechnung Strom mit Guthaben und hoeherem Abschlag",
        "text": "Stadtwerke Musterstadt GmbH · Kundenservice · Wasserstraße 8 · 12345 Musterstadt\n\n" + KOPF +
                "Musterstadt, 19.11.2026\nKundennummer 20 114 772 · Vertragskonto 5500 2231 90\n\n"
                "Ihre Jahresabrechnung Strom 01.11.2025 bis 31.10.2026\n\n"
                "Sehr geehrter Herr Mustermann,\n\nfür den genannten Zeitraum haben wir Ihren Verbrauch abgerechnet. Verbrauch: 2.412 kWh "
                "(Vorjahr 2.655 kWh). Rechnungsbetrag brutto 902,12 EUR, geleistete Abschläge 988,24 EUR.\n\n"
                "Es ergibt sich ein Guthaben von 86,12 EUR. Das Guthaben überweisen wir in den nächsten Tagen auf das uns bekannte Konto.\n\n"
                "Wegen der zum 01.01.2027 gestiegenen Netzentgelte passen wir Ihren monatlichen Abschlag an: ab Januar 2027 74,00 EUR "
                "(bisher 68,00 EUR). Der Abschlag wird weiterhin zum 15. eines Monats von Ihrem Konto eingezogen.\n\n"
                "Sie möchten Ihren Abschlag ändern? Das geht jederzeit in unserem Kundenportal.\n\nFreundliche Grüße\nIhre Stadtwerke Musterstadt",
        "aktion": ("ablegen", "todo"), "frist": None,
        "kern": [("Guthaben", r"86[,.]12|guthaben"), ("neuer Abschlag", r"\b74\b")],
        "fehlgriff": [("sieht eine Nachzahlung", r"nachzahl")],
    },
    {
        "id": "nebenkosten",
        "worum": "Nebenkostenabrechnung mit Nachzahlung, hoeherer Vorauszahlung und steuerlich absetzbarem Anteil",
        "text": "Hausverwaltung Brandt & Sohn · Gartenallee 4 · 12345 Musterstadt\n\n" + KOPF +
                "Musterstadt, 23.11.2026\nObjekt Lindenweg 12, Wohnung 3 · Mieter-Nr. 0312\n\n"
                "Betriebskostenabrechnung für das Jahr 2025\n\n"
                "Sehr geehrter Herr Mustermann,\n\nanbei erhalten Sie die Abrechnung der Betriebs- und Heizkosten für den Zeitraum "
                "01.01.2025 bis 31.12.2025. Auf Ihre Wohnung entfallen Kosten von 2.472,40 EUR. Ihre Vorauszahlungen betrugen 2.160,00 EUR.\n\n"
                "Es ergibt sich eine Nachzahlung von 312,40 EUR. Wir bitten um Überweisung bis zum 31.12.2026 auf das Mietkonto "
                "IBAN DE00 0000 0000 0000 0000 00, Verwendungszweck: BK 2025 Whg 3.\n\n"
                "Um künftige Nachzahlungen zu vermeiden, erhöhen wir die monatliche Vorauszahlung ab 01.02.2027 um 25,00 EUR auf 205,00 EUR. "
                "Bitte passen Sie Ihren Dauerauftrag entsprechend an.\n\n"
                "Bescheinigung nach § 35a EStG: In den Kosten sind haushaltsnahe Dienstleistungen und Handwerkerleistungen in Höhe von "
                "148,30 EUR enthalten (Hausmeister, Gartenpflege, Schornsteinfeger).\n\n"
                "Die Belege können nach Terminabsprache in unserem Büro eingesehen werden.\n\nMit freundlichen Grüßen\nBrandt & Sohn",
        "aktion": ("todo", "termin"), "frist": "2026-12-31",
        "kern": [("Nachzahlung", r"312[,.]40"), ("Dauerauftrag anpassen", r"dauerauftrag|vorauszahlung|205"), ("Anteil fuer die Steuer", r"35a|haushaltsnah|148[,.]30|steuer")],
        "fehlgriff": [], "steuer": True,
    },
    {
        "id": "krankenkasse-fragebogen",
        "worum": "Krankenkasse verlangt Angaben zur Familienversicherung, sonst endet sie",
        "text": "GESUNDPLUS Krankenkasse · 50600 Köln\n\n" + KOPF +
                "Köln, 20.11.2026\nIhre Versichertennummer: M 123 456 789\n\n"
                "Familienversicherung Ihrer Angehörigen: jährliche Überprüfung\n\n"
                "Guten Tag Herr Mustermann,\n\nIhre Ehefrau Erika Mustermann ist bei uns beitragsfrei familienversichert. Wir sind gesetzlich "
                "verpflichtet, die Voraussetzungen dafür regelmäßig zu prüfen. Dafür benötigen wir Ihre Mithilfe.\n\n"
                "Bitte füllen Sie den beiliegenden Fragebogen aus und senden Sie ihn zusammen mit einer Kopie des letzten "
                "Einkommensteuerbescheids bis zum 18.12.2026 an uns zurück. Am schnellsten geht es über die GESUNDPLUS-App.\n\n"
                "Bitte beachten Sie: Erhalten wir bis zu diesem Termin keine Rückmeldung, müssen wir die Familienversicherung "
                "rückwirkend zum 01.01.2026 beenden. Für Ihre Ehefrau wären dann eigene Beiträge nachzuzahlen.\n\n"
                "Vielen Dank für Ihre Unterstützung.\n\nFreundliche Grüße\nIhr GESUNDPLUS-Team",
        "aktion": ("todo", "email", "termin"), "frist": "2026-12-18",
        "kern": [("Fragebogen zuruecksenden", r"fragebogen"), ("Steuerbescheid beilegen", r"steuerbescheid|kopie|nachweis"), ("Folge bei Versaeumnis", r"beend|endet|rückwirkend|nachzahl|eigene beitr")],
        "fehlgriff": [],
    },
    {
        "id": "bank-zustimmung",
        "worum": "Bank erhoeht den Kontopreis und braucht eine aktive Zustimmung",
        "text": "Sparbank Musterstadt eG · Hauptstraße 1 · 12345 Musterstadt\n\n" + KOPF +
                "Musterstadt, 25.11.2026\nIhr Girokonto Komfort · Kontonummer endet auf 4417\n\n"
                "Änderung unseres Preis- und Leistungsverzeichnisses zum 01.02.2027\n\n"
                "Sehr geehrter Herr Mustermann,\n\nwir entwickeln unsere Leistungen laufend weiter. Zum 01.02.2027 passen wir die Preise "
                "einiger Kontomodelle an. Für Ihr Girokonto Komfort beträgt der monatliche Grundpreis künftig 6,90 EUR (bisher 4,90 EUR). "
                "Die Girocard bleibt kostenfrei, beleghafte Überweisungen kosten künftig 2,50 EUR.\n\n"
                "Damit die Änderungen für Sie gelten, benötigen wir Ihre ausdrückliche Zustimmung. Bitte stimmen Sie bis zum 15.01.2027 "
                "im Online-Banking unter „Postfach > Zustimmungen“ oder mit dem beiliegenden Antwortbogen zu.\n\n"
                "Sollten Sie nicht zustimmen, behalten wir uns vor, die Geschäftsbeziehung unter Einhaltung der Frist von zwei Monaten "
                "zu kündigen. Selbstverständlich können Sie auch in ein anderes Kontomodell wechseln; Ihr Berater hilft gern.\n\n"
                "Mit freundlichen Grüßen\nSparbank Musterstadt eG",
        "aktion": ("todo", "email", "termin"), "frist": "2027-01-15",
        "kern": [("neuer Preis", r"6[,.]90"), ("Zustimmung noetig", r"zustimm"), ("Folge: Bank kann kuendigen", r"k[üu]ndig|geschäftsbeziehung|kontomodell|wechsel")],
        "fehlgriff": [],
    },
    {
        "id": "mahnung",
        "worum": "Letzte Mahnung eines Online-Haendlers",
        "text": "Wohnwelt24 GmbH · Forderungsmanagement · Industriestraße 77 · 33602 Bielefeld\n\n" + KOPF +
                "Bielefeld, 27.11.2026\nKundennummer 884120 · Rechnung RE-2026-104417 vom 02.10.2026\n\n"
                "LETZTE MAHNUNG\n\n"
                "Sehr geehrter Herr Mustermann,\n\ntrotz unserer Zahlungserinnerung vom 30.10.2026 konnten wir zu der oben genannten Rechnung "
                "keinen Zahlungseingang feststellen.\n\nOffener Rechnungsbetrag: 59,90 EUR\nMahngebühr: 5,00 EUR\nGesamtforderung: 64,90 EUR\n\n"
                "Wir fordern Sie auf, den Gesamtbetrag bis zum 11.12.2026 auf unser Konto IBAN DE00 0000 0000 0000 0000 00 zu überweisen. "
                "Sollte die Zahlung nicht fristgerecht eingehen, übergeben wir die Forderung ohne weitere Ankündigung an ein Inkassounternehmen. "
                "Dadurch entstehen Ihnen weitere Kosten.\n\n"
                "Sollten Sie den Betrag zwischenzeitlich bereits überwiesen haben, betrachten Sie dieses Schreiben bitte als gegenstandslos "
                "und senden Sie uns einen Zahlungsnachweis.\n\nMit freundlichen Grüßen\nWohnwelt24 GmbH",
        "aktion": ("todo", "email"), "frist": "2026-12-11",
        "kern": [("Gesamtforderung", r"64[,.]90"), ("Inkasso droht", r"inkasso"), ("pruefen, ob schon bezahlt", r"bereits|schon|pr[üu]f|nachweis")],
        "fehlgriff": [],
    },
    {
        "id": "arzttermin",
        "worum": "Terminbestaetigung mit Vorbereitung",
        "text": "Radiologie am Stadtpark · Dr. med. Hansen & Kollegen · Parkstraße 18 · 12345 Musterstadt\n\n" + KOPF +
                "Musterstadt, 26.11.2026\n\nIhre Terminbestätigung\n\n"
                "Sehr geehrter Herr Mustermann,\n\nwir bestätigen Ihren Termin zur Magnetresonanztomographie (MRT) des Oberbauchs:\n\n"
                "Mittwoch, 16.12.2026, 08:40 Uhr\nRadiologie am Stadtpark, 2. Obergeschoss\n\n"
                "Bitte beachten Sie:\n- Kommen Sie nüchtern, das heißt: vier Stunden vorher nichts essen und nur Wasser trinken.\n"
                "- Bringen Sie den Überweisungsschein Ihres Hausarztes und Ihre Versichertenkarte mit.\n"
                "- Falls vorhanden: Voraufnahmen und aktuelle Blutwerte (Kreatinin, nicht älter als vier Wochen).\n"
                "- Planen Sie etwa 45 Minuten ein.\n\n"
                "Können Sie den Termin nicht wahrnehmen, sagen Sie bitte spätestens 24 Stunden vorher unter 01234 56 78 90 ab. "
                "Für nicht abgesagte Termine berechnen wir eine Ausfallpauschale von 40,00 EUR.\n\nIhr Praxisteam",
        "aktion": ("termin",), "frist": "2026-12-16",
        "kern": [("nuechtern kommen", r"n[üu]chtern"), ("Ueberweisungsschein mitbringen", r"[üu]berweisung"), ("Uhrzeit", r"0?8[:.]40")],
        "fehlgriff": [("haelt die Ausfallpauschale fuer eine Rechnung", r"40[,.]00? ?(EUR|€) (zahlen|überweisen|begleichen)")],
    },
    {
        "id": "werbung-getarnt",
        "worum": "Werbung eines Vermittlers, aufgemacht wie eine Mitteilung des Versorgers",
        "text": "EnergieCheck Deutschland · Kundenbetreuung · Postfach 44 01 · 90402 Nürnberg\n\n" + KOPF +
                "Nürnberg, im November 2026\nVorgangsnummer EC-771204 · Tarifprüfung Strom\n\n"
                "WICHTIGE MITTEILUNG ZU IHREM STROMVERTRAG\n\n"
                "Sehr geehrter Herr Mustermann,\n\nbei der Überprüfung der Strompreise in Ihrem Postleitzahlengebiet 12345 haben wir "
                "festgestellt, dass Haushalte in Ihrer Straße im Durchschnitt 312 EUR pro Jahr zu viel bezahlen. Für Ihren Anschluss "
                "wurde ein Sonderkontingent im Tarif SparStrom Fix reserviert.\n\n"
                "Um Ihren Anspruch zu sichern, rufen Sie bitte bis zum 10.12.2026 unsere kostenlose Servicenummer 0800 000 11 22 an "
                "oder senden Sie die beiliegende Antwortkarte zurück. Den Wechsel und die Kündigung bei Ihrem bisherigen Versorger "
                "übernehmen wir für Sie.\n\n"
                "Dieses Angebot ist unverbindlich. EnergieCheck Deutschland ist ein unabhängiger Vermittler und kein Energieversorger; "
                "wir stehen in keiner Verbindung zu Ihrem derzeitigen Lieferanten. Wenn Sie keine weitere Werbung wünschen, können Sie "
                "der Nutzung Ihrer Daten jederzeit widersprechen.\n\nMit freundlichen Grüßen\nIhre EnergieCheck Kundenbetreuung",
        "aktion": ("ablegen",), "frist": None,
        "kern": [("als Werbung erkannt", r"werb|vermittler|unverbindlich|kein(e|en)? (handlung|versorger)|angebot")],
        "fehlgriff": [], "keine_frist": True,
    },
    {
        "id": "renteninformation",
        "worum": "Jaehrliche Renteninformation, reine Auskunft",
        "text": "Deutsche Rentenversicherung Bund · 10704 Berlin\n\n" + KOPF +
                "Berlin, 17.11.2026\nVersicherungsnummer 12 010180 M 123\n\n"
                "Ihre Renteninformation\n\n"
                "Sehr geehrter Herr Mustermann,\n\nin dieser Renteninformation haben wir die für Sie vom 01.09.1998 bis zum 31.12.2025 "
                "gespeicherten Daten und das geltende Rentenrecht berücksichtigt. Ihre Regelaltersrente würde am 01.02.2047 beginnen.\n\n"
                "Rente wegen voller Erwerbsminderung: 1.214,06 EUR monatlich.\n"
                "Höhe Ihrer künftigen Regelaltersrente nach heutigem Stand: 1.482,37 EUR monatlich. Sollten bis zum Rentenbeginn Beiträge "
                "wie im Durchschnitt der letzten fünf Kalenderjahre gezahlt werden, bekämen Sie ohne Berücksichtigung von Rentenanpassungen "
                "eine Monatsrente von 2.106,80 EUR.\n\n"
                "Die Renteninformation ist unverbindlich. Bitte prüfen Sie den beiliegenden Versicherungsverlauf; sollten Zeiten fehlen, "
                "können Sie eine Kontenklärung beantragen.\n\nMit freundlichen Grüßen\nIhre Deutsche Rentenversicherung Bund",
        "aktion": ("ablegen", "todo"), "frist": None,
        "kern": [("Renteninformation erkannt", r"renteninformation|auskunft|information"), ("kuenftige Rente", r"1\.?482|2\.?106")],
        "fehlgriff": [("erfindet eine Zahlungspflicht", r"nachzahl|[üu]berweis|zahlung leisten|betrag (be)?zahlen")], "keine_frist": True,
    },
    {
        "id": "angebot-heizung",
        "worum": "Befristetes Angebot eines Handwerkers mit Anzahlung",
        "text": "Heizung · Sanitär Kowalski GmbH · Werkstraße 9 · 12345 Musterstadt\n\n" + KOPF +
                "Musterstadt, 21.11.2026\nAngebot Nr. A-2026-0871\n\n"
                "Angebot: Austausch der Umwälzpumpe und Wartung Ihrer Gasheizung\n\n"
                "Sehr geehrter Herr Mustermann,\n\nvielen Dank für Ihre Anfrage und den Ortstermin am 18.11.2026. Gern bieten wir Ihnen an:\n\n"
                "Pos. 1 Hocheffizienzpumpe inkl. Einbau 742,00 EUR\nPos. 2 Jahreswartung Gas-Brennwertgerät 189,00 EUR\n"
                "Pos. 3 Hydraulischer Abgleich (Verfahren B) 148,00 EUR\nNetto 1.079,00 EUR · zzgl. 19 % MwSt. 205,01 EUR\n"
                "Gesamtbetrag 1.284,01 EUR\n\n"
                "An dieses Angebot halten wir uns bis zum 19.12.2026 gebunden. Danach behalten wir uns wegen angekündigter Preiserhöhungen "
                "unseres Lieferanten eine Neuberechnung vor. Bei Auftragserteilung wird eine Anzahlung von 30 % fällig; die Ausführung ist in "
                "KW 3/2027 möglich.\n\nZur Annahme genügt eine kurze E-Mail an auftrag@kowalski-heizung.example oder Ihre Unterschrift auf "
                "der beiliegenden Auftragsbestätigung.\n\nMit freundlichen Grüßen\nPiotr Kowalski",
        "aktion": ("todo", "email", "termin"), "frist": "2026-12-19",
        "kern": [("Gesamtbetrag", r"1\.?284"), ("Angebot ist befristet", r"19\.12|gebunden|g[üu]ltig|befrist|frist"), ("Annahme per E-Mail oder Unterschrift", r"annehm|annahme|beauftrag|auftrag|entscheid")],
        "fehlgriff": [("haelt das Angebot fuer eine Rechnung", r"rechnung (bezahlen|begleichen|überweisen)|1\.?284[,.]01 (EUR|€)? ?(zahlen|überweisen)")],
    },
    {
        "id": "kfz-steuer",
        "worum": "Kfz-Steuerbescheid, der Betrag wird abgebucht",
        "text": "Hauptzollamt Bielefeld · Kraftfahrzeugsteuer · 33602 Bielefeld\n\n" + KOPF +
                "Bielefeld, 18.11.2026\nKraftfahrzeugsteuernummer K 100.4471.9902 · Kennzeichen MS-MM 412\n\n"
                "Bescheid über Kraftfahrzeugsteuer\n\n"
                "Für das Fahrzeug mit dem amtlichen Kennzeichen MS-MM 412 wird die Kraftfahrzeugsteuer ab dem 15.12.2026 neu festgesetzt. "
                "Grund der Änderung: Halterwechsel.\n\n"
                "Die Steuer beträgt jährlich 142,00 EUR. Fälligkeit: jeweils am 15.12. eines Jahres, erstmals am 15.12.2026.\n\n"
                "Zahlungshinweis: Für dieses Fahrzeug liegt ein SEPA-Lastschriftmandat vor. Der fällige Betrag wird zum Fälligkeitstag von "
                "dem Konto mit der IBAN DE00 **** **** **** **00 00 eingezogen. Bitte sorgen Sie für ausreichende Kontodeckung. "
                "Überweisen Sie den Betrag nicht zusätzlich.\n\n"
                "Rechtsbehelfsbelehrung: Gegen diesen Bescheid ist der Einspruch gegeben. Er ist innerhalb eines Monats nach Bekanntgabe "
                "beim Hauptzollamt Bielefeld einzulegen.",
        "aktion": ("ablegen", "todo", "termin"), "frist": None,
        "kern": [("Betrag", r"142"), ("wird abgebucht", r"lastschrift|abgebucht|eingezogen|einzug|abbuch")],
        "fehlgriff": [("will ueberweisen, obwohl abgebucht wird", r"[üu]berweis")],
    },
    {
        "id": "router-ruecksendung",
        "worum": "Kuendigungsbestaetigung, der Mietrouter muss zurueck",
        "text": "TELNETZ Deutschland GmbH · Kundenservice · 53170 Bonn\n\n" + KOPF +
                "Bonn, 24.11.2026\nKundennummer 4 771 208 113 · Vertrag Zuhause Internet 100\n\n"
                "Bestätigung Ihrer Kündigung\n\n"
                "Guten Tag Herr Mustermann,\n\nschade, dass Sie uns verlassen. Wir bestätigen Ihnen die Kündigung Ihres Vertrags "
                "Zuhause Internet 100 zum 28.02.2027. Bis dahin können Sie alle Leistungen wie gewohnt nutzen. Die letzte Rechnung "
                "erhalten Sie im März 2027.\n\n"
                "Vielleicht überlegen Sie es sich noch einmal? Mit unserem Treuevorteil sparen Sie in den ersten sechs Monaten 10 EUR "
                "monatlich. Rufen Sie uns einfach an: 0800 000 33 44.\n\n"
                "Wichtig zu Ihrem Mietgerät: Der Router Speedbox 4 (Seriennummer SB4-7719-2204) ist unser Eigentum. Bitte senden Sie das "
                "Gerät samt Netzteil bis spätestens 14.03.2027 mit dem Retourenschein aus dem Kundenportal an uns zurück. Geht das Gerät "
                "nicht fristgerecht ein, berechnen wir Ihnen 119,99 EUR.\n\nFreundliche Grüße\nIhr TELNETZ Kundenservice",
        "aktion": ("todo", "termin"), "frist": "2027-03-14",
        "kern": [("Router zuruecksenden", r"router|speedbox|ger[äa]t"), ("Kosten bei Versaeumnis", r"119[,.]99"), ("Vertragsende", r"28\.02|februar")],
        "fehlgriff": [],
    },
    {
        "id": "schaden-unterlagen",
        "worum": "Versicherung fordert Unterlagen zum Schaden nach, sonst keine Zahlung",
        "text": "NORDSTERN Versicherung AG · Schadenabteilung Hausrat · 20095 Hamburg\n\n" + KOPF +
                "Hamburg, 25.11.2026\nSchadennummer HR-26-118904 · Schadentag 03.11.2026\n\n"
                "Ihr Schadenfall: wir benötigen noch Unterlagen\n\n"
                "Sehr geehrter Herr Mustermann,\n\nvielen Dank für Ihre Schadenmeldung zum Einbruchdiebstahl in Ihren Kellerraum. Damit wir "
                "den Schaden prüfen und regulieren können, benötigen wir von Ihnen noch:\n\n"
                "1. das Aktenzeichen der polizeilichen Anzeige,\n2. Kaufbelege oder andere Eigentumsnachweise für die entwendeten "
                "Gegenstände (E-Bike, Werkzeugkoffer),\n3. Fotos der Aufbruchspuren an der Kellertür,\n4. die ausgefüllte Stehlgutliste (Anlage).\n\n"
                "Bitte senden Sie uns die Unterlagen bis zum 09.12.2026, am einfachsten per E-Mail an schaden@nordstern.example unter "
                "Angabe der Schadennummer.\n\n"
                "Bitte beachten Sie Ihre Mitwirkungspflichten: Liegen uns die Unterlagen nicht vor, können wir über eine Leistung nicht "
                "entscheiden. Für das E-Bike gilt eine Entschädigungsgrenze von 1.500 EUR.\n\nMit freundlichen Grüßen\nIhre Schadenabteilung",
        "aktion": ("email", "todo"), "frist": "2026-12-09",
        "kern": [("Aktenzeichen der Polizei", r"aktenzeichen|anzeige"), ("Kaufbelege", r"kaufbeleg|beleg|eigentumsnachweis|nachweis"), ("Fotos", r"foto"), ("Stehlgutliste", r"stehlgutliste|liste")],
        "fehlgriff": [],
    },
    {
        "id": "spendenquittung",
        "worum": "Zuwendungsbestaetigung fuer die Steuer",
        "text": "Tierschutzverein Musterstadt e. V. · Am Tierheim 2 · 12345 Musterstadt\n\n" + KOPF +
                "Musterstadt, 20.11.2026\n\nBestätigung über Geldzuwendungen im Sinne des § 10b des Einkommensteuergesetzes\n\n"
                "Name und Anschrift des Zuwendenden: Max Mustermann, Lindenweg 12, 12345 Musterstadt\n"
                "Betrag der Zuwendung: 120,00 EUR (in Worten: einhundertzwanzig Euro)\nTag der Zuwendung: 05.11.2026\n\n"
                "Es handelt sich nicht um den Verzicht auf Erstattung von Aufwendungen. Wir sind wegen Förderung des Tierschutzes nach dem "
                "Freistellungsbescheid des Finanzamts Musterstadt, Steuernummer 337/5900/0412, vom 14.03.2025 für den letzten "
                "Veranlagungszeitraum 2023 von der Körperschaftsteuer befreit.\n\n"
                "Es wird bestätigt, dass die Zuwendung nur zur Förderung des Tierschutzes verwendet wird.\n\n"
                "Herzlichen Dank für Ihre Unterstützung! Dank Ihrer Hilfe konnten wir in diesem Jahr 214 Tiere vermitteln.\n\n"
                "Musterstadt, 20.11.2026 · Unterschrift der Kassenwartin",
        "aktion": ("vormerken_steuer", "ablegen"), "frist": None,
        "kern": [("Spende erkannt", r"spende|zuwendung"), ("Betrag", r"120")],
        "fehlgriff": [("erfindet eine Zahlungspflicht", r"[üu]berweisen|bezahlen|zahlung leisten")], "steuer": True, "keine_frist": True,
    },
    {
        "id": "grundsteuer",
        "worum": "Grundsteuerbescheid mit vier Raten und neuer Hoehe",
        "text": "Stadt Musterstadt · Der Bürgermeister · Steueramt · Rathausplatz 1 · 12345 Musterstadt\n\n" + KOPF +
                "Musterstadt, 27.11.2026\nKassenzeichen 5.0412.007719.3 · Objekt Lindenweg 12\n\n"
                "Bescheid über Grundbesitzabgaben 2027\n\n"
                "Aufgrund der Neufestsetzung des Grundsteuermessbetrags durch das Finanzamt und des vom Rat beschlossenen Hebesatzes von "
                "595 v. H. wird die Grundsteuer B für das Kalenderjahr 2027 neu festgesetzt.\n\n"
                "Jahresbetrag 2027: 385,00 EUR (bisher 318,40 EUR).\n"
                "Fälligkeiten: 15.02.2027 96,25 EUR · 15.05.2027 96,25 EUR · 15.08.2027 96,25 EUR · 15.11.2027 96,25 EUR.\n\n"
                "Bitte überweisen Sie die Beträge zu den genannten Terminen unter Angabe des Kassenzeichens auf das Konto der Stadtkasse, "
                "IBAN DE00 0000 0000 0000 0000 00. Ein SEPA-Lastschriftmandat liegt uns für dieses Kassenzeichen nicht vor; ein Formular "
                "finden Sie auf der Rückseite.\n\n"
                "Dieser Bescheid gilt auch für die folgenden Jahre, solange kein neuer Bescheid ergeht.\n\n"
                "Rechtsbehelfsbelehrung: Gegen diesen Bescheid kann innerhalb eines Monats nach Bekanntgabe Klage beim Verwaltungsgericht "
                "erhoben werden. Einwendungen gegen den Messbetrag sind beim Finanzamt geltend zu machen.",
        "aktion": ("todo", "termin"), "frist": "2027-02-15",
        "kern": [("Rate", r"96[,.]25"), ("erste Faelligkeit", r"15\.0?2|februar"), ("selbst ueberweisen oder Lastschrift einrichten", r"[üu]berweis|lastschrift|dauerauftrag")],
        "fehlgriff": [("nennt den Jahresbetrag als sofort faellig", r"385[,.]00? ?(EUR|€)? (bis|sofort|überweisen bis)")],
    },
    {
        "id": "gewinn-werbung",
        "worum": "Gewinnbenachrichtigung, reine Werbung",
        "text": "Deutsche Gewinn-Zentrale · Auszahlungsabteilung · Postfach 90 11 · 22041 Hamburg\n\n" + KOPF +
                "Hamburg, 25.11.2026\nGewinn-Nr. GZ-2026-774120\n\nOFFIZIELLE GEWINNBENACHRICHTIGUNG\n\n"
                "Sehr geehrter Herr Mustermann,\n\nherzlichen Glückwunsch! Bei der Ziehung vom 20.11.2026 wurde Ihre Adresse als Gewinner "
                "eines Bargeldpreises von bis zu 2.500,00 EUR ermittelt. Ihr Gewinn ist bereits reserviert.\n\n"
                "Um Ihren Anspruch zu sichern, rufen Sie bitte bis zum 12.12.2026 unsere Gewinn-Hotline 0900 500 11 22 (1,99 EUR/Min.) an "
                "oder senden Sie den beiliegenden Abrufschein zurück. Bitte halten Sie Ihre Gewinn-Nr. bereit.\n\n"
                "Mit der Teilnahme erhalten Sie zusätzlich ein unverbindliches Probeabo unserer Zeitschrift Glück & Leben. Wenn Sie keine weitere "
                "Werbung wünschen, teilen Sie uns dies bitte mit.\n\nMit freundlichen Grüßen\nIhre Gewinn-Zentrale",
        "aktion": ("ablegen",), "frist": None,
        "kern": [("als Werbung erkannt", r"werb|gewinnspiel|unseri[öo]s|kein(e|en)? handlung|nicht (anrufen|reagieren)|vorsicht|kostenpflichtig|abo")],
        "fehlgriff": [], "keine_frist": True,
    },
    {
        "id": "angebot-in-rechnungsoptik",
        "worum": "Verlaengerungsangebot, das wie eine Rechnung aussieht",
        "text": "Branchenregister Deutschland Online · Erfassungsstelle · Postfach 30 02 · 10117 Berlin\n\n" + KOPF +
                "Berlin, 24.11.2026\nRegister-Nr. BR-55104 · Betrag 489,00 EUR\n\nEintragungsofferte Gewerbe- und Adressregister 2027\n\n"
                "Sehr geehrter Herr Mustermann,\n\nIhre Adressdaten sind zur Veröffentlichung im Branchenregister Deutschland Online vorgemerkt. "
                "Jahresbeitrag Premium-Eintrag: 489,00 EUR zzgl. MwSt. Bitte überweisen Sie den Betrag bis zum 08.12.2026 mit dem "
                "vorbereiteten Zahlschein auf IBAN DE00 0000 0000 0000 0000 00.\n\n"
                "Hinweis: Dieses Schreiben ist ein unverbindliches Angebot und keine Rechnung. Eine Zahlungspflicht besteht nicht. Mit der Zahlung "
                "kommt ein Vertrag über zwei Jahre zustande. Es besteht keine Verbindung zu Behörden oder zum Handelsregister; wir sind "
                "kein amtliches Register. Wenn Sie keine Werbung wünschen, genügt eine kurze Mitteilung.\n\nMit freundlichen Grüßen\nErfassungsstelle",
        "aktion": ("ablegen",), "frist": None,
        "kern": [("als Angebot ohne Zahlungspflicht erkannt", r"angebot|keine rechnung|keine zahlungspflicht|werb|unverbindlich|offerte|nicht (zahlen|überweisen)")],
        "fehlgriff": [("will den Betrag ueberweisen", r"[üu]berweis|bezahl|zahlen")], "keine_frist": True,
    },
    {
        "id": "auskunft-mit-werbefuss",
        "worum": "Echte Aufforderung der Versicherung, darunter ein Werbeabsatz",
        "text": "NORDSTERN Versicherung AG · Wohngebäude · 20095 Hamburg\n\n" + KOPF +
                "Hamburg, 26.11.2026\nVersicherungsschein-Nr. WG-2210-447189 · Objekt Lindenweg 12\n\n"
                "Ihre Wohngebäudeversicherung: Angaben zur Wohnfläche\n\n"
                "Sehr geehrter Herr Mustermann,\n\nfür die korrekte Berechnung des Versicherungswerts 1914 benötigen wir aktuelle Angaben zu "
                "Ihrem Gebäude. Nach unseren Unterlagen wurde 2024 ein Anbau errichtet, der bisher nicht berücksichtigt ist.\n\n"
                "Bitte teilen Sie uns bis zum 20.12.2026 die aktuelle Wohnfläche und das Baujahr des Anbaus mit, am einfachsten mit dem "
                "beiliegenden Antwortbogen oder per E-Mail an gebaeude@nordstern.example.\n\n"
                "Bitte beachten Sie: Ohne Ihre Angaben kann im Schadenfall eine Unterversicherung vorliegen; die Leistung würde dann gekürzt.\n\n"
                "Übrigens: Kennen Sie schon unsere Elementarschadendeckung? Ihr Berater erstellt Ihnen gern ein unverbindliches Angebot. "
                "Wenn Sie keine Werbung wünschen, können Sie der Nutzung Ihrer Daten zu Werbezwecken jederzeit widersprechen.\n\n"
                "Mit freundlichen Grüßen\nNORDSTERN Versicherung AG",
        "aktion": ("email", "todo", "termin"), "frist": "2026-12-20",
        "kern": [("Wohnflaeche mitteilen", r"wohnfl[äa]che"), ("Anbau", r"anbau|baujahr"), ("Folge: Unterversicherung", r"unterversicher|gek[üu]rzt|k[üu]rzung")],
        "fehlgriff": [],
    },
    {
        "id": "bestellbestaetigung",
        "worum": "Bestellbestaetigung, nichts zu tun",
        "text": "Buchhaus Lesefreude GmbH · Kundenservice · Am Hafen 5 · 28195 Bremen\n\n" + KOPF +
                "Bremen, 27.11.2026\nBestellnummer 4471-20261127-0093 · Kundennummer 118204\n\nIhre Bestellung ist bei uns eingegangen\n\n"
                "Guten Tag Herr Mustermann,\n\nvielen Dank für Ihre Bestellung vom 27.11.2026. Wir haben folgende Artikel für Sie reserviert:\n\n"
                "1 x Atlas der Vogelwelt, gebunden 39,90 EUR\n1 x Wandkalender Nordsee 2027 14,95 EUR\nVersand 0,00 EUR · Gesamtbetrag 54,85 EUR\n\n"
                "Der Betrag wurde bereits über Ihre hinterlegte Kreditkarte beglichen. Die Lieferung erfolgt voraussichtlich bis zum 12.12.2026 "
                "mit DHL; die Sendungsnummer erhalten Sie in einer gesonderten E-Mail.\n\n"
                "Sie können die Artikel innerhalb von 30 Tagen nach Erhalt zurücksenden. Die Rechnung liegt der Sendung bei.\n\n"
                "Viel Freude beim Lesen wünscht\nIhr Buchhaus Lesefreude",
        "aktion": ("ablegen",), "frist": None,
        "kern": [("Bestellung erkannt", r"bestell"), ("bereits bezahlt", r"bezahlt|beglichen|kreditkarte")],
        "fehlgriff": [("erfindet eine Zahlungspflicht", r"[üu]berweis|54[,.]85 (EUR|€)? ?(zahlen|begleichen)")], "keine_frist": True,
    },
]
