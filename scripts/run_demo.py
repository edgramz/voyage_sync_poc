"""
Automated Demo & Verification Script for Voyage Sync PoC.
Run while Docker Compose is up:
    python scripts/run_demo.py
"""

import uuid
import httpx

BASE_URL = "http://localhost:8000"


def banner(title: str):
    print("\n" + "=" * 72)
    print(f"  {title}")
    print("=" * 72)


def main():
    client = httpx.Client(base_url=BASE_URL, timeout=15.0)

    banner("1. HEALTH CHECK (PostgreSQL + pgvector + Redis)")
    r = client.get("/health")
    print(f"Status: {r.status_code} | Response: {r.json()}")

    banner("2. POLYGLOT CACHING: Cache MISS vs. Cache HIT (GET /api/listings)")
    r1 = client.get("/api/listings", params={"destination": "Boracay"})
    d1 = r1.json()
    print(f"Call 1 -> Cache: {d1['cache_status']:4s} | Source: {d1['data_source']} | Time: {d1['response_time_ms']} ms")

    r2 = client.get("/api/listings", params={"destination": "Boracay"})
    d2 = r2.json()
    print(f"Call 2 -> Cache: {d2['cache_status']:4s} | Source: {d2['data_source']} | Time: {d2['response_time_ms']} ms | TTL: {d2['ttl_remaining_seconds']}s")

    banner("3. AI SEMANTIC SEARCH (pgvector + Budget & Live Availability Filter)")
    r3 = client.post(
        "/api/search/semantic",
        json={
            "query": "quiet affordable seaside getaway for kids",
            "max_budget": 6000,
            "only_available": True,
            "top_k": 3,
        },
    )
    d3 = r3.json()
    print(f"Query: '{d3['query']}' | Time: {d3['response_time_ms']} ms")
    for m in d3["matches"]:
        print(f"  - [{m['similarity_score']}] {m['listing_name']} ({m['destination']}) | PHP {m['price_amount']} | Stock: {m['available_quantity']}")

    banner("4. ATOMIC BOOKING CHECKOUT (Redis Lock + PostgreSQL ACID + Audit Trail)")
    idem_key = f"demo-idem-{uuid.uuid4().hex[:8]}"
    r4 = client.post(
        "/api/bookings",
        headers={"X-Role": "traveler", "X-User-Id": "1"},
        json={
            "customer_id": 1,
            "inventory_id": 1,
            "quantity": 1,
            "idempotency_key": idem_key,
            "payment_method": "GCASH",
        },
    )
    d4 = r4.json()
    print(f"Status: {r4.status_code} | Ref: {d4.get('booking_reference')} | Remaining Stock: {d4.get('remaining_inventory')} | Time: {d4.get('response_time_ms')} ms")
    booking_id = d4.get("booking_id")

    banner("5. IDEMPOTENCY TEST (Replaying Exact Same Request)")
    r5 = client.post(
        "/api/bookings",
        headers={"X-Role": "traveler", "X-User-Id": "1"},
        json={
            "customer_id": 1,
            "inventory_id": 1,
            "quantity": 1,
            "idempotency_key": idem_key,
            "payment_method": "GCASH",
        },
    )
    print(f"Status: {r5.status_code} | Replay: {r5.json().get('idempotent_replay')} | Ref: {r5.json().get('booking_reference')}")

    banner("6. DOUBLE-BOOKING PREVENTION TEST (Requesting 99 Units -> 409 Conflict)")
    r6 = client.post(
        "/api/bookings",
        headers={"X-Role": "traveler", "X-User-Id": "1"},
        json={
            "customer_id": 1,
            "inventory_id": 8,
            "quantity": 99,
            "idempotency_key": f"demo-overbook-{uuid.uuid4().hex[:6]}",
            "payment_method": "CARD",
        },
    )
    print(f"Status: {r6.status_code} | Detail: {r6.json().get('detail')}")

    banner("7. DATA GOVERNANCE & RBAC (Traveler 403 Forbidden vs. Admin 200 OK)")
    r7a = client.get(f"/api/admin/audit-logs/{booking_id}", headers={"X-Role": "traveler"})
    print(f"Traveler Request -> Status: {r7a.status_code} | Detail: {r7a.json().get('detail')}")

    r7b = client.get(f"/api/admin/audit-logs/{booking_id}", headers={"X-Role": "admin"})
    d7b = r7b.json()
    print(f"Admin Request    -> Status: {r7b.status_code} | Audit Entries: {len(d7b.get('immutable_audit_trail', []))}")
    for entry in d7b.get("immutable_audit_trail", []):
        print(f"  - {entry['previous_status']} -> {entry['new_status']} ({entry['change_reason']})")

    banner("8. PARTNER WEBHOOK SYNC (Updates PostgreSQL + Invalidates Redis Cache)")
    r8 = client.post(
        "/api/partner/inventory-sync",
        headers={"X-Role": "partner"},
        json={"partner_id": 1, "inventory_id": 1, "new_available_quantity": 5, "new_price_amount": 4950.0},
    )
    print(f"Status: {r8.status_code} | Response: {r8.json()}")


if __name__ == "__main__":
    main()
