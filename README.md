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
# điền LLM_API_KEY vào .env
```

Môi trường Docker (docker-compose, Dockerfile) sẽ được bổ sung theo Giai đoạn 1 của Guide.md.
