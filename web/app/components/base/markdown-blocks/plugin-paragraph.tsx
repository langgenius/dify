import type { ReactNode } from 'react'
import type { ExtraProps } from 'streamdown'
import type { SimplePluginInfo } from '@/app/components/base/markdown/streamdown-wrapper'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import ImageGallery from '@/app/components/base/image-gallery'
import { useObjectUrl } from '@/hooks/use-object-url'
import { pluginAssetQueryOptions } from './plugin-asset-query'
import { getMarkdownImageURL, hasImageChild } from './utils'

type PluginParagraphProps = {
  pluginInfo?: SimplePluginInfo
  node?: ExtraProps['node']
  children?: ReactNode
}

export const PluginParagraph = ({ pluginInfo, node, children }: PluginParagraphProps) => {
  const { pluginUniqueIdentifier, pluginId } = pluginInfo || {}
  const childrenNode = node?.children
  const firstChild = childrenNode?.[0]
  const isImageParagraph = firstChild?.type === 'element' && firstChild.tagName === 'img'
  const imageSrc = isImageParagraph ? firstChild.properties.src : undefined

  const { data: assetData } = useQuery(pluginAssetQueryOptions(imageSrc, pluginUniqueIdentifier))
  const blobUrl = useObjectUrl(assetData)

  const imageUrl = useMemo(() => {
    if (blobUrl) return blobUrl

    if (isImageParagraph && imageSrc) return getMarkdownImageURL(imageSrc, pluginId)

    return ''
  }, [blobUrl, imageSrc, isImageParagraph, pluginId])

  if (isImageParagraph) {
    const remainingChildren =
      Array.isArray(children) && children.length > 1 ? children.slice(1) : undefined

    return (
      <div className="markdown-img-wrapper" data-testid="image-paragraph-wrapper">
        <ImageGallery key={JSON.stringify([pluginUniqueIdentifier, imageUrl])} srcs={[imageUrl]} />
        {remainingChildren && (
          <div className="mt-2" data-testid="remaining-children">
            {remainingChildren}
          </div>
        )}
      </div>
    )
  }
  if (hasImageChild(childrenNode))
    return (
      <div className="markdown-p" data-testid="image-fallback-paragraph">
        {children}
      </div>
    )

  return <p data-testid="standard-paragraph">{children}</p>
}
