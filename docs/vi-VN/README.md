<h1 align="center">Xây dựng tác nhân AI và quy trình làm việc với Dify</h1>

<p align="center">Dify là nền tảng mã nguồn mở giúp bạn kết nối mô hình, công cụ và dữ liệu riêng trong trình chỉnh sửa trực quan. Xuất bản ứng dụng lên web hoặc gọi qua API.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Dùng thử Dify Cloud</a></strong> ·
  <strong><a href="#tự-triển-khai-bằng-docker-compose">Tự triển khai bằng Docker</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Tài liệu</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Dùng thử Dify Cloud" width="500"></a>
</p>

<p align="center">
  <sub>
    <a href="../../README.md">English</a> ·
    <a href="../zh-TW/README.md">繁體中文</a> ·
    <a href="../zh-CN/README.md">简体中文</a> ·
    <a href="../ja-JP/README.md">日本語</a> ·
    <a href="../es-ES/README.md">Español</a> ·
    <a href="../fr-FR/README.md">Français</a> ·
    <a href="../ko-KR/README.md">한국어</a> ·
    <a href="../ar-SA/README.md">العربية</a> ·
    <a href="../tr-TR/README.md">Türkçe</a> ·
    <strong>Tiếng&nbsp;Việt</strong><br>
    <a href="../de-DE/README.md">Deutsch</a> ·
    <a href="../it-IT/README.md">Italiano</a> ·
    <a href="../pt-BR/README.md">Português&nbsp;(Brasil)</a> ·
    <a href="../sl-SI/README.md">Slovenščina</a> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## Bắt đầu nhanh

