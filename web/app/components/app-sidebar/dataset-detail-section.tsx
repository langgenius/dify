'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { skipToken, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import ExtraInfo from '@/app/components/datasets/extra-info'
import { selectEvaluationEntryVisible } from '@/app/components/evaluation/entry'
import DatasetDetailContext from '@/context/dataset-detail'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { getDatasetACLCapabilities } from '@/utils/permission'
import DatasetInfo from './dataset-info'
import NavLink from './nav-link'
import { NavLinkSkeleton } from './nav-link/skeleton'

const getDatasetIdFromPathname = (pathname: string) => {
  const [, section, datasetId] = pathname.split('/')
  return section === 'datasets' ? datasetId : undefined
}

type DatasetDetailSectionProps = {
  expand?: boolean
}

const DatasetDetailSection = ({ expand = true }: DatasetDetailSectionProps) => {
  const { t } = useTranslation(['common', 'navigation', 'evaluation'])
  const pathname = usePathname()
  const datasetId = getDatasetIdFromPathname(pathname)
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isRbacEnabled = systemFeatures.rbac_enabled
  const {
    data: datasetRes,
    isPending: isDatasetPending,
    refetch: mutateDatasetRes,
  } = useQuery(
    consoleQuery.datasets.byDatasetId.get.queryOptions({
      input: datasetId ? { params: { dataset_id: datasetId } } : skipToken,
    }),
  )
  const { data: relatedApps } = useQuery(
    consoleQuery.datasets.byDatasetId.relatedApps.get.queryOptions({
      input: datasetId && datasetRes ? { params: { dataset_id: datasetId } } : skipToken,
    }),
  )
  const datasetACLCapabilities = useMemo(
    () =>
      getDatasetACLCapabilities(datasetRes?.permission_keys, {
        currentUserId,
        resourceMaintainer: datasetRes?.maintainer,
        workspacePermissionKeys,
        isRbacEnabled,
      }),
    [
      currentUserId,
      datasetRes?.maintainer,
      datasetRes?.permission_keys,
      isRbacEnabled,
      workspacePermissionKeys,
    ],
  )

  const isButtonDisabledWithPipeline = useMemo(() => {
    if (!datasetRes) return true
    if (datasetRes.provider === 'external') return false
    if (datasetRes.runtime_mode === 'general') return false
    return !datasetRes.is_published
  }, [datasetRes])

  const { data: isEvaluationVisible = false } = useQuery(
    consoleQuery.features.get.queryOptions({ select: selectEvaluationEntryVisible }),
  )
  const navigation = useMemo(() => {
    if (!datasetId) return []

    const baseNavigation: {
      name: string
      href: string
      icon: string
      selectedIcon: string
      disabled: boolean
      disabledReason?: string
    }[] = [
      {
        name: t(($) => $['datasetMenus.hitTesting'], { ns: 'common' }),
        href: `/datasets/${datasetId}/hitTesting`,
        icon: 'i-ri-focus-2-line',
        selectedIcon: 'i-ri-focus-2-fill',
        disabled: isButtonDisabledWithPipeline || !datasetACLCapabilities.canRetrievalRecall,
      },
      {
        name: t(($) => $['datasetMenus.settings'], { ns: 'common' }),
        href: `/datasets/${datasetId}/settings`,
        icon: 'i-ri-equalizer-2-line',
        selectedIcon: 'i-ri-equalizer-2-fill',
        disabled: false,
      },
      ...(datasetACLCapabilities.canAccessConfig
        ? [
            {
              name: t(($) => $['settings.resourceAccess'], { ns: 'navigation' }),
              href: `/datasets/${datasetId}/access-config`,
              icon: 'i-ri-lock-2-line',
              selectedIcon: 'i-ri-lock-2-fill',
              disabled: false,
            },
          ]
        : []),
    ]

    if (datasetRes?.provider !== 'external') {
      if (isEvaluationVisible) {
        baseNavigation.unshift({
          name: t(($) => $.title, { ns: 'evaluation' }),
          href: `/datasets/${datasetId}/evaluation`,
          icon: 'i-ri-flask-line',
          selectedIcon: 'i-ri-flask-fill',
          disabled: isButtonDisabledWithPipeline || !datasetACLCapabilities.canPipelineTest,
        })
      }
      baseNavigation.unshift({
        name: t(($) => $['datasetMenus.pipeline'], { ns: 'common' }),
        href: `/datasets/${datasetId}/pipeline`,
        icon: 'i-custom-vender-pipeline-pipeline-line',
        selectedIcon: 'i-custom-vender-pipeline-pipeline-fill',
        disabled: false,
      })
      baseNavigation.unshift({
        name: t(($) => $['datasetMenus.documents'], { ns: 'common' }),
        href: `/datasets/${datasetId}/documents`,
        icon: 'i-ri-file-text-line',
        selectedIcon: 'i-ri-file-text-fill',
        disabled: isButtonDisabledWithPipeline,
      })
    }

    return baseNavigation
  }, [
    t,
    datasetId,
    isButtonDisabledWithPipeline,
    datasetRes?.provider,
    datasetACLCapabilities,
    isEvaluationVisible,
  ])

  const sectionClassName = cn('flex min-h-0 flex-1 flex-col', expand ? 'px-2 pb-2' : 'pb-2')
  const navClassName = cn('mt-3 flex flex-col gap-y-0.5 pb-2', expand ? 'px-1' : 'px-3')
  const collapsedDivider = (
    <div className="flex w-full shrink-0 justify-center px-3.5 pt-0.5 pb-0.75">
      <Separator
        decorative
        orientation="horizontal"
        variant="solid"
        className="my-0 w-6.75 bg-divider-subtle"
      />
    </div>
  )

  if (!datasetRes) {
    if (!isDatasetPending) return null
    return (
      <div className={sectionClassName}>
        {!expand && collapsedDivider}
        <div className="py-2">
          <div
            className={cn(
              'rounded-xl bg-text-quaternary opacity-20',
              expand ? 'h-13' : 'mx-1 h-11',
            )}
          />
        </div>
        <div className={navClassName}>
          <NavLinkSkeleton expand={expand} />
        </div>
      </div>
    )
  }

  return (
    <ContextSelectorProvider
      context={DatasetDetailContext}
      value={{
        indexingTechnique: datasetRes.indexing_technique ?? undefined,
        dataset: datasetRes,
        mutateDatasetRes,
      }}
    >
      <div className={sectionClassName}>
        {!expand && collapsedDivider}
        <div className="py-2">
          <DatasetInfo expand={expand} />
        </div>
        <nav aria-label={datasetRes.name} className={navClassName}>
          {navigation.map((item) => (
            <NavLink
              key={item.href}
              mode={expand ? 'expand' : 'collapse'}
              iconMap={{ selected: item.selectedIcon, normal: item.icon }}
              name={item.name}
              href={item.href}
              disabled={item.disabled}
              disabledReason={item.disabledReason}
              pathname={pathname}
            />
          ))}
        </nav>
        {datasetACLCapabilities.canEdit && (
          <div className="mt-auto shrink-0">
            <ExtraInfo
              relatedApps={relatedApps}
              expand={expand}
              documentCount={datasetRes.document_count}
            />
          </div>
        )}
      </div>
    </ContextSelectorProvider>
  )
}

export default DatasetDetailSection
