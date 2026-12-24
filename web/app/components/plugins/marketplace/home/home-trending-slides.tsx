import type {
  BannerAd,
  BannerBlog,
  BannerEvent,
  BannerRecommend,
  BannerRecommendCard,
  MarketplaceTemplate,
  PluginBanner,
} from '@dify/contracts/marketplace'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { MarketplaceBannerPage } from './banners'
import type { Plugin } from '@/app/components/plugins/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useRef, useState } from 'react'
import { useTranslation } from '#i18n'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import Partner from '@/app/components/plugins/base/badges/partner'
import Verified from '@/app/components/plugins/base/badges/verified'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { reportRequestError } from '@/app/query-error-toast'
import { resolveMarketplaceAssetUrl } from '@/features/marketplace/api'
import {
  getPluginDetailPath,
  getTemplateDetailPath,
  marketplaceLinks,
} from '@/features/marketplace/links'
import Link from '@/next/link'
import { useRouter } from '@/next/navigation'
import { marketplaceClient } from '@/service/marketplace'
import { resolveEmoji } from '@/utils/emoji'
import {
  rememberMarketplaceSiteReferrer,
  trackMarketplaceSiteEvent,
} from '@/utils/marketplace-site-track'
import { PluginDetailDialogContent } from '../detail-dialog'
import PluginIdentityIcon from '../plugin-identity-icon'
import { TemplateDetailDialogContent } from '../templates/template-detail-dialog'
import { useOptionalTemplateDetailRoute } from '../templates/use-optional-template-detail-route'
import { useMarketplaceDetailNavigation } from '../use-detail-navigation'
import background from './assets/background.webp'
import {
  EMBEDDED_MOBILE_BANNER_MEDIA,
  MARKETPLACE_MOBILE_BANNER_MEDIA,
  marketplaceTabletBannerMedia,
  resolveEventAdBannerImageSrcs,
} from './event-ad-banner-image'
import { buildMarketplaceBannerClickProperties } from './home-trending-track'
import styles from './home-trending.module.css'
import { sanitizeMarketplaceHref } from './marketplace-href'

const getPluginIdentity = (itemId: string) => {
  const [org, name, ...rest] = itemId.split('/')
  if (!org || !name || rest.length > 0) return null
  return { org, name }
}

const pathFromHref = (href: string) => {
  if (href.startsWith('/') && !href.startsWith('//')) return href
  try {
    return new URL(href).pathname
  } catch {
    return href
  }
}

const pluginIdentityFromHref = (href: string) => {
  const parts = pathFromHref(href).split('/').filter(Boolean)
  const index = parts.findIndex((part) => part === 'plugin' || part === 'plugins')
  if (index < 0 || index + 2 >= parts.length) return null
  const org = decodeURIComponent(parts[index + 1] ?? '')
  const name = decodeURIComponent(parts[index + 2] ?? '')
  if (!org || !name) return null
  return { org, name }
}

const templateIdFromHref = (href: string) => {
  const path = pathFromHref(href)
  const tid = new URL(path, 'https://marketplace.local').searchParams.get('tid')
  if (tid) return tid
  const parts = path.split('/').filter(Boolean)
  if (parts[0] === 'templates' && parts[1]) return decodeURIComponent(parts[1])
  return null
}

const pluginFromRecommendCard = (card: BannerRecommendCard): Plugin | null => {
  if (card.item_type !== 'plugin') return null
  const identity = getPluginIdentity(card.item_id) ?? pluginIdentityFromHref(card.link)
  if (!identity) return null

  return {
    type: 'plugin',
    org: identity.org,
    name: identity.name,
    plugin_id: `${identity.org}/${identity.name}`,
    version: '',
    latest_version: '',
    latest_package_identifier: '',
    icon: card.icon_url ?? '',
    verified: Boolean(card.badges?.includes('verified')),
    label: { 'en-US': card.display_name },
    brief: {},
    description: {},
    introduction: '',
    repository: '',
    category: PluginCategoryEnum.tool,
    install_count: 0,
    endpoint: { settings: [] },
    tags: [],
    badges: card.badges ?? null,
    verification: {
      authorized_category: card.badges?.includes('partner') ? 'partner' : 'community',
    },
    from: 'marketplace',
  }
}

