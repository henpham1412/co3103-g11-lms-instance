# Hướng dẫn Kiểm thử Chấp nhận Thủ công (Windows + Docker Desktop)

Tài liệu này hướng dẫn chạy toàn bộ hệ thống CO3103 G11 trên máy Windows (Docker Desktop) và kiểm thử chấp nhận thủ công từng luồng nghiệp vụ, bảo mật và tính bền vững dữ liệu.

## 1. Yêu cầu môi trường trên Windows

1. **Docker Desktop for Windows** (đã bật WSL 2 backend, Docker Compose v2 hoạt động).
2. **Git for Windows (Git Bash)** hoặc **WSL 2 (Ubuntu)** — cung cấp `bash` và `openssl`.
3. **Python 3.10+** trên `PATH` (`python3` hoặc `python`; chỉ dùng thư viện chuẩn, **không** cần `pip install`).
4. **Trình duyệt hiện đại** (Chrome / Edge / Firefox) và mở sẵn DevTools (`F12`) khi kiểm tra mạng/console.

> **Lưu ý Git Bash trên Windows:** Khi chạy lệnh `docker compose exec ...` có đường dẫn Unix trong Git Bash, thêm `MSYS_NO_PATHCONV=1` nếu gặp lỗi chuyển đổi đường dẫn.

## 2. Phiên bản mã nguồn (Nhánh kiểm thử)

