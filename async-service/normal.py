import time

def fetch_data(name):
    print(f"Fetching data for {name}")
    time.sleep(3)
    print(f"Data fetched for {name}")


start = time.perf_counter()
fetch_data("Task 1")
fetch_data("Task 2")
fetch_data("Task 3")
end = time.perf_counter()
print(f"Time taken: {end - start} seconds")