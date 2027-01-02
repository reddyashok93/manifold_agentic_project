import asyncio
import time

async def fetch_data(name): # define a coroutine function
    print(f"Fetching data for {name}")
    await asyncio.sleep(3)  # waits for an awaitable, allowing execution to yield when it suspends
    print(f"Data fetched for {name}")

# Async but still sequential

async def main():
    start = time.perf_counter()
    await fetch_data("Task 1")
    await fetch_data("Task 2")
    await fetch_data("Task 3")
    end = time.perf_counter()
    print(f"Time taken: {end - start} seconds")

asyncio.run(main()) # Run the Top Level Coroutine using an event loop