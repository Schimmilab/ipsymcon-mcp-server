"""Betreiber-Schalter für den Config-Export (Security-Audit 2026-12-02).

``include_configuration`` ist ein Tool-Argument — das Modell setzt es. Ein Default,
den das Modell umlegen kann, ist Komfort, kein Schutz. Seit diesem Audit gibt
``ips_export_subtree`` Instanz-Konfigurationen nur noch heraus, wenn der Betreiber
``IPS_ALLOW_CONFIG_EXPORT`` gesetzt hat; ``allow_config_export: false`` an einer
Instanz entzieht es wieder (gleiche Asymmetrie wie beim Write-Gate).

Jeder Muss-rot-Fall hat seine Positivkontrolle — sonst könnte der Test auch dann
grün sein, wenn der Export grundsätzlich kaputt ist.
"""

from __future__ import annotations

import asyncio
import json
import textwrap
from unittest.mock import patch

import pytest

from ipsymcon_mcp import server
from ipsymcon_mcp.server import ExportSubtreeInput, ips_export_subtree


class _FakeClient:
    """Eine Instanz mit Passwort in der Konfiguration."""

    def __init__(self):
        self.gerufen: list[str] = []

    async def call(self, method, params=None):
        self.gerufen.append(method)
        if method == "IPS_GetObject":
            return {"ObjectName": "FritzBox", "ObjectType": 1}
        if method == "IPS_GetInstance":
            return {"ModuleInfo": {"ModuleID": "{ABC}"}}
        if method == "IPS_GetConfiguration":
            return '{"Password":"geheim123"}'
        if method == "IPS_GetChildrenIDs":
            return []
        return None


@pytest.fixture
def instances_yaml(tmp_path, monkeypatch):
    p = tmp_path / "instances.yaml"
    p.write_text(
        textwrap.dedent(
            """
            default: home
            instances:
              home:
                url: https://192.168.1.10:3777/api/
                allow_config_export: false
              linux:
                url: https://192.168.1.20:3777/api/
            """
        ).strip(),
        encoding="utf-8",
    )
    monkeypatch.setenv("IPS_INSTANCES_FILE", str(p))
    monkeypatch.delenv("IPS_URL", raising=False)
    return p


def _export(instance, include=True):
    client = _FakeClient()
    with patch.object(server, "_client", return_value=client):
        out = asyncio.run(ips_export_subtree(
            ExportSubtreeInput(root_id=1, max_depth=1, include_configuration=include, instance=instance)))
    return json.loads(out), client


def test_muss_rot_modell_allein_bekommt_keine_config(instances_yaml, monkeypatch):
    """Das Modell setzt include_configuration=true, der Betreiber hat nichts erlaubt."""
    monkeypatch.delenv("IPS_ALLOW_CONFIG_EXPORT", raising=False)
    node, client = _export("linux")
    assert "geheim123" not in json.dumps(node)
    assert "IPS_GetConfiguration" not in client.gerufen, "Gar nicht erst abrufen"
    assert "IPS_ALLOW_CONFIG_EXPORT" in node["configuration_omitted"], "Grund muss sichtbar sein"


def test_positivkontrolle_betreiber_erlaubt(instances_yaml, monkeypatch):
    monkeypatch.setenv("IPS_ALLOW_CONFIG_EXPORT", "true")
    node, client = _export("linux")
    assert "geheim123" in node["configuration"]
    assert "IPS_GetConfiguration" in client.gerufen


def test_muss_rot_instanz_entzieht_trotz_globalem_schalter(instances_yaml, monkeypatch):
    monkeypatch.setenv("IPS_ALLOW_CONFIG_EXPORT", "true")
    node, client = _export("home")
    assert "geheim123" not in json.dumps(node)
    assert "IPS_GetConfiguration" not in client.gerufen


def test_ohne_anforderung_bleibt_es_beim_alten_hinweis(instances_yaml, monkeypatch):
    monkeypatch.setenv("IPS_ALLOW_CONFIG_EXPORT", "true")
    node, client = _export("linux", include=False)
    assert "IPS_GetConfiguration" not in client.gerufen
    assert node["configuration_omitted"] == "set include_configuration=true to export it"


@pytest.mark.parametrize("wert", ["", "false", "0", "nein"])
def test_unklare_werte_erlauben_nichts(instances_yaml, monkeypatch, wert):
    monkeypatch.setenv("IPS_ALLOW_CONFIG_EXPORT", wert)
    assert server._config_export_enabled("linux") is False