const templateFromRecommendCard = (card: BannerRecommendCard): MarketplaceTemplate | null => {
  if (card.item_type !== 'template') return null
  const id = card.item_id || templateIdFromHref(card.link)
  if (!id) return null

  return {
    id,
    template_name: card.display_name,
    overview: '',
    icon: card.icon ?? '',
    icon_background: card.icon_background ?? '',
    icon_file_key: '',
    publisher_unique_handle: card.creator,
    usage_count: 0,
    categories: [],
    badges: card.badges,
  }
}

const getLocalCardHref = (card: BannerRecommendCard) => {
  if (card.item_type === 'plugin') {
    const identity = getPluginIdentity(card.item_id)
    if (identity) return getPluginDetailPath(identity)
  }

  if (card.item_type === 'template')
    return getTemplateDetailPath({
      id: card.item_id,
      publisher_unique_handle: card.creator || 'template',
    })

  return '/'
}

const getCardHref = (card: BannerRecommendCard, isMarketplacePlatform: boolean) => {
  if (isMarketplacePlatform) return getLocalCardHref(card)
  const deliveryHref = card.link ? sanitizeMarketplaceHref(card.link) : null
  if (deliveryHref) return deliveryHref

  return getLocalCardHref(card)
}

const recommendCardClassName = cn(
  styles.card,
  'flex h-[116px] shrink-0 flex-col items-start justify-between overflow-hidden rounded-lg bg-background-default-dodge p-3.5',
)
const focusableRecommendCardClassName = cn(
  recommendCardClassName,
  'outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
)

const getCardCreator = (card: BannerRecommendCard) => {
  if (card.creator) return card.creator
  // Template item_id is a UUID, not org/name, so author has to come from the payload.
  if (card.item_type !== 'plugin') return ''

  return card.item_id.split('/')[0] || ''
}

const getBannerFrameProps = (banner: PluginBanner, page: MarketplaceBannerPage) => ({
  banner_id: banner.id,
  sort: banner.sort,
  page,
  language: banner.language,
  style_type: banner.style_type,
})

const trackMarketplaceBannerClick = (
  banner: PluginBanner,
  cardClick?: Parameters<typeof buildMarketplaceBannerClickProperties>[1],
) => {
  trackMarketplaceSiteEvent(
    'marketplace_banner_click',
    buildMarketplaceBannerClickProperties(banner, cardClick),
  )
}

function TrendingCopy({
  banner,
  isMarketplacePlatform,
}: {
  banner: BannerRecommend
  isMarketplacePlatform: boolean
}) {
  const { t } = useTranslation(['plugin'])
  const heading = banner.content.heading || t(($) => $['marketplace.home.trendingTitle'])
  const description =
    banner.content.description ||
    banner.content.subheadings?.join(' · ') ||
    t(($) => $['marketplace.home.trendingDescription'])

  return (
    <div
      className={cn(
        styles.copy,
        'flex min-w-0 flex-col items-start overflow-hidden p-5',
        isMarketplacePlatform ? styles.marketplaceCopy : styles.embeddedCopy,
      )}
    >
      <div className="flex w-full flex-col items-start gap-2 overflow-hidden">
        <p className="shrink-0 rounded-sm bg-state-accent-hover-alt px-1.5 py-0.5 text-[10px] leading-3 font-semibold tracking-[-0.2px] text-text-accent">
          {banner.title}
        </p>
        <h2 className="shrink-0 text-xl leading-6 font-semibold tracking-[-0.4px] text-text-primary">
          {heading}
        </h2>
        <p
          className={cn(
            styles.copyDescription,
            'w-full text-[13px] leading-5 font-normal tracking-[-0.065px] text-text-tertiary',
          )}
        >
          {description}
        </p>
      </div>
    </div>
  )
}

