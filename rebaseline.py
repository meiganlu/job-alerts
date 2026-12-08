"""One-time catch-up after widening the title rules: marks every board as not yet baselined,
so the next poller run remembers all currently open jobs without alerting.
Only jobs posted after that run will ping you."""
from concurrent.futures import ThreadPoolExecutor

from jobalerts.companies import companies_table, load_all
from jobalerts.pipeline import _update

table = companies_table()
companies = [company for company in load_all(table) if not company.get("dead")]
print(f"Resetting {len(companies)} boards...")

with ThreadPoolExecutor(max_workers=16) as pool:  # 16 small writes at a time
    list(pool.map(lambda company: _update(table, company["company_id"], {"baselined": False}), companies))

print("Done. The next poller run will remember current jobs without alerting.")