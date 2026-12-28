import type { BannerResponse } from '@dify/contracts/api/console/explore/types.gen'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { trackEvent } from '@/app/components/base/amplitude/utils'

type BannerItemProps = {
  banner: BannerResponse
  sort: number
  language: string
  accountId?: string
  titleId: string
}

export function BannerItem({ banner, sort, language, accountId, titleId }: BannerItemProps) {
  const { category, title, description, 'img-src': imgSrc } = banner.content

  const handleBannerClick = () => {
    trackEvent('explore_banner_click', {
      banner_id: banner.id,
      title,
      sort,
      link: banner.link,
      page: 'explore',
      language,
      account_id: accountId,
      event_time: Date.now(),
    })
  }

  return (
    <article className="relative flex h-56 w-full items-start overflow-hidden rounded-2xl bg-components-panel-on-panel-item-bg shadow-xs after:pointer-events-none after:absolute after:inset-0 after:rounded-2xl after:content-[''] has-[>a:focus-visible]:after:outline-2 has-[>a:focus-visible]:after:-outline-offset-2 has-[>a:focus-visible]:after:outline-state-accent-solid has-[>a:focus-visible]:after:outline-solid @min-[996px]/banner:h-46">
      <div className="pointer-events-none relative min-w-px flex-1 self-stretch rounded-2xl py-6 ps-8">
        <div className="flex min-h-24 w-full flex-col gap-1 py-1 @min-[996px]/banner:flex-row @min-[996px]/banner:flex-wrap @min-[996px]/banner:items-end">
          <div className="flex min-w-0 flex-col pe-4 @min-[996px]/banner:max-w-170 @min-[996px]/banner:min-w-120 @min-[996px]/banner:flex-[1_0_0]">
            <p className="line-clamp-1 h-[1.8rem] w-full title-4xl-semi-bold wrap-break-word text-dify-logo-blue">
              {category}
            </p>
            <p
              id={titleId}
              className="line-clamp-2 min-h-[3.6rem] w-full title-4xl-semi-bold wrap-break-word text-dify-logo-black"
            >
              {title}
            </p>
          </div>

          <div className="flex min-w-0 items-end pe-4 @min-[996px]/banner:max-w-150 @min-[996px]/banner:min-w-60 @min-[996px]/banner:flex-[1_0_0] @min-[996px]/banner:py-1">
            <p className="line-clamp-3 min-w-0 flex-1 overflow-hidden body-sm-regular text-text-tertiary">
              {description}
            </p>
          </div>
        </div>
      </div>

      <div className="pointer-events-none relative hidden w-[213.65px] max-w-[213.65px] shrink-0 flex-col items-end justify-center self-stretch p-2 @min-[720px]/banner:flex">
        <img
          src={imgSrc}
          alt=""
          width={200}
          height={168}
          className="aspect-20/17 w-full shrink-0 rounded-xl object-cover"
        />
      </div>

      {banner.link && (
        <a
          href={banner.link}
          target="_blank"
          rel="noopener noreferrer"
          aria-labelledby={titleId}
          className="absolute inset-0 touch-manipulation rounded-2xl outline-hidden"
          onClick={handleBannerClick}
        >
          <span className="sr-only">{title}</span>
        </a>
      )}
    </article>
  )
}

export function BannerItemSkeleton() {
  return <Skeleton className="h-56 w-full rounded-2xl @min-[996px]/banner:h-46" />
}
