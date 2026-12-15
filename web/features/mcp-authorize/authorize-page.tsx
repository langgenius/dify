'use client'

import type {
  ConsentSection,
  GrantScope,
  McpAuthorizationPayload,
  McpAuthorizationResponse,
  Reach,
} from '@dify/contracts/api/console/mcp/types.gen'
import type { ComponentType } from 'react'
import type { UserProfileWithMeta } from '@/features/account-profile/client'
import { zConsentSection, zGrantScope, zReach } from '@dify/contracts/api/console/mcp/zod.gen'
import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { ORPCError } from '@orpc/client'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { TextLink } from '@/app/components/base/text-link'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { ConsentActions } from '@/features/auth-consent/consent-actions'
import { ConsentHeading } from '@/features/auth-consent/consent-heading'
import { SignInPrompt } from '@/features/auth-consent/sign-in-prompt'
import { SignedInAccount } from '@/features/auth-consent/signed-in-account'
import { KnowledgeBaseConsent } from '@/features/new-rag/knowledge-base-consent'
import useDocumentTitle from '@/hooks/use-document-title'
import Link from '@/next/link'
import { useSearchParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { isUnauthorizedError } from '@/service/http-error'
import { MCP_AUTHORIZATION_PARAMS } from './authorization-params'

const MCP_AUTHORIZE_PATH = '/account/mcp/authorize'
// Where the member sees and disconnects their signed-in agents.
const ACCOUNT_PATH = '/account'
const SIGN_IN_LIMIT_REACHED = 'sign_in_limit_reached'
const WORKSPACE_CHANGED = 'workspace_changed'
const WRITE_SCOPE = zGrantScope.enum['openapi:write']

type AuthorizationParams = Partial<Record<(typeof MCP_AUTHORIZATION_PARAMS)[number], string>>
type SectionAnswers = NonNullable<McpAuthorizationPayload['sections']>

type ConsentSectionComponent<S extends ConsentSection> = ComponentType<{
  data: NonNullable<McpAuthorizationResponse['sections'][S]>
  value: SectionAnswers[S]
  onChange: (value: SectionAnswers[S]) => void
  disabled: boolean
  error: unknown
}> & {
  explains: (error: unknown) => boolean
}

// A server that declares a new section fails type-check here until the section has a component.
const CONSENT_SECTIONS = {
  [zConsentSection.enum.knowledge_bases]: KnowledgeBaseConsent,
} satisfies { [S in ConsentSection]: ConsentSectionComponent<S> }

const CHOICE_LABELS = {
  [zGrantScope.enum['knowledge:read']]: 'agents.permissionRead',
  [zGrantScope.enum['openapi:read']]: 'agents.scopeOpenapiRead',
  [zGrantScope.enum['openapi:write']]: 'agents.scopeOpenapiWrite',
  [zReach.enum.workspace]: 'agents.reachWorkspace',
  [zReach.enum.all]: 'agents.reachAll',
} as const satisfies Record<GrantScope | Reach, string>

/** Native agents listen on a random loopback port, which means nothing to the person approving. */
function isLoopbackHost(host: string): boolean {
  const name = host.startsWith('[') ? host.slice(0, host.indexOf(']') + 1) : host.split(':')[0]
  return name === 'localhost' || name === '[::1]' || /^127(?:\.\d{1,3}){3}$/.test(name ?? '')
}

/** The limit the server refused a sign-in at; undefined for any other error. */
function signInLimit(error: unknown): number | undefined {
  if (!(error instanceof ORPCError) || error.code !== SIGN_IN_LIMIT_REACHED) return undefined
  const data: unknown = error.data
  const details =
    typeof data === 'object' && data !== null && 'details' in data ? data.details : undefined
  const limit =
    typeof details === 'object' && details !== null && 'limit' in details
      ? details.limit
      : undefined
  return typeof limit === 'number' ? limit : undefined
}

/** Whether the server refused because the workspace on this page is no longer the active one. */
function isWorkspaceChanged(error: unknown): boolean {
  return error instanceof ORPCError && error.code === WORKSPACE_CHANGED
}

function authorizationParams(searchParams: URLSearchParams): AuthorizationParams {
  const params: AuthorizationParams = {}
  for (const key of MCP_AUTHORIZATION_PARAMS) {
    const value = searchParams.get(key)
    if (value !== null) params[key] = value
  }
  return params
}

/**
 * OAuth consent for any MCP server this deployment runs. The agent opened this page; the server's
 * consent form says what to ask, and approving sends the browser back to the agent with a code.
 */
export function McpAuthorizePage() {
  const { t } = useTranslation(['knowledgeSpace', 'oauth', 'login'])
  useDocumentTitle(t(($) => $['agents.authorizeTitle']))
  const searchParams = useSearchParams()
  const params = authorizationParams(searchParams)
  const profile = useQuery({
    ...userProfileQueryOptions(),
    throwOnError: (error) => !isUnauthorizedError(error),
  })
  const request = useQuery({
    ...consoleQuery.mcp.authorize.get.queryOptions({
      input: { query: params },
      meta: { errorToast: false },
    }),
    enabled: Boolean(profile.data),
    retry: false,
  })

  if (isUnauthorizedError(profile.error) || isUnauthorizedError(request.error)) {
    return (
      <div className="flex flex-col gap-4">
        <ConsentHeading title={t(($) => $['agents.authorizeTitle'])} />
        <p className="body-md-regular text-text-secondary">
          {t(($) => $['tips.needLogin'], { ns: 'oauth' })}
        </p>
        <SignInPrompt
          returnUrl={`${MCP_AUTHORIZE_PATH}?${new URLSearchParams(params).toString()}`}
          label={t(($) => $.signBtn, { ns: 'login' })}
        />
      </div>
    )
  }

  if (profile.isPending || request.isPending) return <LoadingPlaceholder className="h-full" />

  if (request.isError) {
    const code = request.error instanceof ORPCError ? request.error.code : undefined
    return (
      <div className="flex flex-col gap-3">
        <h1 className="title-2xl-semi-bold text-text-primary">
          {t(($) => $['agents.authorizeInvalidTitle'])}
        </h1>
        <p role="alert" className="body-md-regular text-text-secondary">
          {code === 'agent_access_unavailable' || code === undefined
            ? t(($) => $['agents.unavailable'])
            : t(($) => $['agents.authorizeInvalid'])}
        </p>
        {code && <p className="system-xs-regular text-text-tertiary">{code}</p>}
      </div>
    )
  }

  return <ConsentForm described={request.data} params={params} account={profile.data?.profile} />
}

type ConsentFormProps = {
  described: McpAuthorizationResponse
  params: AuthorizationParams
  account: UserProfileWithMeta['profile'] | undefined
}

function ConsentForm({ described, params, account }: ConsentFormProps) {
  const { t } = useTranslation(['knowledgeSpace', 'oauth', 'common'])
  const { client, form, resource, workspace } = described
  const [reach, setReach] = useState<Reach | undefined>(form.reaches[0])
  const [access, setAccess] = useState(0)
  const [answers, setAnswers] = useState<SectionAnswers>({})
  const workspaces = useQuery(
    consoleQuery.workspaces.get.queryOptions({ meta: { errorToast: false } }),
  )
  const switchWorkspace = useMutation(
    consoleQuery.workspaces.switch.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: () => window.location.reload(),
    }),
  )
  const decide = useMutation(
    consoleQuery.mcp.authorize.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: ({ redirect_to }) => window.location.assign(redirect_to),
    }),
  )
  // A decision that succeeded is final: the browser is on its way back to the agent, and the
  // one-time request must not be answered again while this page is still on screen.
  const decided = decide.isPending || decide.isSuccess
  const answered = form.sections.every((section) => answers[section] !== undefined)
  // The switch ends in a reload; until then this page still shows the previous workspace.
  const switching = switchWorkspace.isPending || switchWorkspace.isSuccess
  const writeNotChosen =
    described.scopes.includes(WRITE_SCOPE) && resource.scopes.indexOf(WRITE_SCOPE) > access
  const limit = signInLimit(decide.error)
  const workspaceChanged = isWorkspaceChanged(decide.error)
  const explained =
    limit !== undefined ||
    workspaceChanged ||
    form.sections.some((section) => CONSENT_SECTIONS[section].explains(decide.error))
  const workspaceList = workspaces.data?.workspaces ?? []
  const labelValues = { workspace: workspace.name }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <ConsentHeading title={t(($) => $.connect, { ns: 'oauth' })} subject={client.name} />
        <p className="body-md-regular text-text-secondary">
          {isLoopbackHost(client.redirect_host)
            ? t(($) => $['agents.authorizeDescriptionLocal'], {
                client: client.name,
                resource: resource.name,
              })
            : t(($) => $['agents.authorizeDescription'], {
                client: client.name,
                resource: resource.name,
                host: client.redirect_host,
              })}
        </p>
      </div>

      {account && (
        <SignedInAccount name={account.name} email={account.email} avatarUrl={account.avatar_url} />
      )}

      {form.reaches.length > 1 && (
        <Field name="reach">
          <Fieldset
            render={
              <RadioGroup<Reach>
                value={reach}
                onValueChange={setReach}
                disabled={decided}
                className="flex-col items-start"
              />
            }
          >
            <FieldsetLegend>{t(($) => $['agents.reach'])}</FieldsetLegend>
            {form.reaches.map((option) => (
              <FieldItem key={option}>
                <FieldLabel className="flex items-center gap-2 system-sm-regular">
                  <Radio<Reach> value={option} />
                  {t(($) => $[CHOICE_LABELS[option]], labelValues)}
                </FieldLabel>
              </FieldItem>
            ))}
          </Fieldset>
        </Field>
      )}

      {reach === zReach.enum.workspace && (
        <div className="flex flex-col gap-1">
          <span className="system-sm-medium text-text-secondary">
            {t(($) => $['agents.workspace'])}
          </span>
          {workspaceList.length > 1 ? (
            <Select
              value={workspace.id}
              onValueChange={(value) =>
                value &&
                value !== workspace.id &&
                switchWorkspace.mutate({ body: { tenant_id: value } })
              }
            >
              <SelectTrigger
                aria-label={t(($) => $['agents.workspace'])}
                disabled={switching || decided}
              >
                <SelectValue>{workspace.name}</SelectValue>
                <SelectIcon />
              </SelectTrigger>
              <SelectContent>
                {workspaceList.map((option) => (
                  <SelectItem key={option.id} value={option.id}>
                    <SelectItemText>{option.name ?? option.id}</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : (
            <p className="rounded-lg bg-background-section-burn-inverted px-3 py-2 system-sm-medium text-text-secondary">
              {workspace.name}
            </p>
          )}
          {switchWorkspace.isError && (
            <p role="alert" className="body-xs-regular text-text-destructive">
              {t(($) => $['agents.errorGeneric'])}
            </p>
          )}
        </div>
      )}

      {resource.scopes.length > 1 ? (
        <Field name="access">
          <Fieldset
            render={
              <RadioGroup<number>
                value={access}
                onValueChange={setAccess}
                disabled={decided}
                className="flex-col items-start"
              />
            }
          >
            <FieldsetLegend>{t(($) => $['agents.access'])}</FieldsetLegend>
            {resource.scopes.map((scope, index) => (
              <FieldItem key={scope}>
                <FieldLabel className="flex items-center gap-2 system-sm-regular">
                  <Radio<number> value={index} />
                  {t(($) => $[CHOICE_LABELS[scope]])}
                </FieldLabel>
              </FieldItem>
            ))}
          </Fieldset>
          {writeNotChosen && (
            <FieldDescription>
              {t(($) => $['agents.scopeOpenapiWriteRequested'], { client: client.name })}
            </FieldDescription>
          )}
        </Field>
      ) : (
        resource.scopes.map((scope) => (
          <p
            key={scope}
            className="flex items-center gap-2 rounded-xl bg-background-section-burn-inverted px-4 py-3 body-sm-medium text-text-secondary"
          >
            <span aria-hidden="true" className="i-ri-book-open-line size-4 shrink-0" />
            {t(($) => $[CHOICE_LABELS[scope]])}
          </p>
        ))
      )}

      {form.sections.map((section) => {
        const Section = CONSENT_SECTIONS[section]
        const data = described.sections[section]
        if (!data) return null
        return (
          <Section
            key={section}
            data={data}
            value={answers[section]}
            onChange={(value) => setAnswers((current) => ({ ...current, [section]: value }))}
            disabled={decided}
            error={decide.error}
          />
        )
      })}

      {limit !== undefined && (
        <Alert type="error">
          <AlertTitle>
            {t(($) => $['agents.signInLimitTitle'], { limit, resource: resource.name })}
          </AlertTitle>
          <AlertDescription>
            {t(($) => $['agents.signInLimitDescription'])}{' '}
            <TextLink render={<Link href={ACCOUNT_PATH} />}>
              {t(($) => $['agents.manageSignedInAgents'])}
            </TextLink>
          </AlertDescription>
        </Alert>
      )}

      {workspaceChanged && (
        <Alert type="error">
          <AlertTitle>{t(($) => $['agents.workspaceChangedTitle'])}</AlertTitle>
          <AlertDescription>{t(($) => $['agents.workspaceChangedDescription'])}</AlertDescription>
          <AlertActions>
            <Button size="small" onClick={() => window.location.reload()}>
              {t(($) => $['errorBoundary.reloadPage'], { ns: 'common' })}
            </Button>
          </AlertActions>
        </Alert>
      )}

      {decide.isError && !explained && (
        <p role="alert" className="body-xs-regular text-text-destructive">
          {t(($) => $['agents.errorGeneric'])}
        </p>
      )}

      <ConsentActions
        allowLabel={t(($) => $['agents.allow'])}
        allowDisabled={!answered || switching || workspaceChanged}
        pending={decided}
        onAllow={() =>
          decide.mutate({
            body: {
              ...params,
              approve: true,
              workspace_id: workspace.id,
              reach,
              scopes: resource.scopes.slice(0, access + 1),
              sections: answers,
            },
          })
        }
        onCancel={() =>
          decide.mutate({ body: { ...params, approve: false, workspace_id: workspace.id } })
        }
      />
    </div>
  )
}
