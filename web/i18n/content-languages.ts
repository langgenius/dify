/**
 * Languages offered for user content: knowledge Q&A generation and text to speech.
 *
 * Independent of the interface locales in `languages.ts`. Saved datasets and apps hold `prompt_name`
 * and `value`, so removing an interface translation must not remove a language here.
 */
export const contentLanguages = [
  {
    value: 'en-US',
    name: 'English (United States)',
    prompt_name: 'English',
    example: 'Hello, Dify!',
  },
  {
    value: 'zh-Hans',
    name: '简体中文',
    prompt_name: 'Chinese Simplified',
    example: '你好，Dify！',
  },
  {
    value: 'zh-Hant',
    name: '繁體中文',
    prompt_name: 'Chinese Traditional',
    example: '你好，Dify！',
  },
  {
    value: 'pt-BR',
    name: 'Português (Brasil)',
    prompt_name: 'Portuguese',
    example: 'Olá, Dify!',
  },
  {
    value: 'es-ES',
    name: 'Español (España)',
    prompt_name: 'Spanish',
    example: '¡Hola, Dify!',
  },
  {
    value: 'fr-FR',
    name: 'Français (France)',
    prompt_name: 'French',
    example: 'Bonjour, Dify!',
  },
  {
    value: 'de-DE',
    name: 'Deutsch (Deutschland)',
    prompt_name: 'German',
    example: 'Hallo, Dify!',
  },
  {
    value: 'ja-JP',
    name: '日本語 (日本)',
    prompt_name: 'Japanese',
    example: 'こんにちは、Dify!',
  },
  {
    value: 'ko-KR',
    name: '한국어 (대한민국)',
    prompt_name: 'Korean',
    example: '안녕하세요, Dify!',
  },
  {
    value: 'lo-LA',
    name: 'ລາວ (ລາວ)',
    prompt_name: 'Lao',
    example: 'ສະບາຍດີ, Dify!',
  },
  {
    value: 'ru-RU',
    name: 'Русский (Россия)',
    prompt_name: 'Russian',
    example: ' Привет, Dify!',
  },
  {
    value: 'it-IT',
    name: 'Italiano (Italia)',
    prompt_name: 'Italian',
    example: 'Ciao, Dify!',
  },
  {
    value: 'th-TH',
    name: 'ไทย (ประเทศไทย)',
    prompt_name: 'Thai',
    example: 'สวัสดี Dify!',
  },
  {
    value: 'uk-UA',
    name: 'Українська (Україна)',
    prompt_name: 'Ukrainian',
    example: 'Привет, Dify!',
  },
  {
    value: 'vi-VN',
    name: 'Tiếng Việt (Việt Nam)',
    prompt_name: 'Vietnamese',
    example: 'Xin chào, Dify!',
  },
  {
    value: 'ro-RO',
    name: 'Română (România)',
    prompt_name: 'Romanian',
    example: 'Salut, Dify!',
  },
  {
    value: 'pl-PL',
    name: 'Polski (Polish)',
    prompt_name: 'Polish',
    example: 'Cześć, Dify!',
  },
  {
    value: 'hi-IN',
    name: 'Hindi (India)',
    prompt_name: 'Hindi',
    example: 'नमस्ते, Dify!',
  },
  {
    value: 'tr-TR',
    name: 'Türkçe',
    prompt_name: 'Türkçe',
    example: 'Selam!',
  },
  {
    value: 'fa-IR',
    name: 'Farsi (Iran)',
    prompt_name: 'Farsi',
    example: 'سلام, دیفای!',
  },
  {
    value: 'sl-SI',
    name: 'Slovenščina (Slovenija)',
    prompt_name: 'Slovensko',
    example: 'Zdravo, Dify!',
  },
  {
    value: 'id-ID',
    name: 'Bahasa Indonesia',
    prompt_name: 'Indonesian',
    example: 'Halo, Dify!',
  },
  {
    value: 'nl-NL',
    name: 'Nederlands (Nederland)',
    prompt_name: 'Dutch',
    example: 'Hallo, Dify!',
  },
  {
    value: 'ar-TN',
    name: 'العربية (تونس)',
    prompt_name: 'Tunisian Arabic',
    example: 'مرحبا، Dify!',
  },
  {
    value: 'az-AZ',
    name: 'Azərbaycan dili (Azərbaycan)',
    prompt_name: 'Azerbaijani',
    example: 'Salam, Dify!',
  },
] as const
