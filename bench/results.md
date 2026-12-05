# Benchmark results

## Environment

| Item | Value |
|---|---|
| Isobar version | 1.0.0 |
| CPU | AMD Ryzen 7 7735U with Radeon Graphics |
| Logical CPUs | 16 |
| Memory (GB) | 7.4 |
| OS | Linux-6.6.87.2-microsoft-standard-WSL2-x86_64-with-glibc2.41 |
| Python | 3.12.16 |
| NumPy | 2.5.5 |
| Workload seed | 20261205 |

Workload: bonds are drawn from a pool of 1000 distinct structures (conventions, issue and maturity dates, up to 20 years, fixed-rate and zero-coupon and step-up), each with its own coupon, settlement date and yield. Prices are per 100 of face. Rates are bonds per second as median [95% CI of the median]. Repeats per measurement: 10.

## Throughput by stage (one process)

Block of 4096 bonds, up to 240 cash flows each.

| Stage | Bonds per second |
|---|---|
| Reprice at new yields, price and error bound (cached schedules) | 110,151 [103,613, 111,783] |
| Reprice, price only, no error bound | 171,213 [170,296, 174,300] |
| Reprice with duration and convexity (order-2 jets) | 66,404 [65,370, 67,163] |
| Build the block from compiled schedules | 14,031 [13,527, 14,510] |

Cost of the error bound: the certified reprice takes 1.55 times as long as a price-only reprice.

## End to end from parsed requests (one process)

50000 requests, solving nothing (yield quotes), computing price, accrued interest, duration, convexity, DV01 and the error bound.

| Schedule cache | Bonds per second |
|---|---|
| Warm | 24,182 [23,832, 25,802] |
| Cold (compile every structure) | 14,912 [13,088, 15,615] |

## File pipeline and worker scaling

100000 JSON lines parsed, validated and priced.

| Workers | Bonds per second | Speed-up | Output digest |
|---|---|---|---|
| 1 | 4,976 [4,600, 5,146] | 1.00x | `b67957897f3adbf6` |
| 2 | 8,167 [7,557, 8,399] | 1.64x | `b67957897f3adbf6` |
| 4 | 12,729 [11,301, 12,760] | 2.56x | `b67957897f3adbf6` |
| 8 | 14,685 [14,301, 14,699] | 2.95x | `b67957897f3adbf6` |
| 12 | 15,215 [13,985, 15,351] | 3.06x | `b67957897f3adbf6` |

Distinct output digests across worker counts: 1 (must be 1).

## Latency of pricing one bond (warm schedule cache)

5000 calls of `price_requests` with one request, including Python overhead.

| p50 | p95 | p99 | p99.9 |
|---|---|---|---|
| 913 us | 3000 us | 3904 us | 6891 us |

## Baselines

| Method | Bonds per second | Notes |
|---|---|---|
| Naive Python loops with `math.pow`, from compiled flows | 37,978 [36,010, 42,140] | no error bound |
| Isobar kernel on the same block | 126,399 [121,957, 128,486] | with error bound |
| QuantLib loop | not available | QuantLib is a test dependency and was not importable |

Sanity check: 1000 of 1000 sampled requests priced without error.
