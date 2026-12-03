import type { RichText } from './rich-text'
import type { SyntaxToken } from './syntax'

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
  part: string | null
  url: string
  props: ApiProp[]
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

type ApiReturn = {
  type: string
  description: RichText
  callSignatures: string[]
  members: ApiProp[]
}

type ApiFunction = {
  name: string
  description: RichText
  signature: string
  parameters: ApiProp[]
  returns: ApiReturn | null
}

type ApiReference = {
  parts: ApiPart[]
  functions: ApiFunction[]
}

type ApiPropView = ApiProp & {
  typeTokens: SyntaxToken[]
  defaultTokens: SyntaxToken[] | null
}

type ApiPartView = Omit<ApiPart, 'props' | 'inherited'> & {
  props: ApiPropView[]
  inherited: (Omit<ApiInheritedProps, 'props'> & { props: ApiPropView[] }) | null
}

type ApiReturnView = Omit<ApiReturn, 'callSignatures' | 'members'> & {
  typeTokens: SyntaxToken[]
  callSignatures: SyntaxToken[][]
  members: ApiPropView[]
}

type ApiFunctionView = Omit<ApiFunction, 'parameters' | 'returns'> & {
  signatureTokens: SyntaxToken[]
  parameters: ApiPropView[]
  returns: ApiReturnView | null
}

export type {
  ApiAttribute,
  ApiFunction,
  ApiFunctionView,
  ApiInheritedProps,
  ApiPart,
  ApiPartView,
  ApiProp,
  ApiPropCombination,
  ApiPropView,
  ApiReference,
  ApiReturn,
  ApiReturnView,
}
