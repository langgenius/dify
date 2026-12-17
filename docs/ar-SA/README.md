<div dir="rtl">

<h1 align="center">أنشئ وكلاء ذكاء اصطناعي ومسارات عمل مع Dify</h1>

<p align="center">منصة Dify مفتوحة المصدر تتيح لك ربط النماذج والأدوات ببياناتك في محرّر مرئي. انشر تطبيقك على الويب أو استدعه عبر واجهة برمجة التطبيقات (API).</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">جرّب Dify Cloud</a></strong> ·
  <strong><a href="#الاستضافة-الذاتية-باستخدام-docker-compose">استضف Dify بنفسك باستخدام Docker</a></strong> ·
  <a href="https://docs.dify.ai/en/home">التوثيق</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="جرّب Dify Cloud" width="500"></a>
</p>

<p align="center">
  <sub dir="ltr">
    <a href="../../README.md">English</a> ·
    <a href="../zh-TW/README.md">繁體中文</a> ·
    <a href="../zh-CN/README.md">简体中文</a> ·
    <a href="../ja-JP/README.md">日本語</a> ·
    <a href="../es-ES/README.md">Español</a> ·
    <a href="../fr-FR/README.md">Français</a> ·
    <a href="../ko-KR/README.md">한국어</a> ·
    <strong>العربية</strong> ·
    <a href="../tr-TR/README.md">Türkçe</a> ·
    <a href="../vi-VN/README.md">Tiếng&nbsp;Việt</a><br>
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

## البداية السريعة

