import type { RichText } from './rich-text'

type ApiProp = {
  name: string
  type: string
  default: string | null
  description: RichText
  required: boolean
  deprecated: boolean
}

type ApiPropCombination = {
  props: ApiProp[]
}

type ApiInheritedProps = {
  part: string
  url: string
  props: string[]
}

type ApiAttribute = {
  name: string
  type: string | null
  description: RichText
}

type ApiPart = {
  name: string
  description: RichText
  props: ApiProp[]
  combinations: ApiPropCombination[]
  inherited: ApiInheritedProps | null
  dataAttributes: ApiAttribute[]
  cssVariables: ApiAttribute[]
}

export type { ApiAttribute, ApiPart, ApiProp, ApiPropCombination }