function trackRecommendCardClick(
  banner: BannerRecommend,
  card: BannerRecommendCard,
  page: MarketplaceBannerPage,
  href: string,
) {
  trackEvent('marketplace_banner_item_click', {
    ...getBannerFrameProps(banner, page),
    item_type: card.item_type,
    item_id: card.item_id,
    card_position: card.card_position,
    theme_type: banner.content.theme_type,
    auto_batch_id: card.auto_batch_id ?? null,
  })
  rememberMarketplaceSiteReferrer(card.item_id, 'banner')
  trackMarketplaceBannerClick(banner, {
    item_id: card.item_id,
    item_type: card.item_type,
    display_name: card.display_name,
    link: href,
  })
}

function RecommendCardFace({ card }: { card: BannerRecommendCard }) {
  const { t } = useTranslation(['plugin'])
  const iconURL = resolveMarketplaceAssetUrl(card.icon_url)
  const creator = getCardCreator(card)
  const isPartner = card.badges?.includes('partner')
  const isVerified = card.badges?.includes('verified')

  return (
    <>
      {card.item_type === 'plugin' ? (
        <PluginIdentityIcon
          size={40}
          emojiSize={20}
          src={
            iconURL ||
            (card.icon ? { content: card.icon, background: card.icon_background } : undefined)
          }
          className={styles.cardIcon}
        />
      ) : (
        <div
          className={cn(
            styles.cardIcon,
            'flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-[10px] border-[0.5px] border-components-panel-border-subtle bg-background-default-dodge',
          )}
          style={{
            backgroundColor: !iconURL ? card.icon_background : undefined,
          }}
        >
          {iconURL ? (
            <img
              src={iconURL}
              width={40}
              height={40}
              alt=""
              aria-hidden
              className="size-full object-contain object-center"
            />
          ) : card.icon ? (
            <span className="text-xl leading-none">{resolveEmoji(card.icon)}</span>
          ) : (
            <span aria-hidden="true" className="i-ri-image-line size-5 text-text-quaternary" />
          )}
        </div>
      )}

      <div className={cn(styles.cardMeta, 'flex w-full items-end gap-1')}>
        <div className="flex min-w-0 flex-1 flex-col items-start gap-[3px]">
          <div className="flex w-full min-w-0 items-center gap-[3px]">
            <h3 className="min-w-0 truncate text-sm leading-[normal] font-medium text-text-primary">
              {card.display_name}
            </h3>
            {(isPartner || isVerified) && (
              <div className="flex shrink-0 items-start gap-[3.5px]">
                {isPartner && (
                  <Partner className="size-3.5" text={t(($) => $['marketplace.partnerTip'])} />
                )}
                {isVerified && (
                  <Verified className="size-3.5" text={t(($) => $['marketplace.verifiedTip'])} />
                )}
              </div>
            )}
          </div>
          {creator && (
            <p className="w-full truncate text-xs leading-[normal] font-normal text-text-tertiary">
              {t(($) => $['marketplace.home.trendingByCreator'], { creator })}
            </p>
          )}
        </div>
        <span className="shrink-0 rounded-full bg-background-section-burn px-1.5 py-[3px] text-[10px] leading-3 font-normal text-text-primary">
          {t(($) => $['marketplace.home.trendingView'])}
        </span>
      </div>
    </>
  )
}

function EmbeddedRecommendPluginCard(props: Parameters<typeof CloudRecommendPluginCard>[0]) {
  const navigation = useMarketplaceDetailNavigation()
  const href = navigation.pluginHref(props.initialPlugin)
  if (!href) return <CloudRecommendPluginCard {...props} />

  return (
    <Link
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={props.card.display_name}
      className={focusableRecommendCardClassName}
      onClick={() => trackRecommendCardClick(props.banner, props.card, props.page, href)}
    >
      <RecommendCardFace card={props.card} />
    </Link>
  )
}

