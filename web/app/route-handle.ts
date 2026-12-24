import type { ComponentType } from 'react'

export type RouteMetadata = {
  title?: string | { default: string } | { absolute: string } | null
}

export type RouteMetadataArgs = {
  params: Readonly<Record<string, string | undefined>>
  searchParams: Record<string, string | string[] | undefined>
}

export type RouteHandle = {
  routeGroup?: string
  detailSidebar?: ComponentType
  metadataModule?: {
    metadata?: RouteMetadata
    generateMetadata?: (args: RouteMetadataArgs) => RouteMetadata | Promise<RouteMetadata>
  }
}
