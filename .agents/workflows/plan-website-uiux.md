# Kế hoạch xây dựng LƯU HÀNH

## Mục tiêu
Xây dựng website thông tin pháp luật Việt Nam theo hướng **Editorial Ink**, gồm trang chính giới thiệu dịch vụ và một trang trợ lý pháp lý AI riêng. Trợ lý hỗ trợ nhiều cuộc trò chuyện trong phiên hiện tại nhưng không lưu sau khi tải lại hoặc đóng trang.

## Trang chính `/`
- Giữ bố cục biên tập đã chọn: thanh điều hướng, tiêu đề lớn “Pháp luật, đọc được rõ ràng.”, các lĩnh vực tư vấn, quy trình hỗ trợ, lưu ý pháp lý và chân trang tối giản.
- `Hero_chat_demo` hiển thị hội thoại mẫu bằng `ReactMarkdown` sạch sẽ (không lộ dấu `*` / `**` thô) kèm `Status_badge`.
- `Floating_chatbot` (nút nổi góc phải dưới) là Pop-up AI tương tác dùng System Prompt pháp lý chuẩn qua endpoint nhẹ `/api/quick-chat/stream` (`quick_chat.py`, **không gọi RAG pipeline**): cho phép nhập câu hỏi trực tiếp, xem FAQ nhanh, chọn model và nhận phản hồi streaming ngay tại trang chủ hoặc chuyển sang `/tro-ly` khi cần tra cứu RAG sâu.
- Nội dung tập trung vào pháp luật Việt Nam, dùng ngôn ngữ rõ ràng và không đưa ra số liệu, giá hoặc thông tin luật sư chưa được cung cấp.
- Tối ưu hiển thị cho máy tính và điện thoại, với chuyển động xuất hiện tiết chế và hỗ trợ chế độ giảm chuyển động.

## Trang thư viện `/thu-vien` và Đọc văn bản `/thu-vien/:lawId`
- Cho phép tra cứu văn bản, lọc theo lĩnh vực, tìm nhanh theo số Điều (`/`), sao chép trích dẫn và liên kết neo tới từng Điều (`#dieu-N`).
- Tích hợp `Floating_chatbot` (`mode="library"`) ngay trên trang Thư viện và trang Đọc văn bản: khi bấm **"Hỏi trợ lý AI về Điều này"** tại một Điều luật hoặc **"Hỏi AI về văn bản này"**, pop-up mở ngay tại chỗ kèm ngữ cảnh Điều/văn bản vừa chọn và ô nhập INPUT trực tiếp, không ép điều hướng rời trang đang đọc.

## Trang trợ lý `/tro-ly/:threadId`
- Tạo không gian chat riêng theo cùng hệ thống màu sắc và kiểu chữ Editorial Ink (hỗ trợ các giao diện Clean Slate, Dark Slate, Warm Ivory, Grid Pattern).
- Hiển thị danh sách các cuộc trò chuyện, hỗ trợ ghim (Pin), đổi tên trực tiếp, và phân biệt số lượng nhánh thảo luận con (Sub-thread Branch).
- **Phân tách dữ liệu người dùng (User Data Isolation)**: Tích hợp Supabase Auth với Row Level Security (RLS) trên bảng `threads` và `messages`, đảm bảo mỗi người dùng chỉ xem và thao tác trên lịch sử tin nhắn của chính mình.
- **Nút xóa nhanh từng tin nhắn (Quick Message Delete)**: Nút biểu tượng thùng rác ở góc trên bên phải mỗi card tin nhắn (cả User và AI) giúp người dùng xóa bỏ tin nhắn thừa trực tiếp mà không cần vào menu cài đặt.
- **Nhánh thảo luận con (Sub-thread / Deep Dive Branching)**:
  + Ở mỗi câu trả lời của AI có nút "Mở nhánh thảo luận" (hoặc hiển thị số phản hồi con đã có).
  + Khi bấm mở, kích hoạt **Right Panel (Tab nhánh phụ)** chiếm khoảng 1/3 màn hình ở phía bên phải.
  + **Tương tác kéo co giãn (Drag-to-resize)**: Cho phép người dùng kéo thả thanh điều khiển giữa hai màn hình để mở rộng độ rộng tab, hoặc bấm nút Maximize/Minimize để phóng to/thu nhỏ nhanh.
  + Right Panel hiển thị: Trích đoạn câu trả lời gốc làm ngữ cảnh, danh sách thảo luận sâu dạng Markdown, và ô nhập câu hỏi riêng biệt với hiệu ứng streaming mượt mà.
- Trạng thái trống với 4 nhóm câu hỏi mẫu định hướng pháp lý (hợp đồng, lao động, đất đai, doanh nghiệp).
- Hiển thị rõ cảnh báo rằng nội dung chỉ mang tính tham khảo, không thay thế tư vấn chính thức của luật sư.
- Tích hợp Modal Hồ sơ người dùng (Profile Modal) cho phép tải ảnh đại diện lên Supabase Storage và nút "Đăng xuất tài khoản" tiện lợi.

