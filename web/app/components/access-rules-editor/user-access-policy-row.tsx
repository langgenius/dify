'use client'

import type { ResourceUserAccessPolicies } from '@dify/contracts/api/console/workspaces/types.gen'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Badge } from '@langgenius/dify-ui/badge'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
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
import { memo, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { getAvatarInitial } from '@/utils/avatar'
import { ACCESS_RULE_TABLE_GRID, DEFAULT_ACCESS_POLICY_ID } from './constants'
import { isWorkspaceAdminRole } from './is-workspace-admin-role'

type PolicyOption = {
  id: string
  name: string
}

type UserAccessPolicyRowProps = {
  setting: ResourceUserAccessPolicies
  policyOptions: PolicyOption[]
  disabled: boolean
  membershipChangesDisabled?: boolean
  isProtected?: boolean
  isMaintainer?: boolean
  className?: string
  onChange?: (accountId: string, accessPolicyIds: string[]) => void
  onRemove?: (accountId: string, accessPolicyId: string) => void
}

function UserAccessPolicyRow({
  setting,
  policyOptions,
  disabled,
  membershipChangesDisabled = false,
  isProtected = false,
  isMaintainer = false,
  className,
  onChange,
  onRemove,
}: UserAccessPolicyRowProps) {
  const { t } = useTranslation(['common', 'permission'])
  const accountId = setting.account.account_id
  const accountName = setting.account.account_name || setting.account.email || accountId
  const selectedPolicy = setting.access_policies?.[0]
  const selectedPolicyId = selectedPolicy?.id ?? DEFAULT_ACCESS_POLICY_ID
  const isPolicySelectDisabled = disabled || isProtected || !onChange
  const isRemoveDisabled = disabled || membershipChangesDisabled || isProtected || !onRemove
  const defaultAccessPolicyName = t(($) => $['accessRule.defaultPermission'], { ns: 'permission' })
  const maintainerLabel = t(($) => $['accessRule.maintainer'], { ns: 'permission' })
  const workspaceOwnerLabel = t(($) => $['accessRule.workspaceOwner'], { ns: 'permission' })
  const workspaceAdminLabel = t(($) => $['accessRule.workspaceAdmin'], { ns: 'permission' })
  const accountEmail = setting.account.email || accountName
  const isWorkspaceOwner = setting.roles?.some((role) => role.role_tag === 'owner')
  const isWorkspaceAdmin = setting.roles?.some(isWorkspaceAdminRole)

  const handlePolicyChange = useCallback(
    (nextPolicyId: string | null) => {
      if (isPolicySelectDisabled || !nextPolicyId || nextPolicyId === selectedPolicyId) return

      onChange?.(accountId, [nextPolicyId])
    },
    [accountId, isPolicySelectDisabled, onChange, selectedPolicyId],
  )

  const handleRemove = useCallback(() => {
    if (isRemoveDisabled) return

    onRemove?.(accountId, selectedPolicyId)
  }, [accountId, isRemoveDisabled, onRemove, selectedPolicyId])

  return (
    <tr className={cn('grid min-h-19 items-center gap-4 py-4', ACCESS_RULE_TABLE_GRID, className)}>
      <td className="flex min-w-0 items-center gap-3">
        <Checkbox aria-label={accountName} value={accountId} disabled={disabled || isProtected} />
        <Avatar size="md" aria-hidden="true">
          <AvatarFallback className="bg-components-icon-bg-blue-solid">
            {getAvatarInitial(accountName)}
          </AvatarFallback>
          <AvatarImage src={setting.account.avatar || undefined} alt="" />
        </Avatar>
        <div className="min-w-0">
          <div className="flex min-w-0 items-center gap-1.5">
            <span className="truncate system-md-medium text-text-secondary">{accountName}</span>
            {isMaintainer && (
              <Badge tone="accent" size="xs" className="max-w-32">
                <span className="min-w-0 truncate" title={maintainerLabel}>
                  {maintainerLabel}
                </span>
              </Badge>
            )}
            {isWorkspaceOwner && (
              <Badge tone="accent" size="xs" className="max-w-32">
                <span className="min-w-0 truncate" title={workspaceOwnerLabel}>
                  {workspaceOwnerLabel}
                </span>
              </Badge>
            )}
            {isWorkspaceAdmin && (
              <Badge tone="accent" size="xs" className="max-w-32">
                <span className="min-w-0 truncate" title={workspaceAdminLabel}>
                  {workspaceAdminLabel}
                </span>
              </Badge>
            )}
          </div>
          <p className="truncate system-xs-regular text-text-tertiary">{accountEmail}</p>
        </div>
      </td>
      <td>
        <Select value={selectedPolicyId} onValueChange={handlePolicyChange}>
          <SelectTrigger
            aria-label={t(($) => $['accessRule.exceptionPermissionFor'], {
              ns: 'permission',
              name: accountName,
            })}
            size="small"
            disabled={isPolicySelectDisabled}
            className="max-w-50"
          >
            <SelectValue>
              {selectedPolicyId === DEFAULT_ACCESS_POLICY_ID
                ? defaultAccessPolicyName
                : selectedPolicy?.name}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={DEFAULT_ACCESS_POLICY_ID}>
              <SelectItemText>{defaultAccessPolicyName}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
            {policyOptions.map((policy) => (
              <SelectItem key={policy.id} value={policy.id}>
                <SelectItemText>{policy.name}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </td>
      <td>
        <button
          type="button"
          disabled={isRemoveDisabled}
          className="w-fit rounded-md border-none bg-transparent p-0 text-start system-md-medium text-text-destructive outline-hidden hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed disabled:text-text-disabled disabled:hover:no-underline"
          onClick={handleRemove}
        >
          {t(($) => $['operation.remove'], { ns: 'common' })}
        </button>
      </td>
    </tr>
  )
}

export default memo(UserAccessPolicyRow)
