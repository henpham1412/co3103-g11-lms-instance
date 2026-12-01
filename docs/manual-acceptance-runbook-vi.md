# Hướng dẫn Kiểm thử Chấp nhận Thủ công (Windows + Docker Desktop)

Tài liệu này hướng dẫn chạy toàn bộ hệ thống CO3103 G11 trên máy Windows (Docker Desktop) và kiểm thử chấp nhận thủ công từng luồng nghiệp vụ, bảo mật và tính bền vững dữ liệu.

> **Phạm vi đã xác minh:** Toàn bộ kiểm thử tự động (Docker Compose, seeding idempotency, 67/67 HTTP E2E, 17/17 Playwright/Chromium browser E2E, persistence) đã được chạy xác minh trên môi trường **Linux Docker Engine**. Kiểm thử chấp nhận sạch trên **Windows + Docker Desktop** là bước xác nhận tiếp theo của người dùng theo hướng dẫn này.

## 1. Yêu cầu môi trường trên Windows

1. **Docker Desktop for Windows** (đã bật WSL 2 backend, Docker Compose v2 hoạt động).
2. **Git for Windows (Git Bash)** hoặc **WSL 2 (Ubuntu)** — cung cấp `bash` và `openssl`.
3. **Python 3.10+** trên `PATH` (`python3` hoặc `python`; chỉ dùng thư viện chuẩn, **không** cần `pip install`). Các script `.sh` đã tự dò `python3` / `python` và bật sẵn `MSYS_NO_PATHCONV=1`, còn `.gitattributes` đã ghim chuẩn dòng LF (`eol=lf`) cho `*.sh`, `*.py`, `.env.docker.example`.
4. **Trình duyệt hiện đại** (Chrome / Edge / Firefox) và mở sẵn DevTools (`F12`) khi kiểm tra mạng/console.

## 2. Phiên bản mã nguồn (Nhánh & PR kiểm thử)

