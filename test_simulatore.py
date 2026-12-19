"""Test di simulatore.py, su dati sintetici."""
import asyncio
import logging
import types
import unittest

import simulatore as sim

logging.disable(logging.CRITICAL)
OPZIONI = types.SimpleNamespace(seed=1, ripetizioni=2, agenti=3)


class TestSimulatore(unittest.TestCase):
    def setUp(self):
        self.inizio, self.turni = sim.sintetici(4)

    def scenario(self, funzione):
        return asyncio.run(funzione(self.inizio, self.turni, OPZIONI))

    def test_validatore_respinge_le_violazioni(self):
        obs, limiti = self.turni[0], self.inizio["limits"]
        sei = [0.0] * 6
        buona = {"tick": 0, "nonce": "a", "sociale_eur": 0,
                 "listino": {c: {"immissione": sei, "prelievo": sei} for c in ("non_impresa", "impresa")},
                 "permanenza": {"non_impresa_eur_mese": 0, "impresa_eur_mese": 0}}
        self.assertEqual(sim.controlla(buona, obs, limiti), [])
        for modifica in ({"extra": 1}, {"sociale_eur": float("nan")}, {"sociale_eur": True}, {"nonce": ""},
                         {"offerte": [{"candidate_id": "p9999", "bonus_eur": 1}]},
                         {"offerte": [{"candidate_id": "p0001", "bonus_eur": 301}]},
                         {"permanenza": {"non_impresa_eur_mese": 21, "impresa_eur_mese": 0}}):
            with self.subTest(modifica=modifica):
                self.assertNotEqual(sim.controlla({**buona, **modifica}, obs, limiti), [])

    def test_conformita_dati_sporchi_e_injection(self):
        for funzione in (sim.conformita, sim.dati_sporchi, sim.injection):
            with self.subTest(funzione=funzione.__name__):
                ok, testo = self.scenario(funzione)
                self.assertTrue(ok, testo)

    def test_caos_riconnette_senza_perdere_turni(self):
        ok, testo = self.scenario(sim.caos)
        self.assertTrue(ok, testo)

    def test_scadenza_impossibile_elimina(self):
        stati = asyncio.run(sim.gioca(sim.Arena(self.inizio, self.turni, 1.0)))
        self.assertEqual((stati[0]["accettate"], stati[0]["di_fila"]), (0, 3))


if __name__ == "__main__":
    unittest.main()