function CloudRecommendPluginCard({
  banner,
  card,
  initialPlugin,
  page,
}: {
  banner: BannerRecommend
  card: BannerRecommendCard
  initialPlugin: Plugin
  page: MarketplaceBannerPage
}) {
  const [plugin, setPlugin] = useState(initialPlugin)
  if (plugin.plugin_id !== initialPlugin.plugin_id) setPlugin(initialPlugin)
  const href = marketplaceLinks.plugin({
    org: plugin.org,
    name: plugin.name,
    type: 'plugin',
  })

  return (
    <Dialog>
      <DialogTrigger
        aria-label={card.display_name}
        className={cn(recommendCardClassName, 'border-0 text-start')}
        onClick={() => {
          trackRecommendCardClick(banner, card, page, href)
          if (plugin.latest_package_identifier) return

          void marketplaceClient
            .pluginDetail({ params: { organization: plugin.org, pluginName: plugin.name } })
            .then((response) => {
              const info = response.data.plugin
              setPlugin((current) => ({
                ...current,
                latest_package_identifier: info.latest_package_identifier,
                latest_version: info.latest_version,
                version: info.latest_version,
                category: info.category ?? current.category,
              }))
            })
            // The dialog stays open without an installable version, so the lookup failure is reported.
            .catch(reportRequestError)
        }}
      >
        <RecommendCardFace card={card} />
      </DialogTrigger>
      <PluginDetailDialogContent plugin={plugin} />
    </Dialog>
  )
}

function EmbeddedRecommendTemplateCard(props: Parameters<typeof CloudRecommendTemplateCard>[0]) {
  const navigation = useMarketplaceDetailNavigation()
  const href = navigation.templateHref(props.template)
  if (!href) return <CloudRecommendTemplateCard {...props} />

  return (
    <Link
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={props.card.display_name}
      className={focusableRecommendCardClassName}
      onClick={() => trackRecommendCardClick(props.banner, props.card, props.page, href)}
    >
      <RecommendCardFace card={props.card} />
    </Link>
  )
}

function CloudRecommendTemplateCard({
  banner,
  card,
  template,
  page,
}: {
  banner: BannerRecommend
  card: BannerRecommendCard
  template: MarketplaceTemplate
  page: MarketplaceBannerPage
}) {
  const detailActionsRef = useRef<DialogActions>(null)
  const router = useRouter()
  const templateDetailRoute = useOptionalTemplateDetailRoute()
  const href = marketplaceLinks.template(template)

  if (templateDetailRoute)
    return (
      <button
        type="button"
        aria-label={card.display_name}
        className={cn(focusableRecommendCardClassName, 'border-0 text-start')}
        onClick={() => {
          trackRecommendCardClick(banner, card, page, href)
          templateDetailRoute.open(template)
        }}
      >
        <RecommendCardFace card={card} />
      </button>
    )

  return (
    <Dialog actionsRef={detailActionsRef}>
      <DialogTrigger
        aria-label={card.display_name}
        className={cn(recommendCardClassName, 'border-0 text-start')}
        onClick={() => trackRecommendCardClick(banner, card, page, href)}
      >
        <RecommendCardFace card={card} />
      </DialogTrigger>
      <TemplateDetailDialogContent
        template={template}
        onInstall={() => {
          detailActionsRef.current?.close()
          router.push(`/apps?template-id=${encodeURIComponent(template.id)}`)
        }}
      />
    </Dialog>
  )
}

function TrendingCard({
  banner,
  card,
  isMarketplacePlatform,
  page,
}: {
  banner: BannerRecommend
  card: BannerRecommendCard
  isMarketplacePlatform: boolean
  page: MarketplaceBannerPage
}) {
  if (!isMarketplacePlatform) {
    if (card.item_type === 'plugin') {
      const embeddedPlugin = pluginFromRecommendCard(card)
      if (embeddedPlugin) {
        return (
          <EmbeddedRecommendPluginCard
            banner={banner}
            card={card}
            initialPlugin={embeddedPlugin}
            page={page}
          />
        )
      }
    }

    if (card.item_type === 'template') {
      const embeddedTemplate = templateFromRecommendCard(card)
      if (embeddedTemplate) {
        return (
          <EmbeddedRecommendTemplateCard
            banner={banner}
            card={card}
            template={embeddedTemplate}
            page={page}
          />
        )
      }
    }
  }

  const href = getCardHref(card, isMarketplacePlatform)
  if (!href) return null
  const opensInNewTab = !isMarketplacePlatform && /^https?:\/\//.test(href)

  return (
    <Link
      href={href}
      target={opensInNewTab ? '_blank' : undefined}
      rel={opensInNewTab ? 'noopener noreferrer' : undefined}
      aria-label={card.display_name}
      onClick={() => {
        trackRecommendCardClick(banner, card, page, href)
      }}
      className={focusableRecommendCardClassName}
    >
      <RecommendCardFace card={card} />
    </Link>
  )
}

