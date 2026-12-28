# DataLens Analytics — Analytical Artifact Pinning Engine API Specification

**Work Package**: Phase 05 | WP 5.2, WP 5.3, WP 5.4, WP 5.5  
**Backlog Reference**: DL-GAP-04 (Analytical Artifact Pinning & Report Builder Persistence), DL-GAP-12 (Multi-Dataset Navigator)  
**Status**: Implemented, Multi-Tenant Verified & Closed  
**Revision**: 1.1.0 (Phase 05 Closure)  

---

## 1. Overview & Architectural Role

The **Analytical Artifact Pinning Engine** provides the backend persistence layer and REST API contracts for DataLens Analytics Report Builder. It enables users to curate, organize, and persist analytical artifacts—such as Recharts visualizations, AI-generated insights, KPI metric cards, and narrative notes—derived from active or historical dataset explorations.

### Key Architectural Tenets
1. **Zero Data Loss on Dataset Deletion**: A user's curated report and pinned artifact snapshots persist even if the source raw dataset is subsequently deleted (`ON DELETE SET NULL` on `Report.dataset_id` combined with snapshot `Report.dataset_name`).
2. **Tenant Isolation & Anti-Enumeration (IDOR Prevention)**: All report and item queries are strictly resolved through `current_user.id`. Requests targeting non-existent or unowned reports, items, or datasets fail closed with a uniform, non-disclosing `404 Not Found`. Client-supplied user identifiers are never accepted.
3. **Strict Payload Bounding & Finite Number Enforcement**: Pinned artifact payloads are validated against strict boundaries: $\le 100\text{ KB}$, maximum nesting depth $\le 5$, and rejection of non-finite floating point numbers (`NaN`, `Infinity`, `-Infinity`).
4. **Atomic Reordering**: Layout position updates within a report execute within an atomic transaction with complete set verification (rejecting partial, duplicate, or foreign item submissions).
5. **Comprehensive Audit Trail**: All mutations emit structured audit events (`report.create`, `report.update`, `report.delete`, `report_item.create`, `report_item.update`, `report_item.delete`, `report_items.reorder`).
6. **Dual-Prefix Mirroring**: All endpoints are mounted under both `/reports` and `/api/reports` for full frontend and reverse-proxy compatibility.

---

## 2. Relational Data Model

### Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ reports : "owns"
    datasets ||--o{ reports : "references (SET NULL)"
    reports ||--|{ report_items : "cascades (DELETE)"

    users {
        uuid id PK
        string email
        string role
        boolean is_active
        boolean is_verified
    }

    datasets {
        uuid id PK
        uuid user_id FK
        string filename
        int row_count
        int column_count
    }

    reports {
        uuid id PK
        uuid user_id FK
        uuid dataset_id FK "nullable, ON DELETE SET NULL"
        string dataset_name "snapshot"
        string title
        text description
        timestamp created_at
        timestamp updated_at
    }

    report_items {
        uuid id PK
        uuid report_id FK "ON DELETE CASCADE"
        string item_type "chart | insight | metric | text"
        int position
        string title
        text caption
        jsonb artifact_payload
        timestamp created_at
        timestamp updated_at
    }
```

### Table Definitions

#### `reports` Table
| Column | Type | Nullable | Constraints & Defaults | Description |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `UUID` | No | Primary Key, `default=uuid.uuid4` | Unique report identifier |
| `user_id` | `UUID` | No | `FK(users.id, ON DELETE CASCADE)`, Index | Owning tenant identifier |
| `dataset_id` | `UUID` | Yes | `FK(datasets.id, ON DELETE SET NULL)`, Index | Associated dataset identifier |
| `dataset_name` | `VARCHAR(255)` | Yes | — | Snapshot filename at creation |
| `title` | `VARCHAR(255)` | No | `min_length=1, max_length=255` | Report title |
| `description` | `TEXT` | Yes | `max_length=2000` | Optional executive summary |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | No | `server_default=now()` | Report creation timestamp |
| `updated_at` | `TIMESTAMP WITH TIME ZONE` | No | `server_default=now(), onupdate=now()` | Last modification timestamp |

**Indexes**:
- `ix_reports_user_id_id`: Composite index on `(user_id, id)` for efficient tenant filtering.
- `ix_reports_user_id`: Single-column index for report listing.
- `ix_reports_dataset_id`: Index for dataset-scoped filtering.

#### `report_items` Table
| Column | Type | Nullable | Constraints & Defaults | Description |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `UUID` | No | Primary Key, `default=uuid.uuid4` | Unique item identifier |
| `report_id` | `UUID` | No | `FK(reports.id, ON DELETE CASCADE)`, Index | Parent report identifier |
| `item_type` | `VARCHAR(50)` | No | Enum: `chart`, `insight`, `metric`, `text` | Artifact classification |
| `position` | `INTEGER` | No | `ge=0, default=0` | Zero-based ordering index |
| `title` | `VARCHAR(255)` | Yes | `max_length=255` | Artifact title |
| `caption` | `TEXT` | Yes | `max_length=5000` | User commentary or annotation |
| `artifact_payload` | `JSONB` / `JSON` | No | Native PostgreSQL JSONB | Self-contained rendering snapshot |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | No | `server_default=now()` | Item creation timestamp |
| `updated_at` | `TIMESTAMP WITH TIME ZONE` | No | `server_default=now(), onupdate=now()` | Last modification timestamp |

**Indexes**:
- `ix_report_items_report_id_position`: Composite index on `(report_id, position)` for ordered queries.
- `ix_report_items_report_id`: Index for cascade cleanup and count queries.

---

## 3. Database Migration History

The database schema is managed via Alembic:
- **`0001_initial_schema.py`**: Initial tables (`users`, `accounts`, `sessions`, `datasets`, `conversations`, `messages`, `processing_jobs`, `audit_logs`).
- **`0002_user_isolation.py`**: User isolation constraints and foreign keys.
- **`0003_reports_and_items.py`**: Creates `reports` and `report_items` tables with composite indexes, foreign key relationships, cascade rules, and reverse downgrade paths.

---

## 4. REST API Endpoint Specifications

All endpoints require a valid JWT Bearer token via `Authorization: Bearer <token>`. Both `/reports` and `/api/reports` are supported.

### Summary Table

| Method | Endpoint Path | Description | Status Code |
| :--- | :--- | :--- | :--- |
| `POST` | `/reports` | Create a new analytical report | `201 Created` |
| `GET` | `/reports` | List reports owned by user (with filtering and pagination) | `200 OK` |
| `GET` | `/reports/{report_id}` | Retrieve report details with ordered pinned artifacts | `200 OK` |
| `PATCH` | `/reports/{report_id}` | Update report title or description | `200 OK` |
| `DELETE` | `/reports/{report_id}` | Delete report and cascade to its items | `200 OK` |
| `POST` | `/reports/{report_id}/items` | Pin a new analytical artifact into a report | `201 Created` |
| `GET` | `/reports/{report_id}/items` | List all pinned artifacts ordered by position | `200 OK` |
| `PATCH` | `/reports/{report_id}/items/{item_id}` | Update item title, caption, or payload snapshot | `200 OK` |
| `PATCH` | `/reports/{report_id}/items/reorder` | Atomically reorder all items in a report | `200 OK` |
| `DELETE` | `/reports/{report_id}/items/{item_id}` | Remove a pinned artifact from a report | `200 OK` |

---

### Detailed Endpoint Contracts

#### 1. Create Report
- **`POST /reports`**
- **Request Body**:
  ```json
  {
    "title": "Quarterly Performance Review",
    "description": "Executive summary of revenue and growth trends",
    "dataset_id": "8a83fa74-4b41-45da-9411-cf9a7657ad63"
  }
  ```
  *(Note: `dataset_id` is mandatory and must belong to the authenticated user. `description` is optional.)*
- **Response `201 Created`**:
  ```json
  {
    "id": "2b8a09ee-cd41-4e2b-bbd7-133b664d550e",
    "user_id": "f5127be8-0e3a-4db5-9e12-4638a1cf405e",
    "dataset_id": "8a83fa74-4b41-45da-9411-cf9a7657ad63",
    "dataset_name": "sales_q4.csv",
    "title": "Quarterly Performance Review",
    "description": "Executive summary of revenue and growth trends",
    "item_count": 0,
    "created_at": "2026-10-31T17:00:00Z",
    "updated_at": "2026-10-31T17:00:00Z",
    "items": []
  }
  ```

#### 2. List Reports
- **`GET /reports?dataset_id={uuid}&limit=50&offset=0`**
- **Query Parameters**:
  - `dataset_id` *(optional, UUID)*: Filter reports associated with a specific dataset.
  - `limit` *(optional, int, default 50, max 100)*: Pagination page size.
  - `offset` *(optional, int, default 0)*: Pagination offset.
- **Response `200 OK`**:
  ```json
  {
    "reports": [
      {
        "id": "2b8a09ee-cd41-4e2b-bbd7-133b664d550e",
        "user_id": "f5127be8-0e3a-4db5-9e12-4638a1cf405e",
        "dataset_id": "8a83fa74-4b41-45da-9411-cf9a7657ad63",
        "dataset_name": "sales_q4.csv",
        "title": "Quarterly Performance Review",
        "description": "Executive summary of revenue and growth trends",
        "item_count": 4,
        "created_at": "2026-10-31T17:00:00Z",
        "updated_at": "2026-10-31T17:05:00Z"
      }
    ],
    "total": 1,
    "limit": 50,
    "offset": 0
  }
  ```

#### 3. Pin Artifact (Add Report Item)
- **`POST /reports/{report_id}/items`**
- **Request Body**:
  ```json
  {
    "item_type": "chart",
    "title": "Monthly Revenue Trend",
    "caption": "Consistent growth observed from Q1 to Q4.",
    "position": 0,
    "artifact_payload": {
      "chart_type": "trend",
      "selected_columns": ["month", "revenue"],
      "data_points": [
        {"month": "Jan", "revenue": 10500},
        {"month": "Feb", "revenue": 12800}
      ]
    }
  }
  ```
  *(Note: `position` is optional; if omitted, the item is appended at the end of the report.)*
- **Response `201 Created`**:
  ```json
  {
    "id": "e6a1005a-fbe4-4bf8-b80c-7b0b2e3ad86f",
    "report_id": "2b8a09ee-cd41-4e2b-bbd7-133b664d550e",
    "item_type": "chart",
    "position": 0,
    "title": "Monthly Revenue Trend",
    "caption": "Consistent growth observed from Q1 to Q4.",
    "artifact_payload": {
      "chart_type": "trend",
      "selected_columns": ["month", "revenue"],
      "data_points": [
        {"month": "Jan", "revenue": 10500},
        {"month": "Feb", "revenue": 12800}
      ]
    },
    "created_at": "2026-10-31T17:02:00Z",
    "updated_at": "2026-10-31T17:02:00Z"
  }
  ```

#### 4. Atomically Reorder Report Items
- **`PATCH /reports/{report_id}/items/reorder`**
- **Request Body**:
  ```json
  {
    "item_ids": [
      "e6a1005a-fbe4-4bf8-b80c-7b0b2e3ad86f",
      "3a2012bd-7d1a-49a1-9bb4-68f7dc32069b",
      "91b4ca21-5f04-4b67-a2c0-b1848da09033"
    ]
  }
  ```
- **Response `200 OK`**: Returns the list of all report items with newly assigned consecutive positions `0, 1, 2, ...`.
- **Validation & Rollback Rules**:
  - `item_ids` must contain unique UUIDs (duplicates rejected with `422`).
  - Submitted `item_ids` must match the exact set of items currently belonging to the report.
  - If any item is missing, extra, or belongs to another report, the request is rejected with `400 Bad Request` and no positions are modified.

---

## 5. Artifact Payload Types & Validation Rules

All artifact payloads are validated through Pydantic v2 and custom defensive security inspectors.

### Global Constraints
- **Maximum Payload Size**: 102400 bytes (100 KB) in serialized UTF-8 JSON.
- **Maximum Nesting Depth**: 5 levels.
- **Finite Numbers**: Strict rejection of `NaN`, `Infinity`, and `-Infinity`.
- **Extra Fields**: Forbidden on structured schemas (`extra="forbid"`).

### Artifact Type Specifications

#### 1. `chart`
Self-contained snapshot of a chart rendered on the dashboard.
- Required: `chart_type: str`
- Allowed `chart_type` values:
  `trend`, `histogram`, `scatter`, `donut`, `bar`, `box`, `heatmap`, `radar`, `line`, `area`, `composed`.
- Optional: `selected_columns: List[str]`, `data_points: List[Dict[str, Any]]` ($\le 500$ points), `config: Dict[str, Any]`.

#### 2. `insight`
Self-contained snapshot of an automated or AI insight.
- Required: `insight_type: str`, `summary: str` (non-empty).
- Allowed `insight_type` values:
  `health_score`, `correlation`, `outlier`, `distribution`, `question`, `overview`, `general`.
- Optional: `details: Optional[Dict[str, Any]]`, `score: Optional[float]`.

#### 3. `metric`
Single KPI or summary metric card.
- Required: `label: str` (non-empty), `value: Union[float, int, str]`.
- Optional: `unit: Optional[str]`, `change_pct: Optional[float]`, `benchmark: Optional[str]`.

#### 4. `text`
User commentary, executive notes, or markdown section.
- Required: `content: str` (non-empty, max 10,000 characters).

---

## 6. Audit Trail Actions

Every mutation logs a structured record in `audit_logs`:

| Action | Target Entity | Details Logged |
| :--- | :--- | :--- |
| `report.create` | `report` | `title`, `dataset_id`, `dataset_name` |
| `report.update` | `report` | Modified attributes (`title`, `description`) |
| `report.delete` | `report` | `title` |
| `report_item.create` | `report_item` | `report_id`, `item_type`, `position` |
| `report_item.update` | `report_item` | `report_id`, modified fields |
| `report_item.delete` | `report_item` | `report_id` |
| `report_items.reorder` | `report` | `item_count` |

