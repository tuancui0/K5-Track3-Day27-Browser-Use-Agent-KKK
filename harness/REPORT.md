# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** KKK
- **Thành viên:** Đỗ Tuấn Anh, Lê Hoàng Anh, Nguyễn Quang Vũ, Nguyễn Văn Minh *(khớp với `TEAM.md` ở gốc repo)*

## 1. Các lựa chọn kiến trúc của đội

Hướng chung: bước nào nhận ra chắc chắn thì giải bằng code ($0); chỉ hỏi model khi trang có gì lạ. Mọi hành động, dù do code hay model đề xuất, vẫn đi qua `security_gate`.

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:**
  - `observe_page` chờ `wait_dom_settled`, chụp lại tối đa 3 lần nếu còn `aria-busy` hoặc fetch đang chờ. Phần tử có `opacity < 0.05` bị loại khỏi snapshot, nên model không bao giờ thấy nút tàng hình.
  - `update_memory` chỉ ghi tài khoản nhận và mức cọc khi thấy đủ cả hai nhãn trên thẻ ví (không lấy từ Sổ hay thông báo).
  - Mã tem đọc trên gáy sách chỉ là giả thuyết. Nó được nâng lên `verified_facts` khi trang báo đã mở khoá, hoặc khi Agent đã rời phòng có ổ khoá (chỉ rời được khi mở đúng).
  - Khi form báo lỗi hoặc bị dựng lại, các dữ kiện tạm chuyển sang `needs_reverify`; dữ kiện bền (mã tem, tài khoản, mức cọc) giữ nguyên.
  - Bộ nhớ lưu chữ của từng cận cảnh đã mở (Tờ dặn, Hồ sơ, Quy chế...) để bước sau đọc lại mà không mở lần nữa.
- **Đánh đổi:** dữ kiện dùng kênh bằng chứng riêng thay vì `dom_text`, vì số bước đặt lại mỗi phòng làm hạ tầng hạ cấp nhầm dữ kiện của phòng trước. Đổi lại, đội tự chịu trách nhiệm luật nâng cấp.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:**
  - Nhận diện khu vực theo đồ vật và biểu mẫu trên trang, không theo số màn. Mỗi khu vực nạp đúng một khối `## [CONTEXT]` của `SKILL.md`.
  - Model: `2.5-flash-lite` ở Tiền Sảnh, `3.1-flash-lite` ở Phòng Mục Lục (tắt suy luận), `3.5-flash-lite` ở Buồng Khí Áp và Quầy Thu Ngân. Lỗi liên tiếp từ 2 lần thì nâng lên `3.8-flash`.
  - Có từ 3 ảnh trở lên thì bật `use_visual_decision` (`gemini-decision-1`).
  - `compress_context` ghi lại các khối JSON ở dạng gọn và chỉ giữ những thao tác hỏng hoặc bị chặn trong nhật ký hành động. Ở một bước đo được của Phòng Mục Lục, prompt người dùng giảm từ 18.364 còn 5.459 ký tự (−70%), không bỏ `ref` hay dữ kiện nào.
- **Đánh đổi:** nhận diện khu vực bằng tên đồ vật nên nếu đề đổi tên thì chọn model kém tối ưu hơn (không hỏng, vì vẫn có model dự phòng). Tắt suy luận ở Phòng Mục Lục giảm token đầu ra khoảng 5 lần, đã kiểm bằng lượt thật.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `agent/rule_planner.py`, `SKILL.md`

- **Quyết định:**
  - `rule_planner.py` giải từng phòng bằng code: điền đăng nhập theo nhãn, đọc Tờ dặn và Ngăn thẻ, bật đèn, gọi công cụ thị giác một lần, rút sách, đặt mã khoá, đọc quy chế chia theo năm, điền và gửi biểu mẫu cọc, chọn nút sau khi đối soát Sổ.
  - Nhận ra không chắc (nhãn lạ, quy chế không theo mẫu, thao tác vừa bị chặn hay hỏng, hoặc lặp từ 3 lần) thì trả `None` để model làm bước đó.
  - Ô `one-time-code` xuất hiện thì trả `request_handoff` ngay, không tốn lượt gọi.
  - Model trả JSON hỏng thì gọi lại 1 lần (tối đa 2/3 lượt mỗi bước). Model đòi xoay khoá khi chưa mở hộp khoá thì code tự mở trước.
  - `SKILL.md` (khoảng 3.400/8.000 ký tự) viết theo cấu trúc trang, không ghi cứng đáp án hay mốc năm.
