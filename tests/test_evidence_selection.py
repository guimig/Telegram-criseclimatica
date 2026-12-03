"""Producer same-level evidence selection: consumers never reclassify."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import unittest

from src.source import (
    DASHBOARD_KIND, HISTORY_KIND, NOTIFICATION_KIND, RISK_KIND,
    RISK_PUBLICATION_POLICY, SourceError, validate_publication,
)
from src.evidence import extract_drivers
from src.situations import aggregate_situations

NOW = datetime(2026, 12, 3, 17, 33, 20, tzinfo=timezone.utc)
SELECTION = "highest_level_then_effective_validity_stable_v1"


def stamp(minutes=0):
    return (NOW + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def candidate(reason, nature, expiry, level="amarelo"):
    return {
        "level": level, "basis": "numeric_attention", "reason": reason,
        "valid_until": stamp(expiry),
        "evidence": [{
            "source": "IFC" if nature == "observation" else "Open-Meteo",
            "station": "ifc-araquari" if nature == "observation" else "model",
            "variable": "gust_kmh", "nature": nature, "band": 1,
            "scope": "araquari", "value": 50, "unit": "km/h",
            "end_at": stamp(-1 if nature == "observation" else 60),
        }],
    }


def products(compact):
    short = candidate("Rajada observada.", "observation", 7)
    long = candidate("Rajada prevista.", "forecast", 240)
    notice = {
        "level": "amarelo", "basis": "applicable_official_notice",
        "reason": "INMET: Tempestade.", "valid_until": stamp(400),
        "evidence": [{"source": "INMET", "id": "12345", "title": "Tempestade",
                      "start_at": stamp(-60), "end_at": stamp(400),
                      "scope": "municipality_explicit", "severity": "Perigo potencial"}],
    }
    risk = {
        "kind": RISK_KIND, "official_level": None, "generated_at": stamp(),
        "method_version": "araquari-risk-v5",
        "publication_policy": dict(RISK_PUBLICATION_POLICY),
        "evidence_selection": SELECTION,
        "candidates": [short, long, notice],
        **{k: long[k] for k in ("level", "basis", "reason", "valid_until")},
        "information_sufficiency": {
            "kind": "coverage_of_normality_requirements_not_risk_or_probability",
            "evaluated_at": stamp(), "available_requirement_ids": ["warnings"],
            "missing_requirement_ids": ["rain_1h_mm"], "status": "limited_monitored_requirements",
        },
    }
    dashboard = {
        "kind": NOTIFICATION_KIND if compact else DASHBOARD_KIND,
        "schema_version": 1, "source_kind": DASHBOARD_KIND,
        "fixture_mode": False, "location_id": "araquari", "decision_automated": False,
        "generated_at": stamp(), "publication_at": stamp(),
        "bordering_notice_context": {"checked_at": stamp()},
        "risk_classification": risk,
    }
    history = {
        "kind": HISTORY_KIND, "location_id": "araquari",
        "publication_at": stamp(), "generated_at": stamp(),
        "episodes": [{"state": "amarelo", "first_seen_at": stamp(-20), "last_seen_at": stamp()}],
    }
    return dashboard, history


class EvidenceSelectionContractTests(unittest.TestCase):
    def test_nonfirst_selected_candidate_and_material_drivers_unchanged(self):
        for compact in (False, True):
            with self.subTest(compact=compact):
                dashboard, history = products(compact)
                risk = dashboard["risk_classification"]
                legacy = deepcopy(risk)
                legacy.pop("evidence_selection")
                legacy.update({k: legacy["candidates"][0][k]
                               for k in ("level", "basis", "reason", "valid_until")})
                old_dashboard = dict(dashboard, risk_classification=legacy)
                validate_publication(old_dashboard, history, now=NOW)
                validate_publication(dashboard, history, now=NOW)
                self.assertEqual(extract_drivers(legacy, at=stamp()),
                                 extract_drivers(risk, at=stamp()))
                self.assertEqual(aggregate_situations(extract_drivers(legacy, at=stamp())),
                                 aggregate_situations(extract_drivers(risk, at=stamp())))
                self.assertEqual(len(extract_drivers(risk, at=stamp())), 3)
                with self.assertRaisesRegex(SourceError, "expirada"):
                    validate_publication(old_dashboard, history, now=NOW + timedelta(minutes=7))
                # Only the producer's newer selection permits consumption.
                validate_publication(dashboard, history, now=NOW + timedelta(minutes=7))
                self.assertEqual(len(extract_drivers(risk, at=stamp(7))), 2)

    def test_expiry_and_tampering_fail_closed(self):
        dashboard, history = products(True)
        risk = dashboard["risk_classification"]
        with self.assertRaisesRegex(SourceError, "duas horas"):
            validate_publication(dashboard, history, now=NOW + timedelta(minutes=120, seconds=1))
        wrong = deepcopy(dashboard)
        wrong["risk_classification"]["reason"] = "Motivo sem candidato."
        with self.assertRaisesRegex(SourceError, "evidência selecionada"):
            validate_publication(wrong, history, now=NOW)
        # A consumer must not switch to any other same-level or lower evidence.
        short = risk["candidates"][0]
        selected_short = dict(risk, **{k: short[k] for k in ("level", "basis", "reason", "valid_until")})
        with self.assertRaisesRegex(SourceError, "expirada"):
            validate_publication(dict(dashboard, risk_classification=selected_short),
                                 history, now=NOW + timedelta(minutes=7))


if __name__ == "__main__":
    unittest.main()
