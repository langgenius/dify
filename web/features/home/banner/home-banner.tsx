'use client'

import { useSuspenseQuery } from '@tanstack/react-query'
import { useLocale } from '#i18n'
import { homeExploreBannersQueryOptions } from '../queries'
import { Banner } from './banner'

export function HomeBanner() {
  const locale = useLocale()
  const { data: banners } = useSuspenseQuery(homeExploreBannersQueryOptions(locale))

  return <Banner banners={banners} />
}
