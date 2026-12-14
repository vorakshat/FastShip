Here is the complete architectural map of **FastShip**, traced directly from the codebase (no files have been modified).

---

### 1. Folder Structure

- **Root**: [alembic.ini](file:///c:/Desktop/Backend/alembic.ini), [requirements.txt](file:///c:/Desktop/Backend/requirements.txt), [README.md](file:///c:/Desktop/Backend/README.md), [migrations/](file:///c:/Desktop/Backend/migrations/env.py) (11 Alembic revisions under `migrations/versions/`), plus local `.env`, `dump.rdb`, and `file.log`.
- **`app/`**:
  - [main.py](file:///c:/Desktop/Backend/app/main.py) — FastAPI factory, `lifespan_handler` (calls `create_db_tables()`), HTTP timing middleware (`add_log.delay`), exception handler registration, `/favicon.ico`, and Scalar API UI at `/docs`.
  - [config.py](file:///c:/Desktop/Backend/app/config.py) — `pydantic_settings.BaseSettings` grouped into `AppSettings`, `DatabaseSettings`, `SecuritySettings`, and `NotificationSettings`.
  - [utils.py](file:///c:/Desktop/Backend/app/utils.py) — `PyJWT` access tokens (`generate_access_token`, `decode_access_token`), salted `itsdangerous.URLSafeTimedSerializer` action tokens, and `TEMPLATE_DIR`.
  - **`app/api/`**:
    - [router.py](file:///c:/Desktop/Backend/app/api/router.py) (`master_router`) & [tag.py](file:///c:/Desktop/Backend/app/api/tag.py) (`APITag` enum).
    - [dependencies.py](file:///c:/Desktop/Backend/app/api/dependencies.py) — `SessionDep`, OAuth2 + Redis JTI blacklist auth guards (`SellerDep`, `DeliveryPartnerDep`), and service DI factories.
    - `routers/`: [shipment.py](file:///c:/Desktop/Backend/app/api/routers/shipment.py), [seller.py](file:///c:/Desktop/Backend/app/api/routers/seller.py), [delivery_partner.py](file:///c:/Desktop/Backend/app/api/routers/delivery_partner.py).
    - `schemas/`: [shipment.py](file:///c:/Desktop/Backend/app/api/schemas/shipment.py), [seller.py](file:///c:/Desktop/Backend/app/api/schemas/seller.py), [delivery_partner.py](file:///c:/Desktop/Backend/app/api/schemas/delivery_partner.py).
  - **`app/core/`**:
    - [exceptions.py](file:///c:/Desktop/Backend/app/core/exceptions.py) — `FastShipError` hierarchy registered via `__subclasses__()` reflection + global `500` JSON handler.
    - [security.py](file:///c:/Desktop/Backend/app/core/security.py) — `OAuth2PasswordBearer` schemes (`oauth2_scheme_seller`, `oauth2_scheme_partner`) and unused `TokenData`.
  - **`app/database/`**:
    - [models.py](file:///c:/Desktop/Backend/app/database/models.py) — SQLModel tables, link tables, and enums.
    - [session.py](file:///c:/Desktop/Backend/app/database/session.py) — `create_async_engine` (`asyncpg`), module-scoped `async_sessionmaker(expire_on_commit=False)`, `create_db_tables()`, and `get_session()`.
    - [redis.py](file:///c:/Desktop/Backend/app/database/redis.py) — Async Redis clients for JWT JTI blacklist (DB `0`) and delivery OTPs (DB `1`).
  - **`app/services/`**: [base.py](file:///c:/Desktop/Backend/app/services/base.py), [user.py](file:///c:/Desktop/Backend/app/services/user.py), [seller.py](file:///c:/Desktop/Backend/app/services/seller.py), [delivery_partner.py](file:///c:/Desktop/Backend/app/services/delivery_partner.py), [shipment.py](file:///c:/Desktop/Backend/app/services/shipment.py), [shipment_event.py](file:///c:/Desktop/Backend/app/services/shipment_event.py), and unused [notification.py](file:///c:/Desktop/Backend/app/services/notification.py).
  - **`app/worker/`**: [tasks.py](file:///c:/Desktop/Backend/app/worker/tasks.py) — Celery worker app and tasks.
  - **`app/templates/` & `app/static/`**: 11 Jinja2 HTML templates (5 web pages + 6 emails) and [FastShip_logo.png](file:///c:/Desktop/Backend/app/static/FastShip_logo.png).

> **Backend Mentor Note (Connection Pooling & Async Session Lifecycle):**
> - In [session.py](file:///c:/Desktop/Backend/app/database/session.py), hoisting `async_sessionmaker` to module scope (and keeping `engine` as a singleton) shares one `asyncpg` **connection pool** across requests instead of opening/tearing down TCP + TLS handshakes per query.
> - `expire_on_commit=False` is critical in async SQLAlchemy: after `await session.commit()`, accessing `entity.id` or loaded attributes won't trigger an implicit lazy reload (which raises `MissingGreenlet` on an async driver).
> - **Trade-off**: `lazy="selectin"` on relationships avoids N+1 queries for collections, but loading `DeliveryPartner.shipments` unconditionally via `selectin` pulls a partner's entire historical shipment list into memory just to count `active_shipments` in Python ([models.py](file:///c:/Desktop/Backend/app/database/models.py#L239-L255)). A `COUNT(*)` SQL query (or materialized counter) scales much better.

---

### 2. Database Models ([models.py](file:///c:/Desktop/Backend/app/database/models.py))

```mermaid
erDiagram
    SELLER ||--o{ SHIPMENT : "originates"
    DELIVERY_PARTNER ||--o{ SHIPMENT : "fulfills"
    SHIPMENT ||--o{ SHIPMENT_EVENT : "timeline (CASCADE)"
    SHIPMENT ||--o| REVIEW : "review"
    SHIPMENT ||--o{ SHIPMENT_TAG : "has"
    TAG ||--o{ SHIPMENT_TAG : "categorizes"
    SHIPMENT ||--o{ ORDER : "contains"
    PRODUCT ||--o{ ORDER : "in"
```

| Model / Table | Key Columns & Constraints | Relationships & Notes |
| :--- | :--- | :--- |
| `User` (abstract base) | `name`, `email` (unique + indexed), `email_verified` (`False`), `password_hash` (`exclude=True`), `created_at` | Shared by `Seller` and `DeliveryPartner` |
| `Seller` (`seller`) | `id` (`UUID` PK), `address`, `zip_code` (`int \| None`) | `shipments: list[Shipment]` (`selectin`) |
| `DeliveryPartner` (`delivery_partner`) | `id` (`UUID` PK), `serviceable_zip_codes` (`ARRAY(INTEGER)`), `max_handling_capacity` | `shipments: list[Shipment]` (`selectin`); `@property active_shipments`, `current_handling_capacity` |
| `Shipment` (`shipment`) | `id` (`UUID` PK), `created_at`, `client_contact_email`, `client_contact_phone`, `content`, `weight` (`<= 25`), `destination`, `estimated_delivery`, `seller_id` FK, `delivery_partner_id` FK | `timeline` (`selectin`, `cascade="all, delete-orphan"`, ordered by `ShipmentEvent.created_at`), `seller`, `delivery_partner`, `review`, `tags` (`lazy="immediate"`), `orders`; `@property status` reads `timeline[-1].status` |
| `ShipmentEvent` (`shipment_event`) | `id` (`UUID` PK), `created_at`, `location`, `status` (`ShipmentStatus`), `description`, `shipment_id` FK (`ondelete="CASCADE"`) | `ShipmentStatus`: `placed`, `in_transit`, `out_for_delivery`, `delivered`, `cancelled` |
| `Tag` (`tag`) & `ShipmentTag` (`shipment_tag`) | `Tag`: `id`, `name` (`TagName` enum), `instruction`. `ShipmentTag`: composite PK `(shipment_id, tag_id)` | `TagName` has 10 values (`express`..`documents`) and async helper `TagName.tag(session)` |
| `Product` (`product`) & `Order` (`order`) | `Product`: `id`, `title`, `description`, `price`, `weight`. `Order`: composite PK `(shipment_id, product_id)`, `quantity`, `created_at` | Defined in schema and migration `2b0b2e299f87`, currently unused by API/services |
| `Review` (`reviews`) | `id` (`UUID` PK), `created_at`, `rating` (`1..5`), `comment`, `shipment_id` FK | 1:1 with `Shipment` via `Shipment.review` |

> **Backend Mentor Note (Postgres `ARRAY` vs Join Table & Indexing):**
> Storing `serviceable_zip_codes` as `ARRAY(INTEGER)` and querying `zipcode == any_(DeliveryPartner.serviceable_zip_codes)` avoids a join table, **but** a plain B-tree index does not accelerate `= ANY(array_col)` lookups. Without a **GIN index** on `serviceable_zip_codes`, partner lookup degrades to a sequential scan as partners grow.

---

### 3. Background Task Queues & Redis Stores

- **Redis Logical DB Split**:
  - **DB `0`** ([redis.py](file:///c:/Desktop/Backend/app/database/redis.py#L7-L24)): Async `Redis` client storing revoked JWT `jti` values (`add_jti_to_blacklist`, `is_jti_blacklisted`).
  - **DB `1`** ([redis.py](file:///c:/Desktop/Backend/app/database/redis.py#L13-L30)): Async `Redis` client (`decode_responses=True`) storing 6-digit delivery verification OTPs keyed by `str(shipment.id)`.
  - **DB `9`** ([tasks.py](file:///c:/Desktop/Backend/app/worker/tasks.py#L18-L22)): Celery broker and result backend (`database_settings.REDIS_URL(9)`).
- **Celery Tasks** ([tasks.py](file:///c:/Desktop/Backend/app/worker/tasks.py)):
  - `add_log(log)` — Appends middleware request/latency lines to `file.log`.
  - `send_mail(recipients, subject, body)` — Plaintext email via `FastMail` bridged to sync Celery via `asgiref.sync.async_to_sync`.
  - `send_email_with_template(recipients, subject, context, template_name)` — HTML email rendered from `app/templates/` via `FastMail`.
  - `send_sms(self, to, body)` — Bound task (`max_retries=3`, `default_retry_delay=60`) calling `twilio_client.messages.create(...)`.
  - `background_task(name, data)` — Unused `sleep(5)` placeholder.
- **Legacy Queue Layer**: [notification.py](file:///c:/Desktop/Backend/app/services/notification.py) implements `NotificationService` over FastAPI `BackgroundTasks` + `AsyncTwilioHttpClient`, and is currently unreferenced.

> **Backend Mentor Note (Task Queues vs `BackgroundTasks` & Event Loop Isolation):**
> Moving emails/SMS from FastAPI `BackgroundTasks` to **Celery + Redis** isolates slow third-party SMTP/Twilio I/O from the Uvicorn ASGI event loop and persists tasks across API restarts. **Pitfall**: Celery workers are synchronous processes; wrapping `FastMail` with `async_to_sync` creates/runs an event loop per task call, and if the Redis broker is down during `add_log.delay()` in global middleware, *every* HTTP request can stall or fail.

---

### 4. API Endpoints

Root docs/static routes in [main.py](file:///c:/Desktop/Backend/app/main.py):
- `GET /docs` — Scalar API reference (Swagger UI & ReDoc disabled; `/scalar` does not exist).
- `GET /favicon.ico` — Serves `app/static/FastShip_logo.png`.

**Seller Router** (`/seller`, [seller.py](file:///c:/Desktop/Backend/app/api/routers/seller.py)):
- `POST /seller/signup` — Register seller, send verification email (`Public`).
- `POST /seller/token` — OAuth2 password form login returning HS256 JWT (`Public`).
- `GET /seller/verify?token=...` — Verify seller email (`Public`, salted `itsdangerous` token).
- `POST /seller/forgot_password?email=...` — Send password reset email (`Public`).
- `GET /seller/reset_password_form?token=...` — Render HTML reset form (`Public`).
- `POST /seller/reset_password?token=...` — Submit form & render success/failure HTML (`Public`).
- `GET /seller/logout` — Blacklist JWT `jti` in Redis DB `0` (`SellerDep`).

**Delivery Partner Router** (`/partner`, [delivery_partner.py](file:///c:/Desktop/Backend/app/api/routers/delivery_partner.py)):
- `POST /partner/signup` — Register partner, send verification email (`Public`).
- `POST /partner/token` — OAuth2 password form login returning HS256 JWT (`Public`).
- `GET /partner/verify?token=...` — Verify partner email (`Public`).
- `POST /partner/` — Update `serviceable_zip_codes` / `max_handling_capacity` (`DeliveryPartnerDep`).
- `GET /partner/logout` — Blacklist JWT `jti` in Redis DB `0` (`DeliveryPartnerDep`).

**Shipment Router** (`/shipment`, [shipment.py](file:///c:/Desktop/Backend/app/api/routers/shipment.py)):
- `GET /shipment/?id=...` — Fetch shipment (`SellerDep`).
- `POST /shipment/` — Create shipment (`SellerDep`, `201`).
- `PATCH /shipment/?id=...` — Update location/status/description/estimated_delivery (`DeliveryPartnerDep`).
- `GET /shipment/cancel?id=...` — Cancel shipment (`SellerDep`).
- `DELETE /shipment/?id=...` — Delete shipment (`Public` — unauthenticated!).
- `GET /shipment/track?id=...` — Render public HTML tracking page (`Public`, hidden from OpenAPI).
- `GET /shipment/tagged?tag_name=...` — List shipments by tag (`Public`).
- `GET /shipment/tag?id=...&tag_name=...` — Attach tag (`Public`).
- `DELETE /shipment/remove_tag?id=...&tag_name=...` — Detach tag (`Public`).
- `GET /shipment/review?token=...` — Render HTML review form (`Public`, signed token).
- `POST /shipment/review?token=...` — Submit rating/comment form (`Public`, signed token).

---

### 5. Frontend Structure

There is **no separate SPA/React/JS frontend**. Presentation is handled via:
1. **Server-Side Rendered (SSR) Jinja2 HTML Pages** ([app/templates/](file:///c:/Desktop/Backend/app/templates)) with inline CSS:
   - [track.html](file:///c:/Desktop/Backend/app/templates/track.html) — Parcel summary card + reverse-chronological event timeline with status color badges.
   - [review.html](file:///c:/Desktop/Backend/app/templates/review.html) — 1–5 radio button rating scale + textarea posting form data to `/shipment/review`.
   - [password/reset.html](file:///c:/Desktop/Backend/app/templates/password/reset.html), [password/reset_success.html](file:///c:/Desktop/Backend/app/templates/password/reset_success.html), [password/reset_failed.html](file:///c:/Desktop/Backend/app/templates/password/reset_failed.html) — Password reset web flow.
2. **HTML Email Templates**: [mail_email_verify.html](file:///c:/Desktop/Backend/app/templates/mail_email_verify.html), [mail_password_reset.html](file:///c:/Desktop/Backend/app/templates/mail_password_reset.html), [mail_placed.html](file:///c:/Desktop/Backend/app/templates/mail_placed.html), [mail_out_for_delivery.html](file:///c:/Desktop/Backend/app/templates/mail_out_for_delivery.html), [mail_delivered.html](file:///c:/Desktop/Backend/app/templates/mail_delivered.html), [mail_cancelled.html](file:///c:/Desktop/Backend/app/templates/mail_cancelled.html).
3. **API Documentation UI**: Scalar mounted at `/docs`.

---

### 6. End-to-End Parcel Shipment Data Flow

```mermaid
sequenceDiagram
    participant Seller
    participant API as FastAPI (Routers & DI)
    participant PG as PostgreSQL (asyncpg)
    participant R0 as Redis DB 0 (JTI)
    participant R1 as Redis DB 1 (OTP)
    participant Celery as Redis DB 9 + Celery

    Seller->>API: POST /shipment/ (Bearer JWT)
    API->>R0: EXISTS jti
    API->>PG: Get Seller + Partners matching destination ZIP
    API->>PG: INSERT Shipment + ShipmentEvent(placed)
    API->>Celery: enqueue send_email_with_template(mail_placed.html)
    API-->>Seller: 201 ShipmentRead

    Note over API,Celery: Partner updates status via PATCH /shipment/
    API->>PG: Verify partner ownership + INSERT ShipmentEvent(in_transit)
    API->>PG: INSERT ShipmentEvent(out_for_delivery)
    API->>R1: SET shipment_id = 6-digit OTP
    API->>Celery: enqueue send_email_with_template(mail_out_for_delivery.html + OTP)

    API->>R1: GET shipment_id (compare verification_code)
    API->>PG: INSERT ShipmentEvent(delivered)
    API->>Celery: enqueue send_email_with_template(mail_delivered.html + signed review_url)
```

1. **Creation (`POST /shipment/`)**:
   - `SellerDep` decodes JWT ([utils.py](file:///c:/Desktop/Backend/app/utils.py#L30-L38)), checks `jti` isn't in Redis DB `0` ([dependencies.py](file:///c:/Desktop/Backend/app/api/dependencies.py#L24-L41)), and loads `Seller`.
   - `ShipmentService.add` ([shipment.py](file:///c:/Desktop/Backend/app/services/shipment.py#L42-L67)) constructs `Shipment` (`estimated_delivery = now + 3 days`), calls `DeliveryPartnerService.assign_shipment`, which queries `destination == any_(DeliveryPartner.serviceable_zip_codes)` and selects the first partner with `current_handling_capacity > 0`.
   - Commits `Shipment` to PostgreSQL, then calls `ShipmentEventService.add` with `status=placed`, `location=seller.zip_code`, `description="assigned to <partner>"`.
   - `ShipmentEventService._notify` ([shipment_event.py](file:///c:/Desktop/Backend/app/services/shipment_event.py#L58-L107)) enqueues `send_email_with_template.delay` with `mail_placed.html` (containing a tracking link) to `client_contact_email`.
2. **Public Tracking (`GET /shipment/track?id=...`)**:
   - Loads `Shipment` + `delivery_partner` + `timeline` (`selectin`), reverses `timeline`, and renders [track.html](file:///c:/Desktop/Backend/app/templates/track.html).
3. **Status Transitions (`PATCH /shipment/?id=...`)**:
   - `DeliveryPartnerDep` authenticates the partner; `ShipmentService.update` ([shipment.py](file:///c:/Desktop/Backend/app/services/shipment.py#L69-L96)) checks `shipment.delivery_partner_id == partner.id`.
   - **`in_transit`**: Appends `ShipmentEvent`; `_notify` returns early (no email).
   - **`out_for_delivery`**: `_notify` generates `randint(100_000, 999_999)`, stores it in Redis DB `1`, and emails `mail_out_for_delivery.html` with the OTP.
   - **`delivered`**: `ShipmentService.update` fetches OTP from Redis DB `1` and raises `ClientNotAuthorized` on mismatch; on match, logs `ShipmentEvent` and `_notify` generates a `salt="shipment-review"` signed token and emails `mail_delivered.html` with `review_url`.
4. **Cancellation (`GET /shipment/cancel`) & Review (`POST /shipment/review`)**:
   - Seller cancels own shipment -> `ShipmentEvent(status=cancelled)` + email; Customer opens `review_url` -> `review.html` -> `POST /shipment/review` verifies `salt="shipment-review"` token and inserts `Review`.

---

### 7. Incomplete Features, TODOs, Bugs & Test Status

- **Tests (0 tests in repo)**: Running `.\venv\Scripts\pytest.exe --collect-only` returns `collected 0 items` (exit code 1). Although `.mypy_cache/3.12/app/tests/` shows `conftest.py` and `test_main.py` existed previously, no test files exist in the working tree.
- **Explicit TODOs / Stubs**: No `TODO`/`FIXME` comments exist; only empty `pass` schema subclasses (`SellerRead`, `DeliveryPartnerRead`) and an unused `background_task` in [tasks.py](file:///c:/Desktop/Backend/app/worker/tasks.py#L98-L101).
- **Incomplete / Orphaned Features**:
  1. `Product` and `Order` models/tables ([models.py](file:///c:/Desktop/Backend/app/database/models.py#L67-L97)) have no schemas, services, or routes.
  2. `DeliveryPartner` has no `/forgot_password`, `/reset_password_form`, or `/reset_password` endpoints despite `UserService` supporting them.
  3. `Seller.address` exists on the DB model ([models.py](file:///c:/Desktop/Backend/app/database/models.py#L215)) but is omitted from [seller.py](file:///c:/Desktop/Backend/app/api/schemas/seller.py) schemas.
  4. SMS delivery (`send_sms`) is commented out in [shipment_event.py](file:///c:/Desktop/Backend/app/services/shipment_event.py#L82-L89) (and previously omitted `.delay()`), and [notification.py](file:///c:/Desktop/Backend/app/services/notification.py) is dead code.
  5. `DeliveryPartnerNotAvailable` ([exceptions.py](file:///c:/Desktop/Backend/app/core/exceptions.py#L46)) is never raised (`assign_shipment` raises `DeliveryPartnerCapacityExceeded` even when zero partners cover the zip code).
- **Verified Bugs & Architectural Risks**:
  1. **Tag enum case mismatch & `None` crash**: Migration [70a9b88915db_add_tag.py](file:///c:/Desktop/Backend/migrations/versions/70a9b88915db_add_tag.py#L42-L52) seeds uppercase tag names (`'EXPRESS'`), while `TagName` values ([models.py](file:///c:/Desktop/Backend/app/database/models.py#L12-L27)) are lowercase (`"express"`). `TagName.tag()` returns `None`, causing `AttributeError` in `GET /shipment/tagged` ([shipment.py](file:///c:/Desktop/Backend/app/api/routers/shipment.py#L71-L73)) and `add_tag`/`remove_tag`.
  2. **Cancelled shipment sends wrong email template**: [shipment_event.py](file:///c:/Desktop/Backend/app/services/shipment_event.py#L98-L100) assigns `template_name = "mail_delivered.html"` instead of `"mail_cancelled.html"` (missing `seller` and `review_url` context).
  3. **Dropped event when `estimated_delivery` is updated**: [shipment.py](file:///c:/Desktop/Backend/app/services/shipment.py#L90) uses `and not shipment_update.estimated_delivery`, so passing `status` or `location` alongside `estimated_delivery` skips `event_service.add(...)`. Line 96 also calls `shipment.sqlmodel_update(shipment)`.
  4. **Double-slash URLs & hardcoded domain**: [seller.py](file:///c:/Desktop/Backend/app/api/routers/seller.py#L44) passes `router.prefix` (`"/seller"`), while [user.py](file:///c:/Desktop/Backend/app/services/user.py#L121) prepends a `/` (`//seller/reset_password_form`); [mail_placed.html](file:///c:/Desktop/Backend/app/templates/mail_placed.html#L6) hardcodes `http://localhost:8000/...` instead of `app_settings.APP_DOMAIN`.
  5. **Authorization & HTTP verb gaps**: `DELETE /shipment/`, `GET /shipment/tag`, `DELETE /shipment/remove_tag`, and `GET /shipment/tagged` have no auth guards; `GET /shipment/` doesn't verify `shipment.seller_id == seller.id`; `GET /shipment/cancel` and `GET /shipment/tag` mutate state via `GET`.
  6. **OTP & JTI Redis hygiene**: OTPs in Redis DB `1` have no TTL, are never deleted on delivery, and `get_shipment_verification_code` converts missing keys to `"None"`. Blacklisted JTIs in DB `0` also have no TTL.
  7. **Concurrency & edge-case crashes**:
     - Concurrent `POST /shipment/` requests can over-assign a partner's `max_handling_capacity` (no `SELECT ... FOR UPDATE` or atomic capacity check).
     - `Seller.zip_code` is nullable, yet `ShipmentService.add` passes it to `ShipmentEventService.add`, where `not location` calls `get_latest_event()` on an empty timeline (`IndexError`).
     - `ShipmentService.cancel` doesn't block cancelling an already `delivered`/`cancelled` shipment (and omits `location`).
     - `GET /shipment/track` crashes if `timeline` is empty (`status.value` on `None`).
     - Duplicate email signup raises an unhandled `IntegrityError` -> `500` with raw exception in `X-Error` header.
  8. **Migrations / Config drift**: [migrations/env.py](file:///c:/Desktop/Backend/migrations/env.py#L11-L16) doesn't import `Tag`, `ShipmentTag`, `Order`, `Product`, or `Review`; [session.py](file:///c:/Desktop/Backend/app/database/session.py#L11) hardcodes `echo=True`; uncommitted edits are currently sitting in `app/services/base.py`, `app/services/user.py`, and `app/utils.py`.

---

### Next Step
Before we design or change anything: **which area would you like to plan and tackle first** (e.g., fixing the critical shipment/auth/tag bugs, building a `pytest` suite, wiring `Product`/`Order`, or hardening partner capacity assignment against race conditions)?