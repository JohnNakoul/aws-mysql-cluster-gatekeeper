import asyncio
import aiohttp
import time
import random

GATEKEEPER_PORT = 5000
ADMIN_KEY = "admin_key_123"
USER_KEY = "test_key_789"

READ_QUERY = "SELECT * FROM actor LIMIT 1"
WRITE_QUERY = "INSERT INTO actor (first_name, last_name) VALUES ('BENCHMARK', 'TEST')"

async def send_request(session, url, query, request_id):
    headers = {
        'Content-Type': 'application/json',
        'X-API-Key': USER_KEY
    }
    payload = {"query": query}
    
    try:
        start = time.time()
        async with session.post(f"{url}/query", json=payload, headers=headers) as response:
            latency = time.time() - start
            status = response.status
            
            try:
                data = await response.json()
            except:
                data = {}
            
            return {
                "id": request_id,
                "status": status,
                "latency": latency,
                "target": data.get("target_host", "unknown"),
                "mode": data.get("routing_mode", "unknown")
            }
    except Exception as e:
        return {"id": request_id, "status": "error", "error": str(e)}

async def run_batch(gatekeeper_ip, mode_name, num_reads=1000, num_writes=1000):
    url = f"http://{gatekeeper_ip}:{GATEKEEPER_PORT}"
    print(f"\n--- Starting Benchmark for Mode: {mode_name.upper()} ---")
    print(f"Payload: {num_reads} Reads, {num_writes} Writes")
    
    tasks = []
    async with aiohttp.ClientSession() as session:
        print(f"Setting Proxy Mode to '{mode_name}'...")
        async with session.post(
            f"{url}/mode/{mode_name}", 
            headers={'X-API-Key': ADMIN_KEY}
        ) as resp:
            if resp.status != 200:
                print(f"FAILED to set mode: {await resp.text()}")
                return
        
        await asyncio.sleep(1)

        for i in range(num_reads):
            tasks.append(send_request(session, url, READ_QUERY, f"R-{i}"))
            
        for i in range(num_writes):
            tasks.append(send_request(session, url, WRITE_QUERY, f"W-{i}"))
            
        random.shuffle(tasks)
        
        print("Sending requests...")
        start_time = time.time()
        results = await asyncio.gather(*tasks)
        total_time = time.time() - start_time
        
    success_count = sum(1 for r in results if r['status'] == 200)
    error_count = len(results) - success_count
    avg_latency = sum(r['latency'] for r in results if 'latency' in r) / len(results) if results else 0
    
    targets = {}
    for r in results:
        if 'target' in r:
            t = r['target']
            targets[t] = targets.get(t, 0) + 1

    print(f"\nResults for {mode_name}:")
    print(f"  Total Time: {total_time:.2f}s")
    print(f"  Avg Latency: {avg_latency*1000:.2f}ms")
    print(f"  Success: {success_count}")
    print(f"  Errors: {error_count}")
    print(f"  Target Distribution: {targets}") 
    print("-" * 40)

async def benchmark_gatekeeper(gatekeeper_ip):
    print(f"Targeting Gatekeeper at {gatekeeper_ip}")
    await run_batch(gatekeeper_ip, "direct", 1000, 1000)
    await run_batch(gatekeeper_ip, "random", 1000, 1000)
    await run_batch(gatekeeper_ip, "customized", 1000, 1000)

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        asyncio.run(benchmark_gatekeeper(sys.argv[1]))
    else:
        print("Usage: python benchmark.py <GATEKEEPER_IP>")