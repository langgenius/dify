<h1 align="center">Dify के साथ एआई एजेंट और वर्कफ़्लो बनाएँ</h1>

<p align="center">Dify एक ओपन सोर्स प्लेटफ़ॉर्म है। इसके विज़ुअल एडिटर में मॉडल, टूल और अपना डेटा जोड़ें। ऐप को वेब पर प्रकाशित करें या API के ज़रिए चलाएँ।</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Dify Cloud आज़माएँ</a></strong> ·
  <strong><a href="#docker-compose-से-अपने-सर्वर-पर-होस्ट-करें">Docker से अपने सर्वर पर होस्ट करें</a></strong> ·
  <a href="https://docs.dify.ai/en/home">दस्तावेज़</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Dify Cloud आज़माएँ" width="500"></a>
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
    <strong>हिन्दी</strong> ·
    <a href="../id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## त्वरित शुरुआत

[अपना पहला वर्कफ़्लो बनाएँ](https://docs.dify.ai/en/quick-start)। एक दस्तावेज़ से अलग-अलग सोशल मीडिया प्लेटफ़ॉर्म के लिए पोस्ट तैयार करें। [Dify Cloud](https://cloud.dify.ai) या [अपने सर्वर](#docker-compose-से-अपने-सर्वर-पर-होस्ट-करें) पर ट्यूटोरियल के चरणों का पालन करें।

## आप क्या बना सकते हैं

[वर्कफ़्लो](#वर्कफ़्लो-से-काम-ऑटोमेट-करें) · [एजेंट](#एजेंट-को-टूल-से-जोड़ें) · [नॉलेज बेस और RAG](#अपने-दस्तावेज़ों-के-आधार-पर-सवालों-के-जवाब-दें-rag) · [चैटफ़्लो](#चैट-में-पिछले-संदेशों-का-संदर्भ-बनाए-रखें) · [मॉडल](#मॉडल-और-प्रॉम्प्ट-की-तुलना-करें) · [प्रकाशन और निगरानी](#ऐप-प्रकाशित-करें-और-उसके-प्रदर्शन-पर-नज़र-रखें)

### वर्कफ़्लो से काम ऑटोमेट करें

सपोर्ट टिकट से जवाब का मसौदा तैयार करें। अनुरोध की श्रेणी पहचानें और उसे सही शाखा में भेजें। किसी टीम सदस्य के जवाब की समीक्षा करने तक वर्कफ़्लो को रोक दें। आप वर्कफ़्लो को तय समय पर या वेबहुक के ज़रिए शुरू कर सकते हैं। [वर्कफ़्लो गाइड](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="वर्कफ़्लो एडिटर में नोड चुनने की सूची और टेस्ट रन का विवरण" width="520">
  </picture>
</p>

### एजेंट को टूल से जोड़ें

एजेंट को कोई काम सौंपें, जैसे यात्रा के अलग-अलग विकल्पों की तुलना करके रिपोर्ट सेव करना। एजेंट से स्किल, MCP सर्वर या अपने API जोड़ें। एजेंट अपने सैंडबॉक्स में कमांड चला सकता है और फ़ाइलों पर काम कर सकता है। इसे चैट ऐप के रूप में या वर्कफ़्लो के किसी चरण में इस्तेमाल करें। [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="एजेंट एडिटर में टूल की सूची और चैट का प्रीव्यू" width="520">
  </picture>
</p>

### अपने दस्तावेज़ों के आधार पर सवालों के जवाब दें (RAG)

ऐसा हेल्प डेस्क असिस्टेंट बनाएँ जो आपकी नियमावलियों से जानकारी लेकर जवाब दे। फ़ाइलें या वेब पेज इंपोर्ट करें, उन्हें हिस्सों में बाँटने और इंडेक्स करने का तरीका चुनें और जाँचें कि किसी सवाल पर कौन-से अंश मिलते हैं। [नॉलेज बेस गाइड](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="नॉलेज पाइपलाइन में फ़ाइलों और वेब पेजों से टेक्स्ट निकालने और उसे हिस्सों में बाँटने के चरण" width="520">
  </picture>
</p>

### चैट में पिछले संदेशों का संदर्भ बनाए रखें

ऐसा चैटफ़्लो बनाएँ जो पिछले संदेश याद रखे। ग्राहक अपने ऑर्डर के बारे में सवाल पूछने के बाद बिना ऑर्डर नंबर दोहराए पूछ सकता है, “यह कब पहुँचेगा?” [चैटफ़्लो गाइड](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="चैटफ़्लो कैनवस पर बातचीत का लाइव प्रीव्यू" width="520">
  </picture>
</p>

### मॉडल और प्रॉम्प्ट की तुलना करें

अलग-अलग मॉडल पर अनुवाद के लिए एक ही प्रॉम्प्ट आज़माएँ। मूल टेक्स्ट और अनुवाद की भाषा के लिए वेरिएबल इस्तेमाल करें। फिर अपने या किसी सेवा प्रदाता के सर्वर पर होस्ट किए गए मॉडल के नतीजों की तुलना करें। [मॉडल प्रदाता](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="प्रॉम्प्ट एडिटर में वेरिएबल और अनुवाद का प्रीव्यू" width="520">
  </picture>
</p>

### ऐप प्रकाशित करें और उसके प्रदर्शन पर नज़र रखें

- वेब ऐप प्रकाशित करें, अपनी साइट पर चैटबॉट एम्बेड करें या [API](https://docs.dify.ai/en/api-reference/guides/workflow) के ज़रिए वर्कफ़्लो चलाएँ।
- पता लगाने के लिए कि कौन-से चरण ज़्यादा समय ले रहे हैं, रन लॉग, जवाब मिलने में लगने वाला समय और टोकन का इस्तेमाल देखें। अनुरोधों को ट्रेस करने के लिए [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) या [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix) का इस्तेमाल करें।

## Docker Compose से अपने सर्वर पर होस्ट करें

आपको कम से कम 2 CPU कोर और 4 GiB RAM की ज़रूरत होगी। [Docker](https://docs.docker.com/get-docker/) डेमन चालू रखें और Docker Compose v2.35.0 या इसके बाद का संस्करण और OpenSSL इंस्टॉल करें।

**नई इंस्टॉलेशन** के लिए रिपॉज़िटरी की रूट डायरेक्टरी से ये कमांड चलाएँ। अपग्रेड करते समय अपनी मौजूदा `.env` फ़ाइल बनाए रखें और [अपग्रेड गाइड](../../docker/README.md#review-configuration-after-an-upgrade) के निर्देशों का पालन करें।

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

`.env` में `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` का मान अभी जनरेट किए गए टोकन पर सेट करें। साथ में दी गई सेवाओं के लिए `COMPOSE_PROFILES` का डिफ़ॉल्ट मान बनाए रखें। उसी `docker` डायरेक्टरी से सेवाएँ शुरू करें और उनकी स्थिति जाँचें।

```bash
docker compose up -d
docker compose ps --all
```

सेवाएँ तैयार होने पर [http://localhost/install](http://localhost/install) खोलें और सेटअप पूरा करें। एक बार चलने वाली सेवा `init_permissions` को एग्ज़िट कोड `0` के साथ बंद हो जाना चाहिए।

[Docker कॉन्फ़िगरेशन](../../docker/README.md#configure-dify) · [समस्या निवारण](../../docker/README.md#troubleshoot-setup-and-configuration) · [उन्नत सेटअप](ADVANCED_SETUP.md) · [सोर्स कोड से चलाएँ](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Docker Compose की मदद से अपने इन्फ़्रास्ट्रक्चर पर Dify Community Edition चलाएँ। सिंगल साइन-ऑन (SSO), भूमिका के आधार पर ऐक्सेस और समर्पित सहायता के लिए [Dify Enterprise](https://dify.ai/dify-enterprise) देखें।

## समुदाय और सहायता

[GitHub Discussions](https://github.com/langgenius/dify/discussions) या [Discord](https://discord.gg/FngNHpbcY7) पर सवाल पूछें और अपने ऐप साझा करें। जिन बग को आप दोबारा उत्पन्न कर सकते हैं, उनकी रिपोर्ट [GitHub Issues](https://github.com/langgenius/dify/issues) पर करें।

सर्वर सँभाले बिना [Dify Cloud](https://cloud.dify.ai) आज़माएँ। [प्लान की तुलना करें](https://dify.ai/pricing) या [क्लाउड सपोर्ट टीम से संपर्क करें](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support)।

[रिलीज़ नोट्स](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## योगदान

[योगदान गाइड](CONTRIBUTING.md) पढ़ें और [नए योगदानकर्ताओं के लिए उपयुक्त इश्यू](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22) देखें। अनुवाद जोड़ने या अपडेट करने के लिए [अंतर्राष्ट्रीयकरण गाइड](../../web/i18n/README.md) देखें।

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Dify के योगदानकर्ता" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## सुरक्षा

सुरक्षा खामियों की जानकारी GitHub Security Advisories के ज़रिए निजी तौर पर दें। हमारी [सुरक्षा नीति](../../SECURITY.md) का पालन करें और सार्वजनिक इश्यू, चर्चाओं या पुल रिक्वेस्ट में खामियों का विवरण साझा न करें।

## लाइसेंस

[Dify ओपन सोर्स लाइसेंस](../../LICENSE) Apache 2.0 पर आधारित है और इसमें कुछ अतिरिक्त शर्तें हैं।
