type RichTextInline =
  | { type: 'text'; value: string }
  | { type: 'code'; value: string }
  | { type: 'strong'; children: RichTextInline[] }
  | { type: 'link'; href: string; children: RichTextInline[] }

type RichTextParagraph = RichTextInline[]

type RichText = RichTextParagraph[]

export type { RichText, RichTextInline }
