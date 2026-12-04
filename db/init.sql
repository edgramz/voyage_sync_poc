-- Voyage Sync Proof of Concept (PoC) PostgreSQL + pgvector Schema
-- Aligned with Phase 4/5 Logical ERD & Data Dictionary

CREATE EXTENSION IF NOT EXISTS vector;

-- 1. CUSTOMERS
CREATE TABLE IF NOT EXISTS customers (
    customer_id BIGSERIAL PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    first_name VARCHAR(100) NOT NULL,
    last_name VARCHAR(100) NOT NULL,
    phone VARCHAR(30),
    account_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. CUSTOMER_PREFERENCES
CREATE TABLE IF NOT EXISTS customer_preferences (
    preference_id BIGSERIAL PRIMARY KEY,
    customer_id BIGINT NOT NULL UNIQUE REFERENCES customers(customer_id) ON DELETE CASCADE,
    preferred_destinations JSONB,
    budget_min NUMERIC(12,2) CHECK (budget_min >= 0),
    budget_max NUMERIC(12,2) CHECK (budget_max >= budget_min),
    travel_style VARCHAR(100),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. TRAVEL_PARTNERS
CREATE TABLE IF NOT EXISTS travel_partners (
    partner_id BIGSERIAL PRIMARY KEY,
    partner_name VARCHAR(150) NOT NULL,
    partner_type VARCHAR(30) NOT NULL,
    api_endpoint TEXT,
    integration_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. TRAVEL_LISTINGS (includes pgvector embedding column for PoC AI semantic search)
CREATE TABLE IF NOT EXISTS travel_listings (
    listing_id BIGSERIAL PRIMARY KEY,
    partner_id BIGINT NOT NULL REFERENCES travel_partners(partner_id),
    provider_listing_ref VARCHAR(150) NOT NULL,
    listing_type VARCHAR(30) NOT NULL,
    listing_name VARCHAR(255) NOT NULL,
    destination VARCHAR(255),
    description TEXT,
    embedding vector(32),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. INVENTORY_SLOTS
CREATE TABLE IF NOT EXISTS inventory_slots (
    inventory_id BIGSERIAL PRIMARY KEY,
    listing_id BIGINT NOT NULL REFERENCES travel_listings(listing_id),
    start_datetime TIMESTAMPTZ NOT NULL,
    end_datetime TIMESTAMPTZ,
    available_quantity INTEGER NOT NULL CHECK (available_quantity >= 0),
    price_amount NUMERIC(12,2) NOT NULL CHECK (price_amount >= 0),
    currency_code CHAR(3) NOT NULL DEFAULT 'PHP',
    availability_status VARCHAR(20) NOT NULL DEFAULT 'AVAILABLE',
    last_synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. BOOKINGS
CREATE TABLE IF NOT EXISTS bookings (
    booking_id BIGSERIAL PRIMARY KEY,
    customer_id BIGINT NOT NULL REFERENCES customers(customer_id),
    booking_reference VARCHAR(40) NOT NULL UNIQUE,
    booking_status VARCHAR(25) NOT NULL,
    total_amount NUMERIC(12,2) NOT NULL CHECK (total_amount >= 0),
    currency_code CHAR(3) NOT NULL DEFAULT 'PHP',
    idempotency_key VARCHAR(100) NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. BOOKING_ITEMS
CREATE TABLE IF NOT EXISTS booking_items (
    booking_item_id BIGSERIAL PRIMARY KEY,
    booking_id BIGINT NOT NULL REFERENCES bookings(booking_id) ON DELETE CASCADE,
    inventory_id BIGINT NOT NULL REFERENCES inventory_slots(inventory_id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(12,2) NOT NULL CHECK (unit_price >= 0),
    line_total NUMERIC(12,2) NOT NULL CHECK (line_total >= 0),
    item_status VARCHAR(25) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8. PAYMENTS (PCI-DSS compliant: gateway_reference only, no raw card numbers/CVV)
CREATE TABLE IF NOT EXISTS payments (
    payment_id BIGSERIAL PRIMARY KEY,
    booking_id BIGINT NOT NULL REFERENCES bookings(booking_id),
    gateway_reference VARCHAR(150),
    amount NUMERIC(12,2) NOT NULL CHECK (amount >= 0),
    currency_code CHAR(3) NOT NULL DEFAULT 'PHP',
    payment_status VARCHAR(25) NOT NULL,
    idempotency_key VARCHAR(100) UNIQUE,
    processed_at TIMESTAMPTZ
);

-- 9. REFUNDS
CREATE TABLE IF NOT EXISTS refunds (
    refund_id BIGSERIAL PRIMARY KEY,
    payment_id BIGINT NOT NULL REFERENCES payments(payment_id),
    gateway_refund_reference VARCHAR(150),
    refund_amount NUMERIC(12,2) NOT NULL CHECK (refund_amount > 0),
    refund_status VARCHAR(25) NOT NULL,
    processed_at TIMESTAMPTZ
);

-- 10. PROVIDER_RESERVATIONS
CREATE TABLE IF NOT EXISTS provider_reservations (
    reservation_id BIGSERIAL PRIMARY KEY,
    booking_item_id BIGINT NOT NULL UNIQUE REFERENCES booking_items(booking_item_id),
    provider_confirmation_ref VARCHAR(150),
    reservation_status VARCHAR(25) NOT NULL,
    confirmed_at TIMESTAMPTZ,
    cancelled_at TIMESTAMPTZ
);

-- 11. BOOKING_STATUS_HISTORY (Immutable append-only audit trail)
CREATE TABLE IF NOT EXISTS booking_status_history (
    history_id BIGSERIAL PRIMARY KEY,
    booking_id BIGINT NOT NULL REFERENCES bookings(booking_id),
    previous_status VARCHAR(25),
    new_status VARCHAR(25) NOT NULL,
    change_reason TEXT,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 12. PARTNER_SYNC_LOGS
CREATE TABLE IF NOT EXISTS partner_sync_logs (
    sync_log_id BIGSERIAL PRIMARY KEY,
    partner_id BIGINT NOT NULL REFERENCES travel_partners(partner_id),
    sync_method VARCHAR(20) NOT NULL,
    sync_status VARCHAR(20) NOT NULL,
    records_received INTEGER NOT NULL DEFAULT 0 CHECK (records_received >= 0),
    error_message TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

-- ============================================================================
-- SEED DATA (Philippine Travel & Hospitality Demo Dataset)
-- ============================================================================

INSERT INTO customers (email, first_name, last_name, phone, account_status) VALUES
('juan.delacruz@example.com', 'Juan', 'Dela Cruz', '+639171234567', 'ACTIVE'),
('maria.santos@example.com', 'Maria', 'Santos', '+639189876543', 'ACTIVE')
ON CONFLICT (email) DO NOTHING;

INSERT INTO customer_preferences (customer_id, preferred_destinations, budget_min, budget_max, travel_style) VALUES
(1, '["Boracay", "Palawan", "Siargao"]'::jsonb, 3000.00, 9000.00, 'Relaxing Beach Family Getaway'),
(2, '["Baguio", "Cebu", "Manila"]'::jsonb, 4000.00, 15000.00, 'Luxury City and Mountain Retreat')
ON CONFLICT (customer_id) DO NOTHING;

INSERT INTO travel_partners (partner_name, partner_type, api_endpoint, integration_status) VALUES
('Island Breeze Hospitality Group', 'HOTEL', 'https://api.islandbreeze.ph/v2/inventory', 'ACTIVE'),
('Philippine Skies Express', 'AIRLINE', 'https://api.phskies.com/v1/flights', 'ACTIVE'),
('Archipelago Adventures Co.', 'ACTIVITY', 'https://api.archipelagoadventures.ph/v1/tours', 'ACTIVE');

INSERT INTO travel_listings (partner_id, provider_listing_ref, listing_type, listing_name, destination, description, is_active) VALUES
(1, 'IBH-BOR-001', 'HOTEL', 'White Sand Haven Family Resort', 'Boracay',
 'Quiet affordable beachfront resort with white sand shoreline, kids pool, spacious family rooms, and peaceful ocean sunset views.', TRUE),
(1, 'IBH-ELN-002', 'HOTEL', 'El Nido Cliffside Luxury Villa', 'Palawan',
 'Exclusive five-star luxury oceanfront villa with private infinity pool, romantic sunset dining, spa wellness retreat, and honeymoon suites.', TRUE),
(1, 'IBH-BAG-003', 'HOTEL', 'Pine Ridge Cool Mountain Lodge', 'Baguio',
 'Cozy budget mountain cabin surrounded by pine trees, cool weather, fireplace lounge, and peaceful highlands retreat for families.', TRUE),
(1, 'IBH-MNL-004', 'HOTEL', 'Makati Central Business Suites', 'Manila',
 'Modern urban business hotel in the city center with high-speed Wi-Fi, conference rooms, executive lounge, and airport shuttle.', TRUE),
(2, 'PSE-FLT-101', 'FLIGHT', 'Manila to Caticlan Direct Morning Flight', 'Boracay',
 'Fast direct domestic flight from Manila NAIA to Boracay Caticlan airport with 20kg baggage allowance and affordable economy fare.', TRUE),
(2, 'PSE-FLT-102', 'FLIGHT', 'Manila to Cebu Business Express', 'Cebu',
 'Direct flight from Manila to Cebu Mactan international airport featuring priority boarding and comfortable cabin seating.', TRUE),
(3, 'AAC-SIA-201', 'ACTIVITY', 'Siargao Island Hopping & Surfing Adventure', 'Siargao',
 'Full-day tropical island hopping tour, beginner surfing lessons at Cloud 9, snorkeling in turquoise lagoons, and seafood lunch.', TRUE),
(3, 'AAC-ELN-202', 'ACTIVITY', 'El Nido Hidden Lagoons Kayaking Tour', 'Palawan',
 'Guided eco-adventure kayaking through emerald lagoons, coral reef snorkeling, and secluded white sand beaches.', TRUE);

INSERT INTO inventory_slots (listing_id, start_datetime, end_datetime, available_quantity, price_amount, currency_code, availability_status) VALUES
(1, '2026-12-20 14:00:00+08', '2026-12-22 12:00:00+08', 3, 4800.00, 'PHP', 'AVAILABLE'),
(2, '2026-12-20 14:00:00+08', '2026-12-22 12:00:00+08', 2, 18500.00, 'PHP', 'LIMITED'),
(3, '2026-12-20 14:00:00+08', '2026-12-22 12:00:00+08', 5, 3200.00, 'PHP', 'AVAILABLE'),
(4, '2026-12-20 14:00:00+08', '2026-12-22 12:00:00+08', 8, 5500.00, 'PHP', 'AVAILABLE'),
(5, '2026-12-20 08:00:00+08', '2026-12-20 09:15:00+08', 10, 2950.00, 'PHP', 'AVAILABLE'),
(6, '2026-12-20 10:30:00+08', '2026-12-20 12:00:00+08', 6, 4200.00, 'PHP', 'AVAILABLE'),
(7, '2026-12-21 07:30:00+08', '2026-12-21 16:30:00+08', 4, 2400.00, 'PHP', 'AVAILABLE'),
(8, '2026-12-21 08:00:00+08', '2026-12-21 16:00:00+08', 1, 1950.00, 'PHP', 'LIMITED');

INSERT INTO partner_sync_logs (partner_id, sync_method, sync_status, records_received, started_at, completed_at) VALUES
(1, 'WEBHOOK', 'SUCCESS', 4, NOW() - INTERVAL '5 minutes', NOW() - INTERVAL '4 minutes'),
(2, 'WEBHOOK', 'SUCCESS', 2, NOW() - INTERVAL '5 minutes', NOW() - INTERVAL '4 minutes'),
(3, 'WEBHOOK', 'SUCCESS', 2, NOW() - INTERVAL '5 minutes', NOW() - INTERVAL '4 minutes');
