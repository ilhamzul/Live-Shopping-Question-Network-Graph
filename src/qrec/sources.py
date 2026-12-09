"""Data sources. Each returns {dataset_name: DataFrame} validated against the contracts.

  SampleSource : synthetic data in the exact contract shape (for development, tests and the demo)
  CsvSource    : one <dataset>.csv (or .parquet) per contract, e.g. exported from Hive/Presto
  SqlSource    : runs the templates in qrec/sql/<dataset>.sql on any DB-API 2.0 connection (Presto/Trino, Hive, Spark Thrift)
"""
from pathlib import Path

import pandas as pd

from .contracts import CONTRACTS, validate

SQL_DIR = Path(__file__).parent / "sql"


class Source:
    def load(self) -> dict:
        raw = self._load()
        return {n: validate(n, raw[n]) for n in CONTRACTS}


class SampleSource(Source):
    def __init__(self, seed=7, **kw):
        self.seed, self.kw = seed, kw

    def _load(self):
        from .sample_data import generate
        return generate(seed=self.seed, **self.kw)


class CsvSource(Source):
    def __init__(self, input_dir):
        self.dir = Path(input_dir)

    def _load(self):
        out = {}
        for n in CONTRACTS:
            pq, csv = self.dir / f"{n}.parquet", self.dir / f"{n}.csv"
            if pq.exists():
                out[n] = pd.read_parquet(pq)
            elif csv.exists():
                out[n] = pd.read_csv(csv, keep_default_na=True)
            else:
                raise FileNotFoundError(f"missing input {csv} (or .parquet)")
        return out


class SqlSource(Source):
    """conn: a DB-API connection (e.g. trino.dbapi.connect(...)). params fill {start_date}/{end_date}/{region} in the templates."""

    def __init__(self, conn, **params):
        self.conn, self.params = conn, params

    def _load(self):
        out = {}
        for n in CONTRACTS:
            sql = (SQL_DIR / f"{n}.sql").read_text().format(**self.params)
            out[n] = pd.read_sql(sql, self.conn)
        return out


def write_csv(data: dict, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for n, df in data.items():
        df.to_csv(out / f"{n}.csv", index=False)
    return out