[Tạo quy trình đầu tiên của bạn](https://docs.dify.ai/en/quick-start). Biến một tài liệu thành các bài đăng cho nhiều nền tảng mạng xã hội. Làm theo hướng dẫn trên [Dify Cloud](https://cloud.dify.ai) hoặc [máy chủ của bạn](#tự-triển-khai-bằng-docker-compose).

## Bạn có thể xây dựng những gì?

[Quy trình](#tự-động-hóa-tác-vụ-bằng-quy-trình-làm-việc) · [Tác nhân](#kết-nối-tác-nhân-với-công-cụ) · [Tri thức và RAG](#trả-lời-câu-hỏi-dựa-trên-tài-liệu-của-bạn-rag) · [Hội thoại](#duy-trì-ngữ-cảnh-qua-các-tin-nhắn) · [Mô hình](#so-sánh-mô-hình-và-câu-lệnh) · [Xuất bản](#xuất-bản-và-giám-sát-ứng-dụng)

### Tự động hóa tác vụ bằng quy trình làm việc

Soạn bản nháp phản hồi từ một yêu cầu hỗ trợ. Phân loại yêu cầu, chuyển đến nhánh phù hợp rồi tạm dừng để nhân viên xem lại phản hồi. Bạn có thể khởi chạy quy trình theo lịch hoặc qua webhook. [Hướng dẫn về quy trình làm việc](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Trình chỉnh sửa quy trình với danh sách nút để chọn và thông tin chi tiết về lần chạy thử" width="520">
  </picture>
</p>

### Kết nối tác nhân với công cụ

Giao cho tác nhân một nhiệm vụ như so sánh các phương án di chuyển và lưu báo cáo. Thêm kỹ năng, kết nối máy chủ MCP hoặc API của bạn. Tác nhân có thể chạy lệnh và xử lý tệp trong môi trường cách ly riêng. Bạn có thể dùng tác nhân làm ứng dụng trò chuyện hoặc một bước trong quy trình. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Trình chỉnh sửa tác nhân với danh sách công cụ và bản xem trước cuộc trò chuyện" width="520">
  </picture>
</p>

### Trả lời câu hỏi dựa trên tài liệu của bạn (RAG)

Tạo trợ lý hỗ trợ người dùng dựa trên nội dung tài liệu hướng dẫn của bạn. Nhập tệp hoặc trang web, chọn cách chia nhỏ nội dung và lập chỉ mục, rồi thử đặt câu hỏi để xem những đoạn nào được truy xuất. [Hướng dẫn về cơ sở tri thức](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Quy trình xử lý tri thức từ tệp và trang web với các bước trích xuất và chia nhỏ văn bản" width="520">
  </picture>
</p>

### Duy trì ngữ cảnh qua các tin nhắn

Tạo luồng hội thoại ghi nhớ các tin nhắn trước đó. Sau khi hỏi về đơn hàng, khách hàng có thể hỏi tiếp “Khi nào tôi nhận được hàng?” mà không cần nhắc lại mã đơn hàng. [Hướng dẫn về luồng hội thoại](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Trình chỉnh sửa luồng hội thoại với bản xem trước cuộc trò chuyện theo thời gian thực" width="520">
  </picture>
</p>

### So sánh mô hình và câu lệnh

Thử cùng một câu lệnh dịch với nhiều mô hình. Dùng biến cho văn bản gốc và ngôn ngữ đích, sau đó so sánh kết quả của các mô hình do nhà cung cấp hoặc chính bạn triển khai. [Nhà cung cấp mô hình](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Trình chỉnh sửa câu lệnh với các biến và bản xem trước bản dịch" width="520">
  </picture>
</p>

### Xuất bản và giám sát ứng dụng

- Xuất bản ứng dụng web, nhúng chatbot vào trang web của bạn hoặc gọi quy trình qua [API](https://docs.dify.ai/en/api-reference/guides/workflow).
- Xem nhật ký thực thi, độ trễ và số token đã dùng để xác định các bước chạy chậm. Truy vết yêu cầu bằng [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) hoặc [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Tự triển khai bằng Docker Compose

Bạn cần ít nhất 2 lõi CPU và 4 GiB RAM. Hãy đảm bảo dịch vụ [Docker](https://docs.docker.com/get-docker/) đang chạy và bạn đã cài đặt Docker Compose v2.35.0 trở lên cùng với OpenSSL.

Để **cài đặt mới**, hãy chạy các lệnh sau từ thư mục gốc của kho mã. Nếu đang nâng cấp, hãy giữ lại tệp `.env` hiện có và làm theo [hướng dẫn nâng cấp](../../docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Trong tệp `.env`, đặt `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` thành giá trị vừa tạo. Giữ nguyên giá trị mặc định của `COMPOSE_PROFILES` để sử dụng các dịch vụ đi kèm. Từ cùng thư mục `docker`, khởi động các dịch vụ và kiểm tra trạng thái.

```bash
docker compose up -d
docker compose ps --all
```

Khi các dịch vụ đã sẵn sàng, mở [http://localhost/install](http://localhost/install) để hoàn tất thiết lập. Dịch vụ `init_permissions` chỉ chạy một lần và sẽ kết thúc với mã thoát `0`.

[Cấu hình Docker](../../docker/README.md#configure-dify) · [Khắc phục sự cố](../../docker/README.md#troubleshoot-setup-and-configuration) · [Thiết lập nâng cao](ADVANCED_SETUP.md) · [Chạy từ mã nguồn](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Chạy Dify Community Edition trên hạ tầng của bạn bằng Docker Compose. Nếu cần đăng nhập một lần (SSO), phân quyền theo vai trò và hỗ trợ riêng, hãy xem [Dify Enterprise](https://dify.ai/dify-enterprise).

## Cộng đồng và hỗ trợ

Đặt câu hỏi và chia sẻ ứng dụng của bạn trên [GitHub Discussions](https://github.com/langgenius/dify/discussions) hoặc [Discord](https://discord.gg/FngNHpbcY7). Báo cáo các lỗi có thể tái hiện trên [GitHub Issues](https://github.com/langgenius/dify/issues).

Dùng thử [Dify Cloud](https://cloud.dify.ai) mà không cần quản lý máy chủ. [So sánh các gói](https://dify.ai/pricing) hoặc [liên hệ đội ngũ hỗ trợ Dify Cloud](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Ghi chú phát hành](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

<p align="center">
  <a href="https://www.star-history.com/langgenius/dify">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/badge?repo=langgenius/dify&amp;type=rank&amp;theme=dark">
      <img src="https://api.star-history.com/badge?repo=langgenius/dify&amp;type=rank" alt="Star History Rank" width="162" height="48">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://discord.gg/FngNHpbcY7" title="Discord · Dify"><img src="https://img.shields.io/badge/%20-5865F2?logo=discord&amp;logoColor=white" alt="Discord" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://reddit.com/r/difyai" title="Reddit · r/difyai"><img src="https://img.shields.io/badge/%20-D93A00?logo=reddit&amp;logoColor=white" alt="Reddit" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://x.com/dify_ai" title="X · @dify_ai"><img src="https://img.shields.io/badge/%20-18181B?logo=x&amp;logoColor=white" alt="X" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://www.linkedin.com/company/langgenius/" title="LinkedIn · LangGenius"><img src="https://custom-icon-badges.demolab.com/badge/%20-0A66C2?logo=linkedin-white&amp;logoColor=fff" alt="LinkedIn" width="40" height="32"></a>
</p>

## Đóng góp

Đọc [hướng dẫn đóng góp](CONTRIBUTING.md) và xem [các nhiệm vụ phù hợp với người mới](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). Để thêm hoặc cập nhật bản dịch, hãy xem [hướng dẫn quốc tế hóa](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Những người đóng góp cho Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Bảo mật

Báo cáo riêng các lỗ hổng qua GitHub Security Advisories. Tuân thủ [chính sách bảo mật](../../SECURITY.md) của chúng tôi và không tiết lộ chi tiết trong các issue, cuộc thảo luận hoặc pull request công khai.

## Giấy phép

[Giấy phép mã nguồn mở Dify](../../LICENSE) dựa trên giấy phép Apache 2.0 và có một số điều kiện bổ sung.
