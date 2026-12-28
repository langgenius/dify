<h1 align="center">Dify দিয়ে এআই এজেন্ট ও ওয়ার্কফ্লো তৈরি করুন</h1>

<p align="center">Dify একটি ওপেন সোর্স প্ল্যাটফর্ম। এর ভিজ্যুয়াল এডিটরে মডেল, টুল ও আপনার নিজস্ব ডেটা যুক্ত করুন। অ্যাপটি ওয়েবে প্রকাশ করুন বা API দিয়ে চালান।</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Dify Cloud ব্যবহার করে দেখুন</a></strong> ·
  <strong><a href="#docker-compose-দিয়ে-নিজস্ব-সার্ভারে-হোস্টিং">Docker দিয়ে নিজের সার্ভারে হোস্ট করুন</a></strong> ·
  <a href="https://docs.dify.ai/en/home">ডকুমেন্টেশন</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Dify Cloud ব্যবহার করে দেখুন" width="500"></a>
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
    <strong>বাংলা</strong> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## দ্রুত শুরু করুন

[আপনার প্রথম ওয়ার্কফ্লো তৈরি করুন](https://docs.dify.ai/en/quick-start)। একটি ডকুমেন্ট থেকে বিভিন্ন সামাজিক যোগাযোগমাধ্যমের জন্য পোস্ট তৈরি করুন। [Dify Cloud](https://cloud.dify.ai) বা [নিজের সার্ভারে](#docker-compose-দিয়ে-নিজস্ব-সার্ভারে-হোস্টিং) টিউটোরিয়ালের ধাপগুলো অনুসরণ করুন।

## যা যা তৈরি করতে পারেন

[ওয়ার্কফ্লো](#ওয়ার্কফ্লো-দিয়ে-কাজ-স্বয়ংক্রিয়-করুন) · [এজেন্ট](#এজেন্টের-সঙ্গে-টুল-যুক্ত-করুন) · [জ্ঞানভান্ডার ও RAG](#নিজের-ডকুমেন্ট-থেকে-প্রশ্নের-উত্তর-দিন-rag) · [চ্যাটফ্লো](#চ্যাটে-আগের-কথার-প্রসঙ্গ-ধরে-রাখুন) · [মডেল](#মডেল-ও-প্রম্পট-তুলনা-করুন) · [প্রকাশ ও পর্যবেক্ষণ](#অ্যাপ-প্রকাশ-ও-পর্যবেক্ষণ-করুন)

### ওয়ার্কফ্লো দিয়ে কাজ স্বয়ংক্রিয় করুন

সাপোর্ট টিকিট থেকে উত্তরের খসড়া তৈরি করুন। অনুরোধের ধরন অনুযায়ী সেটিকে সঠিক শাখায় পাঠান। দলের কেউ উত্তরটি পর্যালোচনা করা পর্যন্ত ওয়ার্কফ্লো থামিয়ে রাখুন। নির্দিষ্ট সময়সূচি অনুযায়ী বা ওয়েবহুকের মাধ্যমে ওয়ার্কফ্লো চালু করতে পারেন। [ওয়ার্কফ্লো নির্দেশিকা](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="ওয়ার্কফ্লো এডিটরে নোড বাছাইয়ের তালিকা ও পরীক্ষামূলকভাবে চালানোর বিবরণ" width="520">
  </picture>
</p>

### এজেন্টের সঙ্গে টুল যুক্ত করুন

এজেন্টকে কাজ দিন, যেমন ভ্রমণের বিভিন্ন বিকল্প তুলনা করে একটি প্রতিবেদন সংরক্ষণ করা। এজেন্টের সঙ্গে স্কিল, MCP সার্ভার বা আপনার নিজস্ব API যুক্ত করুন। এজেন্ট তার স্যান্ডবক্সে কমান্ড চালাতে ও ফাইল নিয়ে কাজ করতে পারে। এজেন্টকে চ্যাট অ্যাপ হিসেবে বা ওয়ার্কফ্লোর একটি ধাপে ব্যবহার করুন। [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="এজেন্ট এডিটরে টুলের তালিকা ও চ্যাটের প্রিভিউ" width="520">
  </picture>
</p>

### নিজের ডকুমেন্ট থেকে প্রশ্নের উত্তর দিন (RAG)

এমন একটি সাপোর্ট সহকারী তৈরি করুন যা আপনার ব্যবহারবিধি থেকে তথ্য নিয়ে উত্তর দেয়। ফাইল বা ওয়েব পেজ ইমপোর্ট করুন, কীভাবে সেগুলোকে ছোট ছোট অংশে ভাগ করে সূচি তৈরি করবেন তা ঠিক করুন এবং কোনো প্রশ্নের জন্য কোন অংশগুলো পাওয়া যায় তা পরীক্ষা করুন। [জ্ঞানভান্ডার নির্দেশিকা](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="জ্ঞানভান্ডারের পাইপলাইনে ফাইল ও ওয়েব পেজ থেকে লেখা সংগ্রহ ও ছোট ছোট অংশে ভাগ করার ধাপ" width="520">
  </picture>
</p>

### চ্যাটে আগের কথার প্রসঙ্গ ধরে রাখুন

এমন একটি চ্যাটফ্লো তৈরি করুন যা আগের বার্তাগুলো মনে রাখে। কোনো গ্রাহক অর্ডার নিয়ে প্রশ্ন করার পর অর্ডার নম্বরটি আবার না বলেই জিজ্ঞাসা করতে পারেন, “এটা কবে পৌঁছাবে?” [চ্যাটফ্লো নির্দেশিকা](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="চ্যাটফ্লো ক্যানভাসে কথোপকথনের লাইভ প্রিভিউ" width="520">
  </picture>
</p>

### মডেল ও প্রম্পট তুলনা করুন

বিভিন্ন মডেলে অনুবাদের জন্য একই প্রম্পট ব্যবহার করে দেখুন। মূল লেখা ও অনুবাদের ভাষার জন্য ভেরিয়েবল ব্যবহার করুন। এরপর আপনার নিজের সার্ভারে বা অন্য সেবাদাতার সার্ভারে চলা মডেলগুলোর ফলাফল তুলনা করুন। [মডেল সেবাদাতা](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="প্রম্পট এডিটরে ভেরিয়েবল ও অনুবাদের প্রিভিউ" width="520">
  </picture>
</p>

### অ্যাপ প্রকাশ ও পর্যবেক্ষণ করুন

- ওয়েব অ্যাপ প্রকাশ করুন, আপনার সাইটে চ্যাটবট যুক্ত করুন অথবা [API](https://docs.dify.ai/en/api-reference/guides/workflow) দিয়ে ওয়ার্কফ্লো চালান।
- কোন ধাপে বেশি সময় লাগছে তা জানতে রান লগ, সাড়া দিতে লাগা সময় ও টোকেনের ব্যবহার দেখুন। রিকোয়েস্ট ট্রেস করতে [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) অথবা [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix) ব্যবহার করুন।

## Docker Compose দিয়ে নিজস্ব সার্ভারে হোস্টিং

অন্তত 2টি CPU কোর ও 4 GiB RAM প্রয়োজন। [Docker](https://docs.docker.com/get-docker/) ডেমন চালু রাখুন এবং Docker Compose v2.35.0 বা পরবর্তী সংস্করণ ও OpenSSL ইনস্টল করুন।

**নতুন করে ইনস্টল করতে** রিপোজিটরির মূল ডিরেক্টরি থেকে নিচের কমান্ডগুলো চালান। আপগ্রেড করার সময় বর্তমান `.env` ফাইলটি রেখে দিন এবং [আপগ্রেড নির্দেশিকা](../../docker/README.md#review-configuration-after-an-upgrade) অনুসরণ করুন।

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

`.env` ফাইলে `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN`-এর মান হিসেবে সদ্য তৈরি টোকেনটি বসান। সঙ্গে দেওয়া সার্ভিসগুলো ব্যবহার করতে `COMPOSE_PROFILES`-এর ডিফল্ট মান অপরিবর্তিত রাখুন। একই `docker` ডিরেক্টরি থেকে সার্ভিসগুলো চালু করে সেগুলোর অবস্থা দেখুন।

```bash
docker compose up -d
docker compose ps --all
```

সার্ভিসগুলো প্রস্তুত হলে [http://localhost/install](http://localhost/install) খুলে সেটআপ শেষ করুন। `init_permissions` সার্ভিসটি একবার চলে এবং `0` কোড দিয়ে এর কাজ শেষ হওয়ার কথা।

[Docker কনফিগারেশন](../../docker/README.md#configure-dify) · [সমস্যার সমাধান](../../docker/README.md#troubleshoot-setup-and-configuration) · [উন্নত সেটআপ](ADVANCED_SETUP.md) · [সোর্স কোড থেকে চালান](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Docker Compose দিয়ে আপনার নিজস্ব অবকাঠামোতে Dify Community Edition চালান। সিঙ্গেল সাইন-অন (SSO), ভূমিকা অনুযায়ী অ্যাক্সেস নিয়ন্ত্রণ ও বিশেষায়িত সহায়তার জন্য [Dify Enterprise](https://dify.ai/dify-enterprise) দেখুন।

## কমিউনিটি ও সহায়তা

[GitHub Discussions](https://github.com/langgenius/dify/discussions) বা [Discord](https://discord.gg/FngNHpbcY7)-এ প্রশ্ন করুন এবং আপনার তৈরি অ্যাপ শেয়ার করুন। যেসব বাগের পুনরাবৃত্তি ঘটানো যায়, সেগুলো [GitHub Issues](https://github.com/langgenius/dify/issues)-এ জানান।

সার্ভার পরিচালনার ঝামেলা ছাড়াই [Dify Cloud](https://cloud.dify.ai) ব্যবহার করে দেখুন। [প্ল্যানগুলো তুলনা করুন](https://dify.ai/pricing) অথবা [ক্লাউড সাপোর্ট টিমের সঙ্গে যোগাযোগ করুন](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support)।

[রিলিজ নোট](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## অবদান

[অবদান রাখার নির্দেশিকা](../../CONTRIBUTING.md) পড়ুন এবং [নতুনদের জন্য উপযোগী ইস্যুগুলো](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22) দেখুন। অনুবাদ যোগ বা হালনাগাদ করতে [আন্তর্জাতিকীকরণ নির্দেশিকা](../../web/i18n/README.md) দেখুন।

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Dify-এর অবদানকারীরা" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## নিরাপত্তা

নিরাপত্তাজনিত দুর্বলতার কথা GitHub Security Advisories-এর মাধ্যমে গোপনে জানান। আমাদের [নিরাপত্তা নীতি](../../SECURITY.md) অনুসরণ করুন। প্রকাশ্য ইস্যু, আলোচনা বা পুল রিকোয়েস্টে এসব তথ্য দেবেন না।

## লাইসেন্স

[Dify ওপেন সোর্স লাইসেন্স](../../LICENSE) Apache 2.0-এর ওপর ভিত্তি করে তৈরি এবং এতে কিছু অতিরিক্ত শর্ত রয়েছে।
