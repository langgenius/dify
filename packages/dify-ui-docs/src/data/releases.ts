import type { RichText, RichTextInline } from './rich-text'

type ReleaseSection = {
  heading: string | null
  paragraphs: RichText
  items: RichTextInline[][]
}

type ReleaseEntry = {
  version: string
  date: string | null
  sections: ReleaseSection[]
}

export type { ReleaseEntry, ReleaseSection }
