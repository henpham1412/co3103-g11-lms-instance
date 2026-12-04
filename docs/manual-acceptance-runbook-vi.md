# Hướng dẫn triển khai và trình diễn trên Windows

Dùng hướng dẫn này để cài mới môi trường demo trên Docker Desktop hoặc kiểm tra sau khi cập nhật môi trường có sẵn. Xem cấu hình chi tiết, Flyway, JWT và khởi tạo Quản trị viên trong [hướng dẫn triển khai](./deployment-and-demo-guide.md).

## 1. Phiên bản ứng dụng đã xác minh

Ba kho được đặt cùng thư mục cha và lấy mã từ `main`. Các SHA sau xác định bản ứng dụng đã kiểm chứng. Các commit chỉ cập nhật tài liệu có thể nằm sau mốc này.

| Thư mục | Commit ứng dụng |
| --- | --- |
| `co3103-g11-central-identity` | `c5dbab486f9fc89534c4d7b93366eaccba7b5143` |
| `co3103-g11-lms-instance` | `3a20b18aff083af06aa98ccb29e45f6e49ba7e26` |
| `co3103-g11-frontend` | `1af9ac5797458e9c99709a1b39983d80d4a2d94e` |

## 2. Cài mới môi trường demo

1. Cài Docker Desktop với WSL 2, Git for Windows có Git Bash và OpenSSL, Python 3.10 trở lên và trình duyệt Chrome hoặc Edge. Chạy lệnh Bash trong Git Bash.
2. Clone ba kho và checkout đúng SHA theo [quy trình cài mới](./deployment-and-demo-guide.md#3-fresh-local-deployment). Chạy `bash scripts/init-docker-env.sh` trong kho LMS để tạo `.env.docker` và các khóa JWT, recovery trong `secrets/`. Giữ cấu hình và khóa trên máy cục bộ.
3. Nếu chạy song song với môi trường có sẵn, chọn thư mục riêng, tên Compose project riêng, cổng trống và subnet riêng. Dùng cùng project cho toàn bộ các lệnh Docker và các script demo. Xem cài đặt `COMPOSE_PROJECT_NAME` và `PUBLIC_ORIGIN` trong quy trình cài mới.
4. Build tuần tự để giảm tải bộ nhớ. Chờ hai cơ sở dữ liệu PostgreSQL riêng, Central Identity, LMS và Frontend báo `healthy`. Xem log của hai backend để xác nhận Flyway chạy thành công.

```bash
docker compose --env-file .env.docker config --quiet
docker compose --env-file .env.docker build central-identity
docker compose --env-file .env.docker build lms-instance
docker compose --env-file .env.docker build frontend
docker compose --env-file .env.docker up -d --no-build --wait --wait-timeout 240
docker compose --env-file .env.docker ps
```

5. Chạy seeder trên môi trường demo mới. Nhập mật khẩu dành riêng cho demo. Giữ biến `DEMO_PASSWORD` trong phiên Git Bash này nếu chạy các script xác minh demo. Seeder đăng ký client LMS và dùng bootstrap một lần để tạo Quản trị viên đầu tiên. Nếu triển khai dữ liệu thật, dùng [quy trình bootstrap](./administrator-bootstrap.md).

```bash
read -rsp 'Mật khẩu riêng cho demo: ' DEMO_PASSWORD
printf '\n'
export DEMO_PASSWORD
python scripts/seed-demo.py --confirm-demo-seed
```

Truy cập `http://localhost:3000` với cấu hình mặc định. Nginx chuyển tiếp hai API qua cùng origin. Hai database và hai backend nằm trong mạng nội bộ Docker.

## 3. Cập nhật môi trường có sẵn

1. Kiểm tra trạng thái Git và remote của cả ba kho. Giữ nguyên thay đổi cục bộ, tên Compose project, `.env.docker`, khóa và năm volume. Sao lưu hai database và dữ liệu file trước khi cập nhật.
2. Dùng [quy trình cập nhật fast-forward](./deployment-and-demo-guide.md#4-non-destructive-update-of-an-existing-deployment) để đưa LMS và Frontend tới đúng SHA mục 1. Giữ Central Identity ở SHA tương thích. Xác nhận lại bằng `git rev-parse HEAD`.
3. Build và khởi động riêng `lms-instance`, chờ healthy rồi mới build và khởi động `frontend`. Giữ `--no-deps` để Compose chỉ thay hai service này. Dùng project hiện có.

```bash
docker compose --env-file .env.docker up -d --build --no-deps --wait --wait-timeout 240 lms-instance
docker compose --env-file .env.docker up -d --build --no-deps --wait --wait-timeout 240 frontend
docker compose --env-file .env.docker ps
```

4. Đối chiếu `/healthz`, `/identity/.well-known/jwks.json` và phản hồi `401` của `/lms/api/v1/classes` khi chưa đăng nhập. Trên môi trường giữ nguyên dữ liệu, chỉ đọc dữ liệu đã có và thực hiện đăng nhập/đăng xuất. Dành seeding, mở bài học đang hoạt động (có ghi lần truy cập cuối), nộp bài, chấm điểm, đổi quyền và kiểm tra restart/recreate cho môi trường demo riêng.

## 4. Tài khoản và dữ liệu demo

Đăng nhập qua `/login` với tài khoản trong bảng và mật khẩu đã nhập lúc tạo demo. Với môi trường demo có sẵn, dùng thông tin đăng nhập do người vận hành cung cấp. Các trạng thái bên dưới mô tả bản seed ban đầu.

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
- **`ARCH001` — Archived: Legacy Course** (`ARCHIVED`, Tutor Alice): nội dung và thành viên ở chế độ chỉ đọc cho đến khi lớp hoạt động trở lại.

## 5. Kịch bản trình diễn

### Tutor — lớp, nội dung và tiến độ

1. Đăng nhập với `tutor1@demo.lms.test`. Mở `/tutor/dashboard` để xem tổng quan, rồi vào `/tutor/classes`, chọn `DEMO101` và mở chi tiết lớp.
2. Mở **Member** để xem danh sách thành viên hoạt động. Chuyển sang **Progress**, chọn một học viên và đối chiếu số bài học hoàn thành. Xem lớp `ARCH001` và mở nội dung chỉ đọc. Các thao tác sửa nội dung bị vô hiệu hóa khi lớp đã lưu trữ.
3. Trên môi trường demo riêng, tạo lớp **Open**, thêm một chương và bài học đã xuất bản. Trong **Manage content**, tạo Quiz ở trạng thái **Hidden**, thêm ít nhất một câu hỏi với đáp án đúng, lưu và chuyển **Visibility** sang **Published**. Tải lại trang để xác nhận trạng thái. Dùng lớp này cho bước tham gia và nộp Quiz của Học viên.

### Student — tham gia lớp, học và xem kết quả

1. Đăng nhập với `student1@demo.lms.test`. Mở `/dashboard` và **Classes** để xem lớp `DEMO101`.
2. Vào **Assessment History**, lọc theo Quiz hoặc Assignment. Xem kết quả được phép, tải bài nộp PDF và đối chiếu điểm đã lưu. Tóm tắt Quiz đã lưu trữ vẫn có thể được hiển thị theo quyền truy cập. Phần chi tiết từng câu hỏi của Quiz đã lưu trữ trả `409` theo LMS-8.
3. Ở chiều rộng 390 px, mở **Menu**, lần lượt vào Dashboard, Classes, Assessment History, Discussion và Notifications. Kiểm tra trang hiện tại được đánh dấu, mở **Account Profile**, rồi **Sign out**. Mở lại một URL được bảo vệ để xác nhận chuyển về trang đăng nhập.
4. Trên môi trường demo riêng, dùng `student1@demo.lms.test` mở bài **Variables and Types** trong `DEMO101` để tải PDF tài liệu. Mở **Assignment 1 - Loops** để xem đề bài, điểm và nhận xét.
5. Trên môi trường demo riêng, đăng nhập bằng `student3@demo.lms.test` và tham gia lớp Open vừa tạo. Mở bài học, bắt đầu Quiz, chọn đáp án, chọn **Finish attempt…** và **Submit**, rồi xem điểm và lịch sử. Có thể thử nộp PDF, chấm bằng tài khoản Tutor và xem điểm bằng tài khoản Student với Assignment trên môi trường đó.

### Adaptive Learning — đề xuất dựa trên kết quả Quiz

1. Trên bản seed mới, trước khi nộp thêm Quiz, mở tiến độ `DEMO101` với `student1@demo.lms.test`. Sau khi hoàn thành các bài đủ điều kiện, gợi ý theo trình tự là **Quiz 2 - Objects**.
2. Mở tiến độ cùng lớp với `student2@demo.lms.test`. Dữ liệu Quiz yếu trong bản seed dẫn tới gợi ý ôn tập **Quiz 1 - Types**. Trên tài khoản còn bài chưa hoàn thành, giao diện ưu tiên tiếp tục bài học kế tiếp.
3. Dùng tài khoản Tutor để chọn học viên trong **Progress** và đối chiếu tiến độ và mức độ thành thạo theo kỹ năng với hành vi quan sát được.

### Administrator — vai trò, báo cáo và nhật ký

1. Đăng nhập với `admin1@demo.lms.test`. Vào `/admin/users` để xem và lọc vai trò hoặc trạng thái, chẳng hạn `SUSPENDED`.
2. Mở `/admin/content-reports`, xem chi tiết một báo cáo đã có. Vào `/admin/reports` xem Enrollment, Completion và Assessment. Mở `/admin/audit-logs` và xem chi tiết một bản ghi thay đổi.
3. Với `student5@demo.lms.test`, xác nhận Central Identity cho đăng nhập nhưng LMS chặn truy cập workspace vì tài khoản LMS đang bị đình chỉ. Kiểm tra **Sign out** vẫn sử dụng được.

## 6. Kết quả xác minh và giới hạn

| Đợt xác minh | Kết quả | Phạm vi |
| --- | --- | --- |
| Cài mới Windows trước đây | PASS | Khởi tạo dữ liệu mới, Flyway và năm container healthy ở các phiên bản tại thời điểm đó. |
| Windows HTTP E2E trước đây | 67/67 | HTTP thật qua gateway Windows. |
| Seed lặp lại và persistence Windows trước đây | PASS | Seed idempotency và giữ dữ liệu qua restart/recreate. |
| Release gate trên các bản ứng viên cuối | 77/77 | Quan sát sau khi đối chiếu các lượt kiểm tra tương đương. Các thao tác ghi dùng stack riêng. |
| Smoke Windows ở đúng commit đã merge | 19/19 | Cập nhật tại chỗ, giữ dữ liệu, kiểm tra bằng Chrome và API thật. |

Các kết quả thuộc những đợt riêng. Đợt smoke cập nhật tại chỗ kế thừa bằng chứng cài mới trước đó. Đối chiếu sau cập nhật khớp số dòng LMS đã kiểm tra, 17/18 dấu vân tay bảng hoặc tập trường, và cả tám file. Vai trò và trạng thái truy cập của chín tài khoản LMS khớp. Dấu vân tay toàn dòng của `lms_user_access` thay đổi sau kiểm tra có đăng nhập. Chưa xác nhận chính xác các trường thay đổi hoặc toàn bộ hai database giống hệt nhau. Xem [giới hạn MVP và bằng chứng phát hành](./deployment-and-demo-guide.md#6-demo-verification-and-release-evidence).

Khi cần tái hiện các bài kiểm tra trước đây, dùng môi trường demo riêng với `python scripts/verify-e2e.py` và `bash scripts/verify-persistence.sh`. Bộ HTTP tạo dữ liệu thử; script persistence restart và recreate dịch vụ. Chỉ chia sẻ kết quả đã lọc, che giá trị bí mật và dữ liệu cá nhân trước khi công bố.

## 7. Xử lý sự cố và dừng an toàn

- Nếu cổng mặc định đã được dùng, chọn origin, cổng và subnet khác ngay khi tạo môi trường demo riêng. Cập nhật origin dựa trên quy trình trong [hướng dẫn triển khai](./deployment-and-demo-guide.md#5-server-deployment-and-administrator-bootstrap).
- Nếu LMS chưa healthy, kiểm tra `docker compose --env-file .env.docker logs lms-instance` để xem Flyway và trạng thái khởi động. Với lỗi tải Maven, xem mục mirror trong hướng dẫn triển khai.
- Dừng dịch vụ bằng `docker compose --env-file .env.docker stop` với cùng tên project để giữ volume và các khóa.
