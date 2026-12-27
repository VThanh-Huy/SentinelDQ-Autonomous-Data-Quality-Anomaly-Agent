# SentinelDQ: Autonomous Data Quality & Anomaly Agent

AI Agent tự động khảo sát, đề xuất quy tắc chất lượng dữ liệu, phát hiện bất thường và chẩn đoán nguyên nhân gốc. Xem đặc tả đầy đủ trong [Guide.md](Guide.md).

## Cấu trúc thư mục

```text
.
├── backend/                 # FastAPI + LangGraph + guardrails
│   ├── app/
│   │   ├── api/             # Endpoints (auth, profiling, rules, runs, alerts)
│   │   ├── agents/          # Đồ thị LangGraph, state, prompts, checkpointer
│   │   ├── guardrails/      # SQL AST (sqlglot), Presidio PII, RBAC, dry-run
│   │   ├── analytics/       # Z-score, Isolation Forest, Lineage, eval
│   │   ├── connectors/      # BigQuery / Snowflake / DuckDB
│   │   ├── runners/         # Sinh & chạy dbt tests / Great Expectations
│   │   └── models/          # Pydantic schemas & ORM models
│   └── tests/
├── frontend/                # React + Ant Design
│   └── src/{components,pages,services}
├── orchestration/           # Airflow DAGs / Dagster assets
│   └── dags/
├── semantic_layer/          # YAML định nghĩa chỉ số & bảng mẫu
├── benchmarks/              # Đánh giá NAB, Febrl/Splink, Presidio
├── db/init/                 # Script khởi tạo DB (pgvector extension)
├── data/                    # Dữ liệu DuckDB local dev
└── scripts/                 # Script tiện ích (seed, migrate, ...)
```

## Bắt đầu nhanh

```bash
cp .env.example .env
# điền LLM_API_KEY vào .env khi cần gọi LLM
```

Khởi động môi trường Docker (PostgreSQL + `pgvector` và FastAPI backend):

```bash
# Chạy đầy đủ Postgres + Backend
docker compose up -d --build

# Hoặc chỉ chạy PostgreSQL + pgvector
docker compose up -d postgres
```

Kiểm tra sau khi khởi động:
- Health check (kèm kiểm tra kết nối Postgres & extension `pgvector`): http://localhost:8000/health
- Tài liệu API (Swagger UI): http://localhost:8000/docs

Dừng container:

```bash
# Dừng và giữ nguyên dữ liệu DB
docker compose down

# Dừng và xoá volume dữ liệu DB (reset hoàn toàn)
docker compose down -v
```

### Khởi tạo dữ liệu thử nghiệm (DuckDB) & Semantic Layer

Sau khi container `backend` đã chạy, tạo kho dữ liệu DuckDB giả lập (6 bảng có quan hệ kèm lỗi chất lượng dữ liệu có chủ đích):

```bash
docker compose exec backend python -m app.connectors.seed
```

Các endpoint tra cứu kho dữ liệu & Semantic Layer:
- Danh sách bảng kèm metadata & SLA freshness: http://localhost:8000/api/v1/warehouse/tables
- Schema chi tiết một bảng (ví dụ `orders`): http://localhost:8000/api/v1/warehouse/tables/orders/schema
- Toàn bộ Semantic Layer YAML (JSON): http://localhost:8000/api/v1/warehouse/semantic-layer

Các endpoint Profiling (Metadata-only + Microsoft Presidio PII redaction):
- Profile toàn bộ các bảng: http://localhost:8000/api/v1/profiling
- Profile một bảng cụ thể (ví dụ `customers`): http://localhost:8000/api/v1/profiling/customers
- Kích hoạt profile qua `POST`: `POST /api/v1/profiling/run` với body `{"table_name": "orders", "sample_size": 150}`

Chạy bộ unit test & kiểm tra bảo mật chống rò rỉ PII:

```bash
docker compose exec backend pytest -v
```

### Kiểm tra Lớp Guardrails xác định (SQL AST + RBAC/RLS + Cost Check)

- Xem cấu hình phân quyền RBAC/RLS & danh sách lệnh/hàm bị cấm: http://localhost:8000/api/v1/guardrails/policies
- Kiểm tra an toàn một câu SQL (không thực thi): `POST /api/v1/guardrails/validate` với body `{"sql": "SELECT COUNT(*) FROM orders WHERE ord_amt < 0", "role": "steward"}`
- Thực thi truy vấn chỉ đọc qua cổng bảo vệ Guardrails (trả về `403` nếu vi phạm): `POST /api/v1/guardrails/query`
