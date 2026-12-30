'use client'

import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import type { Resource } from 'i18next'
import type { Locale } from '@/i18n/locale'
import type { WebAppAddress } from '@/service/webapp-address'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createInstance } from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import { Suspense, useEffect, useState } from 'react'
import { I18nextProvider, Trans, useTranslation } from 'react-i18next'
import { LoadingPlaceholder, StartupPlaceholder } from '@/app/components/base/loading-placeholder'
import { DifyLogo } from '@/app/components/base/logo/dify-logo'
import { I18nDirectionProvider } from '@/app/components/provider/i18n-direction'
import { ThemeSelector } from '@/features/theme/theme-selector'
import { loadI18nResource } from '@/i18n/load-resource'
import { getInitOptions } from '@/i18n/settings'
import { usePathname, useSearchParams } from '@/next/navigation'
import { parseWebAppAddress } from '@/service/webapp-address'
import { getAvatarInitial } from '@/utils/avatar'
import { registerActiveClientDocumentTitle } from '@/utils/document-title'
import { basePath } from '@/utils/var'
import { getBrowserLocale, usePreviousWebAppLanguage } from './locale'
import LocaleMenu from './locale-menu'
import { getClientIp } from './state'

type AppNotAccessibleProps = {
  clientIp?: string
  quotaDisabled?: boolean
  account?: Pick<GetAccountProfileResponse, 'name' | 'avatar_url'>
  /** A dialog supplies its own landmarks and close control. */
  embedded?: boolean
  /** Only the standalone error document owns the document language. */
  syncDocument?: boolean
  /** The document gate supplies browser-language resources before streaming. */
  initialLocale?: Locale
  initialResources?: Resource
}

