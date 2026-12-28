# 🌙 Luna’s Little Library — Bộ kỹ năng điều phối AI từ cơ bản đến nâng cao

**Một file tải xuống, năm skill và công cụ Python chạy offline.** Giúp bạn biến AI từ một trợ lý trả lời thành một người đồng đội có quy trình, kiểm chứng và khả năng tiếp tục công việc.

[⬇ Tải bản phát hành ZIP](https://github.com/vantunnn2k3/LunaLittleLibrary/releases/latest) · [English README](README.md)

## Dành cho người mới

1. Tải ZIP và SHA-256 ở trang Releases. Kiểm tra SHA bằng PowerShell: `Get-FileHash .\LunaLittleLibrary_v0.3.1.zip -Algorithm SHA256`. Giải nén vào thư mục xem xét; không chạy nếu checksum khác.
2. Mở terminal tại thư mục đã giải nén. Dùng Python 3.10+ (chỉ dùng thư viện chuẩn, không cần tài khoản/API):
   ```sh
   python -B luna-little-library/scripts/luna_little_library.py selftest
   python -B luna-little-library/scripts/luna_little_library.py demo
   ```
3. Sau khi kiểm tra, đưa thư mục `luna-little-library/` vào thư mục skill do công cụ AI của bạn hỗ trợ hoặc cho AI đọc [SKILL.md](luna-little-library/SKILL.md) và hướng dẫn liên quan. Không ghi đè bản đang dùng nếu chưa sao lưu. Gửi câu sau:

> Dùng Luna’s Little Library cho dự án của tôi. Xác định mục tiêu, phạm vi, tiêu chí nghiệm thu, kiểm tra quyền cần dùng và gom các quyền còn thiếu để tôi duyệt trước. Chia việc độc lập, kiểm chứng kết quả và báo cáo trung thực.

Không có Python? Bạn vẫn có thể áp dụng phương pháp bằng chat, nhưng không được nói đã chạy kiểm thử CLI.

## Dành cho người am hiểu

- **Điều phối:** ID nhiệm vụ, dependency, khóa hợp tác local, phạm vi ghi, receipt, chống trùng.
- **Quản lý model và quota:** chỉ đề xuất route khi khả năng, chi phí, quota và quyền được kiểm chứng. Không mua thêm, không lách giới hạn, không suy diễn số token.
- **Chất lượng và phục hồi:** tiêu chí nghiệm thu quan sát được, kiểm thử, checkpoint, retry có giới hạn, chặn đúng phần lỗi.
- **Ngữ cảnh và bộ nhớ:** tra đúng phần liên quan trước việc thực chất; lưu dấu vết đọc hoặc dùng lại, không chứa bí mật. Chủ động sửa khoảng thiếu khi có bằng chứng, không làm trùng.
- **Bảo mật skill:** xem trước, đối chiếu nguồn/giấy phép, dữ liệu và quyền, không cài hàng loạt.
- **Bốn skill chuyên sâu:** nhu cầu người dùng, nghiên cứu OSS, benchmark tiếng Việt, tài liệu cộng đồng.

[Kiến trúc và CLI](README.md#for-builders) · [Hướng dẫn setup](luna-little-library/references/setup.md) · [Thay đổi phiên bản](RELEASE_NOTES.md).

**Kết quả kiểm thử:** 552/552 bài test mô phỏng local đạt, 52 tệp manifest khớp. Demo xác minh việc tránh trùng phạm vi, chặn provider chưa rõ quyền và không gọi API.

**Giới hạn:** công cụ lập kế hoạch local, không có dịch vụ chạy nền, khóa phân tán, API dispatch tự động, dữ liệu tài khoản, đo token thật hoặc bảo đảm giảm token. Công việc thật cần quyền và môi trường của bạn. Kết quả mô phỏng không thay thế bằng chứng runtime.

Mã nguồn MIT, tài liệu CC BY 4.0, ghi công nguồn ở [sources.md](luna-little-library/references/sources.md).

Dữ liệu dự án từ phiên bản trước được dùng lại tại chỗ; khởi tạo mới bị chặn nếu đã có dữ liệu cũ. Nếu tồn tại hai thư mục metadata, đối soát thủ công, không chọn tự động. Với dự án tạo bằng phiên bản mới, dùng CLI hiện tại; bản 0.3.0 không nhận thư mục mới và có thể tạo board cũ thứ hai nếu chạy init.
