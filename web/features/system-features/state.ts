import { atom } from 'jotai'
import { atomWithResolvedSuspenseQuery } from '@/utils/query-atoms'
import { resourceAccessConfigAvailable, systemFeaturesQueryOptions } from './client'

const systemFeaturesQueryAtom = atomWithResolvedSuspenseQuery(() => systemFeaturesQueryOptions())

const systemFeaturesAtom = atom((get) => {
  return get(systemFeaturesQueryAtom).data
})

export const deploymentEditionAtom = atom((get) => {
  return get(systemFeaturesAtom).deployment_edition
})

export const rbacEnabledAtom = atom((get) => {
  return get(systemFeaturesAtom).rbac_enabled
})

export const appDeployEnabledAtom = atom(
  (get) => get(systemFeaturesAtom).enable_app_deploy === true,
)

export const resourceAccessConfigAvailableAtom = atom((get) => {
  return resourceAccessConfigAvailable(get(systemFeaturesAtom))
})
