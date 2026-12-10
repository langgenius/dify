import type { PersonalAccessTokenResourceResponse } from '@dify/contracts/api/console/account/types.gen'
import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import TreeBranchLine from '@/app/components/base/tree-branch-line'
import { consoleQuery } from '@/service/console'
import PickerList from './picker-list'

const resourceKey = (resource: PersonalAccessTokenResourceResponse) =>
  `${resource.resource_type}:${resource.resource_id}`

type ResourceRowProps = {
  resource: PersonalAccessTokenResourceResponse
  checked: boolean
  onToggle: (resource: PersonalAccessTokenResourceResponse) => void
  nested?: boolean
  displayName?: string
  lastNested?: boolean
}

const ResourceRow = ({
  resource,
  checked,
  onToggle,
  nested = false,
  displayName = resource.display_name,
  lastNested = false,
}: ResourceRowProps) => {
  const { t } = useTranslation(['accountSettings', 'common', 'dataset'])

  return (
    <div
      className={`relative flex items-center gap-3 py-1.5 ${nested ? 'min-h-13 ps-6' : 'min-h-10'}`}
    >
      {nested && <TreeBranchLine last={lastNested} />}
      {!nested && (
        <Avatar size="xs">
          <AvatarFallback>{displayName.slice(0, 1)}</AvatarFallback>
        </Avatar>
      )}
      <div className="min-w-0 flex-1">
        <Tooltip>
          <TooltipTrigger
            render={
              <button
                type="button"
                onClick={() => onToggle(resource)}
                disabled={!resource.available && !checked}
                className="max-w-full truncate text-start system-sm-medium text-text-secondary focus-visible:outline-2"
              />
            }
          >
            {displayName}
          </TooltipTrigger>
          <TooltipContent>
            {resource.resource_type === 'app_deployment' ? 'deployment_id' : 'ID'}:{' '}
            {resource.resource_id}
          </TooltipContent>
        </Tooltip>
        {!nested && (
          <p className="system-xs-regular break-words text-text-tertiary">
            {resource.resource_type === 'app_deployment'
              ? t(($) => $['personalAccessToken.appDeployment'])
              : t(($) => $['resourceAccessToken.tabApps'])}{' '}
            · {resource.workspace_name}
          </p>
        )}
      </div>
      {!resource.available && (
        <span className="system-xs-regular text-text-warning">
          {resource.reason === 'workspace_not_current'
            ? t(($) => $['personalAccessToken.workspaceNotCurrent'])
            : t(($) => $['personalAccessToken.deleted'])}
        </span>
      )}
      <Checkbox
        data-pat-picker-item=""
        checked={checked}
        disabled={!resource.available && !checked}
        aria-label={displayName}
        onCheckedChange={() => onToggle(resource)}
      />
    </div>
  )
}

