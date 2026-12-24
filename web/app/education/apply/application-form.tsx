import type { contract } from '@dify/contracts/api/console/account/orpc.gen'
import type { SubscriptionModel } from '@dify/contracts/api/console/features/types.gen'
import type { GetWorkspacesCurrentSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ErrorFromErrorMap, InferContractRouterErrorMap } from '@orpc/contract'
import type { TFunction } from 'i18next'
import type { ReactNode } from 'react'
import type { EducationRole } from './types'
import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Form } from '@langgenius/dify-ui/form'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { isDefinedError } from '@orpc/client'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { TextLink } from '@/app/components/base/text-link'
import { getBillingErrorMessage } from '@/app/components/billing/billing-error'
import {
  billingPermissionsErrorAtom,
  billingPermissionsLoadingAtom,
  canChangePlanAtom,
  canManageBillingPortalAtom,
} from '@/app/components/billing/permissions'
import { toast } from '@/app/notifications'
import { useDocLink } from '@/context/i18n'
import { currentWorkspaceAtom } from '@/context/workspace-state'
import { useAsyncWindowOpen } from '@/hooks/use-async-window-open'
import { consoleClient, consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getErrorMessage } from '@/utils/error-message'
import UserInfo from '../user-info'
import AppliedEducationContent from './applied-education-content'
import InstitutionField from './institution-field'
import RoleSelector from './role-selector'

const REQUIRED_AGREEMENTS = ['age', 'inSchool', 'personalUse']

const AppliedEducationCase = {
  loadingPermissions: 'loadingPermissions',
  permissionsError: 'permissionsError',
  eligible: 'eligible',
  activeSubscription: 'activeSubscription',
  noPaymentPermission: 'noPaymentPermission',
} as const

type EducationApplyError = ErrorFromErrorMap<
  InferContractRouterErrorMap<typeof contract.account.education.post>
>

function educationApplyErrorMessage(
  error: EducationApplyError,
  t: TFunction<['billing', 'common', 'education']>,
  describeRequestError: (error: unknown, fallback?: string) => string,
) {
  const code = isDefinedError(error) ? error.code : undefined
  switch (code) {
    case 'education_activate_failed':
      return t(($) => $.activateFailed, { ns: 'education' })
    case 'education_activate_limit':
      return t(($) => $.tooManyAttempts, { ns: 'education' })
    default:
      return getBillingErrorMessage(error, t, describeRequestError)
  }
}

type EducationApplyPageProps = {
  plan: SubscriptionModel['plan']
  token: string
}

