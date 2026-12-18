"""Load test for the performance requirement: 100 payments per second for 1 minute.

Run against the docker compose stack:
    python scripts/load_test.py --rate 100 --seconds 60

Why several processes: one Python httpx client with hundreds of requests in flight spends
most of its time managing its own connection pool (we measured it: the TESTER was the
bottleneck, not PayLink). So the load is split over --procs processes, each with a small pool.

Each customer gets enough money and makes at most 4 payments per minute (the velocity rule
allows 5), so the test measures the payment path and not the fraud block.
"""

import argparse
import asyncio
import multiprocessing as mp
import statistics
import time
import uuid

import httpx


async def run_client(api: str, rate: float, seconds: int, customers: int, out: mp.Queue) -> None:
    async with httpx.AsyncClient(base_url=api, timeout=30, limits=httpx.Limits(max_connections=20)) as client:
        ids = []
        for i in range(customers):
            phone = "011" + str(uuid.uuid4().int)[:8]
            user = (await client.post("/customers", json={"name": f"Load {i}", "phone": phone})).json()
            await client.post(f"/customers/{user['id']}/topups", json={"amount": "9000.00"})
            ids.append(user["id"])
        out.put(("ready", None))
        start_at = out_start.get()  # every process starts sending at the same moment
        await asyncio.sleep(max(0.0, start_at - time.time()))

        latencies, results = [], {}

        async def one(n: int) -> None:
            body = {
                "payer_id": ids[n % len(ids)],
                "biller_code": "ELECTROCO",
                "account_number": "12345678",
                "amount": "10.00",
            }
            begin = time.perf_counter()
            try:
                response = await client.post("/payments", json=body)
                state = response.json().get("state", f"HTTP {response.status_code}")
            except httpx.HTTPError as exc:
                state = type(exc).__name__
            latencies.append(time.perf_counter() - begin)
            results[state] = results.get(state, 0) + 1

        tasks, began = [], time.perf_counter()
        for n in range(int(rate * seconds)):
            tasks.append(asyncio.create_task(one(n)))
            await asyncio.sleep(max(0.0, began + (n + 1) / rate - time.perf_counter()))
        await asyncio.gather(*tasks)
        out.put(("done", (latencies, results, time.perf_counter() - began)))


out_start: mp.Queue


def child(api, rate, seconds, customers, out, start_queue):
    global out_start
    out_start = start_queue
    asyncio.run(run_client(api, rate, seconds, customers, out))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--rate", type=int, default=100, help="payments per second (all processes together)")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--procs", type=int, default=8)
    args = parser.parse_args()

    per_proc_rate = args.rate / args.procs
    customers = max(10, int(per_proc_rate * 60 / 4) + 1)  # <= 4 payments per customer per minute
    out, start = mp.Queue(), mp.Queue()
    procs = [
        mp.Process(target=child, args=(args.api, per_proc_rate, args.seconds, customers, out, start))
        for _ in range(args.procs)
    ]
    for p in procs:
        p.start()
    for _ in procs:
        assert out.get()[0] == "ready"
    start_at = time.time() + 1
    for _ in procs:
        start.put(start_at)

    latencies, results, elapsed = [], {}, 0.0
    for _ in procs:
        _, (lat, res, took) = out.get()
        latencies += lat
        elapsed = max(elapsed, took)
        for key, value in res.items():
            results[key] = results.get(key, 0) + value
    for p in procs:
        p.join()

    latencies.sort()
    print(f"payments sent : {len(latencies)} in {elapsed:.1f} s  -> {len(latencies) / elapsed:.1f} per second")
    print(f"results       : {results}")
    print(f"latency p50   : {statistics.median(latencies) * 1000:.0f} ms")
    print(f"latency p95   : {latencies[int(len(latencies) * 0.95) - 1] * 1000:.0f} ms")
    print(f"latency p99   : {latencies[int(len(latencies) * 0.99) - 1] * 1000:.0f} ms")
    print(f"not completed : {len(latencies) - results.get('Completed', 0)}")


if __name__ == "__main__":
    main()
