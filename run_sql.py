import duckdb

con = duckdb.connect("finance.duckdb")
sql = open("04_variance_queries.sql", encoding="utf-8").read()

for stmt in sql.split(";"):
    body = "\n".join(l for l in stmt.splitlines() if not l.strip().startswith("--")).strip()
    if not body:
        continue
    result = con.sql(body)
    if result is not None:
        print(result)

con.close()
