"""Owner-scoped persistence for Gambit's financial engine (books.db, schema v2).

The engine (``gambit.books``) stays pure. This package stores its validated analyses:

* ``repository``        database-neutral contract: errors, records, the ``BooksRepository`` protocol
* ``records``           engine Analysis -> plain rows, and the integrity check run before serving
* ``sqlite_repository`` the SQLite implementation; every SQL statement lives there
* ``service``           ``BooksService``, the offline interface a Flask route can call

Nothing is imported here on purpose, so importing the service never loads a database driver.
See ``README.md`` in this folder for the integration contract.
"""
