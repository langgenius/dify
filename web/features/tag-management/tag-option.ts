import type { TagResponse as Tag, TagType } from '@dify/contracts/api/console/tags/types.gen'
import type { SelectFilterProviderProps } from '@langgenius/dify-ui/select'

type CreateTagOption = {
  id: string
  name: string
  type: TagType
  binding_count: string
  isCreateOption: true
}

export type TagComboboxItem = Tag | CreateTagOption

export const isCreateTagOption = (tag: TagComboboxItem): tag is CreateTagOption => {
  return 'isCreateOption' in tag
}

export const normalizeTagName = (name: string) => name.trim().toLocaleLowerCase()

export const filterTagOption: NonNullable<SelectFilterProviderProps['filter']> = (text, query) =>
  normalizeTagName(text).includes(normalizeTagName(query))
