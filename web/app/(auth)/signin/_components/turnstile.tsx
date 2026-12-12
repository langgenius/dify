import type { Ref } from 'react'
import type { ResolvedTheme } from '@/features/theme/theme'
import type { Locale } from '@/i18n/locale'
import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { useEffect, useEffectEvent, useImperativeHandle, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { useResolvedTheme } from '@/features/theme/hooks'
import Script from '@/next/script'

const TURNSTILE_SCRIPT_SRC = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'

// Official Cloudflare Turnstile supported language codes; unsupported locales fall back to 'auto'.
const TURNSTILE_LANGUAGE_BY_LOCALE = {
  'ar-TN': 'ar',
  'az-AZ': 'auto',
  'de-DE': 'de',
  'en-US': 'en',
  'es-ES': 'es',
  'fa-IR': 'fa',
  'fr-FR': 'fr',
  'hi-IN': 'hi',
  'id-ID': 'id',
  'it-IT': 'it',
  'ja-JP': 'ja',
  'ko-KR': 'ko',
  'lo-LA': 'auto',
  'nl-NL': 'nl',
  'pl-PL': 'pl',
  'pt-BR': 'pt-br',
  'ro-RO': 'ro',
  'ru-RU': 'ru',
  'sl-SI': 'sl',
  'th-TH': 'th',
  'tr-TR': 'tr',
  'uk-UA': 'uk',
  'vi-VN': 'vi',
  'zh-Hans': 'zh-cn',
  'zh-Hant': 'zh-tw',
} as const satisfies Record<Locale, string>

type TurnstileLanguage = (typeof TURNSTILE_LANGUAGE_BY_LOCALE)[Locale]

type TurnstileAction = 'signin_code' | 'signin_code_verify'

const getTurnstileLanguage = (locale: Locale): TurnstileLanguage =>
  TURNSTILE_LANGUAGE_BY_LOCALE[locale] ?? 'auto'

export type TurnstileRenderOptions = {
  sitekey: string
  action: TurnstileAction
  appearance: 'always'
  language: TurnstileLanguage
  size: 'flexible'
  theme: ResolvedTheme
  callback: (token: string) => void
  'error-callback': (errorCode: string) => boolean
  'expired-callback': () => void
  'timeout-callback': () => void
  'unsupported-callback': () => void
}

export type TurnstileApi = {
  render: (container: HTMLElement, options: TurnstileRenderOptions) => string
  reset: (widgetId: string) => void
  remove: (widgetId: string) => void
}

type TurnstileWindow = Window & {
  turnstile?: TurnstileApi
}

const getTurnstileApi = (node?: Node | null): TurnstileApi | undefined => {
  const win = (node?.ownerDocument?.defaultView ??
    (typeof window === 'undefined' ? undefined : window)) as TurnstileWindow | undefined
  return win?.turnstile
}

export type TurnstileActions = {
  reset: () => void
}

type TurnstileProps = {
  actionsRef?: Ref<TurnstileActions>
  action: TurnstileAction
  siteKey: string
  onVerify: (token: string) => void
  onInvalidate: () => void
  onError?: () => void
}

export default function Turnstile({
  actionsRef,
  action,
  siteKey,
  onVerify,
  onInvalidate,
  onError,
}: TurnstileProps) {
  const { t } = useTranslation(['common', 'login'])
  const locale = useLocale()
  const theme = useResolvedTheme()
  const language = getTurnstileLanguage(locale)
  const containerRef = useRef<HTMLDivElement>(null)
  const widgetIdRef = useRef<string | undefined>(undefined)
  const hasVerifiedTokenRef = useRef(false)
  const lastRenderedConfigRef = useRef<{
    language: TurnstileLanguage
    siteKey: string
    theme: ResolvedTheme
  } | null>(null)
  const onErrorRef = useRef(onError)
  const [hasError, setHasError] = useState(false)
  const [isScriptReady, setIsScriptReady] = useState(() => Boolean(getTurnstileApi()))
  const [scriptGeneration, setScriptGeneration] = useState(0)

  useEffect(() => {
    onErrorRef.current = onError
  }, [onError])

  const reportChallengeError = () => {
    hasVerifiedTokenRef.current = false
    onErrorRef.current?.()
    setHasError(true)
  }

  const handleWidgetVerify = useEffectEvent((token: string) => {
    hasVerifiedTokenRef.current = true
    onVerify(token)
  })

  const handleWidgetInvalidate = useEffectEvent(() => {
    hasVerifiedTokenRef.current = false
    onInvalidate()
  })

  const handleWidgetError = useEffectEvent(() => {
    reportChallengeError()
  })

  useImperativeHandle(
    actionsRef,
    () => ({
      reset: () => {
        const turnstile = getTurnstileApi(containerRef.current)
        const widgetId = widgetIdRef.current
        if (!turnstile || !widgetId) return

        hasVerifiedTokenRef.current = false
        try {
          turnstile.reset(widgetId)
        } catch {
          onErrorRef.current?.()
          setHasError(true)
        }
      },
    }),
    [],
  )

  useEffect(() => {
    if (!isScriptReady || hasError) return

    const container = containerRef.current
    const turnstile = getTurnstileApi(container)
    if (!container || !turnstile) return

    const previousConfig = lastRenderedConfigRef.current
    const didRenderConfigChange =
      previousConfig !== null &&
      (previousConfig.language !== language ||
        previousConfig.siteKey !== siteKey ||
        previousConfig.theme !== theme)

    if (didRenderConfigChange && hasVerifiedTokenRef.current) handleWidgetInvalidate()

    lastRenderedConfigRef.current = { language, siteKey, theme }
    hasVerifiedTokenRef.current = false

    let widgetId: string | undefined
    try {
      widgetId = turnstile.render(container, {
        sitekey: siteKey,
        action,
        appearance: 'always',
        language,
        size: 'flexible',
        theme,
        callback: handleWidgetVerify,
        'error-callback': () => {
          handleWidgetError()
          return true
        },
        'expired-callback': handleWidgetInvalidate,
        'timeout-callback': handleWidgetInvalidate,
        'unsupported-callback': handleWidgetError,
      })
      widgetIdRef.current = widgetId
    } catch {
      queueMicrotask(handleWidgetError)
    }

    return () => {
      if (!widgetId) return
      if (widgetIdRef.current === widgetId) widgetIdRef.current = undefined
      try {
        turnstile.remove(widgetId)
      } catch {
        // Ignore cleanup failures from an already-invalidated widget so error recovery can still render.
      }
    }
  }, [action, hasError, isScriptReady, language, siteKey, theme])

  const handleScriptReady = () => {
    if (getTurnstileApi(containerRef.current)) {
      setIsScriptReady(true)
      return
    }

    setIsScriptReady(false)
    reportChallengeError()
  }

  const handleScriptError = () => {
    setIsScriptReady(false)
    reportChallengeError()
  }

  const handleRetry = () => {
    const canReuseLoadedScript = Boolean(getTurnstileApi(containerRef.current))

    setHasError(false)

    if (canReuseLoadedScript) {
      setIsScriptReady(true)
      return
    }

    setIsScriptReady(false)
    setScriptGeneration((current) => current + 1)
  }

  const scriptId = scriptGeneration
    ? `cloudflare-turnstile-${scriptGeneration}`
    : 'cloudflare-turnstile'
  const scriptSrc = scriptGeneration
    ? `${TURNSTILE_SCRIPT_SRC}#retry-${scriptGeneration}`
    : TURNSTILE_SCRIPT_SRC

  return (
    <>
      <div className="mt-3 grid min-h-18.25 items-center">
        {hasError && (
          <Alert type="error" className="w-full">
            <AlertTitle>{t(($) => $['turnstile.loadError'], { ns: 'login' })}</AlertTitle>
            <AlertActions>
              <Button type="button" size="small" onClick={handleRetry}>
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </AlertActions>
          </Alert>
        )}
        <div ref={containerRef} className={`h-16.25 w-full ${hasError ? 'hidden' : ''}`} />
      </div>
      {!isScriptReady && (
        <Script
          key={scriptGeneration}
          id={scriptId}
          src={scriptSrc}
          strategy="afterInteractive"
          onReady={handleScriptReady}
          onError={handleScriptError}
        />
      )}
    </>
  )
}