Clone hoặc checkout cả 3 kho mã nguồn nằm **cùng một thư mục cha** (ví dụ `C:\projects\co3103-g11\`):

| Kho mã nguồn | Nhánh | PR | Nội dung chính |
| :--- | :--- | :--- | :--- |
| `co3103-g11-central-identity` | `feat/ops-1-docker-integration` | PR #11 | Dockerfile JDK/JRE 25 + mirror tùy chọn + SHA-256 wrapper |
| `co3103-g11-frontend` | `feat/ops-1-docker-integration` | PR #28 | Nginx unprivileged + dynamic DNS + security headers, sửa tải PDF `/lms/api/v1`, sửa P1 `ClassActivityPage`, sửa P3 modal `Add Question` |
| `co3103-g11-lms-instance` | `feat/ops-1-docker-integration` | PR #44 | `docker-compose.yml`, Dockerfile (`ffmpeg`, healthcheck `401`), `.gitattributes`/`.dockerignore`, scripts seed/E2E/persistence an toàn, docs |

```bash
# Kiểm tra nhanh nhánh & commit mới nhất trên cả 3 repo (trong thư mục cha)
for r in co3103-g11-central-identity co3103-g11-lms-instance co3103-g11-frontend; do
  echo "== $r"
  git -C "$r" fetch origin
  git -C "$r" checkout feat/ops-1-docker-integration
  git -C "$r" pull --ff-only origin feat/ops-1-docker-integration
  git -C "$r" log --oneline -1
done
```

## 3. Khởi tạo môi trường, khởi động Docker và nạp dữ liệu Demo

Chạy trong **Git Bash** (hoặc WSL) tại thư mục `co3103-g11-lms-instance`:

```bash
# 1. Tạo .env.docker và cặp khóa JWT/recovery trong ./secrets/ (an toàn, không ghi đè nếu đã có)
./scripts/init-docker-env.sh

# 2. Build và khởi động toàn bộ 5 container
docker compose --env-file .env.docker up -d --build

# 3. Chờ đến khi cả 5 container đều báo (healthy)
docker compose --env-file .env.docker ps
```

> Nếu build Java gặp lỗi `HTTP 429` từ Maven Central, thêm 2 dòng sau vào `.env.docker` rồi chạy lại bước 2:
> ```dotenv
> MVNW_REPOURL=https://maven-central.storage-download.googleapis.com/maven2
> MAVEN_MIRROR_URL=https://maven-central.storage-download.googleapis.com/maven2
> ```

```bash
# 4. Nạp dữ liệu demo (opt-in, idempotent, có chốt chặn chống seed nhầm production)
python scripts/seed-demo.py --confirm-demo-seed
# (hoặc dùng python3 nếu hệ thống dùng tên lệnh python3)
```

Truy cập ứng dụng tại: **http://localhost:3000** (chỉ duy nhất cổng Nginx `127.0.0.1:3000` được mở ra máy host; DB và 2 backend chỉ chạy trong mạng nội bộ Docker).

## 4. Danh sách tài khoản Demo & Trạng thái khởi điểm

Mật khẩu chung cho toàn bộ tài khoản demo: **`Demo@12345`** *(chỉ dùng cho môi trường demo cục bộ)*.

| Email | Vai trò LMS | Trạng thái | Ngữ cảnh demo sẵn có |
| :--- | :--- | :--- | :--- |
| `admin1@demo.lms.test` | `ADMINISTRATOR` | `ACTIVE` | Admin khởi tạo qua Bootstrap CLI |
| `admin2@demo.lms.test` | `ADMINISTRATOR` | `ACTIVE` | Admin thứ hai (phục vụ test bảo vệ Admin hoạt động cuối cùng) |
| `tutor1@demo.lms.test` | `TUTOR` | `ACTIVE` | Chủ lớp `DEMO101` (Ready-to-Demo) và `ARCH001` (Archived) |
| `tutor2@demo.lms.test` | `TUTOR` | `ACTIVE` | Chủ lớp `FRESH201` (Fresh Journey, `APPROVAL_REQUIRED`) |
| `student1@demo.lms.test` | `STUDENT` | `ACTIVE` | Thành viên `DEMO101`, hoàn thành 3/3 bài học, Quiz 1 đạt `100%`, Assignment 1 đã chấm `9.0` (`Great work!`), Adaptive Learning gợi ý `Quiz 2` (`Next learning activity`) |
| `student2@demo.lms.test` | `STUDENT` | `ACTIVE` | Thành viên `DEMO101`, hoàn thành 3/3 bài học, Quiz 1 đạt `0%`, Assignment 1 đã nộp chờ chấm, bị từ chối lớp `FRESH201`, Adaptive Learning gợi ý `Quiz 1` (`Additional practice`, `Control Flow: Weak`, `Variables and Types: Weak`) |
| `student3@demo.lms.test` | `STUDENT` | `ACTIVE` | **Fresh Journey**: chưa tham gia lớp nào, chưa có tiến độ |
| `student4@demo.lms.test` | `STUDENT` | `ACTIVE` | Đang có yêu cầu `PENDING` vào lớp `FRESH201` |
| `student5@demo.lms.test` | `STUDENT` | `SUSPENDED` | Tài khoản bị khóa trên LMS (dùng để kiểm thử từ chối `403`) |

### Lớp học demo sẵn có
- **`DEMO101` — Ready-to-Demo: Java Fundamentals** (`OPEN`, `ACTIVE`, Tutor Alice):
  - 2 chương, 3 bài học (`Variables and Types`, `Control Flow`, `Classes and Objects`), 5 tài liệu gồm TEXT, 2 file PDF thật đã upload, và URL.
  - 3 Quiz tạo qua production API:
    - `Quiz 1 - Types (published, has attempts)` — đã có bài làm của `student1` (100%) và `student2` (0%), đang ở trạng thái khóa chỉnh sửa hạn chế.
    - `Quiz 2 - Objects (published, no attempts)` — đã xuất bản, chưa có bài làm.
    - `Quiz 3 - Draft (hidden, empty)` — bản nháp ẩn chưa có câu hỏi.
  - 1 Assignment (`Assignment 1 - Loops`) có file đề PDF đính kèm (`assignment-brief.pdf`), 2 bài nộp (`student1` đã chấm `9.0`, `student2` chờ chấm).
  - 3 Skill Topics có quan hệ tiên quyết (`Variables and Types` -> `Control Flow` -> `Object-Oriented Design`).
  - Thảo luận, phản hồi, và 2 Content Report (1 `RESOLVED`, 1 `PENDING`).
- **`FRESH201` — Fresh Journey: Web Basics** (`APPROVAL_REQUIRED`, `ACTIVE`, Tutor Bob): có yêu cầu chờ duyệt của `student4`.
- **`ARCH001` — Archived: Legacy Course** (`ARCHIVED`, Tutor Alice): chỉ đọc, mọi thao tác ghi đều bị chặn `409`.

## 5. Kịch bản Kiểm thử Chấp nhận Thủ công trên Giao diện

### Kịch bản A — Tutor tạo, chỉnh sửa và xuất bản Quiz (Xác minh DEFECT-01, DEFECT-02 & sửa P3)
1. Đăng nhập bằng `tutor1@demo.lms.test` / `Demo@12345` tại `/login`.
2. Vào **Classes** (`/tutor/classes`) -> chọn `DEMO101` -> **Content Management** (`/tutor/classes/<DEMO101>/content`).
3. Tại bài học `Control Flow`, tạo mới Quiz (hoặc mở `Quiz 3 - Draft (hidden, empty)`):
   - Nhập Title, Time limit, Attempts allowed, Deadline, giữ trạng thái **Hidden** -> bấm **Create Quiz**.
   - **Kết quả kỳ vọng:** Toast `Quiz created. Add questions before publishing.`, chuyển sang **Quiz Editor** (`/tutor/classes/<id>/content/quiz/<activityId>`) với tab `Questions (0)`.
4. Chuyển sang tab **Questions** -> bấm **Add Question**:
   - Tạo câu hỏi 1 (`MCQ_SINGLE`), bật công tắc `Correct` cho đáp án đầu tiên -> **Save Question**.
   - Bấm **Add Question** ngay lập tức cho câu hỏi 2 -> **Kết quả kỳ vọng (xác minh sửa P3):** cả hai công tắc `Correct` đều khởi tạo ở trạng thái **tắt** (không giữ trạng thái từ câu hỏi 1). Chọn đáp án 2 là đúng -> **Save Question** -> hiển thị `Questions (2)`.
5. Bấm **Edit** câu hỏi 2 -> sửa nội dung -> **Save Question** -> xác nhận cập nhật.
6. Bấm **Delete** câu hỏi 2 -> xác nhận -> danh sách còn `Questions (1)`.
7. Nhấn **F5 (Hard Reload)** ngay tại URL `/tutor/classes/<id>/content/quiz/<activityId>`:
   - **Kết quả kỳ vọng:** Nginx trả về SPA (`200`), tải lại đầy đủ metadata + `Questions (1)` (không bị 404 hay mất dữ liệu).
8. Chuyển sang tab **Settings** -> bật **Visibility = Published** -> **Save Settings** -> F5 lại xác nhận trạng thái **Published** vẫn giữ nguyên.
9. Mở `Quiz 1 - Types (published, has attempts)`:
   - **Kết quả kỳ vọng:** Hiện cảnh báo màu vàng `This quiz is locked for restricted edits because students have attempted it.`, nút `Add Question` bị vô hiệu hóa; tab **Attempts** hiển thị bài làm của `student1` (100%) và `student2` (0%).

### Kịch bản B — Hành trình Học viên, tải PDF, Quiz, Assignment & Adaptive Learning (Xác minh sửa P1)
1. Đăng xuất và đăng nhập bằng `student1@demo.lms.test`.
2. Mở `/classes` -> vào `DEMO101` -> mở bài học **Variables and Types**:
   - Xác nhận hiển thị tài liệu dạng Text, PDF (`Variables - slides (PDF)`) và URL.
   - Bấm **Download material** trên tài liệu PDF -> **Kết quả kỳ vọng:** Trình duyệt tải về file PDF hợp lệ, DevTools Network ghi nhận `GET /lms/api/v1/materials/files/<uuid>.pdf` trả `200 OK`.
3. Mở bài học **Classes and Objects** -> bấm vào `Quiz 2 - Objects (published, no attempts)`:
   - **Kết quả kỳ vọng (xác minh sửa P1):** Trang **Quiz overview** hiển thị bình thường với nút **Attempt quiz** (không còn lỗi `This activity is not available in the lesson.`).
   - Bấm **Attempt quiz** -> chọn đáp án `Creates an object` -> bấm **Finish attempt…** -> xác nhận **Submit** -> hiển thị điểm `100%` / `Passed`.
4. Mở bài học **Control Flow** -> bấm vào `Assignment 1 - Loops`:
   - **Kết quả kỳ vọng (xác minh sửa P1):** Trang **Assignment** mở được đầy đủ đề bài, tải được file đính kèm `assignment-brief.pdf`, hiển thị bài nộp đã chấm `9.0` và nhận xét `Great work!`.
5. Vào **Learning progress** (`/classes/<DEMO101>/progress`) khi đăng nhập bằng `student2@demo.lms.test`:
   - **Kết quả kỳ vọng (Adaptive Learning — trường hợp yếu):** Hiển thị thẻ **Recommended next Quiz** gợi ý **`Quiz 1 - Types (published, has attempts)`**, nhãn **`Additional practice`**, kèm mức độ kỹ năng **`Control Flow: Weak`** và **`Variables and Types: Weak`**.
   - *(Ghi chú: Bạn cũng có thể thử nộp lại bài hoặc dùng Tutor Alice mở trang chấm điểm `Assignment 1 - Loops` để chấm bài nộp đang ở trạng thái `Needs grading` của `student2`.)*
6. *(Nên chạy sau cùng để không làm thay đổi trạng thái Fresh Journey ban đầu)* Đăng nhập bằng `student3@demo.lms.test` -> vào `/classes` -> tham gia `DEMO101` (`OPEN`, vào ngay) và gửi yêu cầu tham gia `FRESH201` (`APPROVAL_REQUIRED` -> `PENDING`).

### Kịch bản C — Quản trị viên (Administrator)
1. Đăng nhập bằng `admin1@demo.lms.test`.
2. Kiểm tra lần lượt các màn hình:
   - `/admin/users`: thấy đầy đủ 9 tài khoản, thử tìm kiếm theo tên/email, lọc theo vai trò `TUTOR` / trạng thái `SUSPENDED`.
   - `/admin/content-reports`: thấy 2 báo cáo nội dung (`RESOLVED` và `PENDING`).
   - `/admin/reports`: xem báo cáo Enrollment / Completion / Assessment.
   - `/admin/audit-logs`: xác nhận có nhật ký kiểm toán các thao tác phân quyền & duyệt báo cáo.

### Kịch bản D — Bảo mật & Kiểm thử tự động HTTP (QA-1 / QA-2)
1. Thử đăng nhập bằng `student5@demo.lms.test` (`SUSPENDED`) -> **Kết quả kỳ vọng:** Bị từ chối truy cập không gian LMS (`403`), không vào được danh sách lớp.
2. Mở tab ẩn danh và truy cập trực tiếp `http://localhost:3000/lms/api/v1/classes` -> trả về JSON `401`.
3. Chạy bộ kiểm thử E2E & bảo mật tự động qua HTTP thật (dùng lớp dùng một lần `QAE2E-<timestamp>`, **không** làm thay đổi dữ liệu `DEMO101`):
   ```bash
   python scripts/verify-e2e.py
   ```
   **Kết quả kỳ vọng:** `67/67 checks passed` (bao gồm đăng ký + từ chối LMS-2, Quiz, Assignment + chấm điểm, kiểm chứng nội dung Adaptive Learning, và từ chối `401` đối với **expired RS256 JWT**).

### Kịch bản E — Kiểm tra tính bền vững dữ liệu (Restart & Recreate)
Chạy script kiểm thử tự động:
```bash
./scripts/verify-persistence.sh
```
**Kết quả kỳ vọng:** Cả 2 pha (`restart` và `recreate` không xóa volume) đều `PASS`: số dòng DB, **giá trị nghiệp vụ đã lưu (`--fingerprint`)**, JWKS, JWT đã cấp trước đó, checksum file PDF tài liệu, checksum file PDF bài nộp và recovery key đều giữ nguyên 100%.

## 6. Danh sách ảnh chụp màn hình cần lưu làm minh chứng

- [ ] Output lệnh `docker compose --env-file .env.docker ps` (5/5 container `healthy`).
- [ ] Màn hình Tutor **Quiz Editor** sau khi tạo Quiz, thêm 2 câu hỏi liên tiếp và F5 thành công.
- [ ] Màn hình Tutor **Quiz Editor** của `Quiz 1` hiển thị banner khóa chỉnh sửa + tab **Attempts**.
- [ ] Màn hình Học viên tải thành công file PDF (`200 OK` trong DevTools Network), hoàn thành **Quiz 2** đạt `100%`, và mở **Assignment 1**.
- [ ] Màn hình `/classes/<DEMO101>/progress` của `student2` hiển thị thẻ **Recommended next Quiz** (`Quiz 1`, `Additional practice`, `Control Flow: Weak`, `Variables and Types: Weak`).
- [ ] Màn hình Admin `/admin/users`, `/admin/content-reports`, `/admin/reports`, `/admin/audit-logs`.
- [ ] Màn hình từ chối tài khoản `student5@demo.lms.test` (`SUSPENDED`).
- [ ] Output chạy thành công `scripts/verify-e2e.py` (`67/67`) và `scripts/verify-persistence.sh`.

## 7. Xử lý sự cố thường gặp

- **Cổng `3000` đang bị chiếm trên Windows:** Đổi `FRONTEND_PORT=3001`, `PUBLIC_ORIGIN=http://localhost:3001`, và `APP_RESET_PASSWORD_BASE_URL=http://localhost:3001/reset-password` trong `.env.docker`, sau đó chạy `docker compose --env-file .env.docker up -d --build frontend` và chạy lại `python scripts/seed-demo.py --confirm-demo-seed` (các script tự động đọc `PUBLIC_ORIGIN` mới từ `.env.docker` và cập nhật `redirect_uris` cho client LMS).
- **Container `lms-instance` khởi động lâu (>60s):** Máy Windows ít RAM có thể cần đợi thêm 15–30s; kiểm tra bằng `docker compose --env-file .env.docker logs -f lms-instance`.
- **Lỗi `Permission denied` khi chạy script `.sh`:** Chạy `chmod +x scripts/*.sh` hoặc gọi qua `bash scripts/init-docker-env.sh`.

## 8. Tắt hệ thống an toàn

- **Tắt và GIỮ toàn bộ dữ liệu + khóa ký JWT (khuyên dùng):**
  ```bash
  docker compose --env-file .env.docker down
  ```
- **Xóa sạch toàn bộ dữ liệu demo để làm lại từ đầu (CHỈ dùng cho môi trường demo):**
  ```bash
  docker compose --env-file .env.docker down -v
  ```
