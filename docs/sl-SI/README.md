<h1 align="center">Z Difyjem ustvarite agente umetne inteligence in delovne tokove</h1>

<p align="center">Dify je odprtokodna platforma za povezovanje modelov, orodij in lastnih podatkov v vizualnem urejevalniku. Aplikacijo objavite v spletu ali jo pokličite prek API-ja.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Preizkusite Dify Cloud</a></strong> ·
  <strong><a href="#lastno-gostovanje-z-orodjem-docker-compose">Lastno gostovanje z Dockerjem</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Dokumentacija</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Preizkusite Dify Cloud" width="500"></a>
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
    <strong>Slovenščina</strong> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## Hitri začetek

[Ustvarite svoj prvi delovni tok](https://docs.dify.ai/en/quick-start). Iz dokumenta pripravite objave za različna družbena omrežja. Sledite navodilom v storitvi [Dify Cloud](https://cloud.dify.ai) ali na [lastnem strežniku](#lastno-gostovanje-z-orodjem-docker-compose).

## Kaj lahko ustvarite z Difyjem

[Delovni tokovi](#avtomatizirajte-opravila-z-delovnimi-tokovi) · [Agenti](#povežite-agente-z-orodji) · [Znanje in RAG](#odgovarjajte-na-vprašanja-na-podlagi-svojih-dokumentov-rag) · [Klepet](#ohranite-kontekst-med-sporočili-v-klepetu) · [Modeli](#primerjajte-modele-in-pozive) · [Objava](#objavite-aplikacijo-in-spremljajte-njeno-delovanje)

### Avtomatizirajte opravila z delovnimi tokovi

Pripravite osnutek odgovora na zahtevek za podporo. Delovni tok razvrsti zahtevek, izbere ustrezno vejo in počaka, da nekdo pregleda odgovor. Delovni tok lahko zaženete po urniku ali prek spletnega kavlja (webhook). [Vodnik po delovnih tokovih](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Urejevalnik delovnih tokov z izbirnikom vozlišč in podrobnostmi o poskusnem zagonu" width="520">
  </picture>
</p>

### Povežite agente z orodji

Agentu naročite, naj primerja možnosti potovanja in shrani poročilo. Dodajte veščine, strežnike MCP ali svoje API-je. Agent lahko v izoliranem okolju izvaja ukaze in obdeluje datoteke. Uporabite ga kot aplikacijo za klepet ali kot korak v delovnem toku. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Urejevalnik agentov s seznamom orodij in predogledom pogovora" width="520">
  </picture>
</p>

### Odgovarjajte na vprašanja na podlagi svojih dokumentov (RAG)

Ustvarite pomočnika za podporo, ki odgovarja na vprašanja na podlagi vaših priročnikov. Uvozite datoteke ali spletne strani, izberite način razdelitve in indeksiranja vsebine ter preverite, katere odlomke iskalnik najde za posamezno vprašanje. [Vodnik po zbirkah znanja](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Obdelava datotek in spletnih strani z zajemom besedila in razdelitvijo na odlomke" width="520">
  </picture>
</p>

### Ohranite kontekst med sporočili v klepetu

Ustvarite pogovorni tok, ki si zapomni prejšnja sporočila. Stranka lahko poizve o naročilu in nato vpraša »Kdaj bo prispelo?«, ne da bi morala ponoviti številko naročila. [Vodnik po pogovornih tokovih](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Urejevalnik pogovornih tokov s sprotnim predogledom pogovora" width="520">
  </picture>
</p>

### Primerjajte modele in pozive

Preizkusite isti poziv za prevajanje z različnimi modeli. Za izvirno besedilo in ciljni jezik uporabite spremenljivke. Primerjajte rezultate modelov, ki jih gostite sami ali jih gostijo zunanji ponudniki. [Ponudniki modelov](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Urejevalnik pozivov s spremenljivkami in predogledom prevoda" width="520">
  </picture>
</p>

### Objavite aplikacijo in spremljajte njeno delovanje

- Objavite spletno aplikacijo, vdelajte klepetalnega robota v svoje spletno mesto ali pokličite delovni tok prek [API-ja](https://docs.dify.ai/en/api-reference/guides/workflow).
- Preglejte dnevnike izvajanja, zakasnitve in porabo žetonov, da odkrijete počasne korake. Zahtevam sledite z orodji [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) ali [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Lastno gostovanje z orodjem Docker Compose

Potrebujete vsaj 2 procesorski jedri in 4 GiB pomnilnika RAM, delujočo storitev [Docker](https://docs.docker.com/get-docker/) v ozadju, Docker Compose v2.35.0 ali novejšo različico in OpenSSL.

Za **novo namestitev** zaženite te ukaze v korenskem imeniku repozitorija. Če nameščate nadgradnjo, ohranite obstoječo datoteko `.env` in sledite [navodilom za nadgradnjo](../../docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Spremenljivki `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` v datoteki `.env` dodelite ustvarjeno vrednost. Za priložene storitve ohranite privzeto vrednost spremenljivke `COMPOSE_PROFILES`. V istem imeniku `docker` zaženite storitve in preverite njihovo stanje.

```bash
docker compose up -d
docker compose ps --all
```

Ko so storitve pripravljene, odprite [http://localhost/install](http://localhost/install) in dokončajte nastavitev. Storitev `init_permissions` se izvede samo enkrat in naj bi se končala z izhodno kodo `0`.

[Nastavitve Dockerja](../../docker/README.md#configure-dify) · [Odpravljanje težav](../../docker/README.md#troubleshoot-setup-and-configuration) · [Napredne nastavitve](ADVANCED_SETUP.md) · [Zagon iz izvorne kode](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Z orodjem Docker Compose zaženite Dify Community Edition na lastni infrastrukturi. Za enotno prijavo (SSO), nadzor dostopa na podlagi vlog in namensko podporo si oglejte [Dify Enterprise](https://dify.ai/dify-enterprise).

## Skupnost in podpora

Zastavite vprašanja in delite svoje aplikacije v [razpravah na GitHubu](https://github.com/langgenius/dify/discussions) ali na [Discordu](https://discord.gg/FngNHpbcY7). Napake, ki jih lahko ponovite, prijavite prek [GitHub Issues](https://github.com/langgenius/dify/issues).

Preizkusite [Dify Cloud](https://cloud.dify.ai) brez upravljanja lastnega strežnika. [Primerjajte pakete](https://dify.ai/pricing) ali [se obrnite na podporo za Dify Cloud](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Opombe ob izdaji](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## Kako prispevati

Preberite [vodnik za prispevke](../../CONTRIBUTING.md) in si oglejte [naloge za nove sodelavce](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). Navodila za dodajanje ali posodabljanje prevodov najdete v [vodniku za internacionalizacijo](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Sodelavci projekta Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Varnost

Ranljivosti prijavite zasebno prek GitHub Security Advisories. Upoštevajte našo [varnostno politiko](../../SECURITY.md) in ne razkrivajte podrobnosti v javnih prijavah težav, razpravah ali zahtevkih za združitev.

## Licenca

[Odprtokodna licenca Dify](../../LICENSE) temelji na licenci Apache 2.0 in vsebuje dodatne pogoje.
