from psycopg.rows import dict_row

from pg import connect


def open_db():
    """One transaction: commits at the end of the with block, rolls back on an error."""
    return connect(row_factory=dict_row)


def rows(query, params=None):
    with open_db() as db:
        return db.execute(query, params).fetchall()


def row(query, params=None):
    with open_db() as db:
        return db.execute(query, params).fetchone()
