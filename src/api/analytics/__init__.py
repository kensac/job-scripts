"""The admin board analytics page: per-board aggregates, assembled into rows.

`queries` holds the aggregate SQL, `models` the rows it returns and the
response shapes, and `assembly` computes the tables once and builds each
board's row from them.
"""