function TrendingRecommendationSlide({
  banner,
  isMarketplacePlatform,
  page,
}: {
  banner: BannerRecommend
  isMarketplacePlatform: boolean
  page: MarketplaceBannerPage
}) {
  return (
    <div
      className={cn(
        'flex h-[200px] w-full overflow-hidden rounded-2xl bg-background-body',
        isMarketplacePlatform && styles.stackedSlide,
      )}
    >
      <TrendingCopy banner={banner} isMarketplacePlatform={isMarketplacePlatform} />
      <div
        className={cn(
          styles.recommendVisual,
          'relative h-[200px] shrink-0 overflow-hidden rounded-xl bg-background-body',
          isMarketplacePlatform && styles.stackedVisual,
        )}
      >
        <img
          src={background.src}
          width={1600}
          height={900}
          alt=""
          aria-hidden
          className={cn(
            styles.recommendBackdrop,
            'absolute inset-s-[-990px] top-[-173px] h-[1201px] w-[2135px] max-w-none opacity-80',
          )}
        />
        <div
          aria-hidden
          className={cn(
            styles.recommendBackdrop,
            'absolute inset-0 bg-text-accent mix-blend-color',
          )}
        />

        <div className={cn(styles.recommendCards, 'relative z-10 h-full items-center')}>
          {banner.content.cards.map((card) => (
            <TrendingCard
              key={`${card.item_type}:${card.item_id}`}
              banner={banner}
              card={card}
              isMarketplacePlatform={isMarketplacePlatform}
              page={page}
            />
          ))}
        </div>
      </div>
    </div>
  )
}

function BlogBannerSlide({
  banner,
  isMarketplacePlatform,
  page,
}: {
  banner: BannerBlog
  isMarketplacePlatform: boolean
  page: MarketplaceBannerPage
}) {
  const { t } = useTranslation(['plugin'])
  const href = sanitizeMarketplaceHref(banner.content.link)
  if (!href) return null
  const opensInNewTab = /^https?:\/\//.test(href)
  const coverSrc = resolveMarketplaceAssetUrl(banner.content.cover_image)

  return (
    <Link
      href={href}
      target={opensInNewTab ? '_blank' : undefined}
      rel={opensInNewTab ? 'noopener noreferrer' : undefined}
      onClick={() => {
        trackEvent('marketplace_banner_click', getBannerFrameProps(banner, page))
        trackMarketplaceBannerClick(banner)
      }}
      aria-label={t(($) => $['marketplace.home.trendingReadMoreAbout'], {
        title: banner.content.blog_title,
      })}
      className={cn(
        'flex h-[200px] w-full overflow-hidden rounded-2xl bg-background-body outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        isMarketplacePlatform && styles.stackedSlide,
      )}
    >
      <div
        className={cn(
          'flex min-w-0 flex-1 flex-col items-start overflow-hidden px-6 py-5',
          isMarketplacePlatform && styles.stackedCopy,
        )}
      >
        <div className="flex min-h-0 w-full flex-1 flex-col items-start gap-2">
          <div className="flex w-full min-w-0 items-center">
            <p
              className={cn(
                'max-w-full min-w-0 rounded-sm bg-state-success-hover-alt px-1.5 py-0.5 text-[10px] leading-3 font-semibold tracking-[-0.2px] text-text-success',
                isMarketplacePlatform && styles.blogTag,
              )}
            >
              {banner.title}
            </p>
          </div>
          <div className="flex min-h-0 w-full max-w-[800px] flex-1 flex-col items-start gap-3">
            <h2
              className={cn(
                'w-full min-w-0 shrink-0 text-xl leading-6 font-semibold tracking-[-0.4px] text-text-primary',
                isMarketplacePlatform && styles.blogTitle,
              )}
            >
              {banner.content.blog_title}
            </h2>
            <div
              className={cn(
                'flex min-h-0 w-full flex-1 flex-col items-start gap-2',
                isMarketplacePlatform && styles.stackedCopyMeta,
              )}
            >
              {banner.content.subtitle && (
                <p
                  className={cn(
                    'w-full min-w-0 shrink-0 text-[15px] leading-[18px] font-normal tracking-[-0.3px] text-text-primary',
                    isMarketplacePlatform && styles.blogSubtitle,
                  )}
                >
                  {banner.content.subtitle}
                </p>
              )}
              {banner.content.description && (
                <p
                  className={cn(
                    styles.updatesDescription,
                    'min-h-0 w-full min-w-0 overflow-hidden text-[13px] leading-5 font-normal tracking-[-0.065px] text-text-tertiary',
                  )}
                >
                  {banner.content.description}
                </p>
              )}
              <span
                aria-hidden
                className={cn(
                  'flex shrink-0 items-center gap-1 text-[13px] leading-[normal] font-medium text-text-accent underline decoration-[10%] underline-offset-2',
                  isMarketplacePlatform && styles.readMoreDesktop,
                )}
              >
                <span>{t(($) => $['marketplace.home.trendingReadMore'])}</span>
                <span className="i-ri-arrow-right-s-line size-4" />
              </span>
            </div>
          </div>
        </div>
      </div>
      {coverSrc ? (
        <img
          src={coverSrc}
          width={400}
          height={200}
          alt=""
          aria-hidden
          className={cn(
            styles.updatesArt,
            isMarketplacePlatform && styles.stackedVisual,
            'h-[200px] shrink-0 rounded-2xl object-cover object-left',
          )}
        />
      ) : null}
    </Link>
  )
}