export default function ResourcePicker({
  selected,
  onToggle,
}: {
  selected: PersonalAccessTokenResourceResponse[]
  onToggle: (resource: PersonalAccessTokenResourceResponse) => void
}) {
  const { t } = useTranslation(['accountSettings', 'common', 'dataset'])
  const [search, setSearch] = useState('')
  const [collapsedApps, setCollapsedApps] = useState<Set<string>>(() => new Set())
  const keyword = useDebouncedValue(search.trim(), 200)
  const query = useInfiniteQuery(
    consoleQuery.account.personalAccessTokenResources.get.infiniteOptions({
      meta: { errorToast: false },
      initialPageParam: 0,
      input: (cursor) => ({ query: { cursor, limit: 20, keyword, resource_type: 'app' } }),
      getNextPageParam: (page) => page.next_cursor ?? undefined,
    }),
  )
  const selectedKeys = new Set(selected.map(resourceKey))
  const normalizedKeyword = keyword.toLowerCase()
  const candidates = new Map<string, PersonalAccessTokenResourceResponse>()
  for (const resource of selected) {
    // Dataset resources saved on existing tokens stay in `selected` but are not
    // offered here: knowledge base querying is not exposed through OpenAPI yet.
    if (
      resource.resource_type !== 'dataset' &&
      [resource.display_name, resource.workspace_name, resource.resource_id].some((value) =>
        value.toLowerCase().includes(normalizedKeyword),
      )
    )
      candidates.set(resourceKey(resource), resource)
  }
  for (const page of query.data?.pages ?? []) {
    for (const resource of page.data) candidates.set(resourceKey(resource), resource)
  }

  const values = Array.from(candidates.values())
  const apps = values.filter((resource) => resource.resource_type === 'app')
  const nestedDeploymentIds = new Set(
    apps.flatMap((app) => (app.app_deployments ?? []).map((runner) => runner.resource_id)),
  )
  const standaloneDeployments = values.filter(
    (resource) =>
      resource.resource_type === 'app_deployment' && !nestedDeploymentIds.has(resource.resource_id),
  )
  const isExpanded = (appId: string) => !collapsedApps.has(appId)

  return (
    <div className="contents">
      <SearchInput
        className="mt-2 sm:mt-0"
        value={search}
        onValueChange={setSearch}
        placeholder={t(($) => $['personalAccessToken.searchResources'])}
      />
      <PickerList
        query={query}
        keyword={keyword}
        hasVisibleItems={candidates.size > 0}
        labels={{
          loading: t(($) => $['resourceAccessToken.loadingResources']),
          loadError: t(($) => $['resourceAccessToken.couldNotLoadResources']),
          empty: keyword
            ? t(($) => $['resourceAccessToken.noResourceSearchResults'])
            : t(($) => $['resourceAccessToken.noResourcesAvailable']),
          emptyHint: keyword
            ? undefined
            : t(($) => $['resourceAccessToken.resourcesWillAppearHere']),
          loadMore: t(($) => $['personalAccessToken.loadMoreResources']),
        }}
      >
        <div className="-mx-4 divide-y divide-divider-subtle">
          {apps.map((app) => (
            <div key={resourceKey(app)} className="px-4 py-2 first:pt-0 last:pb-0">
              <Tooltip>
                <TooltipTrigger
                  render={
                    <button
                      type="button"
                      data-pat-picker-item=""
                      aria-expanded={isExpanded(app.resource_id)}
                      onClick={() =>
                        setCollapsedApps((current) => {
                          const next = new Set(current)
                          if (next.has(app.resource_id)) next.delete(app.resource_id)
                          else next.add(app.resource_id)
                          return next
                        })
                      }
                      className="flex min-h-10 w-full items-center gap-3 rounded py-1.5 text-start focus-visible:outline-2"
                    />
                  }
                >
                  <Avatar size="xs" render={<span />} aria-hidden="true">
                    <AvatarFallback render={<span />}>
                      {app.display_name.slice(0, 1)}
                    </AvatarFallback>
                  </Avatar>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate system-sm-medium text-text-secondary">
                      {app.display_name}
                    </span>
                    <span className="block truncate system-xs-regular text-text-tertiary">
                      {t(($) => $['personalAccessToken.workspace'])}: {app.workspace_name}
                    </span>
                  </span>
                  <span
                    aria-hidden="true"
                    className={`ms-auto size-4 shrink-0 text-text-tertiary ${
                      isExpanded(app.resource_id)
                        ? 'i-ri-arrow-down-s-line'
                        : 'i-ri-arrow-right-s-line [&:dir(rtl)]:-scale-x-100'
                    }`}
                  />
                </TooltipTrigger>
                <TooltipContent>ID: {app.resource_id}</TooltipContent>
              </Tooltip>
              {isExpanded(app.resource_id) && (
                <div className="ms-3">
                  <ResourceRow
                    resource={app}
                    checked={selectedKeys.has(resourceKey(app))}
                    onToggle={onToggle}
                    nested
                    displayName={t(($) => $['metadata.datasetMetadata.builtIn'], {
                      ns: 'dataset',
                    })}
                    lastNested={(app.app_deployments ?? []).length === 0}
                  />
                  {(app.app_deployments ?? []).map((runner, index, runners) => (
                    <ResourceRow
                      key={resourceKey(runner)}
                      resource={runner}
                      checked={selectedKeys.has(resourceKey(runner))}
                      onToggle={onToggle}
                      nested
                      displayName={
                        runner.display_name.startsWith(`${app.display_name} / `)
                          ? runner.display_name.slice(app.display_name.length + 3)
                          : runner.display_name
                      }
                      lastNested={index === runners.length - 1}
                    />
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
        {standaloneDeployments.map((runner) => (
          <ResourceRow
            key={resourceKey(runner)}
            resource={runner}
            checked={selectedKeys.has(resourceKey(runner))}
            onToggle={onToggle}
          />
        ))}
      </PickerList>
    </div>
  )
}
