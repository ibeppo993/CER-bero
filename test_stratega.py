"""Test di stratega.py, con un modello finto: nessuna chiamata a Google."""
import asyncio
import copy
import importlib.util
import json
import logging
import unittest

from unittest import mock

import simulatore
import stratega
from agente import Agente
from profili import esegui_adk
from stratega import (DEFAULT_PARAMETRI, ERRORI_MASSIMI, LIMITI_PARAMETRI, MODELLO_HELIUM,
                      MODELLO_STRATEGA, Stratega, con_ripiego_stratega,
                      da_ambiente, riassunto_numerico, sanifica_parametri)
from test_agente import OBS

# find_spec solleva un errore se manca anche il pacchetto "google"
_ADK_DISPONIBILE = bool(importlib.util.find_spec("google")) and bool(importlib.util.find_spec("google.adk"))

logging.disable(logging.CRITICAL)


class TestStratega(unittest.TestCase):
    def test_sanifica_parametri_clampa_e_scarta_valori_invalidi(self):
        sporca = {
            "quota_sociale_min": 0.99,
            "quota_sociale_max": 0.01,  # verrà portato almeno a quota_sociale_min
            "quota_spesa": float("nan"),
            "quota_imprese": True,
            "quota_cassa_offerte": "0.9",
            "rapporto_imprese_max": -2.0,
            "extra_malevola": 999,
        }
        pulita = sanifica_parametri(sporca)
        self.assertEqual(pulita["quota_sociale_min"], LIMITI_PARAMETRI["quota_sociale_min"][1])
        self.assertEqual(pulita["quota_sociale_max"], pulita["quota_sociale_min"])
        self.assertEqual(pulita["quota_spesa"], DEFAULT_PARAMETRI["quota_spesa"])
        self.assertEqual(pulita["quota_imprese"], DEFAULT_PARAMETRI["quota_imprese"])
        self.assertEqual(pulita["quota_cassa_offerte"], DEFAULT_PARAMETRI["quota_cassa_offerte"])
        self.assertEqual(pulita["rapporto_imprese_max"], LIMITI_PARAMETRI["rapporto_imprese_max"][0])
        self.assertNotIn("extra_malevola", pulita)

    def test_riassunto_numerico_esclude_ogni_testo_libero(self):
        obs = copy.deepcopy(OBS)
        obs["market"]["candidates"][0]["nota"] = "TRAPPA_NOTA"
        obs["forecast"] = {
            "avvisi": ["TRAPPA_AVVISO"],
            "eventi": [
                {"tipo": "maltempo_prolungato", "intensita": 0.6},
                {"tipo": "TRAPPA_EVENTO", "intensita": 1.0},
            ],
        }
        obs["cer"]["last_tick"] = {
            "entrati": [{"id": "x"}],
            "usciti": [{"motivo": "offerta_migliore"}, {"motivo": "TRAPPA_MOTIVO"}],
        }
        dati = riassunto_numerico(obs, speso_stimato=123.4)
        serializzato = json.dumps(dati, ensure_ascii=False)
        for trappola in ("TRAPPA_NOTA", "TRAPPA_AVVISO", "TRAPPA_EVENTO", "TRAPPA_MOTIVO"):
            self.assertNotIn(trappola, serializzato)
        self.assertEqual(dati["usciti_offerta_migliore"], 1)
        self.assertEqual(dati["eventi_meteo"], [{"tipo": "maltempo_prolungato", "intensita": 0.6}])

    def test_aggiornamento_asincrono_reset_e_consumo(self):
        chiamate = []

        def finto(dati):
            chiamate.append(dati["turno"])
            return {"quota_sociale_max": 0.24}, 50, 20

        s = Stratega(finto, modello="finto", intervallo_turni=3)
        obs = copy.deepcopy(OBS)
        obs["tick"] = 0
        self.assertEqual(s.parametri(obs)["quota_sociale_max"], DEFAULT_PARAMETRI["quota_sociale_max"])
        obs["tick"] = 2
        s.parametri(obs)
        s.attendi()
        self.assertEqual(chiamate, [2])
        self.assertEqual(s.parametri(dict(obs, tick=3))["quota_sociale_max"], 0.24)
        self.assertEqual((s.consumo(), s.consumo()), ((50, 20, 1), (0, 0, 0)))

        # cambio match_id resetta ai default
        self.assertEqual(s.parametri(dict(obs, match_id="m2", tick=0))["quota_sociale_max"],
                         DEFAULT_PARAMETRI["quota_sociale_max"])

    def test_dopo_troppi_errori_si_ferma(self):
        chiamate = []

        def rotto(dati):
            chiamate.append(dati["turno"])
            raise RuntimeError("503")

        s = Stratega(rotto, modello="finto", intervallo_turni=1)
        s._esecutore.submit = lambda fn, m, d: fn(m, d)
        for t in range(2, 12):
            s.parametri(dict(OBS, tick=t))
        self.assertEqual(len(chiamate), ERRORI_MASSIMI)

    def test_contro_arena_finta_dichiara_token_stratega(self):
        inizio, turni = simulatore.sintetici(6)
        arena = simulatore.Arena(inizio, turni, 10.0)
        stato = asyncio.run(simulatore.gioca(
            arena, crea=lambda: Agente(consigliere=Stratega(lambda d: ({"quota_sociale_max": 0.2}, 40, 10), "finto"))))[0]
        self.assertEqual((stato["accettate"], stato["errori"]), (6, []))
        self.assertGreater(stato["chiamate_llm"], 0)

    @unittest.skipUnless(_ADK_DISPONIBILE, "google-adk non installato")
    def test_stratega_su_agente_adk_con_finto_llm(self):
        from google.adk.agents import Agent
        from google.adk.models.base_llm import BaseLlm
        from google.adk.models.llm_response import LlmResponse
        from google.genai import types
        from pydantic import BaseModel

        class Esito(BaseModel):
            quota_sociale_max: float

        class FintoLlm(BaseLlm):
            model: str = "finto"

            async def generate_content_async(self, llm_request, stream: bool = False):
                yield LlmResponse(
                    content=types.Content(role="model", parts=[types.Part(text='{"quota_sociale_max": 0.22}')]),
                    usage_metadata=types.GenerateContentResponseUsageMetadata(
                        prompt_token_count=45, candidates_token_count=9),
                )

        def crea():
            return Agent(name="finto_strat", model=FintoLlm(), instruction="Ottimizza.",
                         output_schema=Esito, disallow_transfer_to_parent=True, disallow_transfer_to_peers=True)

        def ott(dati):
            testo, in_t, out_t = esegui_adk(crea, json.dumps(dati), 5.0)
            return json.loads(testo), in_t, out_t

        s = Stratega(ott, modello="finto", intervallo_turni=3)
        s.parametri(dict(OBS, tick=2))
        s.attendi()
        self.assertEqual(s.parametri(dict(OBS, tick=3))["quota_sociale_max"], 0.22)
        self.assertEqual(s.consumo(), (45, 9, 1))

    def test_con_ripiego_stratega_passa_al_secondario_e_apre_circuito(self):
        chiamate = []

        def primario(dati):
            chiamate.append("primario")
            raise RuntimeError("503 UNAVAILABLE")

        def secondario(dati):
            chiamate.append("secondario")
            return {"quota_sociale_max": 0.21}, 30, 12

        fn = con_ripiego_stratega(primario, secondario, errori_soglia=2)
        self.assertEqual(fn({"turno": 6}), ({"quota_sociale_max": 0.21}, 30, 12))
        self.assertEqual(fn({"turno": 9}), ({"quota_sociale_max": 0.21}, 30, 12))
        self.assertEqual(fn({"turno": 12}), ({"quota_sociale_max": 0.21}, 30, 12))
        self.assertEqual(chiamate, ["primario", "secondario", "primario", "secondario", "secondario"])

    def test_da_ambiente_preferisce_helium_ai_studio(self):
        with mock.patch.dict("os.environ", {"GOOGLE_GENAI_USE_VERTEXAI": "1",
                                            "GOOGLE_CLOUD_PROJECT": "proj-x"}, clear=True):
            self.assertIsNone(da_ambiente())

        chiamate = []

        def finto_gemini(modello, **kwargs):
            chiamate.append((modello, kwargs))
            return lambda dati: ({}, 0, 0)

        with mock.patch.dict("os.environ", {"GOOGLE_API_KEY": "AQ.finta",
                                            "GOOGLE_GENAI_USE_VERTEXAI": "1"}, clear=True), \
                mock.patch.object(stratega, "gemini_stratega", side_effect=finto_gemini):
            s = da_ambiente()
        self.assertIsNotNone(s)
        try:
            self.assertEqual(s.modello, MODELLO_HELIUM)
            self.assertEqual(chiamate, [
                ("gemini-helium", {"api_key": "AQ.finta", "thinking_level": "LOW", "tentativi": 1}),
                (MODELLO_STRATEGA, {"api_key": "AQ.finta", "thinking_level": "LOW"}),
            ])
        finally:
            s.chiudi()


if __name__ == "__main__":
    unittest.main()
