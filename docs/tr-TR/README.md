<h1 align="center">Dify ile yapay zekâ ajanları ve iş akışları oluşturun</h1>

<p align="center">Dify, modelleri, araçları ve kendi verilerinizi görsel bir düzenleyicide birbirine bağlayabileceğiniz açık kaynaklı bir platformdur. Uygulamanızı web'de yayımlayın veya API üzerinden çağırın.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Dify Cloud’u deneyin</a></strong> ·
  <strong><a href="#docker-compose-ile-kendi-sunucunuzda-barındırın">Docker ile kendi sunucunuzda çalıştırın</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Belgeler</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Dify Cloud’u deneyin" width="500"></a>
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
    <strong>Türkçe</strong> ·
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

## Hızlı başlangıç

[İlk iş akışınızı oluşturun](https://docs.dify.ai/en/quick-start). Tek bir belgeden farklı sosyal medya platformları için gönderiler hazırlayın. Eğitimdeki adımları [Dify Cloud](https://cloud.dify.ai) üzerinde veya [kendi sunucunuzda](#docker-compose-ile-kendi-sunucunuzda-barındırın) uygulayın.

## Neler geliştirebilirsiniz?

[İş akışları](#görevleri-iş-akışlarıyla-otomatikleştirin) · [Ajanlar](#ajanlara-araç-bağlayın) · [Bilgi tabanı ve RAG](#soruları-belgelerinize-dayanarak-yanıtlayın-rag) · [Sohbet](#sohbette-önceki-mesajların-bağlamını-koruyun) · [Modeller](#modelleri-ve-istemleri-karşılaştırın) · [Yayımlama](#uygulamanızı-yayımlayın-ve-izleyin)

### Görevleri iş akışlarıyla otomatikleştirin

Bir destek talebinden yanıt taslağı oluşturun. Talebi sınıflandırın, uygun dala yönlendirin ve ekipten birinin yanıtı incelemesi için akışı duraklatın. İş akışını belirli bir zamanlamaya göre veya webhook ile başlatın. [İş akışı kılavuzu](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Düğüm seçim menüsünü ve test çalıştırmasının ayrıntılarını gösteren iş akışı düzenleyicisi" width="520">
  </picture>
</p>

### Ajanlara araç bağlayın

Ajana seyahat seçeneklerini karşılaştırıp sonuçları bir rapora kaydetme gibi bir görev verin. Ajana beceriler ekleyin, MCP sunucularını veya kendi API'lerinizi bağlayın. Ajan, kendi yalıtılmış ortamında komut çalıştırabilir ve dosyalarla işlem yapabilir. Ajanı sohbet uygulaması olarak veya bir iş akışının adımında kullanın. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Araç listesini ve sohbet önizlemesini gösteren ajan düzenleyicisi" width="520">
  </picture>
</p>

### Soruları belgelerinize dayanarak yanıtlayın (RAG)

Soruları kılavuzlarınıza dayanarak yanıtlayan bir destek asistanı oluşturun. Dosyaları veya web sayfalarını içe aktarın, içeriğin nasıl bölünüp dizine ekleneceğini seçin ve bir soru sorduğunuzda hangi bölümlerin getirildiğini test edin. [Bilgi tabanı kılavuzu](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Dosya ve web kaynaklarından metin çıkarma ve metni parçalara ayırma adımlarını gösteren bilgi işleme akışı" width="520">
  </picture>
</p>

### Sohbette önceki mesajların bağlamını koruyun

Önceki mesajları hatırlayan bir sohbet akışı oluşturun. Müşteriniz siparişiyle ilgili bir soru sorduktan sonra sipariş numarasını tekrarlamadan “Ne zaman gelir?” diye sorabilir. [Sohbet akışı kılavuzu](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Canlı konuşma önizlemesiyle birlikte sohbet akışı düzenleyicisi" width="520">
  </picture>
</p>

### Modelleri ve istemleri karşılaştırın

Aynı çeviri istemini farklı modellerle deneyin. Kaynak metin ve hedef dil için değişkenler kullanın. Ardından bir sağlayıcının veya sizin barındırdığınız modellerin çıktılarını karşılaştırın. [Model sağlayıcıları](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Değişkenleri ve çeviri önizlemesini gösteren istem düzenleyicisi" width="520">
  </picture>
</p>

### Uygulamanızı yayımlayın ve izleyin

- Bir web uygulaması yayımlayın, sitenize sohbet botu ekleyin veya [API](https://docs.dify.ai/en/api-reference/guides/workflow) üzerinden bir iş akışı çağırın.
- Yavaş adımları belirlemek için çalıştırma günlüklerini, gecikme sürelerini ve token kullanımını inceleyin. İstekleri [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) veya [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix) ile izleyin.

## Docker Compose ile kendi sunucunuzda barındırın

En az 2 CPU çekirdeğine ve 4 GiB RAM'e ihtiyacınız var. [Docker](https://docs.docker.com/get-docker/) arka plan hizmetinin çalıştığından, Docker Compose v2.35.0 veya daha yeni bir sürümün ve OpenSSL'in kurulu olduğundan emin olun.

**Yeni kurulum** için aşağıdaki komutları deponun kök dizininden çalıştırın. Sürüm yükseltiyorsanız mevcut `.env` dosyanızı koruyun ve [yükseltme kılavuzunu](../../docker/README.md#review-configuration-after-an-upgrade) izleyin.

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

`.env` dosyasında `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` değişkenine oluşturduğunuz değeri atayın. Pakete dâhil hizmetler için `COMPOSE_PROFILES` değişkeninin varsayılan değerini koruyun. Aynı `docker` dizininden hizmetleri başlatın ve durumlarını kontrol edin.

```bash
docker compose up -d
docker compose ps --all
```

Hizmetler hazır olduğunda kurulumu tamamlamak için [http://localhost/install](http://localhost/install) adresini açın. Yalnızca bir kez çalışan `init_permissions` hizmetinin `0` koduyla sonlanması beklenir.

[Docker yapılandırması](../../docker/README.md#configure-dify) · [Sorun giderme](../../docker/README.md#troubleshoot-setup-and-configuration) · [Gelişmiş kurulum](ADVANCED_SETUP.md) · [Kaynak koddan çalıştırma](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Dify Community Edition'ı Docker Compose ile kendi altyapınızda çalıştırın. Tek oturum açma (SSO), rol tabanlı erişim ve özel destek için [Dify Enterprise](https://dify.ai/dify-enterprise) sürümünü inceleyin.

## Topluluk ve destek

[GitHub Discussions](https://github.com/langgenius/dify/discussions) veya [Discord](https://discord.gg/FngNHpbcY7) üzerinden sorularınızı sorun ve uygulamalarınızı paylaşın. Tekrarlanabilen hataları [GitHub Issues](https://github.com/langgenius/dify/issues) üzerinden bildirin.

Sunucu yönetmeden [Dify Cloud](https://cloud.dify.ai) hizmetini deneyin. [Planları karşılaştırın](https://dify.ai/pricing) veya [Cloud destek ekibiyle iletişime geçin](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Sürüm notları](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## Katkıda bulunma

[Katkı kılavuzunu](CONTRIBUTING.md) okuyun ve [ilk katkınız için uygun görevlere](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22) göz atın. Çeviri eklemek veya güncellemek için [uluslararasılaştırma kılavuzuna](../../web/i18n/README.md) bakın.

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Dify'a katkıda bulunanlar" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Güvenlik

Güvenlik açıklarını GitHub Security Advisories üzerinden gizli olarak bildirin. [Güvenlik politikamıza](../../SECURITY.md) uyun ve ayrıntıları herkese açık sorun bildirimlerinde, tartışmalarda veya çekme isteklerinde paylaşmayın.

## Lisans

[Dify Açık Kaynak Lisansı](../../LICENSE), Apache 2.0 lisansına dayanır ve ek koşullar içerir.
