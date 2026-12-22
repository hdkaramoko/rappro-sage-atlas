"""Chronomètres scalaires et progression espacée, sans métadonnées pandas."""

from contextvars import ContextVar
import logging
from time import perf_counter

logger = logging.getLogger(__name__)
_run = ContextVar("reconciliation_performance", default=None)


def record_duration(label, seconds, *, level=0):
    """Ajoute une durée au bilan courant ; les sous-durées ne sont pas sommées."""
    run = _run.get()
    if run is not None:
        key = (level, label)
        run.durations[key] = run.durations.get(key, 0.0) + seconds


class PerformanceRun:
    """Un bilan par appel CLI réussi, sans configuration globale du logging."""

    def __enter__(self):
        self.started = perf_counter()
        self.durations = {}
        self.token = _run.set(self)
        return self

    def __exit__(self, kind, value, traceback):
        try:
            if kind is None:
                logger.info("Bilan des performances (sous-durées incluses, non additionnables) :")
                details = {
                    "Chargement Atlas": ("Sélection annuelle Atlas",),
                    "Rapprochement": ("Agrégations et index", "Cascade principale", "Recours résiduels"),
                    "Génération JSONL": ("Préparation des index et projections JSONL",
                                         "Plans ODG et préparation sur disque",
                                         "Écriture propositions et preuves",
                                         "Construction et émission des contrôles multiples"),
                }
                for (level, label), seconds in self.durations.items():
                    if level:
                        continue
                    logger.info("%s : %.3f s", label, seconds)
                    for child in details.get(label, ()):
                        if child == "Agrégations et index":
                            duration = sum(self.durations.get((1, name), 0.0) for name in
                                           ("Agrégation SAGE", "Index des candidats SAGE", "Agrégation Atlas"))
                        else:
                            duration = self.durations.get((1, child))
                        if duration is not None:
                            logger.info("  %s : %.3f s (incluse)", child, duration)
                logger.info("Durée totale : %.3f s", perf_counter() - self.started)
        finally:
            _run.reset(self.token)


class Phase:
    """Un chronomètre par phase et au plus un log de progression toutes les 15 s.

    Compteurs/totaux fournis par les boucles existantes, sans parcours ajouté.
    """

    def __init__(self, label, *, total=None, unit="lignes", level=1):
        self.label, self.total, self.unit, self.level = label, total, unit, level
        self.started = self.last_progress = perf_counter()
        self.finished = False
        logger.info("%s : démarrage%s", label,
                    f", {total} {unit}" if total is not None else "")

    def tick(self, count):
        if not logger.isEnabledFor(logging.INFO):
            return
        now = perf_counter()
        if now - self.last_progress >= 15:
            self.last_progress = now
            volume = f"{count}/{self.total} {self.unit}" if self.total is not None else f"{count} {self.unit}"
            percent = f" ({100 * count / self.total:.1f} %)" if self.total else ""
            logger.info("%s : %s%s, durée %.3f s", self.label, volume, percent, now - self.started)

    def finish(self, count=None):
        if self.finished:
            return
        self.finished = True
        seconds = perf_counter() - self.started
        record_duration(self.label, seconds, level=self.level)
        logger.info("%s : terminé%s, durée %.3f s", self.label,
                    f", {count} {self.unit}" if count is not None else "", seconds)

    def observe(self, rows):
        """Suit un itérable existant sans l'anticiper ni le matérialiser."""
        for count, row in enumerate(rows, 1):
            yield row
            self.tick(count)

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.finish()
        else:
            logger.info("%s : interrompu après %.3f s", self.label, perf_counter() - self.started)
