import type { SimplePluginInfo } from '@/app/components/base/markdown/streamdown-wrapper'
/**
 * @fileoverview Img component for rendering <img> tags in Markdown.
 * Extracted from the main markdown renderer for modularity.
 * Uses the ImageGallery component to display images.
 */
import { useQuery } from '@tanstack/react-query'
import { memo, useMemo } from 'react'
import ImageGallery from '@/app/components/base/image-gallery'
import { useObjectUrl } from '@/hooks/use-object-url'
import { pluginAssetQueryOptions } from './plugin-asset-query'
import { getMarkdownImageURL } from './utils'

type ImgProps = {
  src: string
  pluginInfo?: SimplePluginInfo
}

export const PluginImg = memo<ImgProps>(({ src, pluginInfo }) => {
  const { pluginUniqueIdentifier, pluginId } = pluginInfo || {}
  const { data: assetData } = useQuery(pluginAssetQueryOptions(src, pluginUniqueIdentifier))
  const blobUrl = useObjectUrl(assetData)

  const imageUrl = useMemo(() => {
    if (blobUrl) return blobUrl

    return getMarkdownImageURL(src, pluginId)
  }, [blobUrl, pluginId, src])

  const srcs = useMemo(() => [imageUrl], [imageUrl])

  return (
    <div className="markdown-img-wrapper">
      <ImageGallery key={JSON.stringify([pluginUniqueIdentifier, imageUrl])} srcs={srcs} />
    </div>
  )
})
