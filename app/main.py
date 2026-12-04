"""
Voyage Sync — Proof of Concept (PoC) API
Demonstrates 4 of 5 Project 2 Architectural Principles:
  1. Polyglot Persistence (PostgreSQL ACID + Redis Cache/Locks)
  2. API Integration (FastAPI REST endpoints + Partner Webhook Sync)
  3. AI Component (pgvector Semantic Similarity Search + Live Availability Filter)
  4. Data Governance (RBAC Access Control + Idempotency + Immutable Audit Trail)
"""

import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Optional

import psycopg
from psycopg.rows import dict_row
import redis
from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.embeddings import encode_text, to_pgvector_literal

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://voyage_user:voyage_password@localhost:5432/voyage_sync",
)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)


def get_db_conn():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def seed_embeddings():
    """Populate pgvector embeddings for all travel_listings on startup."""
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT listing_id, listing_type, listing_name, destination, description
                FROM travel_listings
                WHERE embedding IS NULL
                """
            )
            rows = cur.fetchall()
            for row in rows:
                combined = (
                    f"{row['listing_type']} {row['listing_name']} "
                    f"{row['destination'] or ''} {row['description'] or ''}"
                )
                vec_str = to_pgvector_literal(encode_text(combined))
                cur.execute(
                    "UPDATE travel_listings SET embedding = %s::vector WHERE listing_id = %s",
                    (vec_str, row["listing_id"]),
                )
        conn.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed_embeddings()
    yield


app = FastAPI(
    title="Voyage Sync PoC API",
    description=(
        "Group 7 Proof of Concept validating Polyglot Persistence (PostgreSQL + Redis), "
        "API Integration, AI Semantic Search (pgvector), and Data Governance (RBAC + Audit Trail)."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# ============================================================================
# Pydantic Request Models
# ============================================================================

class SemanticSearchRequest(BaseModel):
    query: str = Field(..., examples=["quiet affordable seaside getaway for kids"])
    max_budget: Optional[float] = Field(None, ge=0, examples=[6000.0])
    only_available: bool = Field(True)
    top_k: int = Field(5, ge=1, le=20)


class BookingCreateRequest(BaseModel):
    customer_id: int = Field(..., examples=[1])
    inventory_id: int = Field(..., examples=[1])
    quantity: int = Field(1, ge=1, examples=[1])
    idempotency_key: str = Field(..., min_length=4, examples=["idem-booking-001"])
    payment_method: str = Field("GCASH", examples=["GCASH"])


class PartnerInventorySyncRequest(BaseModel):
    partner_id: int = Field(..., examples=[1])
    inventory_id: int = Field(..., examples=[1])
    new_available_quantity: int = Field(..., ge=0, examples=[5])
    new_price_amount: Optional[float] = Field(None, ge=0, examples=[4950.0])


# ============================================================================
# Helper: Cache Invalidation
# ============================================================================

def invalidate_listing_caches() -> int:
    keys = list(redis_client.scan_iter("listings:*"))
    if keys:
        redis_client.delete(*keys)
    return len(keys)


# ============================================================================
# 1. Health Check (Verifies PostgreSQL + pgvector + Redis)
# ============================================================================

@app.get("/health", tags=["System"])
def health_check():
    pg_ok = False
    pgvector_ok = False
    redis_ok = False

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok")
            pg_ok = cur.fetchone()["ok"] == 1
            cur.execute("SELECT extname FROM pg_extension WHERE extname = 'vector'")
            pgvector_ok = cur.fetchone() is not None

    redis_ok = redis_client.ping()

    return {
        "status": "healthy" if (pg_ok and pgvector_ok and redis_ok) else "degraded",
        "services": {
            "postgresql": "connected" if pg_ok else "error",
            "pgvector_extension": "enabled" if pgvector_ok else "missing",
            "redis": "connected" if redis_ok else "error",
        },
    }


# ============================================================================
# 2. Listings Search with Redis Caching (Demonstrates Cache MISS vs HIT)
# ============================================================================

@app.get("/api/listings", tags=["1. Polyglot Caching (Redis + PostgreSQL)"])
def get_listings(
    destination: Optional[str] = Query(None, examples=["Boracay"]),
    listing_type: Optional[str] = Query(None, examples=["HOTEL"]),
    max_price: Optional[float] = Query(None, ge=0, examples=[10000.0]),
):
    start = time.perf_counter()
    cache_key = f"listings:{(destination or 'all').lower()}:{(listing_type or 'all').lower()}:{max_price or 'any'}"

    cached_payload = redis_client.get(cache_key)
    if cached_payload:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        ttl = redis_client.ttl(cache_key)
        return {
            "cache_status": "HIT",
            "cache_key": cache_key,
            "ttl_remaining_seconds": ttl,
            "data_source": "Redis (In-Memory Cache)",
            "response_time_ms": elapsed_ms,
            "results": json.loads(cached_payload),
        }

    # Cache MISS -> Query PostgreSQL
    sql = """
        SELECT
            tl.listing_id,
            tl.listing_type,
            tl.listing_name,
            tl.destination,
            tl.description,
            tp.partner_name,
            inv.inventory_id,
            inv.start_datetime,
            inv.end_datetime,
            inv.available_quantity,
            inv.price_amount,
            inv.currency_code,
            inv.availability_status
        FROM travel_listings tl
        JOIN travel_partners tp ON tl.partner_id = tp.partner_id
        JOIN inventory_slots inv ON tl.listing_id = inv.listing_id
        WHERE tl.is_active = TRUE
    """
    params = []
    if destination:
        sql += " AND LOWER(tl.destination) = LOWER(%s)"
        params.append(destination)
    if listing_type:
        sql += " AND UPPER(tl.listing_type) = UPPER(%s)"
        params.append(listing_type)
    if max_price is not None:
        sql += " AND inv.price_amount <= %s"
        params.append(max_price)

    sql += " ORDER BY inv.price_amount ASC"

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

    # Convert Decimal & datetime for JSON serialization
    results = []
    for r in rows:
        results.append(
            {
                "listing_id": r["listing_id"],
                "inventory_id": r["inventory_id"],
                "listing_type": r["listing_type"],
                "listing_name": r["listing_name"],
                "destination": r["destination"],
                "partner_name": r["partner_name"],
                "description": r["description"],
                "available_quantity": r["available_quantity"],
                "price_amount": float(r["price_amount"]),
                "currency_code": r["currency_code"],
                "availability_status": r["availability_status"],
                "start_datetime": r["start_datetime"].isoformat(),
                "end_datetime": r["end_datetime"].isoformat() if r["end_datetime"] else None,
            }
        )

    # Store in Redis with 60-second TTL
    redis_client.setex(cache_key, 60, json.dumps(results))
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)

    return {
        "cache_status": "MISS",
        "cache_key": cache_key,
        "ttl_remaining_seconds": 60,
        "data_source": "PostgreSQL (Cached to Redis for 60s)",
        "response_time_ms": elapsed_ms,
        "results": results,
    }


# ============================================================================
# 3. AI Semantic Search (pgvector Cosine Similarity + Live Availability Filter)
# ============================================================================

@app.post("/api/search/semantic", tags=["2. AI Component (pgvector Semantic Search)"])
def semantic_search(payload: SemanticSearchRequest):
    start = time.perf_counter()
    query_vec = to_pgvector_literal(encode_text(payload.query))

    sql = """
        SELECT
            tl.listing_id,
            inv.inventory_id,
            tl.listing_type,
            tl.listing_name,
            tl.destination,
            tl.description,
            inv.available_quantity,
            inv.price_amount,
            inv.currency_code,
            inv.availability_status,
            ROUND((1 - (tl.embedding <=> %s::vector))::numeric, 4) AS similarity_score
        FROM travel_listings tl
        JOIN inventory_slots inv ON tl.listing_id = inv.listing_id
        WHERE tl.is_active = TRUE
          AND tl.embedding IS NOT NULL
    """
    params = [query_vec]

    if payload.only_available:
        sql += " AND inv.available_quantity > 0"
    if payload.max_budget is not None:
        sql += " AND inv.price_amount <= %s"
        params.append(payload.max_budget)

    sql += " ORDER BY tl.embedding <=> %s::vector ASC LIMIT %s"
    params.extend([query_vec, payload.top_k])

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()

    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)

    return {
        "query": payload.query,
        "filters_applied": {
            "max_budget": payload.max_budget,
            "only_available": payload.only_available,
        },
        "engine": "PostgreSQL + pgvector (Cosine Similarity <=>)",
        "response_time_ms": elapsed_ms,
        "matches": [
            {
                "listing_id": r["listing_id"],
                "inventory_id": r["inventory_id"],
                "listing_type": r["listing_type"],
                "listing_name": r["listing_name"],
                "destination": r["destination"],
                "price_amount": float(r["price_amount"]),
                "currency_code": r["currency_code"],
                "available_quantity": r["available_quantity"],
                "similarity_score": float(r["similarity_score"]),
                "description": r["description"],
            }
            for r in rows
        ],
    }


# ============================================================================
# 4. Atomic Booking Checkout (Redis Lock + PostgreSQL ACID + Idempotency + Audit)
# ============================================================================

@app.post("/api/bookings", status_code=201, tags=["3. Atomic Booking & Polyglot Flow"])
def create_booking(
    payload: BookingCreateRequest,
    x_role: str = Header("traveler", alias="X-Role"),
    x_user_id: int = Header(1, alias="X-User-Id"),
):
    start = time.perf_counter()

    # Governance RBAC check: travelers can only book for their own customer_id
    if x_role.lower() not in ("traveler", "admin"):
        raise HTTPException(status_code=403, detail="RBAC Denied: Invalid role for booking.")
    if x_role.lower() == "traveler" and x_user_id != payload.customer_id:
        raise HTTPException(
            status_code=403,
            detail="RBAC Denied: Travelers may only create bookings for their own account.",
        )

    # Step 1: Idempotency check (prevents duplicate bookings on network retries)
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT booking_id, booking_reference, booking_status, total_amount, currency_code
                FROM bookings
                WHERE idempotency_key = %s
                """,
                (payload.idempotency_key,),
            )
            existing = cur.fetchone()
            if existing:
                elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
                return {
                    "message": "Idempotent replay detected — returning existing booking without double-charging.",
                    "idempotent_replay": True,
                    "booking_id": existing["booking_id"],
                    "booking_reference": existing["booking_reference"],
                    "booking_status": existing["booking_status"],
                    "total_amount": float(existing["total_amount"]),
                    "currency_code": existing["currency_code"],
                    "response_time_ms": elapsed_ms,
                }

    # Step 2: Acquire short-lived temporary reservation hold in Redis (TTL 30s)
    hold_key = f"hold:slot:{payload.inventory_id}:cust:{payload.customer_id}"
    hold_acquired = redis_client.set(hold_key, payload.idempotency_key, nx=True, ex=30)
    if not hold_acquired:
        raise HTTPException(
            status_code=409,
            detail="Concurrent checkout hold already active in Redis for this slot. Please retry shortly.",
        )

    try:
        # Step 3: PostgreSQL ACID Transaction with row-level lock (SELECT ... FOR UPDATE)
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT inv.inventory_id, inv.available_quantity, inv.price_amount,
                           inv.currency_code, tl.listing_name
                    FROM inventory_slots inv
                    JOIN travel_listings tl ON inv.listing_id = tl.listing_id
                    WHERE inv.inventory_id = %s
                    FOR UPDATE
                    """,
                    (payload.inventory_id,),
                )
                slot = cur.fetchone()
                if not slot:
                    raise HTTPException(status_code=404, detail="Inventory slot not found.")

                if slot["available_quantity"] < payload.quantity:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Double-booking prevented! Only {slot['available_quantity']} unit(s) "
                            f"remaining for '{slot['listing_name']}', requested {payload.quantity}."
                        ),
                    )

                new_qty = slot["available_quantity"] - payload.quantity
                new_avail_status = (
                    "UNAVAILABLE" if new_qty == 0 else ("LIMITED" if new_qty <= 2 else "AVAILABLE")
                )

                # Decrement inventory slot
                cur.execute(
                    """
                    UPDATE inventory_slots
                    SET available_quantity = %s,
                        availability_status = %s,
                        last_synced_at = NOW()
                    WHERE inventory_id = %s
                    """,
                    (new_qty, new_avail_status, payload.inventory_id),
                )

                unit_price = float(slot["price_amount"])
                total_amount = round(unit_price * payload.quantity, 2)
                booking_ref = f"VS-{uuid.uuid4().hex[:8].upper()}"
                gateway_ref = f"PAY-{payload.payment_method.upper()}-{uuid.uuid4().hex[:10].upper()}"
                provider_ref = f"PROV-CONF-{uuid.uuid4().hex[:8].upper()}"

                # Insert BOOKINGS
                cur.execute(
                    """
                    INSERT INTO bookings (
                        customer_id, booking_reference, booking_status,
                        total_amount, currency_code, idempotency_key
                    )
                    VALUES (%s, %s, 'CONFIRMED', %s, %s, %s)
                    RETURNING booking_id
                    """,
                    (
                        payload.customer_id,
                        booking_ref,
                        total_amount,
                        slot["currency_code"],
                        payload.idempotency_key,
                    ),
                )
                booking_id = cur.fetchone()["booking_id"]

                # Insert BOOKING_ITEMS
                cur.execute(
                    """
                    INSERT INTO booking_items (
                        booking_id, inventory_id, quantity, unit_price, line_total, item_status
                    )
                    VALUES (%s, %s, %s, %s, %s, 'CONFIRMED')
                    RETURNING booking_item_id
                    """,
                    (booking_id, payload.inventory_id, payload.quantity, unit_price, total_amount),
                )
                booking_item_id = cur.fetchone()["booking_item_id"]

                # Insert PAYMENTS (tokenized gateway_reference only — PCI-DSS compliant)
                cur.execute(
                    """
                    INSERT INTO payments (
                        booking_id, gateway_reference, amount, currency_code,
                        payment_status, idempotency_key, processed_at
                    )
                    VALUES (%s, %s, %s, %s, 'COMPLETED', %s, NOW())
                    """,
                    (
                        booking_id,
                        gateway_ref,
                        total_amount,
                        slot["currency_code"],
                        f"pay-{payload.idempotency_key}",
                    ),
                )

                # Insert PROVIDER_RESERVATIONS
                cur.execute(
                    """
                    INSERT INTO provider_reservations (
                        booking_item_id, provider_confirmation_ref, reservation_status, confirmed_at
                    )
                    VALUES (%s, %s, 'CONFIRMED', NOW())
                    """,
                    (booking_item_id, provider_ref),
                )

                # Insert Immutable Audit Trail in BOOKING_STATUS_HISTORY
                cur.execute(
                    """
                    INSERT INTO booking_status_history (booking_id, previous_status, new_status, change_reason)
                    VALUES
                        (%s, NULL, 'PENDING', 'Booking request validated and Redis hold acquired'),
                        (%s, 'PENDING', 'CONFIRMED', 'Payment tokenized/completed and provider stock locked')
                    """,
                    (booking_id, booking_id),
                )

            conn.commit()

        # Step 4: Invalidate stale Redis search caches so updated stock is immediately visible
        cleared_keys = invalidate_listing_caches()
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)

        return {
            "message": "Booking confirmed atomically across PostgreSQL and Redis.",
            "idempotent_replay": False,
            "booking_id": booking_id,
            "booking_reference": booking_ref,
            "booking_status": "CONFIRMED",
            "listing_name": slot["listing_name"],
            "quantity_booked": payload.quantity,
            "remaining_inventory": new_qty,
            "total_amount": total_amount,
            "currency_code": slot["currency_code"],
            "payment_gateway_reference": gateway_ref,
            "provider_confirmation_ref": provider_ref,
            "redis_hold_key": hold_key,
            "redis_cache_keys_invalidated": cleared_keys,
            "response_time_ms": elapsed_ms,
        }
    except HTTPException:
        redis_client.delete(hold_key)
        raise
    except Exception as exc:
        redis_client.delete(hold_key)
        raise HTTPException(status_code=500, detail=str(exc))


# ============================================================================
# 5. Governance & RBAC: Admin Audit Trail Endpoint
# ============================================================================

@app.get("/api/admin/audit-logs/{booking_id}", tags=["4. Data Governance (RBAC & Audit Trail)"])
def get_booking_audit_logs(
    booking_id: int,
    x_role: str = Header("traveler", alias="X-Role"),
):
    if x_role.lower() != "admin":
        raise HTTPException(
            status_code=403,
            detail="RBAC Access Denied (403): Admin privileges required to view immutable audit logs.",
        )

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT booking_id, booking_reference, customer_id, booking_status,
                       total_amount, currency_code, idempotency_key, created_at
                FROM bookings
                WHERE booking_id = %s
                """,
                (booking_id,),
            )
            booking = cur.fetchone()
            if not booking:
                raise HTTPException(status_code=404, detail="Booking not found.")

            cur.execute(
                """
                SELECT history_id, previous_status, new_status, change_reason, changed_at
                FROM booking_status_history
                WHERE booking_id = %s
                ORDER BY history_id ASC
                """,
                (booking_id,),
            )
            history = cur.fetchall()

            cur.execute(
                """
                SELECT payment_id, gateway_reference, amount, currency_code, payment_status, processed_at
                FROM payments
                WHERE booking_id = %s
                """,
                (booking_id,),
            )
            payments = cur.fetchall()

    return {
        "governance_check": "PASSED (X-Role: admin)",
        "booking": booking,
        "immutable_audit_trail": history,
        "tokenized_payments": payments,
    }