const EducationApplyPage = ({ plan, token }: EducationApplyPageProps) => {
  const { t } = useTranslation(['billing', 'common', 'education'])
  const describeRequestError = useRequestErrorDescriber()
  const [schoolName, setSchoolName] = useState('')
  const [role, setRole] = useState<EducationRole>('Student')
  const [agreements, setAgreements] = useState<string[]>([])
  const [hasSubmittedEducation, setHasSubmittedEducation] = useState(false)
  const [isOpeningBillingPortal, setIsOpeningBillingPortal] = useState(false)
  const [isRetryingPermissions, setIsRetryingPermissions] = useState(false)
  const queryClient = useQueryClient()
  const {
    error: submitError,
    isPending,
    mutate: educationAdd,
  } = useMutation(
    consoleQuery.account.education.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { data: isEducationAccount = false } = useQuery(
    consoleQuery.account.education.get.queryOptions({
      select: ({ is_student }) => is_student,
    }),
  )
  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const isPermissionsLoading = useAtomValue(billingPermissionsLoadingAtom)
  const permissionsError = useAtomValue(billingPermissionsErrorAtom)
  const canChangePlan = useAtomValue(canChangePlanAtom)
  const canManageBillingPortal = useAtomValue(canManageBillingPortalAtom)
  const docLink = useDocLink()
  const educationCheckout = useMutation(
    consoleQuery.billing.subscription.get.mutationOptions({
      onSuccess: ({ url }) => {
        window.location.href = url
      },
    }),
  )
  const openAsyncWindow = useAsyncWindowOpen()
  const switchWorkspaceMutation = useMutation(
    consoleQuery.workspaces.switch.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const appliedEducationCase = (() => {
    if (isPermissionsLoading) return AppliedEducationCase.loadingPermissions
    if (permissionsError) return AppliedEducationCase.permissionsError

    if (plan === 'sandbox') {
      return canChangePlan
        ? AppliedEducationCase.eligible
        : AppliedEducationCase.noPaymentPermission
    }

    return canManageBillingPortal
      ? AppliedEducationCase.activeSubscription
      : AppliedEducationCase.noPaymentPermission
  })()
  const handleSubmit = () => {
    educationAdd(
      {
        body: {
          token,
          role,
          institution: schoolName,
        },
      },
      {
        onSuccess: (res) => {
          if (res.message === 'success') {
            setHasSubmittedEducation(true)
          } else {
            toast.error(t(($) => $.submitError, { ns: 'education' }))
          }
        },
      },
    )
  }
  const handleOpenBillingPortal = async () => {
    if (isOpeningBillingPortal) return

    setIsOpeningBillingPortal(true)
    try {
      await openAsyncWindow(
        async () => {
          const res = await consoleClient.billing.invoices.get()
          if (res.url) return res.url

          throw new Error('Failed to open billing page')
        },
        {
          onError: (error) => {
            toast.error(getBillingErrorMessage(error, t, describeRequestError))
          },
        },
      )
    } finally {
      setIsOpeningBillingPortal(false)
    }
  }
  const renderBackToDifyButton = () => (
    <Link className={buttonVariants({ variant: 'ghost-accent' })} to="/">
      <span className="i-ri-arrow-left-line size-4" aria-hidden="true" />
      {t(($) => $['applied.noPaymentPermission.returnHome'], { ns: 'education' })}
    </Link>
  )
  const handleSwitchWorkspace = async (tenantId: string) => {
    if (tenantId === currentWorkspace?.id) return

    try {
      await switchWorkspaceMutation.mutateAsync({ body: { tenant_id: tenantId } })
      globalThis.location.reload()
    } catch (error) {
      toast.error(
        getErrorMessage(error) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
      )
    }
  }

  const handleRetryPermissions = async () => {
    if (isRetryingPermissions) return

    setIsRetryingPermissions(true)
    try {
      await queryClient.refetchQueries({
        queryKey: consoleQuery.workspaces.current.rbac.myPermissions.get.queryKey(),
      })
    } finally {
      setIsRetryingPermissions(false)
    }
  }

  const renderAppliedEducationAction = () => {
    if (appliedEducationCase === AppliedEducationCase.loadingPermissions) {
      return (
        <div role="status" aria-label={t(($) => $.loading, { ns: 'common' })}>
          <Skeleton className="h-9 w-48 rounded-lg" />
        </div>
      )
    }

    if (appliedEducationCase === AppliedEducationCase.permissionsError) {
      return (
        <div className="flex w-full flex-col items-start gap-3">
          <Alert type="error" className="w-full">
            <AlertTitle>
              {describeRequestError(
                permissionsError,
                t(($) => $.error, { ns: 'common' }),
              )}
            </AlertTitle>
            <AlertActions>
              <Button
                size="sm"
                loading={isRetryingPermissions}
                onClick={() => {
                  void handleRetryPermissions()
                }}
              >
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </AlertActions>
          </Alert>
          {renderBackToDifyButton()}
        </div>
      )
    }

    if (appliedEducationCase === AppliedEducationCase.eligible) {
      return (
        <Button
          variant="primary"
          loading={educationCheckout.isPending || educationCheckout.isSuccess}
          onClick={() =>
            educationCheckout.mutate({ query: { plan: 'professional', interval: 'year' } })
          }
        >
          {t(($) => $.useEducationDiscount, { ns: 'education' })}
        </Button>
      )
    }

    if (appliedEducationCase === AppliedEducationCase.activeSubscription) {
      return (
        <div className="flex w-full flex-col items-start gap-3">
          <Alert type="warning" className="w-full">
            <AlertTitle>
              <Trans
                i18nKey={($) => $['applied.activeSubscription.description']}
                ns="education"
                components={{
                  stripeLink: (
                    <button
                      type="button"
                      className="rounded-sm text-text-accent outline-hidden hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed disabled:text-text-disabled"
                      onClick={handleOpenBillingPortal}
                      disabled={isOpeningBillingPortal}
                    />
                  ),
                }}
              />
            </AlertTitle>
          </Alert>
          {renderBackToDifyButton()}
        </div>
      )
    }

    return (
      <div className="flex w-full flex-col items-start gap-3">
        <Alert type="warning" className="w-full">
          <AlertTitle>
            {t(($) => $['applied.noPaymentPermission.description'], { ns: 'education' })}
          </AlertTitle>
        </Alert>
        {renderBackToDifyButton()}
      </div>
    )
  }

  return (
    <>
      <div className="mb-7">
        <UserInfo />
      </div>
      {isEducationAccount || hasSubmittedEducation ? (
        <div className="flex">
          <AppliedEducationWorkspaceContent
            currentWorkspace={currentWorkspace}
            plan={plan}
            action={renderAppliedEducationAction()}
            isSwitchingWorkspace={switchWorkspaceMutation.isPending}
            onSwitchWorkspace={(value) => {
              void handleSwitchWorkspace(value)
            }}
          />
        </div>
      ) : (
        <Form onFormSubmit={handleSubmit}>
          <InstitutionField value={schoolName} onValueChange={setSchoolName} />
          <RoleSelector value={role} onChange={setRole} />
          <Field name="agreements" className="mb-7">
            <Fieldset
              render={
                <CheckboxGroup
                  value={agreements}
                  onValueChange={setAgreements}
                  allValues={REQUIRED_AGREEMENTS}
                />
              }
            >
              <FieldsetLegend className="mb-1 flex h-6 items-center system-md-semibold text-text-secondary">
                {t(($) => $['form.terms.title'], { ns: 'education' })}
              </FieldsetLegend>
              <FieldDescription className="mb-1 py-0 system-md-regular text-text-tertiary">
                {t(($) => $['form.terms.desc.front'], { ns: 'education' })}
                &nbsp;
                <a
                  href="https://dify.ai/terms"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-text-secondary hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                >
                  {t(($) => $['form.terms.desc.termsOfService'], { ns: 'education' })}
                </a>
                &nbsp;
                {t(($) => $['form.terms.desc.and'], { ns: 'education' })}
                &nbsp;
                <a
                  href="https://dify.ai/privacy"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-text-secondary hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                >
                  {t(($) => $['form.terms.desc.privacyPolicy'], { ns: 'education' })}
                </a>
                {t(($) => $['form.terms.desc.end'], { ns: 'education' })}
              </FieldDescription>
              <div className="py-2 system-md-regular text-text-primary">
                <FieldItem>
                  <FieldLabel className="mb-2 flex cursor-pointer items-start gap-2 py-0">
                    <Checkbox value="age" />
                    {t(($) => $['form.terms.option.age'], { ns: 'education' })}
                  </FieldLabel>
                </FieldItem>
                <FieldItem>
                  <FieldLabel className="mb-2 flex cursor-pointer items-start gap-2 py-0">
                    <Checkbox value="inSchool" />
                    {t(($) => $['form.terms.option.inSchool'], { ns: 'education' })}
                  </FieldLabel>
                </FieldItem>
                <FieldItem>
                  <FieldLabel className="flex cursor-pointer items-start gap-2 py-0">
                    <Checkbox value="personalUse" />
                    {t(($) => $['form.terms.option.personalUse'], { ns: 'education' })}
                  </FieldLabel>
                </FieldItem>
              </div>
            </Fieldset>
          </Field>
          <Button
            type="submit"
            variant="primary"
            loading={isPending}
            disabled={agreements.length !== REQUIRED_AGREEMENTS.length || !schoolName || !role}
          >
            {t(($) => $.submit, { ns: 'education' })}
          </Button>
          {submitError && (
            <p role="alert" className="mt-2 system-sm-regular text-text-destructive">
              {educationApplyErrorMessage(submitError, t, describeRequestError)}
            </p>
          )}
          <div className="mt-5 mb-4 h-px bg-linear-to-r from-[rgba(16,24,40,0.08)]" />
          <TextLink
            className="system-xs-regular"
            href={docLink('/use-dify/workspace/subscription-management#dify-for-education')}
            target="_blank"
          >
            {t(($) => $.learn, { ns: 'education' })}
          </TextLink>
        </Form>
      )}
    </>
  )
}

type AppliedEducationWorkspaceBlockProps = {
  currentWorkspace: GetWorkspacesCurrentSummaryResponse
  plan: SubscriptionModel['plan']
  action: ReactNode
  isSwitchingWorkspace: boolean
  onSwitchWorkspace: (tenantId: string) => void
}

function AppliedEducationWorkspaceContent({
  currentWorkspace,
  plan,
  action,
  isSwitchingWorkspace,
  onSwitchWorkspace,
}: AppliedEducationWorkspaceBlockProps) {
  const { data: workspacesData } = useQuery(consoleQuery.workspaces.get.queryOptions())
  const workspaces = workspacesData?.workspaces ?? []

  return (
    <AppliedEducationContent
      workspaces={workspaces}
      currentWorkspace={currentWorkspace}
      plan={plan}
      action={action}
      isSwitchingWorkspace={isSwitchingWorkspace}
      onSwitchWorkspace={onSwitchWorkspace}
    />
  )
}

export default EducationApplyPage

type AppliedEducationCase = (typeof AppliedEducationCase)[keyof typeof AppliedEducationCase]
