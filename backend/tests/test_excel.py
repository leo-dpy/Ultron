"""Écriture Excel : seules les cases visées changent, rien n'est supprimé."""
import openpyxl
import pytest
from openpyxl.worksheet.datavalidation import DataValidation

from ultron import excel_maj


def _classeur(chemin):
    wb = openpyxl.Workbook()
    wb.active.title = "Stages"
    wb.create_sheet("Alternances")
    for ws in wb:
        for r in (1, 2, 3):
            ws.cell(r, 1, f"entête {r}")
        dv = DataValidation(type="list", formula1='"À contacter,Candidaté,Relancé,Entretien,Refusé"')
        dv.add("J4:J30")
        ws.add_data_validation(dv)
    s = wb["Stages"]
    s.append([None] * 16)
    s["A4"], s["D4"], s["J4"], s["K4"] = "2026-12-10", "Worldline", "Candidaté", "17/12/2026 (prévue) - relance"
    s["F4"].hyperlink = "https://exemple.fr/contact"
    s["D5"], s["J5"] = "Listen too", "Candidaté"
    wb.save(chemin)


def test_operations(tmp_path):
    src, dst = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    _classeur(src)
    faits = excel_maj.appliquer(str(src), str(dst), [
        {"op": "ajouter", "feuille": "Alternances", "ligne": {"entreprise": "Orange", "poste": "Alternance SOC",
                                                               "date": "2026-12-16", "lien": "https://o.fr", "relance_1": "2026-12-23"}},
        {"op": "relance", "entreprise": "worldline", "date": "2026-12-16"},
        {"op": "statut", "entreprise": "Listen Too", "statut": "Refusé", "date": "2026-12-16"},
    ])
    assert faits == ["Ligne 4 ajoutée (Alternances)", "Stages ligne 4 : relance 1 notée", "Stages ligne 5 : statut « Refusé »"]
    wb = openpyxl.load_workbook(dst)
    s, a = wb["Stages"], wb["Alternances"]
    assert s["K4"].value == "16/12/2026 - relance" and s["J4"].value == "Relancé"
    assert s["J5"].value == "Refusé" and s["P5"].value == "Refus (16/12/2026)"
    assert s["F4"].hyperlink.target == "https://exemple.fr/contact"
    assert a["D4"].value == "Orange" and a["C4"].hyperlink.target == "https://o.fr" and a["K4"].value == "23/12/2026 (prévue) - relance"
    assert len(s.data_validations.dataValidation) == 1 and s["A1"].value == "entête 1"


def test_refus_sans_rien_ecrire(tmp_path):
    src = tmp_path / "a.xlsx"
    _classeur(src)
    with pytest.raises(ValueError):
        excel_maj.appliquer(str(src), str(tmp_path / "b.xlsx"), [{"op": "statut", "entreprise": "Inconnue", "statut": "Refusé"}])
    with pytest.raises(ValueError):
        excel_maj.appliquer(str(src), str(tmp_path / "b.xlsx"),
                            [{"op": "ajouter", "feuille": "Stages", "ligne": {"entreprise": "Worldline"}}])
    assert not (tmp_path / "b.xlsx").exists()