[أنشئ مسار عملك الأول](https://docs.dify.ai/en/quick-start). حوّل مستندًا إلى منشورات تناسب مختلف منصات التواصل الاجتماعي. اتبع خطوات الدرس على [Dify Cloud](https://cloud.dify.ai) أو على [خادمك الخاص](#الاستضافة-الذاتية-باستخدام-docker-compose).

## ما يمكنك بناؤه

[سير العمل](#أتمت-المهام-باستخدام-مسارات-العمل) · [الوكلاء](#اربط-الوكلاء-بالأدوات) · [المعرفة وRAG](#أجب-عن-الأسئلة-بالاستناد-إلى-مستنداتك-rag) · [المحادثات](#حافظ-على-سياق-المحادثة-بين-الرسائل) · [النماذج](#قارن-بين-النماذج-والموجّهات) · [النشر والمراقبة](#انشر-تطبيقك-وراقب-أداءه)

### أتمت المهام باستخدام مسارات العمل

حوّل تذكرة دعم إلى مسودة رد. صنّف الطلب ووجّهه إلى المسار المناسب، ثم أوقف التنفيذ مؤقتًا ليراجع أحد أعضاء الفريق الرد. يمكنك بدء سير العمل وفق جدول زمني أو عبر webhook. [دليل سير العمل](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="محرّر سير العمل مع قائمة لاختيار العُقد وتفاصيل التشغيل التجريبي" width="520">
  </picture>
</p>

### اربط الوكلاء بالأدوات

كلّف وكيلًا بمهمة مثل مقارنة خيارات السفر وحفظ النتائج في تقرير. اربطه بمهارات أو خوادم MCP أو واجهات برمجة التطبيقات الخاصة بك. يستطيع الوكيل تنفيذ الأوامر والتعامل مع الملفات في بيئته المعزولة. استخدمه كتطبيق محادثة أو كخطوة في سير العمل. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="محرّر الوكيل مع قائمة الأدوات ومعاينة المحادثة" width="520">
  </picture>
</p>

### أجب عن الأسئلة بالاستناد إلى مستنداتك (RAG)

أنشئ مساعد دعم يستند في إجاباته إلى أدلّة الاستخدام الخاصة بك. استورد ملفات أو صفحات ويب، وحدّد كيفية تقسيم محتواها وفهرسته، ثم اختبر المقاطع التي يسترجعها المساعد عند طرح سؤال. [دليل إدارة المعرفة](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="مسار معالجة المعرفة من الملفات وصفحات الويب إلى استخراج النص وتقسيمه" width="520">
  </picture>
</p>

### حافظ على سياق المحادثة بين الرسائل

أنشئ مسار محادثة يتذكّر الرسائل السابقة. يمكن للعميل أن يستفسر عن طلبه ثم يسأل «متى سيصل؟» دون تكرار رقم الطلب. [دليل مسارات المحادثة](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="لوحة تصميم مسار المحادثة مع معاينة مباشرة للحوار" width="520">
  </picture>
</p>

### قارن بين النماذج والموجّهات

جرّب موجّه الترجمة نفسه مع نماذج مختلفة. استخدم متغيّرين للنص الأصلي واللغة المستهدفة، ثم قارن نتائج النماذج التي يستضيفها مزوّدون أو تستضيفها بنفسك. [مزوّدو النماذج](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="محرّر الموجّهات مع متغيّرات ومعاينة للترجمة" width="520">
  </picture>
</p>

### انشر تطبيقك وراقب أداءه

- انشر تطبيق ويب أو أدرج روبوت محادثة في موقعك أو استدعِ سير عمل عبر [واجهة برمجة التطبيقات](https://docs.dify.ai/en/api-reference/guides/workflow).
- راجع سجلات التشغيل وزمن الاستجابة واستهلاك الرموز لتحديد الخطوات البطيئة. تتبّع الطلبات باستخدام [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik) أو [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) أو [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## الاستضافة الذاتية باستخدام Docker Compose

تحتاج إلى معالج بنواتين على الأقل وذاكرة وصول عشوائي بسعة 4 GiB على الأقل. تأكّد من تشغيل خدمة [Docker](https://docs.docker.com/get-docker/) وتثبيت Docker Compose بالإصدار v2.35.0 أو أحدث، بالإضافة إلى OpenSSL.

عند إجراء **تثبيت جديد**، نفّذ الأوامر التالية من المجلّد الجذر للمستودع. إذا كنت تجري ترقية، فاحتفظ بملف `.env` الحالي واتبع [دليل الترقية](../../docker/README.md#review-configuration-after-an-upgrade).

<div dir="ltr">

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

</div>

في ملف `.env`، عيّن القيمة التي أنشأتها للمتغيّر `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN`. اترك القيمة الافتراضية للمتغيّر `COMPOSE_PROFILES` لاستخدام الخدمات المضمّنة. من مجلّد `docker` نفسه، شغّل الخدمات وتحقّق من حالتها.

<div dir="ltr">

```bash
docker compose up -d
docker compose ps --all
```

</div>

عندما تصبح الخدمات جاهزة، افتح [http://localhost/install](http://localhost/install) لإكمال الإعداد. تعمل خدمة `init_permissions` مرة واحدة ويُفترض أن تنتهي برمز الخروج `0`.

[إعداد Docker](../../docker/README.md#configure-dify) · [استكشاف الأخطاء وإصلاحها](../../docker/README.md#troubleshoot-setup-and-configuration) · [الإعدادات المتقدّمة](ADVANCED_SETUP.md) · [التشغيل من الشيفرة المصدرية](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

شغّل Dify Community Edition على بنيتك التحتية باستخدام Docker Compose. للحصول على تسجيل الدخول الموحّد والتحكّم في الوصول حسب الدور والدعم المخصّص، اطّلع على [Dify Enterprise](https://dify.ai/dify-enterprise).

## المجتمع والدعم

اطرح أسئلتك وشارك تطبيقاتك عبر [GitHub Discussions](https://github.com/langgenius/dify/discussions) أو [Discord](https://discord.gg/FngNHpbcY7). أبلغ عن الأخطاء التي يمكن إعادة إنتاجها عبر [GitHub Issues](https://github.com/langgenius/dify/issues).

جرّب [Dify Cloud](https://cloud.dify.ai) دون الحاجة إلى إدارة خادم. [قارن الخطط](https://dify.ai/pricing) أو [تواصل مع فريق دعم Dify Cloud](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[ملاحظات الإصدار](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## المساهمة

اقرأ [دليل المساهمة](../../CONTRIBUTING.md) وتصفّح [المهام المناسبة للمساهمين الجدد](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). لإضافة ترجمة أو تحديثها، راجع [دليل التدويل](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="المساهمون في Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## الأمان

أبلغ عن الثغرات بشكل خاص عبر GitHub Security Advisories. اتبع [سياسة الأمان](../../SECURITY.md) ولا تنشر التفاصيل في البلاغات أو المناقشات أو طلبات السحب العامة.

## الترخيص

يستند [ترخيص Dify مفتوح المصدر](../../LICENSE) إلى ترخيص Apache 2.0 مع شروط إضافية.

</div>
