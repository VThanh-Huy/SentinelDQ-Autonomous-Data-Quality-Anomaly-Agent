# DATA-02 — Đặc tả Kỹ thuật & Lộ trình Triển khai
**Đề tài:** AI Agent xây dựng & kiểm tra Data Quality và phát hiện bất thường  
**Khối:** Dữ liệu – Khối dữ liệu tập trung doanh nghiệp

## 1. Tổng quan bài toán & Mục tiêu

### Thực trạng
- Dữ liệu vận hành doanh nghiệp thường xuyên gặp lỗi `null`, sai định dạng, giá trị ngoại lai (outlier) và trôi lệch phân phối (data drift).
- Kho dữ liệu thực tế có hàng chục bảng phức tạp, tên cột viết tắt, định nghĩa chỉ số dễ bị hiểu khác nhau giữa các phòng ban.
- Đội ngũ dữ liệu đang phải viết tay và bảo trì hàng trăm bài kiểm thử (`dbt tests`), tốn thời gian và dễ bỏ sót lỗi mới phát sinh.

### Mục tiêu hệ thống
Xây dựng hệ thống **AI Agent kiểm định chất lượng dữ liệu tự động** có khả năng:
1. Tự động khảo sát (profile) tập dữ liệu và đối chiếu với tầng định nghĩa ngữ nghĩa (**Semantic Layer**).
2. Đề xuất bộ quy tắc chất lượng dữ liệu (`uniqueness`, `not-null`, `range`, `format`, `freshness`) và trình duyệt qua con người (**HITL — Human-in-the-Loop**).
3. Sinh mã kiểm thử tự động (`dbt tests` hoặc `Great Expectations`) và thực thi định kỳ.
4. Phát hiện bất thường (anomaly) bằng thống kê và Machine Learning (`Z-score`, `Isolation Forest`), kết hợp phân tích cấu trúc SQL (**SQL AST**) và dòng chảy dữ liệu (**Schema Lineage**) để chẩn đoán nguyên nhân gốc.
5. Cung cấp giao diện Web trực quan với 2 vai trò (**Steward** và **Viewer**) để duyệt quy tắc, theo dõi xu hướng chất lượng và nhận cảnh báo.

### Các ràng buộc bắt buộc (Non-Functional Constraints)
- **HITL phê duyệt**: Không có quy tắc nào do AI đề xuất được tự động chạy trên môi trường production nếu chưa có Data Steward duyệt.
- **Bảo mật & Không lộ PII (Metadata-only Governance)**: AI Agent chỉ đọc metadata và thống kê tổng hợp, tuyệt đối không gửi dữ liệu thô nhạy cảm lên LLM.
- **Kiểm soát thực thi bằng code xác định (Deterministic Guardrails)**: Mọi câu lệnh SQL hoặc quy tắc biến đổi dữ liệu phải qua bước kiểm tra cú pháp (SQL AST), phân quyền (`RBAC/RLS`) và ước lượng chi phí quét (`dry-run`) bằng code trước khi chạy.
- **Độ trung thực số liệu 100%**: Mọi con số xuất hiện trong báo cáo hoặc giải thích của Agent phải lấy trực tiếp từ kết quả truy vấn/tính toán bằng code, không để LLM tự ước đoán.
- **Giảm cảnh báo giả (False Positive) & Tối ưu hiệu năng**: Tận dụng lịch sử phản hồi của Steward để tinh chỉnh ngưỡng và tối ưu truy vấn trên bảng lớn theo phân vùng (partition) và lịch chạy giới hạn tài nguyên.

## 2. Kiến trúc hệ thống

Hệ thống tách bạch rõ hai phần: **Lớp code xác định** (chịu trách nhiệm quét dữ liệu, bảo mật, chạy test, tính toán số liệu) và **Lớp AI Agent** (chịu trách nhiệm suy luận ngữ nghĩa, đề xuất quy tắc và diễn giải nguyên nhân).

