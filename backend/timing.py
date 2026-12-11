import json
import logging
from contextlib import contextmanager
from time import perf_counter


logger = logging.getLogger("urbangreen.timing")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


@contextmanager
def timed_stage(operation, stage, timings=None, attributes=None):
    started = perf_counter()

    try:
        yield
    except Exception as error:
        elapsed = round(perf_counter() - started, 3)
        if timings is not None:
            timings[stage] = elapsed
        record = {
            "event": "stage_timing",
            "operation": operation,
            "stage": stage,
            "elapsed_seconds": elapsed,
            "outcome": "error",
            "error_type": type(error).__name__,
        }
        if attributes:
            record.update(attributes)
        logger.info("%s", json.dumps(record, sort_keys=True))
        raise
    else:
        elapsed = round(perf_counter() - started, 3)
        if timings is not None:
            timings[stage] = elapsed
        record = {
            "event": "stage_timing",
            "operation": operation,
            "stage": stage,
            "elapsed_seconds": elapsed,
            "outcome": "success",
        }
        if attributes:
            record.update(attributes)
        logger.info("%s", json.dumps(record, sort_keys=True))
