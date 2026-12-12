from hypragent.config import CapsConfig, PerfBenchmark

assert CapsConfig(file_loc=100).file_loc == 100
assert PerfBenchmark(name="run", command=["true"], warmup=0).warmup == 0