# ============================================================================
# 6. Partner Real-Time Webhook Sync (Logs to PARTNER_SYNC_LOGS + Cache Bust)
# ============================================================================

@app.post("/api/partner/inventory-sync", tags=["5. Partner API Integration"])
def partner_inventory_sync(
    payload: PartnerInventorySyncRequest,
    x_role: str = Header("partner", alias="X-Role"),
):
    if x_role.lower() not in ("partner", "admin"):
        raise HTTPException(
            status_code=403,
            detail="RBAC Access Denied (403): Partner or Admin role required for inventory sync.",
        )

    start = time.perf_counter()
    new_status = (
        "UNAVAILABLE"
        if payload.new_available_quantity == 0
        else ("LIMITED" if payload.new_available_quantity <= 2 else "AVAILABLE")
    )

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            if payload.new_price_amount is not None:
                cur.execute(
                    """
                    UPDATE inventory_slots
                    SET available_quantity = %s,
                        price_amount = %s,
                        availability_status = %s,
                        last_synced_at = NOW()
                    WHERE inventory_id = %s
                    RETURNING inventory_id
                    """,
                    (
                        payload.new_available_quantity,
                        payload.new_price_amount,
                        new_status,
                        payload.inventory_id,
                    ),
                )
            else:
                cur.execute(
                    """
                    UPDATE inventory_slots
                    SET available_quantity = %s,
                        availability_status = %s,
                        last_synced_at = NOW()
                    WHERE inventory_id = %s
                    RETURNING inventory_id
                    """,
                    (payload.new_available_quantity, new_status, payload.inventory_id),
                )

            updated = cur.fetchone()
            if not updated:
                raise HTTPException(status_code=404, detail="Inventory slot not found.")

            cur.execute(
                """
                INSERT INTO partner_sync_logs (
                    partner_id, sync_method, sync_status, records_received, started_at, completed_at
                )
                VALUES (%s, 'WEBHOOK', 'SUCCESS', 1, NOW(), NOW())
                RETURNING sync_log_id
                """,
                (payload.partner_id,),
            )
            sync_log_id = cur.fetchone()["sync_log_id"]
        conn.commit()

    cleared = invalidate_listing_caches()
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)

    return {
        "message": "Partner webhook inventory update applied and Redis search cache invalidated.",
        "sync_log_id": sync_log_id,
        "inventory_id": payload.inventory_id,
        "new_available_quantity": payload.new_available_quantity,
        "new_availability_status": new_status,
        "redis_cache_keys_invalidated": cleared,
        "response_time_ms": elapsed_ms,
    }
