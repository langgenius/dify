import { skipToken, useQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'

export function NotionResult() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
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
    if (data) void navigate('/', { replace: true })
  }, [data, navigate])

  const shownRef = useRef(false)
  useEffect(() => {
    if (!isNotion || !notionError || shownRef.current) return
    shownRef.current = true
    toast.error(notionError)
    void navigate('/', { replace: true })
  }, [isNotion, notionError, navigate])

  return null
}
