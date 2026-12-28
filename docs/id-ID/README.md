<h1 align="center">Buat agen AI dan alur kerja dengan Dify</h1>

<p align="center">Dify adalah platform sumber terbuka untuk menghubungkan model, alat, dan data Anda di editor visual. Publikasikan aplikasi di web atau panggil melalui API.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Coba Dify Cloud</a></strong> ·
  <strong><a href="#hosting-mandiri-dengan-docker-compose">Hosting mandiri dengan Docker</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Dokumentasi</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Coba Dify Cloud" width="500"></a>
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
    <a href="../vi-VN/README.md">Tiếng&nbsp;Việt</a><br>
    <a href="../de-DE/README.md">Deutsch</a> ·
    <a href="../it-IT/README.md">Italiano</a> ·
    <a href="../pt-BR/README.md">Português&nbsp;(Brasil)</a> ·
    <a href="../sl-SI/README.md">Slovenščina</a> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <strong>Bahasa&nbsp;Indonesia</strong> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## Mulai cepat

[Buat alur kerja pertama Anda](https://docs.dify.ai/en/quick-start). Ubah satu dokumen menjadi konten untuk berbagai platform media sosial. Ikuti tutorialnya di [Dify Cloud](https://cloud.dify.ai) atau [server Anda sendiri](#hosting-mandiri-dengan-docker-compose).

## Apa saja yang bisa Anda buat?

[Alur kerja](#otomatiskan-tugas-dengan-alur-kerja) · [Agen](#hubungkan-agen-dengan-alat) · [Pengetahuan dan RAG](#jawab-pertanyaan-berdasarkan-dokumen-anda-rag) · [Chatflow](#pertahankan-konteks-percakapan) · [Model](#bandingkan-model-dan-prompt) · [Publikasi](#publikasikan-dan-pantau-aplikasi-anda)

### Otomatiskan tugas dengan alur kerja

Buat draf balasan dari tiket dukungan. Klasifikasikan permintaan, arahkan ke cabang yang sesuai, lalu jeda alur kerja agar anggota tim dapat meninjau balasannya. Jalankan alur kerja sesuai jadwal atau melalui webhook. [Panduan alur kerja](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Editor alur kerja dengan menu pemilihan simpul dan detail uji coba" width="520">
  </picture>
</p>

### Hubungkan agen dengan alat

Beri agen tugas seperti membandingkan pilihan perjalanan dan menyimpan hasilnya dalam laporan. Hubungkan agen dengan keterampilan, server MCP, atau API Anda sendiri. Agen dapat menjalankan perintah dan mengolah berkas di dalam sandbox. Gunakan agen sebagai aplikasi obrolan atau sebagai salah satu langkah dalam alur kerja. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Editor agen dengan daftar alat dan pratinjau percakapan" width="520">
  </picture>
</p>

### Jawab pertanyaan berdasarkan dokumen Anda (RAG)

Buat asisten dukungan yang menjawab pertanyaan berdasarkan buku panduan Anda. Impor berkas atau halaman web, pilih cara membagi dan mengindeks isinya, lalu uji bagian mana yang ditemukan saat Anda mengajukan pertanyaan. [Panduan basis pengetahuan](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Alur pengolahan pengetahuan dengan sumber berkas dan web, ekstraksi teks, serta pembagian teks menjadi potongan kecil" width="520">
  </picture>
</p>

### Pertahankan konteks percakapan

Buat chatflow yang mengingat pesan sebelumnya. Pelanggan dapat menanyakan pesanan, lalu bertanya “Kapan sampainya?” tanpa perlu mengulangi nomor pesanan. [Panduan chatflow](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Kanvas chatflow dengan pratinjau percakapan langsung" width="520">
  </picture>
</p>

### Bandingkan model dan prompt

Coba prompt terjemahan yang sama pada berbagai model. Gunakan variabel untuk teks sumber dan bahasa tujuan, lalu bandingkan hasil dari model yang dihosting oleh penyedia layanan atau di server Anda sendiri. [Penyedia model](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Editor prompt dengan variabel dan pratinjau terjemahan" width="520">
  </picture>
</p>

### Publikasikan dan pantau aplikasi Anda

- Publikasikan aplikasi web, sematkan chatbot di situs Anda, atau panggil alur kerja melalui [API](https://docs.dify.ai/en/api-reference/guides/workflow).
- Periksa log eksekusi, latensi, dan penggunaan token untuk menemukan langkah yang lambat. Telusuri permintaan dengan [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) atau [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Hosting mandiri dengan Docker Compose

Anda memerlukan setidaknya 2 inti CPU dan RAM 4 GiB. Pastikan daemon [Docker](https://docs.docker.com/get-docker/) berjalan serta Docker Compose v2.35.0 atau yang lebih baru dan OpenSSL sudah terpasang.

Untuk **instalasi baru**, jalankan perintah berikut dari direktori utama repositori. Jika Anda memperbarui instalasi yang sudah ada, pertahankan berkas `.env` saat ini dan ikuti [panduan pembaruan](../../docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Di berkas `.env`, isi `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` dengan token yang baru dibuat. Biarkan nilai bawaan `COMPOSE_PROFILES` untuk menggunakan layanan yang disertakan. Dari direktori `docker` yang sama, jalankan layanan dan periksa statusnya.

```bash
docker compose up -d
docker compose ps --all
```

Setelah layanan siap, buka [http://localhost/install](http://localhost/install) untuk menyelesaikan penyiapan. Layanan `init_permissions` hanya berjalan sekali dan seharusnya berhenti dengan kode `0`.

[Konfigurasi Docker](../../docker/README.md#configure-dify) · [Pemecahan masalah](../../docker/README.md#troubleshoot-setup-and-configuration) · [Pengaturan lanjutan](../ADVANCED_SETUP.md) · [Jalankan dari kode sumber](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Jalankan Dify Community Edition di infrastruktur Anda sendiri dengan Docker Compose. Untuk SSO, akses berbasis peran, dan dukungan khusus, lihat [Dify Enterprise](https://dify.ai/dify-enterprise).

## Komunitas dan dukungan

Ajukan pertanyaan dan bagikan aplikasi Anda di [GitHub Discussions](https://github.com/langgenius/dify/discussions) atau [Discord](https://discord.gg/FngNHpbcY7). Laporkan bug yang dapat direproduksi di [GitHub Issues](https://github.com/langgenius/dify/issues).

Coba [Dify Cloud](https://cloud.dify.ai) tanpa harus mengelola server. [Bandingkan paket](https://dify.ai/pricing) atau [hubungi tim dukungan Cloud](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Catatan rilis](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## Berkontribusi

Baca [panduan kontribusi](../../CONTRIBUTING.md) dan telusuri [isu yang cocok untuk kontributor baru](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). Untuk menambahkan atau memperbarui terjemahan, lihat [panduan internasionalisasi](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Kontributor Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Keamanan

Laporkan kerentanan secara privat melalui GitHub Security Advisories. Ikuti [kebijakan keamanan](../../SECURITY.md) kami dan jangan ungkapkan detailnya dalam isu, diskusi, atau pull request publik.

## Lisensi

[Dify Open Source License](../../LICENSE) didasarkan pada Apache 2.0 dengan beberapa ketentuan tambahan.