Clone hoặc checkout cả 3 kho mã nguồn nằm **cùng một thư mục cha** (ví dụ `C:\projects\co3103-g11\`):

| Kho mã nguồn | Nhánh | Ghi chú |
| :--- | :--- | :--- |
| `co3103-g11-central-identity` | `feat/ops-1-docker-integration` | Dockerfile JDK/JRE 25 + mirror tùy chọn |
| `co3103-g11-lms-instance` | `feat/ops-1-docker-integration` | `docker-compose.yml`, Dockerfile (+ `ffmpeg`), scripts seed/verify, docs |
| `co3103-g11-frontend` | `feat/ops-1-docker-integration` | Dockerfile Nginx unprivileged, `nginx.conf` dynamic DNS, sửa tải PDF với prefix `/lms/api/v1` |

```bash
# Kiểm tra nhanh nhánh & commit trên cả 3 repo (trong thư mục cha)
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
# 4. Nạp dữ liệu demo (opt-in, idempotent - chạy lại nhiều lần không trùng dữ liệu)
python3 scripts/seed-demo.py --confirm-demo-seed
```

Truy cập ứng dụng tại: **http://localhost:3000** (chỉ duy nhất cổng Nginx `127.0.0.1:3000` được mở ra máy host; DB và 2 backend chỉ chạy trong mạng nội bộ Docker).

## 4. Danh sách tài khoản Demo & Trạng thái khởi điểm

Mật khẩu chung cho toàn bộ tài khoản demo: **`Demo@12345`**

| Email | Vai trò LMS | Trạng thái | Ngữ cảnh demo sẵn có |
| :--- | :--- | :--- | :--- |
| `admin1@demo.lms.test` | `ADMINISTRATOR` | `ACTIVE` | Admin khởi tạo qua Bootstrap CLI |
| `admin2@demo.lms.test` | `ADMINISTRATOR` | `ACTIVE` | Admin thứ hai (phục vụ test không khóa Admin cuối cùng) |
| `tutor1@demo.lms.test` | `TUTOR` | `ACTIVE` | Chủ lớp `DEMO101` (Ready-to-Demo) và `ARCH001` (Archived) |
| `tutor2@demo.lms.test` | `TUTOR` | `ACTIVE` | Chủ lớp `FRESH201` (Fresh Journey, `APPROVAL_REQUIRED`) |
| `student1@demo.lms.test` | `STUDENT` | `ACTIVE` | Thành viên `DEMO101`, đã làm Quiz 1 (100 điểm), đã nộp Assignment 1 (được chấm 9.0) |
| `student2@demo.lms.test` | `STUDENT` | `ACTIVE` | Thành viên `DEMO101`, Quiz 1 đạt 0 điểm (kích hoạt gợi ý Adaptive Learning), đã nộp Assignment 1 (chưa chấm), bị từ chối lớp `FRESH201` |
| `student3@demo.lms.test` | `STUDENT` | `ACTIVE` | **Fresh Journey**: chưa tham gia lớp nào, chưa có tiến độ |
| `student4@demo.lms.test` | `STUDENT` | `ACTIVE` | Đang có yêu cầu `PENDING` vào lớp `FRESH201` |
| `student5@demo.lms.test` | `STUDENT` | `SUSPENDED` | Tài khoản bị khóa trên LMS (dùng để kiểm thử từ chối `403`) |

### Lớp học demo sẵn có
- **`DEMO101` — Ready-to-Demo: Java Fundamentals** (`OPEN`, `ACTIVE`, Tutor Alice):
  - 2 chương, 3 bài học (`Variables and Types`, `Control Flow`, `Classes and Objects`), 5 tài liệu gồm TEXT, 2 file PDF thật đã upload, và URL.
  - 3 Quiz tạo qua production API:
    - `Quiz 1 - Types (published, has attempts)` — đã có bài làm của `student1` và `student2` (đang bị khóa chỉnh sửa hạn chế).
    - `Quiz 2 - Objects (published, no attempts)` — đã xuất bản, chưa có bài làm.
    - `Quiz 3 - Draft (hidden, empty)` — bản nháp ẩn chưa có câu hỏi.
  - 1 Assignment (`Assignment 1 - Loops`) có file đề PDF đính kèm, 2 bài nộp (`student1` đã chấm `9.0`, `student2` chờ chấm).
  - 3 Skill Topics có quan hệ tiên quyết (`Variables and Types` -> `Control Flow` -> `Object-Oriented Design`).
  - Thảo luận, phản hồi, và 2 Content Report (1 `RESOLVED`, 1 `PENDING`).
- **`FRESH201` — Fresh Journey: Web Basics** (`APPROVAL_REQUIRED`, `ACTIVE`, Tutor Bob): có yêu cầu chờ duyệt của `student4`.
- **`ARCH001` — Archived: Legacy Course** (`ARCHIVED`, Tutor Alice): chỉ đọc, mọi thao tác ghi đều bị chặn `409`.

## 5. Kịch bản Kiểm thử Chấp nhận Thủ công trên Giao diện

### Kịch bản A — Tutor tạo, chỉnh sửa và xuất bản Quiz (Xác minh DEFECT-01 & DEFECT-02)
1. Đăng nhập bằng `tutor1@demo.lms.test` / `Demo@12345` tại `/login`.
2. Vào **Classes** (`/tutor/classes`) -> chọn `DEMO101` -> **Content Management** (`/tutor/classes/<DEMO101>/content`).
3. Mở bài học `Control Flow` -> tạo mới Quiz (hoặc mở `Quiz 3 - Draft (hidden, empty)`):
   - Nhập Title, Time limit, Attempts allowed, Deadline, giữ trạng thái **Hidden** -> bấm **Create Quiz**.
   - **Kết quả kỳ vọng:** Toast `Quiz created. Add questions before publishing.`, chuyển sang màn hình **Quiz Editor** (`/tutor/classes/<id>/content/quiz/<activityId>`) với tab `Questions (0)`.
4. Chuyển sang tab **Questions** -> bấm **Add Question**:
   - Tạo câu hỏi `MCQ_SINGLE`, nhập 2 đáp án, bật công tắc `Correct` cho 1 đáp án -> **Save Question**.
   - Tạo thêm câu hỏi thứ 2 -> kiểm tra cả 2 câu hỏi hiện trong danh sách.
   - *(Lưu ý UX đã ghi nhận)*: Khi mở modal Add Question lần 2 liên tiếp, kiểm tra kỹ công tắc `Correct` của đáp án đầu tiên trước khi lưu.
5. Bấm **Edit** câu hỏi thứ 2 -> sửa nội dung -> **Save Question** -> xác nhận nội dung mới được lưu.
6. Bấm **Delete** câu hỏi thứ 2 -> xác nhận -> danh sách còn `Questions (1)`.
7. Nhấn **F5 (Hard Reload)** ngay tại URL `/tutor/classes/<id>/content/quiz/<activityId>`:
   - **Kết quả kỳ vọng:** Nginx trả về SPA (`200`), giao diện tải lại đầy đủ metadata + danh sách `Questions (1)` (không bị 404 hay rỗng).
8. Chuyển sang tab **Settings** -> bật **Visibility = Published** -> **Save Settings** -> F5 lại xác nhận trạng thái **Published** vẫn giữ nguyên.
9. Mở `Quiz 1 - Types (published, has attempts)`:
   - **Kết quả kỳ vọng:** Hiện cảnh báo màu vàng `This quiz is locked for restricted edits because students have attempted it.`, nút `Add Question` và `Delete` bị vô hiệu hóa; tab **Attempts** hiển thị bài làm của `student1` (100%) và `student2` (0%).

### Kịch bản B — Hành trình Học viên, tải PDF bảo vệ & Adaptive Learning
1. Đăng xuất và đăng nhập bằng `student1@demo.lms.test`.
2. Mở `/classes` -> vào `DEMO101` -> mở bài học **Variables and Types**:
   - Xác nhận hiển thị tài liệu dạng Text, PDF (`Variables - slides (PDF)`) và URL.
   - Bấm **Download material** trên tài liệu PDF -> **Kết quả kỳ vọng:** Trình duyệt tải về file PDF hợp lệ, mở được bằng trình đọc PDF, Network Tab ghi nhận `GET /lms/api/v1/materials/files/<uuid>.pdf` trả `200 OK`.
3. Vào **Learning progress** (`/classes/<DEMO101>/progress`) -> kiểm tra tiến độ bài học và mục thảo luận (`/classes/<DEMO101>/discussions`).
4. Đăng nhập bằng `student2@demo.lms.test` -> vào `/classes/<DEMO101>/progress` để xem điểm yếu/gợi ý Adaptive Learning (vì `student2` đạt 0 điểm Quiz 1).
5. Đăng nhập bằng `student3@demo.lms.test` (Fresh Journey) -> vào `/classes` -> tham gia `DEMO101` (OPEN, vào ngay) và gửi yêu cầu tham gia `FRESH201` (APPROVAL_REQUIRED -> `PENDING`).

> **Lưu ý về lỗi ứng dụng sẵn có trên `main` (không thuộc phạm vi OPS-1/Docker):**
> Khi Học viên bấm link `Take quiz` hoặc mở trực tiếp `/classes/:classId/lessons/:lessonId/activities/:activityId` trên UI hiện tại, màn hình có thể báo `Could not load activity: This activity is not available in the lesson.` do `ClassActivityPage.tsx` gọi `GET /api/v1/lessons/{lessonId}` (endpoint này không trả về mảng `activities`, mảng này nằm trong `GET /api/v1/classes/{classId}/outline`). Luồng làm bài Quiz ở tầng backend API đã được xác minh đầy đủ qua `scripts/verify-e2e.py`. Lỗi UI này đã được báo cáo riêng trong báo cáo cuối cùng để xử lý ở một PR sửa lỗi riêng.

### Kịch bản C — Quản trị viên (Administrator)
1. Đăng nhập bằng `admin1@demo.lms.test`.
2. Kiểm tra lần lượt các màn hình:
   - `/admin/users`: thấy đầy đủ 9 tài khoản, thử tìm kiếm theo tên/email, lọc theo vai trò `TUTOR` / trạng thái `SUSPENDED`.
   - `/admin/content-reports`: thấy 2 báo cáo nội dung (`RESOLVED` và `PENDING`).
   - `/admin/reports`: xem báo cáo Enrollment / Completion / Assessment.
   - `/admin/audit-logs`: xác nhận có nhật ký kiểm toán các thao tác phân quyền & duyệt báo cáo.

### Kịch bản D — Bảo mật & Tài khoản bị khóa
1. Thử đăng nhập bằng `student5@demo.lms.test` (`SUSPENDED`) -> **Kết quả kỳ vọng:** Bị từ chối truy cập không gian LMS (`403`), không vào được danh sách lớp.
2. Mở tab ẩn danh (không đăng nhập) và truy cập trực tiếp `http://localhost:3000/lms/api/v1/classes` -> trả về JSON `401`.
3. Chạy bộ kiểm thử bảo mật & E2E tự động (HTTP thật qua Nginx):
   ```bash
   python3 scripts/verify-e2e.py
   ```
   **Kết quả kỳ vọng:** `52/52 checks passed`.

### Kịch bản E — Kiểm tra tính bền vững dữ liệu (Restart & Recreate)
Chạy script kiểm thử tự động:
```bash
./scripts/verify-persistence.sh
```
**Kết quả kỳ vọng:** Cả 2 pha (`restart` và `recreate` không xóa volume) đều `PASS`: số dòng DB, JWKS, JWT đã cấp trước đó, checksum file PDF tài liệu, checksum file PDF bài nộp và recovery key đều giữ nguyên 100%.

## 6. Danh sách ảnh chụp màn hình cần lưu làm minh chứng

- [ ] Output lệnh `docker compose --env-file .env.docker ps` (5/5 container `healthy`).
- [ ] Màn hình Tutor **Quiz Editor** sau khi tạo Quiz, thêm câu hỏi và F5 thành công.
- [ ] Màn hình Tutor **Quiz Editor** của `Quiz 1` hiển thị banner khóa chỉnh sửa sau khi có bài làm + tab **Attempts**.
- [ ] Màn hình Học viên mở bài học `Variables and Types` và tải thành công file PDF (`200 OK` trong DevTools Network).
- [ ] Màn hình Admin `/admin/users`, `/admin/content-reports`, `/admin/reports`, `/admin/audit-logs`.
- [ ] Màn hình từ chối tài khoản `student5@demo.lms.test` (`SUSPENDED`).
- [ ] Output chạy thành công `scripts/verify-e2e.py` (52/52) và `scripts/verify-persistence.sh`.

## 7. Xử lý sự cố thường gặp

- **Cổng `3000` đang bị chiếm trên Windows:** Đổi `FRONTEND_PORT=3001` và `PUBLIC_ORIGIN=http://localhost:3001` trong `.env.docker`, sau đó chạy `docker compose --env-file .env.docker up -d --build frontend` và cập nhật `redirect_uris` trong bảng `lms_clients`.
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
