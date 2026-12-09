"""qrec: production question-recommendation engine for live shopping.

Pipeline:  sources -> clean -> extract -> attribute -> profile segments -> graph -> store -> API
Run:       python -m qrec.pipeline --source sample          (or --source csv --input-dir <dir>)
Serve:     uvicorn qrec.api:app --port 8000                 (docs at /docs)
"""
__version__ = "1.0.0"