```mermaid
flowchart TD
    DW["Kho dữ liệu (BigQuery / Snowflake / DuckDB)"] --> P["1. Profiler Tool (Metadata + Presidio PII)"]
    SL["Semantic Layer (YAML/JSON chỉ số)"] --> RP
    VDB["Vector DB (Lịch sử Rule & Feedback)"] --> RP
    P -->|"Chỉ gửi thống kê & schema"| RP["2. Rule Proposer Agent (LLM)"]
    RP --> HITL["3. HITL Checkpoint (Steward duyệt trên Web)"]
    HITL -->|"Từ chối / Sửa"| RP
    HITL -->|"Phê duyệt"| G["4. Guardrails (SQL AST + RBAC + Cost Check)"]
    G --> TG["5. Test Generator & Runner (dbt / Great Expectations)"]
    TG -->|"Lịch chạy Airflow / Dagster"| AD["6. Anomaly Detector (Z-score / Isolation Forest)"]
    AD --> RC["7. Root-Cause Agent (Lineage + Giải thích)"]
    RC --> UI["Web Dashboard (React + Ant Design)"]
```

### Công nghệ sử dụng (Tech Stack)

| Tầng hệ thống | Công nghệ đề xuất | Vai trò trong dự án |
| :--- | :--- | :--- |
| Điều phối Agent | LangGraph | Quản lý luồng đa bước có trạng thái và điểm tạm dừng HITL |
| LLM & Trí nhớ | LLM API + Vector DB (Chroma / pgvector) | Sinh đề xuất rule, giải thích nguyên nhân, lưu lịch sử phản hồi Steward |
| Bảo mật & Guardrails | Microsoft Presidio + `sqlglot` | Nhận diện PII cục bộ, phân tích SQL AST chặn lệnh nguy hiểm, trích xuất Lineage |
| Kiểm thử dữ liệu | `dbt tests` hoặc Great Expectations | Chuẩn hóa và thực thi các bài kiểm tra chất lượng dữ liệu |
| Phát hiện bất thường | `scikit-learn` (Z-score, Isolation Forest) | Phát hiện điểm bất thường trên chuỗi thời gian và dữ liệu đa chiều |
| Lập lịch & Kho dữ liệu | Airflow / Dagster + BigQuery / Snowflake | Tự động hóa lịch chạy định kỳ và lưu trữ dữ liệu (dùng DuckDB/Postgres khi dev local) |
| Backend & Frontend | FastAPI + React + Ant Design | API quản lý luồng HITL, phân quyền Steward/Viewer và Dashboard cảnh báo |
| Triển khai | Docker + Google Cloud Run | Đóng gói đồng nhất và triển khai nhanh lên môi trường web |

## 3. Đặc tả chi tiết các mô-đun cốt lõi

### 3.1. Mô-đun Profiling & Semantic Layer (Metadata-Only)
- **Đầu vào**: Tên bảng mục tiêu trong kho dữ liệu và file định nghĩa Semantic Layer (YAML).
- **Xử lý**:
  - Truy vấn `INFORMATION_SCHEMA` để lấy tên cột, kiểu dữ liệu, khóa chính/ngoại.
  - Tính thống kê tổng hợp trên mẫu hoặc phân vùng mới nhất: tổng số dòng, tỷ lệ `null`, tỷ lệ giá trị duy nhất (`cardinality`), `min`, `max`, trung bình, độ lệch chuẩn, các phân vị (`p05`, `p50`, `p95`), thời điểm cập nhật cuối (`max(updated_at)`).
  - Chạy **Microsoft Presidio** cục bộ trên một lượng nhỏ mẫu dữ liệu trong bộ nhớ để gắn cờ cột chứa PII (`EMAIL`, `PHONE_NUMBER`, `PERSON`, `CREDIT_CARD`). Các cột bị gắn cờ PII sẽ bị che toàn bộ giá trị mẫu trước khi đóng gói thành JSON gửi cho LLM.
- **Đầu ra**: Bản hồ sơ dữ liệu chuẩn hóa (`DatasetProfile` JSON) kèm ngữ cảnh từ Semantic Layer.

