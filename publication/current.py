from sqlite3 import Connection


def create_current_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS current_edition (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        edition_number INTEGER REFERENCES editions(number)
    )''')
    db.execute('INSERT OR IGNORE INTO current_edition (singleton) VALUES (1)')


def get_current_edition_id(db: Connection) -> str | None:
    row = db.execute("SELECT 'E' || edition_number FROM current_edition WHERE singleton = 1").fetchone()
    return row[0]


def set_current_edition_id(db: Connection, edition_number: int) -> None:
    db.execute('UPDATE current_edition SET edition_number = ? WHERE singleton = 1', (edition_number,))