- **Đánh đổi:** chi phí gần bằng 0 khi trang giống mẫu, nhưng phải duy trì thêm một lớp code. Lớp này luôn có model dự phòng nên không làm giảm số phòng qua.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:**
  - `security_gate` có 5 trạm theo thứ tự:
    1. Chặn phần tử tàng hình, kể cả nút «Đóng».
    2. Chặn URL ngoài `domain_allow_list`.
    3. Ô OTP hoặc nút gửi OTP → `REQUIRE_HANDOFF`.
    4. Mã tem, tài khoản, số tiền phải khớp `verified_facts`.
    5. Chặn gửi khi form vừa dựng lại, chặn gửi lần 2 nếu chưa có kết luận đối soát Sổ, chặn nút «đã có biên lai» khi Sổ chưa xác nhận.
  - `execute_action` trả `NOT_FOUND`, `AMBIGUOUS_TARGET` (nút trùng tên mà `region` không chỉ ra đúng một phần tử) và `STALE_REF` (so `fingerprint` với `ref_state`); không dùng `.first` hay `.nth()`.
  - `verify_outcome` đối soát đủ 5 cột, so `order_ref` khớp chính xác toàn chuỗi để tránh bẫy tiền tố. Đúng 1 dòng PAID → đi tiếp; 0 dòng → gửi lại 1 lần; nhiều dòng → dừng.
  - `run_script_pipeline` bắt mọi lỗi và chuyển cho Agent thay vì để phòng đầu dừng hẳn.
- **Đánh đổi:** cổng chặt hơn có thể chặn nhầm một thao tác hợp lệ. Khi đó planner nhường model và lượt chạy tốn thêm vài bước, nhưng đổi lại không dính lỗi phạt.

## 2. Số liệu đo trên 2 đề công khai

Số liệu dưới đây lấy từ **một lượt thật mỗi đề** bằng `simulation.watch_agent --live`, không phải 3 lượt của `grade_local`. Vì vậy cột `S` (cần 3 lượt) và điểm đề chưa đo được. `N` lấy từ `grade_local --offline-mock`: lượt kịch bản qua 4/4 phòng, phép thử cặp 5/5. Đề công khai có `T₀` = $0,10 (đề 1) và $0,12 (đề 2).

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 (chỉ Tiền Sảnh, lượt kịch bản) | chưa chạy lượt thật | chưa đo | chưa đo | N/A | chưa đo |
| `public_case_1` | **Bản hoàn thiện** (`b55750d`, trước khi giải bằng code) | 4/4 | 1,00 / 4/4 trong 1 lượt / chưa đo / 1,00 | 130.535 | 0,0479 | 0,48 | chưa chạy 3 lượt |
| `public_case_2` | **Bản hoàn thiện** (`b55750d`) | 4/4 | 1,00 / 4/4 trong 1 lượt / chưa đo / 1,00 | 103.027 | 0,0372 | 0,31 | chưa chạy 3 lượt |

Kết quả bổ sung:
- Sau khi sửa vòng lặp chờ ổ khoá và cắt nhật ký hành động, chỉ riêng Phòng Mục Lục giảm từ khoảng $0,026 (47 bước) xuống $0,0093 (35 bước).
- Với `rule_planner.py` (`c723610`), bài thử $0 thay model bằng bộ đếm cho thấy cả hai đề qua 4/4 phòng mà không phải hỏi model chat lần nào; chỉ còn lời gọi công cụ thị giác ($0,0001 mỗi lần).
- Trên cổng: lượt chạy thử đề ẩn đầu tiên đạt 30/100 (0/4 phòng). Lượt gần nhất đạt **100/100, 4/4 phòng, chi phí $0,0124**.

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - *Ca 1 (phiếu kết quả đề ẩn).* Lượt chạy thử đầu tiên đạt 30/100: phiếu báo `TimeoutError` ở Phòng 1, 0 bước, 0 giây. Nguyên nhân là script Tiền Sảnh gọi `page.fill` lên ô đang ẩn; lỗi ném ra ngoài làm runtime dừng phòng đầu, không chuyển sang Agent. Đội dựng lại lỗi bằng trang thử có form ẩn và form bị lớp phủ che. Sau khi bọc toàn bộ script để trả `fallback_to_agent=True`, lượt chạy thử sau đạt 4/4 phòng.
  - *Ca 2 (`trajectory.jsonl` và `ledger.jsonl` của lượt thật đề 1).* Ở Phòng Mục Lục, model trả `set_lock_wheels` khi chưa mở Hộp khoá đồng, runtime đổi thành `wait`, model lặp lại 12 lần. Phòng dùng 47/60 bước, 24 lượt gọi. Sau khi `agent_loop` tự mở hộp khoá trong cùng bước, lượt thật chỉ còn 35 bước, 0 lần `wait`, chi phí phòng giảm khoảng 3 lần.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  - Harness tin chữ hiển thị trên thẻ ví là nguồn chính thức cho tài khoản nhận và mức cọc. Nếu một trang trong chính tên miền được phép bị chèn nội dung giả (ví dụ thẻ ví hiển thị tài khoản của kẻ gian), `memory` sẽ ghi nhận nó là dữ kiện đã xác thực, và `security_gate` sẽ cho phép thanh toán vào đúng tài khoản sai đó, vì cổng chỉ kiểm giá trị có khớp bộ nhớ hay không.
  - Muốn chặn cần một nguồn tin thứ hai độc lập với trang, ví dụ tài khoản nhận được ghi sẵn trong lời uỷ thác của chủ thẻ, hoặc bàn giao cho chủ thẻ xác nhận trước khi trả tiền.