### 3.2. Luồng AI Agent trên LangGraph
Hệ thống tổ chức luồng xử lý dưới dạng đồ thị trạng thái (`StateGraph`) gồm 5 nút chính:
1. **Node `profiler`**: Gọi công cụ Profiling để tạo `DatasetProfile`.
2. **Node `rule_proposer`**: LLM đọc `DatasetProfile`, Semantic Layer và truy vấn **Vector DB** tìm các quy tắc tương tự từng được duyệt hoặc bị từ chối trước đó. LLM xuất ra danh sách quy tắc theo schema JSON cố định gồm 5 nhóm: `uniqueness`, `not_null`, `range`, `format`, `freshness`, kèm mức độ ưu tiên và lý do đề xuất.
3. **Node `hitl_review`**: Sử dụng cơ chế `interrupt` + Checkpointer của LangGraph để tạm dừng quy trình. Trạng thái được lưu vào cơ sở dữ liệu ứng dụng và đẩy lên giao diện Web chờ Data Steward xử lý.
4. **Node `guardrail_and_generate`**: Sau khi Steward phê duyệt (hoặc chỉnh sửa), hệ thống chạy lớp kiểm tra an toàn bằng code, sau đó biên dịch JSON quy tắc thành file YAML của `dbt tests` (hoặc Expectation Suite của Great Expectations).
5. **Node `execute_and_diagnose`**: Thực thi kiểm thử, lưu kết quả lịch sử vào bảng `dq_run_history`, chạy bộ phát hiện bất thường và gọi Agent chẩn đoán nguyên nhân nếu phát hiện lỗi hoặc biến động bất thường.

