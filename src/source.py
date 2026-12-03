"""Leitura e validação dos dados PUBLICADOS pelo Observatório, sem recalcular riscos."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE_URL = "https://guimig.github.io/criseclimatica"
STATES = frozenset({"verde", "azul", "amarelo", "laranja", "vermelho", "roxo", "partial"})
# Estados historicos anteriores a classificacao consultiva em cores.
# Aceitos somente como registros anteriores; nunca sao convertidos em alertas.
LEGACY_STATES = frozenset({"routine", "technical_attention"})
DASHBOARD_KIND = "araquari_weather_dashboard_not_official_decision"
NOTIFICATION_KIND = "araquari_notification_context_not_official_decision"
NOTIFICATION_FLAG = "notification_context_published"
NOTIFICATION_MAX_BYTES = 1_000_000
MANIFEST_MAX_BYTES = 800_000
HISTORY_KIND = "araquari_assessment_episodes_and_epagri_notice_history"
RISK_KIND = "consultative_risk_level_not_official_decision"
RISK_PUBLICATION_POLICY = {"version": 1, "maximum_age_minutes": 120, "future_tolerance_minutes": 5,
                           "expired_snapshot": "no_automatic_reclassification",
                           "retained_notices": "separate_unconfirmed_official_context"}
MULTISOURCE_KIND = "araquari_normalized_evidence_history"


class SourceError(RuntimeError):
    """Fonte indisponível, desatualizada ou incompatível com o contrato."""


@dataclass(frozen=True)
class Publication:
    dashboard: dict[str, Any]
    history: dict[str, Any]
    publication_at: str
    evaluated_at: str | None = None


def timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise SourceError("Horário obrigatório ausente nos dados publicados")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SourceError("Horário inválido nos dados publicados") from exc
    if parsed.tzinfo is None:
        raise SourceError("Horário sem fuso nos dados publicados")
    return parsed.astimezone(timezone.utc)


def get_json(base_url: str, file_name: str, *, max_bytes: int = 5_000_000) -> dict[str, Any]:
    """Recusa respostas truncadas, HTML e arquivos demasiadamente grandes."""
    if not base_url.startswith("https://"):
        raise SourceError("A origem do painel deve utilizar HTTPS")
    url = f"{base_url.rstrip('/')}/data/{file_name}?bot_check={time.time_ns()}"
    request = Request(url, headers={"Accept": "application/json", "Cache-Control": "no-cache",
                                    "User-Agent": "Telegram-criseclimatica/1.0"})
    try:
        with urlopen(request, timeout=15) as response:
            data = response.read(max_bytes + 1)
    except HTTPError as exc:
        raise SourceError(f"HTTP {exc.code} ao obter {file_name}") from None
    except (URLError, TimeoutError, OSError):
        raise SourceError(f"Falha de rede ao obter {file_name}") from None
    if len(data) > max_bytes:
        raise SourceError(f"Arquivo {file_name} excede o limite de segurança")
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise SourceError(f"JSON inválido em {file_name}") from exc
    if not isinstance(payload, dict):
        raise SourceError(f"Objeto JSON esperado em {file_name}")
    if payload.get("fixture_mode"):
        raise SourceError(f"Dados de teste recusados em {file_name}")
    return payload


def validate_publication(dashboard: dict, history: dict, *, now: datetime | None = None) -> Publication:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise SourceError("O relógio local precisa ter fuso")
    if dashboard.get("fixture_mode") or history.get("fixture_mode"):
        raise SourceError("Publicação de teste recusada")
    kind = dashboard.get("kind")
    if kind == NOTIFICATION_KIND and (
            dashboard.get("schema_version") != 1 or dashboard.get("source_kind") != DASHBOARD_KIND
            or dashboard.get("fixture_mode") is not False
            or not isinstance(dashboard.get("bordering_notice_context"), dict)
            or dashboard["bordering_notice_context"].get("checked_at") != dashboard.get("generated_at")):
        raise SourceError("Contexto compacto de notificações inválido")
    if (kind not in (DASHBOARD_KIND, NOTIFICATION_KIND) or dashboard.get("location_id") != "araquari"
            or dashboard.get("decision_automated") is not False
            or history.get("kind") != HISTORY_KIND or history.get("location_id") != "araquari"):
        raise SourceError("Contratos ou localidade incompatíveis com o Observatório")
    risk = dashboard.get("risk_classification")
    if (not isinstance(risk, dict) or risk.get("kind") != RISK_KIND
            or risk.get("official_level") is not None
            or "level" not in risk
            or risk.get("level") not in (None, *STATES - {"partial"})):
        raise SourceError("Classificação consultiva incompatível com o contrato")
    stamp = dashboard.get("publication_at")
    if (not isinstance(stamp, str) or stamp != history.get("publication_at")
            or stamp != dashboard.get("generated_at")
            or stamp != history.get("generated_at")
            or stamp != risk.get("generated_at")):
        raise SourceError("Arquivos de publicações diferentes (CDN/cache); aguardar consistência")
    if "publication_policy" in risk:
        policy = risk["publication_policy"]
        if (not isinstance(policy, dict) or policy != RISK_PUBLICATION_POLICY
                or any(type(policy.get(k)) is not int for k in ("version", "maximum_age_minutes", "future_tolerance_minutes"))
                or risk["level"] == "roxo"):
            raise SourceError("Política de validade da classificação publicada incompatível")
        if risk["level"] is not None:
            candidates = risk.get("candidates")
            if (not isinstance(candidates, list) or not any(
                    isinstance(c, dict) and all(c.get(k) == risk.get(k) for k in ("level", "basis", "reason", "valid_until"))
                    and isinstance(c.get("evidence"), list) and c["evidence"] for c in candidates)):
                raise SourceError("Classificação publicada sem evidência selecionada compatível")
    age = now.astimezone(timezone.utc) - timestamp(stamp)
    if age < -timedelta(minutes=RISK_PUBLICATION_POLICY["future_tolerance_minutes"]) or age > timedelta(minutes=RISK_PUBLICATION_POLICY["maximum_age_minutes"]):
        raise SourceError("Publicação fora da janela de atualidade de duas horas")
    # A recent publication can contain a classification whose supporting
    # validity already expired. Do not notify or advance state on that basis.
    checked = now.astimezone(timezone.utc)
    if risk["level"] is not None:
        expires = timestamp(risk.get("valid_until"))
        if expires <= timestamp(stamp) or expires <= checked:
            raise SourceError("Validade da classificação consultiva expirada; aguardar nova publicação")
    elif risk.get("valid_until") is not None:
        raise SourceError("Classificação indeterminada com validade incompatível")
    if risk.get("method_version") == "araquari-risk-v5":
        sufficiency = risk.get("information_sufficiency")
        if (not isinstance(sufficiency, dict)
                or sufficiency.get("kind") != "coverage_of_normality_requirements_not_risk_or_probability"
                or sufficiency.get("evaluated_at") != stamp):
            raise SourceError("Cobertura informacional incompatível com classificação v5")
        available = sufficiency.get("available_requirement_ids")
        missing = sufficiency.get("missing_requirement_ids")
        if (not isinstance(available, list) or not isinstance(missing, list)
                or any(not isinstance(x, str) or not x for x in available+missing)
                or len(set(available+missing)) != len(available)+len(missing)
                or sufficiency.get("status") != ("limited_monitored_requirements" if missing or not available
                                                   else "complete_monitored_requirements")
                or (risk["level"] == "verde" and (missing or not available))):
            raise SourceError("Requisitos informacionais inconsistentes")
    episodes = history.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        raise SourceError("Histórico de níveis ausente ou vazio")
    previous_at = None
    for episode in episodes:
        if not isinstance(episode, dict):
            raise SourceError("Episódio inválido no histórico de níveis")
        level = episode.get("state")
        if level not in STATES:
            version = episode.get("rule_version")
            if (level not in LEGACY_STATES or not isinstance(version, str)
                    or not version.startswith("pn13-")):
                raise SourceError("Estado de histórico não reconhecido pelo monitor")
        seen_at = timestamp(episode.get("first_seen_at"))
        last_seen = timestamp(episode.get("last_seen_at"))
        if seen_at > last_seen or last_seen > timestamp(stamp) or (previous_at is not None and seen_at <= previous_at):
            raise SourceError("Episódios fora de ordem temporal")
        previous_at = seen_at
    if episodes[-1]["state"] != (risk["level"] or "partial"):
        raise SourceError("Nível atual diverge do último episódio publicado")
    if not risk.get("method_version"):
        raise SourceError("Versão do método consultivo não informada")
    return Publication(dashboard=dashboard, history=history, publication_at=stamp,
                       evaluated_at=checked.isoformat().replace("+00:00", "Z"))


def load_publication(base_url: str = BASE_URL, *, retries: int = 4) -> Publication:
    for attempt in range(retries):
        try:
            manifest = get_json(base_url, "latest.json", max_bytes=MANIFEST_MAX_BYTES)
            stamp = manifest.get("publication_at")
            if (manifest.get("schema_version") != 1 or not isinstance(stamp, str)
                    or manifest.get("generated_at") != stamp
                    or manifest.get(NOTIFICATION_FLAG, False) not in (True, False)
                    or type(manifest.get(NOTIFICATION_FLAG, False)) is not bool):
                raise SourceError("Manifesto de publicação inválido")
            # The manifest announces the exact transport for this generation.
            # An announced compact product must not silently degrade to a
            # different file on error. Legacy rollback has no feature flag.
            compact = manifest.get(NOTIFICATION_FLAG) is True
            if compact:
                dashboard = get_json(base_url, "notification_context.json", max_bytes=NOTIFICATION_MAX_BYTES)
                if dashboard.get("kind") != NOTIFICATION_KIND:
                    raise SourceError("Tipo de contexto compacto incompatível")
            else:
                dashboard = get_json(base_url, "dashboard.json")
                if dashboard.get("kind") != DASHBOARD_KIND:
                    raise SourceError("Tipo de painel legado incompatível")
            history = get_json(base_url, "assessment_history.json")
            publication = validate_publication(dashboard, history)
            if publication.publication_at != stamp:
                raise SourceError("Manifesto e produtos de gerações diferentes; aguardar consistência")
            return publication
        except SourceError:
            if attempt == retries - 1:
                raise
            time.sleep(2)
    raise SourceError("Não foi possível obter uma publicação coerente")


def load_snapshots(base_url: str, publication_at: str) -> dict[str, dict[str, Any]]:
    """Detalhes dos episódios recentes, opcionais; jamais substituir a fonte de estado."""
    history = get_json(base_url, "multisource_history.json", max_bytes=18_000_000)
    if (history.get("kind") != MULTISOURCE_KIND or history.get("location_id") not in (None, "araquari")
            or history.get("publication_at") != publication_at):
        raise SourceError("Memória multifontes não corresponde à publicação consultada")
    snapshots: dict[str, dict[str, Any]] = {}
    for entry in history.get("assessments", []):
        if not isinstance(entry, dict):
            continue
        risk = entry.get("risk_classification")
        if not isinstance(risk, dict) or risk.get("kind") != RISK_KIND:
            continue
        if risk.get("official_level") is not None or risk.get("level") not in (None, *STATES - {"partial"}):
            continue
        if entry.get("generated_at") == risk.get("generated_at"):
            snapshots[entry["generated_at"]] = risk
    return snapshots
