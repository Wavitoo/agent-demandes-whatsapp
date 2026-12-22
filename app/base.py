import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def connexion() -> psycopg.Connection:
    # autocommit : c'est aussi ce que demande le stockage d'état de LangGraph.
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, row_factory=dict_row, prepare_threshold=None)


def creer_schema() -> None:
    with connexion() as c:
        c.execute((Path(__file__).parent / "schema.sql").read_text("utf-8"))


@contextmanager
def conversation(telephone: str):
    """Une seule opération à la fois par conversation : arrivée d'un message ou décision humaine."""
    with connexion() as c:
        c.execute("SELECT pg_advisory_lock(hashtext(%s))", (telephone,))
        yield c  # le verrou tombe à la fermeture de la connexion, même en cas de panne