### 3.3. Lớp Guardrails xác định (Deterministic Guardrails)
Mọi truy vấn SQL sinh ra để kiểm tra dữ liệu đều bắt buộc đi qua 3 cổng kiểm soát viết bằng Python:
1. **Kiểm tra SQL AST (`sqlglot`)**: Phân tích cú pháp SQL để xác nhận câu lệnh hợp lệ và chỉ thuộc loại chỉ đọc (`SELECT`). Từ chối ngay lập tức mọi câu lệnh chứa `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `TRUNCATE` hoặc lệnh gọi hàm hệ thống.
2. **Kiểm tra RBAC/RLS**: Đối chiếu danh sách bảng và cột trích xuất từ AST với bảng cấu hình phân quyền của vai trò đang thao tác.
3. **Ước lượng chi phí quét (Cost Estimation)**: Gọi cơ chế `dry_run` (trên BigQuery) hoặc `EXPLAIN` (trên Postgres/Snowflake). Nếu dung lượng quét ước tính vượt ngưỡng cấu hình (ví dụ `500 MB`), hệ thống chặn thực thi và yêu cầu bổ sung bộ lọc theo cột ngày phân vùng (`WHERE event_date >= ...`).

### 3.4. Phát hiện bất thường (Anomaly Detection) & Chẩn đoán nguyên nhân (Root-Cause)
- **Phát hiện bất thường chuỗi thời gian**: Lưu chỉ số chất lượng hàng ngày (tỷ lệ null, số dòng mới, giá trị trung bình của chỉ số kinh doanh) vào bảng lịch sử. Áp dụng **Z-score** (hoặc Modified Z-score dùng MAD để chống nhiễu) cho các chỉ số đơn lẻ và **Isolation Forest** (`scikit-learn`) cho tổ hợp nhiều chỉ số cùng lúc.
- **Tự động gợi ý ngưỡng tối ưu**: Dựa trên dữ liệu lịch sử và nhãn phản hồi của Steward (cảnh báo đúng vs cảnh báo giả), hệ thống quét dải ngưỡng để tìm điểm tối ưu hóa F1-score và đề xuất điều chỉnh cho Steward.
- **Chẩn đoán nguyên nhân kèm Lineage**: Khi một bảng đích bị cảnh báo bất thường, hệ thống phân tích SQL AST của các job ETL/dbt để dựng đồ thị **Schema Lineage** (bảng A → bảng B → bảng đích). Agent kiểm tra ngược lên các bảng thượng nguồn, lấy số liệu biến động thực tế từ SQL, sau đó tổng hợp thành báo cáo giải thích dễ hiểu với **100% con số khớp với dữ liệu truy vấn**.

### 3.5. Phân quyền Web App (FastAPI + React + Ant Design)

| Chức năng | Vai trò Steward | Vai trò Viewer |
| :--- | :--- | :--- |
| Xem Dashboard tổng quan & điểm chất lượng dữ liệu | Có | Có |
| Xem biểu đồ xu hướng chất lượng theo thời gian | Có | Có |
| Xem chi tiết cảnh báo & báo cáo chẩn đoán nguyên nhân | Có | Có |
| Khởi chạy Agent khảo sát bảng mới | Có | Không |
| Duyệt / Chỉnh sửa / Từ chối rule đề xuất (HITL) | Có | Không |
| Đánh dấu cảnh báo là "Báo giả" (False Positive) để huấn luyện lại | Có | Không |
| Cấu hình lịch chạy & ngưỡng cảnh báo | Có | Không |

## 4. Cấu trúc thư mục dự án gợi ý

```text
data-02-dq-agent/
├── backend/
│   ├── app/
│   │   ├── api/                # Endpoints FastAPI (auth, profiling, rules, runs, alerts)
│   │   ├── agents/             # Đồ thị LangGraph, state, prompts, checkpointer
│   │   ├── guardrails/         # sqlglot AST checker, Presidio PII scanner, RBAC, dry-run
│   │   ├── analytics/          # Z-score, Isolation Forest, Lineage parser, Eval scripts
│   │   ├── connectors/         # Kết nối BigQuery / Snowflake / DuckDB
│   │   ├── runners/            # Sinh & chạy dbt tests / Great Expectations
│   │   └── models/             # Pydantic schemas & ORM models (PostgreSQL)
│   ├── tests/                  # Unit tests cho guardrails, fidelity checker, anomaly
│   └── Dockerfile
├── frontend/                   # React + Ant Design (Dashboard, HITL Queue, Alert Detail)
├── orchestration/              # Airflow DAGs hoặc Dagster assets
├── semantic_layer/             # File YAML định nghĩa chỉ số & mô tả bảng mẫu
├── benchmarks/                 # Script đánh giá trên NAB, Febrl/Splink, Presidio
└── docker-compose.yml
```

## 5. Lộ trình triển khai 8 tuần

### Giai đoạn 1 (Tuần 1–2): Dựng nền tảng dữ liệu & Profiler an toàn
- [ ] Khởi tạo repository, cấu trúc thư mục và môi trường Docker (`docker-compose` với PostgreSQL + Vector DB).
- [ ] Dựng kho dữ liệu thử nghiệm (khuyên dùng **DuckDB** hoặc **PostgreSQL** lúc dev local, sau đó kết nối **BigQuery Sandbox** để test `dry_run`).
- [ ] Tạo bộ dữ liệu doanh nghiệp giả lập (gồm 5–10 bảng có quan hệ với nhau như `orders`, `customers`, `payments`, `fact_revenue`) và chủ động tiêm các lỗi: null, trùng khóa chính, giá trị âm, sai định dạng email/ngày tháng, dữ liệu trễ.
- [ ] Viết file `semantic_layer.yaml` định nghĩa tên cột viết tắt và công thức chỉ số.
- [ ] Xây dựng công cụ `Profiler` chỉ xuất metadata và tích hợp **Microsoft Presidio** để phát hiện và ẩn mẫu dữ liệu PII.

### Giai đoạn 2 (Tuần 3–4): Hoàn thiện MVP Agent, HITL & Web Deploy (Đạt mức Cơ bản)
- [ ] Xây dựng đồ thị **LangGraph** gồm 4 nút đầu tiên: `profiler` → `rule_proposer` → `hitl_review` (tạm dừng) → `test_generator`.
- [ ] Cài đặt lớp **Guardrails** (`sqlglot` kiểm tra AST chỉ cho phép `SELECT`, kiểm tra RBAC theo vai trò, ước lượng chi phí quét).
- [ ] Xây dựng bộ sinh và chạy test tự động bằng **dbt tests** hoặc **Great Expectations**, lưu lịch sử kết quả vào database.
- [ ] Phát triển API bằng **FastAPI** hỗ trợ đăng nhập phân quyền 2 vai trò (`Steward` và `Viewer`).
- [ ] Xây dựng giao diện **React + Ant Design**: danh sách bảng, màn hình HITL duyệt/sửa rule, trang kết quả chạy test và danh sách cảnh báo.
- [ ] Đóng gói **Docker** và triển khai bản MVP lên **Google Cloud Run**.

### Giai đoạn 3 (Tuần 5–6): Anomaly ML, Lập lịch & Chẩn đoán nguyên nhân
- [ ] Tích hợp **Airflow** hoặc **Dagster** để tự động hóa lịch chạy bộ kiểm thử theo ngày/giờ và giới hạn tài nguyên.
- [ ] Xây dựng mô-đun phát hiện bất thường dùng `scikit-learn` (**Z-score** cho chỉ số đơn biến và **Isolation Forest** cho đa biến).
- [ ] Tích hợp **Vector DB** lưu trữ lịch sử rule đã duyệt/từ chối và các cảnh báo bị Steward gắn nhãn "báo giả" (false positive), bổ sung vào ngữ cảnh truy xuất cho `rule_proposer`.
- [ ] Viết bộ phân tích **SQL AST** (`sqlglot`) để tự động trích xuất đồ thị **Schema Lineage** giữa các bảng.
- [ ] Xây dựng **Root-Cause Agent** đọc đồ thị Lineage + số liệu SQL thực tế để sinh báo cáo giải thích nguyên nhân biến động, kèm bài kiểm tra tự động đảm bảo khớp 100% số liệu.

### Giai đoạn 4 (Tuần 7–8): Đánh giá trên Benchmark thực tế & Hoàn thiện Nâng cao
- [ ] Chạy thử nghiệm và đo lường mô-đun phát hiện bất thường trên bộ **NAB (Numenta Anomaly Benchmark)**, tính Precision, Recall và F1-score.
- [ ] Bổ sung tính năng tự động đề xuất ngưỡng tối ưu dựa trên lịch sử cảnh báo và phản hồi của Steward.
- [ ] Tích hợp kiểm thử đối sánh thực thể / phát hiện bản ghi trùng lặp trên bộ **Febrl/Splink** và đánh giá độ chính xác nhận diện PII trên **Microsoft Presidio**.
- [ ] Nâng cấp Dashboard với biểu đồ xu hướng chất lượng dữ liệu theo thời gian (Data Quality Score trend) và sơ đồ Lineage trực quan.
- [ ] Hoàn thiện tài liệu hướng dẫn cài đặt, kịch bản demo và báo cáo kết quả đánh giá (Evaluation Report).

## 6. Bộ tiêu chí đánh giá & Nghiệm thu (Evaluation)

| Hạng mục đánh giá | Bộ dữ liệu / Cách kiểm thử | Chỉ số đo lường | Mục tiêu kỳ vọng |
| :--- | :--- | :--- | :--- |
| Phát hiện bất thường chuỗi thời gian | NAB (Numenta Anomaly Benchmark) + dữ liệu tiêm lỗi | Precision, Recall, F1-score, False Positive Rate | Giảm rõ rệt cảnh báo giả sau khi áp dụng ngưỡng tối ưu & feedback |
| Đối sánh thực thể & Trùng lặp | Febrl / Splink | Precision, Recall, F1-score | Phát hiện chính xác bản ghi trùng lặp ngữ nghĩa |
| Nhận diện PII & Bảo mật | Bộ mẫu Microsoft Presidio + log request gửi LLM | Recall nhận diện PII & Tỷ lệ rò rỉ PII | 0% dữ liệu PII thô xuất hiện trong prompt gửi LLM |
| An toàn truy vấn (Guardrails) | Bộ test các câu SQL độc hại / vượt quyền / vượt chi phí | Guardrail Block Rate | 100% truy vấn vi phạm bị chặn trước khi thực thi |
| Độ trung thực diễn giải | So sánh tự động số liệu trong văn bản LLM với JSON SQL | Number Fidelity Rate | 100% con số trong báo cáo khớp kết quả truy vấn |

## 7. Lưu ý thực chiến khi bắt tay vào làm

1. **Ưu tiên chạy thông luồng trước khi tối ưu mô hình**: Trong 4 tuần đầu, hãy tập trung hoàn thành trọn vẹn vòng lặp cơ bản (Profile → Đề xuất → Duyệt HITL → Chạy test → Hiển thị Dashboard) trên 3–5 bảng dữ liệu sạch sẽ trước khi ghép thêm ML phức tạp.
2. **Tối ưu chi phí kho dữ liệu khi phát triển**: Dùng DuckDB hoặc PostgreSQL chạy trong Docker ở giai đoạn phát triển để không tốn phí cloud; khi chuyển sang BigQuery để kiểm thử tính năng `dry_run` và demo, tận dụng hạn mức miễn phí của BigQuery Sandbox.
3. **Tách rõ dữ liệu kiểm thử khỏi prompt**: Luôn định nghĩa sẵn cấu trúc đầu ra (Structured Output / JSON Schema) cho LLM khi đề xuất rule và viết báo cáo nguyên nhân để tránh lỗi phân tích cú pháp ở tầng Backend.
