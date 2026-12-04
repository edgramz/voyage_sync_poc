# Voyage Sync — Proof of Concept (PoC)
**Group 7 | MSIT 620 Advanced Organization of Database (AODB)**

A lightweight, containerized Proof of Concept validating **four** Project 2 architectural principles in one cohesive travel booking workflow:
1. **Polyglot Persistence:** PostgreSQL 16 (ACID relational schema from Phase 4/5 ERD) + Redis 7 (search-result caching & TTL reservation holds).
2. **API Integration:** Python FastAPI REST endpoints for search, semantic discovery, atomic booking, and partner webhook synchronization.
3. **AI Component:** `pgvector` semantic similarity search (`<=>` cosine distance) filtered strictly by live availability (`available_quantity > 0`) and budget.
4. **Data Governance:** Role-Based Access Control (`X-Role` enforcement), PCI-DSS payment tokenization (no raw card data stored), `idempotency_key` duplicate prevention, and an immutable `booking_status_history` audit trail.

*(Note: For local demo portability, `pgvector` with a lightweight 32-dim concept encoder serves as the fast, offline-safe PoC substitute for the full production OpenSearch + transformer pipeline described in Phase 4.)*

---

## Quick Start (Docker Compose)

1. Ensure **Docker Desktop** is running.
2. Open a terminal inside the extracted `voyage_sync_poc` folder and run:
   ```bash
   docker compose up --build
   ```
3. Wait until you see `Uvicorn running on http://0.0.0.0:8000`.
4. Open Interactive Swagger UI in your browser: **http://localhost:8000/docs**

---

## Running the Demo (2 Options)

### Option A: Postman (Recommended for Report Screenshots)
1. Open Postman -> **Import** -> select `postman/Voyage_Sync_PoC.postman_collection.json`.
2. Execute requests **1 through 7** in order and capture screenshots of the JSON responses and `response_time_ms` metrics.

### Option B: Automated Terminal Demo Script
Run the included verification script inside the API container (no local Python setup required):
```bash
docker exec -it voyage_sync_api python scripts/run_demo.py
```

---

## Database & Redis Verification Commands (For Demo Evidence Screenshots)

### Inspect PostgreSQL Tables (`psql`)
```bash
docker exec -it voyage_sync_postgres psql -U voyage_user -d voyage_sync -c "SELECT booking_id, booking_reference, booking_status, total_amount, idempotency_key FROM bookings;"
```
```bash
docker exec -it voyage_sync_postgres psql -U voyage_user -d voyage_sync -c "SELECT history_id, booking_id, previous_status, new_status, change_reason, changed_at FROM booking_status_history;"
```
```bash
docker exec -it voyage_sync_postgres psql -U voyage_user -d voyage_sync -c "SELECT inventory_id, available_quantity, availability_status, last_synced_at FROM inventory_slots ORDER BY inventory_id;"
```
```bash
docker exec -it voyage_sync_postgres psql -U voyage_user -d voyage_sync -c "SELECT listing_id, listing_name, destination, left(embedding::text, 45) AS vector_preview FROM travel_listings LIMIT 5;"
```

### Inspect Redis Keys & TTL (`redis-cli`)
```bash
docker exec -it voyage_sync_redis redis-cli KEYS "*"
```
```bash
docker exec -it voyage_sync_redis redis-cli TTL "listings:boracay:all:any"
```

---

## Resetting the Demo Database
To wipe all test bookings and start fresh with clean seed data:
```bash
docker compose down -v
docker compose up --build
```
