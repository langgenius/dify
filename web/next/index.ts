type MetadataTitle =
  | string
  | {
      default: string
      template?: string
    }
  | {
      absolute: string
    }

type MetadataIcons = {
  icon?: string
  apple?: string
}

export type Metadata = {
  title?: MetadataTitle | null
  description?: string | null
  icons?: MetadataIcons
  robots?: {
    index?: boolean
    follow?: boolean
  }
}

export type StaticImageData = {
  src: string
  height?: number
  width?: number
  blurDataURL?: string
}