function ImageBannerSlide({
  banner,
  isMarketplacePlatform,
  page,
}: {
  banner: BannerEvent | BannerAd
  isMarketplacePlatform: boolean
  page: MarketplaceBannerPage
}) {
  const href = sanitizeMarketplaceHref(banner.content.link)
  if (!href) return null
  const resolved = resolveEventAdBannerImageSrcs({
    desktop: resolveMarketplaceAssetUrl(banner.content.images.desktop),
    tablet: resolveMarketplaceAssetUrl(banner.content.images.tablet) || undefined,
    mobile: resolveMarketplaceAssetUrl(banner.content.images.mobile) || undefined,
  })

  return (
    <Link
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={() => {
        trackEvent('marketplace_banner_click', getBannerFrameProps(banner, page))
        trackMarketplaceBannerClick(banner)
      }}
      aria-label={banner.content.alt_text || banner.title}
      className={cn(
        'block h-[200px] w-full overflow-hidden rounded-2xl outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        isMarketplacePlatform && styles.imageSlide,
      )}
    >
      <picture className="block size-full">
        <source
          media={
            isMarketplacePlatform ? MARKETPLACE_MOBILE_BANNER_MEDIA : EMBEDDED_MOBILE_BANNER_MEDIA
          }
          srcSet={resolved.mobile}
        />
        {resolved.tablet && (
          <source
            media={marketplaceTabletBannerMedia(isMarketplacePlatform)}
            srcSet={resolved.tablet}
          />
        )}
        <img
          src={resolved.desktop}
          width={1200}
          height={200}
          alt=""
          aria-hidden
          className="size-full object-cover object-left"
        />
      </picture>
    </Link>
  )
}

export function HomeBannerSlide({
  banner,
  isMarketplacePlatform,
  page,
}: {
  banner: PluginBanner
  isMarketplacePlatform: boolean
  page: MarketplaceBannerPage
}) {
  if (banner.style_type === 'blog')
    return (
      <BlogBannerSlide banner={banner} isMarketplacePlatform={isMarketplacePlatform} page={page} />
    )

  if (banner.style_type === 'event' || banner.style_type === 'ad')
    return (
      <ImageBannerSlide banner={banner} isMarketplacePlatform={isMarketplacePlatform} page={page} />
    )

  return (
    <TrendingRecommendationSlide
      banner={banner}
      isMarketplacePlatform={isMarketplacePlatform}
      page={page}
    />
  )
}