## Trợ lý AI, Chọn Model & Backend Hybrid RAG
- Kết nối FastAPI Backend với kiến trúc Hybrid RAG: Dense Retrieval (Qdrant Cloud / Local), Sparse Retrieval (BM25), Knowledge Graph Expansion (Neo4j Aura / Local) và Cross-Encoder Reranker (`bge-reranker-large`).
- Stage 1 Query Evolution hỗ trợ viết lại câu hỏi theo chuẩn pháp lý trước khi tra cứu.
- **Lựa chọn Model trên Input (đồng bộ giữa Trợ lý `/tro-ly`, `Draft_editor` / `Assistant_panel` và `Floating_chatbot`)**:
  + `Qwen 2.5B Instruct (LM Studio)` — kết nối OpenAI-compatible qua `LLM_BASE_URL`.
  + `Qwen3 4B (Ollama Local)` — chạy `qwen3:4b` qua `ollama` SDK (`OLLAMA_HOST`).
- **Chế độ Thinking (chỉ hiển thị nút khi chọn `Qwen3:4B`)**: stream nội dung suy nghĩ trực tiếp qua SSE (`/api/query/stream` và `/api/drafting/assist/stream`) trong lúc AI inference, cho phép người dùng thu gọn/mở rộng (collapse/expand) theo thời gian thực.
- **Slash Commands & Function Calling (`/vbpl`, `/thuvien`, `/luatvn`, `/congbao`, `/websearch`, `/fetch`, `/tools`, `/rag`)**: gõ `/` trong ô INPUT của trang Trợ lý để mở menu gợi ý lệnh tra cứu cổng văn bản pháp luật và web search.
- Developer Verbose Mode: Cho phép mở xem chi tiết Top-K tài liệu pháp lý trích dẫn, điểm số rerank, số hiệu điều luật và thời gian thực thi từng giai đoạn của pipeline.

## Trang Soạn thảo văn bản `/soan-thao` & `/soan-thao/:draftId` (`Drafting`, `Draft_editor` & `Assistant_panel`)
- Cung cấp **15 biểu mẫu Dân sự & Tố tụng** thuộc 3 nhóm: *Tố tụng dân sự* (Đơn khởi kiện 23-DS, Đơn kháng cáo 54-DS, Bản tự khai, Đơn xin hoãn phiên tòa, Đơn xin xét xử vắng mặt, Đơn xin rút đơn khởi kiện, Đơn yêu cầu BPKCTT 01-DS, Đơn đề nghị thu thập chứng cứ), *Việc dân sự & Thi hành án* (Đơn yêu cầu thi hành án dân sự, Đơn thuận tình ly hôn 01-VDS), và *Giao dịch dân sự* (Giấy ủy quyền, Hợp đồng đặt cọc, Hợp đồng vay tiền, Hợp đồng thuê nhà ở, Biên bản thanh lý hợp đồng).
- Trợ lý soạn thảo AI (`drafting.py`) **chủ đích không chạy RAG** (chỉ gọi LLM + JSON Schema trên ngữ cảnh biểu mẫu sẵn có + kiểm tra chống bịa số liệu/tên riêng) để giữ tốc độ phản hồi nhanh, chính xác và không làm nặng RAM bởi Qdrant/BM25/Reranker.
- Hỗ trợ lịch sử hoàn tác/áp dụng lại (`undo`/`redo`), đồng bộ thanh chọn Model (`Qwen 2.5B · LM Studio` / `Qwen3 4B · Ollama`) và nút **Thinking** (chỉ hiển thị với `Qwen3:4B`) kèm khung suy nghĩ streaming trực tiếp ngay trong `Assistant_panel`.

## Giao diện và nền tảng kỹ thuật
- Áp dụng chính xác bảng màu, Anton/Inter/JetBrains Mono, nhịp lưới, đường kẻ và nút nhấn của phương án Editorial Ink.
- Hỗ trợ giao diện sáng / tối (Night Mode) và các theme thẩm mỹ cao.
- Thiết kế bố cục 3 cột linh hoạt: Sidebar trái (Danh sách hội thoại) — Main Panel (Cuộc trò chuyện chính) — Right Panel (Nhánh thảo luận sâu resizable).
- Tạo dấu hiệu nhận diện chữ “L” riêng cho LƯU HÀNH.

## Kiểm tra hoàn thiện
- Kiểm tra kết nối API backend không bị chặn CORS giữa Frontend Vite (port 5173) và Backend FastAPI (port 8000).
- Kiểm tra tính năng kéo co giãn thanh trượt Right Panel mượt mà, không giật lag.
- Kiểm tra tính năng xóa tin nhắn trên từng card hoạt động tức thì.
- Kiểm tra phân quyền RLS Supabase: chuyển đổi tài khoản người dùng đảm bảo không thấy tin nhắn của tài khoản khác.
- Kiểm tra đăng xuất tài khoản từ Profile Modal chuyển hướng an toàn về trang chủ.

