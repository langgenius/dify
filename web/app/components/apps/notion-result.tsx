'use client'

import { skipToken, useQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { toast } from '@/app/notifications'
import { useRouter, useSearchParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'

export function NotionResult() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const isNotion = searchParams.get('type') === 'notion'
  const notionCode = searchParams.get('code')
  const notionError = searchParams.get('error')
  const { data } = useQuery(
    consoleQuery.oauth.dataSource.binding.byProvider.get.queryOptions({
      input:
        isNotion && notionCode && !notionError
          ? { params: { provider: 'notion' }, query: { code: notionCode } }
          : skipToken,
    }),
  )

  useEffect(() => {
    if (data) router.replace('/')
  }, [data, router])

  const shownRef = useRef(false)
  useEffect(() => {
    if (!isNotion || !notionError || shownRef.current) return
    shownRef.current = true
    toast.error(notionError)
    router.replace('/')
  }, [isNotion, notionError, router])

  return null
}
