import type { Locale } from '@/i18n/locale'
import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { safe } from '@orpc/client'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { toast } from '@/app/notifications'
import { TimezoneSelect } from '@/features/account-profile/timezone-select'
import useDocumentTitle from '@/hooks/use-document-title'
import { setLocaleOnClient } from '@/i18n/client'
import { languages } from '@/i18n/language'
import { defaultLocale } from '@/i18n/locale'
import { consoleClient, consoleQuery } from '@/service/console'
import { isUnauthorizedError } from '@/service/http-error'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getBrowserTimezone } from '@/utils/browser-timezone'
import { replaceLoginRedirect } from '@/utils/login-redirect.client'
import { basePath } from '@/utils/var'
import { resolvePostLoginRedirect } from '../_utils/post-login-redirect'

const languageItems = languages
  .filter((item) => item.supported)
  .map((item) => ({ value: item.value, label: item.name }))

const getInitialLanguage = (locale: Locale): Locale => {
  if (languageItems.some((item) => item.value === locale)) return locale

  return defaultLocale
}

export default function InviteSettingsPage() {
  const { t } = useTranslation(['common', 'login'])
  const describeRequestError = useRequestErrorDescriber()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [searchParams] = useSearchParams()
  const token = decodeURIComponent(searchParams.get('invite_token') as string)
  const locale = useLocale()
  const [name, setName] = useState('')
  const [isActivating, setIsActivating] = useState(false)
  const [isWorkspaceFull, setIsWorkspaceFull] = useState(false)
  const [language, setLanguage] = useState(() => getInitialLanguage(locale))
  const [timezone, setTimezone] = useState(() => getBrowserTimezone() || 'America/Los_Angeles')

  const checkParams = {
    url: '/activate/check',
    params: {
      token,
    },
  }
  const { data: checkRes, refetch: recheck } = useQuery(
    consoleQuery.activate.check.get.queryOptions({
      input: { query: checkParams.params },
      enabled: !!token,
      retry: false,
      refetchOnWindowFocus: false,
    }),
  )
  const isInvitationForCurrentAccount = Boolean(
    checkRes?.is_valid && checkRes.data?.is_current_account,
  )
  const shouldReturnToSignIn = Boolean(checkRes?.is_valid && !isInvitationForCurrentAccount)
  const requiresAccountSetup =
    checkRes?.data?.requires_setup ?? checkRes?.data?.account_status === 'pending'
  const setupAccountTitle = t(($) => $.setYourAccount, { ns: 'login' })
  const workspaceInvitationTitle = checkRes?.data?.workspace_name
    ? t(($) => $.joinWorkspace, {
        ns: 'login',
        workspaceName: checkRes.data.workspace_name,
      })
    : setupAccountTitle
  const documentTitle = !checkRes
    ? setupAccountTitle
    : !checkRes.is_valid
      ? t(($) => $.invalid, { ns: 'login' })
      : requiresAccountSetup || !checkRes.data?.workspace_name
        ? setupAccountTitle
        : workspaceInvitationTitle
  useDocumentTitle(documentTitle)

  useEffect(() => {
    if (!shouldReturnToSignIn) return

    void navigate(`/signin?${searchParams.toString()}`, { replace: true })
  }, [navigate, searchParams, shouldReturnToSignIn])

  const handleActivate = useCallback(async () => {
    try {
      if (isActivating) return
      if (!isInvitationForCurrentAccount) return
      setIsActivating(true)
      setIsWorkspaceFull(false)
      const body = requiresAccountSetup
        ? {
            token,
            name,
            interface_language: language,
            timezone,
          }
        : {
            token,
          }
      const [error, res, isDefined] = await safe(
        consoleClient.activate.post({ body }, { context: { handleUnauthorizedLocally: true } }),
      )
      if (error) {
        setIsActivating(false)
        if (isUnauthorizedError(error)) {
          queryClient.removeQueries({ queryKey: consoleQuery.activate.check.get.key() })
          void navigate(`/signin?${searchParams.toString()}`, { replace: true })
          return
        }
        if (isDefined && error.code === 'workspace_member_limit_reached') {
          setIsWorkspaceFull(true)
          return
        }
        toast.error(
          describeRequestError(
            error,
            t(($) => $['api.actionFailed'], { ns: 'common' }),
          ),
        )
        recheck()
        return
      }
      if (res.result === 'success') {
        // Tokens are now stored in cookies by the backend
        if (requiresAccountSetup) await setLocaleOnClient(language)
        queryClient.removeQueries({ queryKey: consoleQuery.activate.check.get.key() })
        await queryClient.resetQueries({ queryKey: consoleQuery.account.profile.get.key() })
        replaceLoginRedirect(resolvePostLoginRedirect(searchParams), navigate, basePath)
      }
    } catch {
      recheck()
      setIsActivating(false)
    }
  }, [
    describeRequestError,
    isInvitationForCurrentAccount,
    isActivating,
    language,
    name,
    queryClient,
    recheck,
    requiresAccountSetup,
    searchParams,
    t,
    timezone,
    token,
    navigate,
  ])

  if (shouldReturnToSignIn || !checkRes) return <LoadingPlaceholder />
  if (!checkRes.is_valid) {
    return (
      <div className="flex flex-col">
        <div className="mx-auto w-full">
          <div className="mb-3 flex size-14 items-center justify-center rounded-2xl border border-components-panel-border-subtle text-2xl font-bold shadow-lg">
            🤷‍♂️
          </div>
          <h1 className="title-4xl-semi-bold text-text-primary">
            {t(($) => $.invalid, { ns: 'login' })}
          </h1>
        </div>
        <div className="mx-auto mt-6 w-full">
          <a
            href="https://dify.ai"
            className={cn(buttonVariants({ variant: 'primary' }), 'w-full text-sm!')}
          >
            {t(($) => $.explore, { ns: 'login' })}
          </a>
        </div>
      </div>
    )
  }

  return (
    <div className="mx-auto flex w-full max-w-100 flex-col gap-3">
      <div className="inline-flex size-14 items-center justify-center rounded-2xl border border-components-panel-border-subtle bg-background-default-dodge shadow-lg">
        <span
          className="i-ri-account-circle-line size-6 text-text-accent-light-mode-only"
          aria-hidden="true"
        />
      </div>
      <h1 className="pt-2 pb-4 title-4xl-semi-bold wrap-anywhere text-text-primary">
        {requiresAccountSetup
          ? t(($) => $.setYourAccount, { ns: 'login' })
          : workspaceInvitationTitle}
      </h1>
      <Form
        className="grid min-w-0 gap-5"
        onFormSubmit={() => {
          void handleActivate()
        }}
      >
        {requiresAccountSetup && (
          <>
            <Field
              name="name"
              validate={(value) => {
                const nameValue = String(value)
                return !nameValue || nameValue.trim()
                  ? null
                  : t(($) => $.enterYourName, { ns: 'login' })
              }}
            >
              <FieldLabel>{t(($) => $.name, { ns: 'login' })}</FieldLabel>
              <Input
                type="text"
                required
                value={name}
                onValueChange={setName}
                placeholder={t(($) => $.namePlaceholder, { ns: 'login' })}
              />
              <FieldError>{t(($) => $.enterYourName, { ns: 'login' })}</FieldError>
            </Field>
            <Field name="interface_language">
              <Select<Locale>
                items={languageItems}
                value={language}
                onValueChange={(value) => {
                  if (value !== null) setLanguage(value)
                }}
              >
                <SelectLabel>{t(($) => $.interfaceLanguage, { ns: 'login' })}</SelectLabel>
                <SelectTrigger>
                  <SelectValue<Locale> />
                  <SelectIcon />
                </SelectTrigger>
                <SelectContent>
                  {languageItems.map((item) => (
                    <SelectItem<Locale> key={item.value} value={item.value}>
                      <SelectItemText>{item.label}</SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field name="timezone">
              <TimezoneSelect
                label={t(($) => $.timezone, { ns: 'login' })}
                value={timezone}
                onValueChange={setTimezone}
              />
            </Field>
          </>
        )}
        {isWorkspaceFull && (
          <Alert type="warning">
            <AlertTitle>{t(($) => $.invitationWorkspaceFull, { ns: 'login' })}</AlertTitle>
          </Alert>
        )}
        <Button
          type="submit"
          variant="primary"
          className="h-auto min-h-8 w-full py-2 wrap-anywhere whitespace-normal"
          loading={isActivating}
        >
          {workspaceInvitationTitle}
        </Button>
      </Form>
    </div>
  )
}