function PageContent({ clientIp, quotaDisabled, embedded, account }: AppNotAccessibleProps) {
  const { t, i18n } = useTranslation(['share', 'login'])
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const query = searchParams.toString()
  const returnTo = `${pathname}${query ? `?${query}` : ''}`
  const signInHref = `${basePath}/signin?${new URLSearchParams({ redirect_url: returnTo })}`
  const [copyrightYear] = useState(() => new Date().getFullYear())
  const unavailableText = t(($) => $['common.appUnavailable'])
  const title = quotaDisabled ? unavailableText : t(($) => $['appNotAccessible.documentTitle'])
  const ip = quotaDisabled ? undefined : getClientIp({ client_ip: clientIp })
  const Content = embedded ? 'div' : 'main'

  useEffect(() => {
    const previous = document.title
    document.title = title
    const unregister = registerActiveClientDocumentTitle()
    return () => {
      unregister()
      document.title = previous
    }
  }, [title])

  return (
    <div
      lang={i18n.language}
      dir={i18n.dir(i18n.language)}
      className={cn(
        'w-full overflow-y-auto bg-background-default-burn p-1',
        embedded ? 'min-h-full' : 'h-dvh',
      )}
    >
      <div className="flex min-h-full min-w-0 flex-col rounded-lg border border-effects-highlight bg-background-default-subtle">
        <header className="flex shrink-0 items-center justify-between gap-2 ps-6 pe-3 pt-4 pb-3">
          <DifyLogo alt="Dify" size="large" className="w-15.75 shrink-0" />
          <div className="flex min-w-0 items-center gap-1">
            <LocaleMenu
              locale={i18n.language as Locale}
              onChange={(value) => {
                void i18n.changeLanguage(value)
              }}
            />
            <ThemeSelector />
            <span aria-hidden className="h-3.5 w-px shrink-0 bg-divider-regular" />
            {/* Error documents skip app bootstrap; native links restore the normal root layout. */}
            {account ? (
              <a
                href={`${basePath}/account`}
                className="inline-flex min-w-0 items-center gap-3 rounded-full py-1 ps-1 pe-4 text-components-main-nav-text hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              >
                <Avatar className="size-7 text-[13px] leading-4" aria-hidden>
                  <AvatarImage src={account.avatar_url ?? undefined} alt="" />
                  <AvatarFallback className="font-semibold">
                    {getAvatarInitial(account.name)}
                  </AvatarFallback>
                </Avatar>
                <span className="min-w-0 system-md-medium wrap-anywhere">{account.name}</span>
              </a>
            ) : (
              <a
                href={signInHref}
                className="inline-flex shrink-0 items-center rounded-full p-0.5 text-components-button-secondary-text hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              >
                <span
                  aria-hidden
                  className="relative size-6 shrink-0 overflow-hidden rounded-full border-[0.5px] border-divider-regular bg-util-colors-gray-gray-300"
                >
                  <img
                    src={`${basePath}/illustrations/sign-in-avatar-person.svg`}
                    width={18}
                    height={29.1429}
                    alt=""
                    className="absolute inset-s-[12.5%] top-[21.43%] w-3/4 max-w-none"
                  />
                </span>
                <span className="px-2 system-sm-medium whitespace-nowrap">
                  {t(($) => $.signBtn, { ns: 'login' })}
                </span>
              </a>
            )}
          </div>
        </header>
        <Content className="flex flex-1 items-center justify-center px-6 py-12 md:pt-0 md:pb-30">
          <div className="flex w-full max-w-120 flex-col items-start">
            <img
              src={`${basePath}/illustrations/app-not-accessible.png`}
              width={184}
              height={184}
              alt=""
              className="mb-6 size-46 max-w-full object-contain"
            />
            <h1 className="text-base leading-[1.2] font-semibold wrap-break-word text-text-primary">
              {quotaDisabled ? unavailableText : t(($) => $['appNotAccessible.title'])}
            </h1>
            {!quotaDisabled && (
              <p className="mt-2 system-md-regular text-text-primary">
                {t(($) => $['appNotAccessible.description'])}
              </p>
            )}
            {ip && (
              <p className="mt-8 max-w-full system-md-regular text-text-primary">
                <Trans
                  t={t}
                  ns="share"
                  i18nKey={($) => $['appNotAccessible.ipAddress']}
                  values={{ ip }}
                  components={{
                    ip: (
                      <code
                        dir="ltr"
                        className="rounded bg-background-default-burn px-1 font-mono text-sm leading-5 font-semibold tracking-[0.07px] break-all"
                      />
                    ),
                  }}
                />
              </p>
            )}
            {account && (
              <a
                href={`${basePath}/my-apps`}
                className={cn(
                  buttonVariants({ variant: 'secondary' }),
                  'mt-6 h-auto min-h-9 max-w-full py-2 whitespace-normal',
                )}
              >
                {t(($) => $['appNotAccessible.backToMyApps'])}
              </a>
            )}
          </div>
        </Content>
        <footer className="shrink-0 px-6 pt-2 pb-6 text-center system-xs-regular text-text-tertiary">
          © {copyrightYear} LangGenius, Inc. All rights reserved.
        </footer>
      </div>
    </div>
  )
}

function UnavailableView(props: AppNotAccessibleProps) {
  const [i18n] = useState(() => {
    // A private instance keeps browser-language selection and menu changes off the console cookie.
    const instance = createInstance()
    void instance.use(resourcesToBackend(loadI18nResource)).init({
      ...getInitOptions(),
      lng:
        props.initialLocale ??
        getBrowserLocale(typeof navigator === 'undefined' ? [] : navigator.languages),
      resources: props.initialResources,
      ns: ['share', 'common', 'login'],
      defaultNS: 'share',
    })
    return instance
  })
  return (
    <Suspense
      fallback={props.embedded ? <LoadingPlaceholder className="h-full" /> : <StartupPlaceholder />}
    >
      <I18nextProvider i18n={i18n}>
        <I18nDirectionProvider syncDocument={props.syncDocument ?? false}>
          <PageContent {...props} />
        </I18nDirectionProvider>
      </I18nextProvider>
    </Suspense>
  )
}

function DisabledWebApp({ address, ...props }: AppNotAccessibleProps & { address: WebAppAddress }) {
  const initialLocale = usePreviousWebAppLanguage(address)
  return <UnavailableView {...props} initialLocale={initialLocale} />
}

export default function AppNotAccessible(props: AppNotAccessibleProps) {
  if (props.quotaDisabled && !props.initialLocale && typeof window !== 'undefined') {
    const address = parseWebAppAddress(window.location.pathname)
    if (address) return <DisabledWebApp {...props} address={address} />
  }
  return <UnavailableView {...props} />
}
