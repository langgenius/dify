import type { AppIconType } from '@/types/app'
import { useEffect } from 'react'
import { renderAgentFaceSvg } from '@/app/components/base/agent-faces/layers'
import { resolveAppIcon } from '@/app/components/base/app-icon/resolve'
import { appDefaultIconBackground } from '@/config'

type UseAppFaviconOptions = {
  enable?: boolean
  icon_type?: AppIconType | null
  icon?: string
  icon_background?: string | null
  icon_url?: string | null
}

export function useAppFavicon(options: UseAppFaviconOptions) {
  const { enable = true, icon_type = 'emoji', icon, icon_background, icon_url } = options

  useEffect(() => {
    let cancelled = false
    let favicon: HTMLLinkElement | null = null

    const syncFavicon = async () => {
      let href: string | null | undefined
      let type: string | undefined

      const resolved = resolveAppIcon({ icon_type, icon, icon_background, icon_url })
      if (resolved?.type === 'image') {
        href = resolved.src
      } else if (resolved?.type === 'face') {
        href = `data:image/svg+xml,${encodeURIComponent(renderAgentFaceSvg(resolved.face, icon_background))}`
        type = 'image/svg+xml'
      } else if (icon_type !== 'emoji' || icon) {
        const emoji = resolved?.emoji ?? '🤖'
        const emojiBackground =
          resolved?.type === 'emoji' && icon_background && !icon_background.includes('/')
            ? icon_background
            : appDefaultIconBackground
        href =
          'data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22>' +
          `<rect width=%22100%25%22 height=%22100%25%22 fill=%22${encodeURIComponent(emojiBackground)}%22 rx=%2230%22 ry=%2230%22 />` +
          `<text x=%2212.5%22 y=%221em%22 font-size=%2275%22>${emoji.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')}</text>` +
          '</svg>'
        type = 'image/svg+xml'
      }

      if (cancelled || !href) return

      favicon = document.createElement('link')
      favicon.dataset.difyAppFavicon = ''
      favicon.rel = 'icon'
      favicon.href = href
      if (type) favicon.type = type
      document.head.appendChild(favicon)
    }

    if (enable) void syncFavicon()

    return () => {
      cancelled = true
      favicon?.remove()
    }
  }, [enable, icon, icon_background, icon_type, icon_url])
}
