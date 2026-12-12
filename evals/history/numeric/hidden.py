from hypragent.config import (
    CapsConfig,
    CommitsConfig,
    PerfBenchmark,
    PerfConfig,
    TestsConfig,
)


def reject(model, **fields):
    try:
        model(**fields)
    except ValueError:
        return
    raise AssertionError(fields)


args = dict(name="b", command=["true"])
for bad in (True, "3", 1.0):
    reject(CapsConfig, file_loc=bad)
    reject(CommitsConfig, max_header_length=bad)
    reject(TestsConfig, max_test_duration_ms=bad)
    reject(PerfBenchmark, **args, runs=bad)
    reject(PerfBenchmark, **args, warmup=bad)
for bad in (float("nan"), float("inf"), -float("inf")):
    for key in (
        "max_bundle_kb",
        "max_bundle_gzip_kb",
        "max_regression_pct",
        "min_regression_ms",
    ):
        reject(PerfConfig, **{key: bad})
    reject(PerfBenchmark, **args, max_ms=bad)
assert PerfConfig(max_bundle_kb=None, max_regression_pct=0).max_bundle_kb is None
assert PerfBenchmark(**args, runs=1, warmup=0, max_ms=0.5).max_ms == 0.5
