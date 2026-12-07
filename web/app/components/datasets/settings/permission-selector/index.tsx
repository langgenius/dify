import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComboboxProps } from '@langgenius/dify-ui/combobox'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Combobox,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { RadioGroup } from '@langgenius/dify-ui/radio-group'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { PermissionLevel } from '@/models/permission'
import { getAvatarInitial } from '@/utils/avatar'
import PermissionItem from './permission-item'

type PermissionSelectorProps = {
  ariaDescribedBy?: string
  ariaLabelledBy?: string
  'aria-labelledby'?: string
  disabled?: boolean
  disableWhenRbacEnabled?: boolean
  invalid?: boolean
  permissionChangeDisabled?: boolean
  permission?: PermissionLevel
  value: string[]
  memberList: Pick<AccountWithRoleResponse, 'id' | 'name' | 'email' | 'avatar_url'>[]
  onChange: (permission?: PermissionLevel) => void
  onMemberSelect: (value: string[]) => void
}

type Member = PermissionSelectorProps['memberList'][number]

const memberFilter: NonNullable<ComboboxProps<Member['id'], true, Member>['filter']> = (
  member,
  query,
) => {
  const normalizedQuery = query.toLocaleLowerCase()
  return (
    member.name.toLocaleLowerCase().includes(normalizedQuery) ||
    member.email.toLocaleLowerCase().includes(normalizedQuery)
  )
}

const PermissionSelector = ({
  ariaDescribedBy,
  ariaLabelledBy,
  'aria-labelledby': labelledBy,
  disabled,
  disableWhenRbacEnabled = true,
  invalid,
  permissionChangeDisabled = false,
  permission,
  value,
  memberList,
  onChange,
  onMemberSelect,
}: PermissionSelectorProps) => {
  const { t } = useTranslation(['common', 'datasetSettings'])
  const selectedValueId = useId()
  const { data: userProfile } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile,
  })
  const { data: isRbacEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ rbac_enabled }) => rbac_enabled,
  })
  const isDisabledByRbac = disableWhenRbacEnabled && isRbacEnabled
  const isDisabled = disabled || isDisabledByRbac

  const otherMembers = useMemo(
    () => memberList.filter((member) => member.id !== userProfile.id),
    [memberList, userProfile.id],
  )
  const memberItems = useMemo(
    () =>
      createComboboxItems([userProfile, ...otherMembers], {
        getValue: (member) => member.id,
        getLabel: (member) => member.name,
      }),
    [otherMembers, userProfile],
  )
  const selectedMemberIds = useMemo(
    () => (value.includes(userProfile.id) ? value : [userProfile.id, ...value]),
    [userProfile.id, value],
  )
  const selectedMembers = useMemo(
    () => [userProfile, ...otherMembers.filter((member) => value.includes(member.id))],
    [otherMembers, userProfile, value],
  )

  const isOnlyMe = permission === PermissionLevel.onlyMe
  const isAllTeamMembers = permission === PermissionLevel.allTeamMembers
  const isPartialMembers = permission === PermissionLevel.partialMembers
  const selectedMemberNames = selectedMembers.map((member) => member.name).join(', ')
  const permissionLabel = t(($) => $['form.permissions'], { ns: 'datasetSettings' })

  return (
    <Popover>
      <PopoverTrigger
        aria-describedby={ariaDescribedBy}
        aria-labelledby={
          ariaLabelledBy || labelledBy
            ? `${ariaLabelledBy || labelledBy} ${selectedValueId}`
            : undefined
        }
        aria-invalid={invalid}
        disabled={isDisabled}
        className={cn(
          'group/permission-trigger flex w-full touch-manipulation items-center gap-x-0.5 rounded-lg bg-components-input-bg-normal px-2 py-1 text-start hover:bg-state-base-hover-alt data-popup-open:bg-state-base-hover-alt',
          'data-disabled:cursor-not-allowed! data-disabled:bg-components-input-bg-disabled! data-disabled:hover:bg-components-input-bg-disabled!',
          // oxlint-disable-next-line shadcn/no-restyle -- Invalid permission trigger uses a static 1px ring border alongside the focus outline.
          invalid && 'ring-1 ring-text-destructive',
        )}
      >
        {isDisabledByRbac && (
          <>
            <div className="flex size-6 shrink-0 items-center justify-center">
              <span aria-hidden="true" className="i-ri-lock-2-line size-4 text-text-tertiary" />
            </div>
            <div
              id={selectedValueId}
              className="grow p-1 system-sm-regular text-components-input-text-placeholder"
            >
              {t(($) => $['form.permissionsAccessConfig'], { ns: 'datasetSettings' })}
            </div>
          </>
        )}
        {!isDisabledByRbac && isOnlyMe && (
          <>
            <div className="flex size-6 shrink-0 items-center justify-center">
              <Avatar size="xs" aria-hidden="true">
                <AvatarFallback>{getAvatarInitial(userProfile.name)}</AvatarFallback>
                <AvatarImage src={userProfile.avatar_url || undefined} alt="" />
              </Avatar>
            </div>
            <div
              id={selectedValueId}
              className="grow p-1 system-sm-regular text-components-input-text-filled"
            >
              {t(($) => $['form.permissionsOnlyMe'], { ns: 'datasetSettings' })}
            </div>
          </>
        )}
        {!isDisabledByRbac && isAllTeamMembers && (
          <>
            <div className="flex size-6 shrink-0 items-center justify-center">
              <span aria-hidden="true" className="i-ri-group-2-line size-4 text-text-secondary" />
            </div>
            <div
              id={selectedValueId}
              className="grow p-1 system-sm-regular text-components-input-text-filled"
            >
              {t(($) => $['form.permissionsAllMember'], { ns: 'datasetSettings' })}
            </div>
          </>
        )}
        {!isDisabledByRbac && isPartialMembers && (
          <>
            <div className="relative flex size-6 shrink-0 items-center justify-center">
              {selectedMembers.length === 1 && (
                <Avatar size="xs" aria-hidden="true">
                  <AvatarFallback>{getAvatarInitial(selectedMembers[0]!.name)}</AvatarFallback>
                  <AvatarImage src={selectedMembers[0]!.avatar_url || undefined} alt="" />
                </Avatar>
              )}
              {selectedMembers.length >= 2 && (
                <>
                  <Avatar className="absolute inset-s-0 top-0 z-0" size="xxs" aria-hidden="true">
                    <AvatarFallback>{getAvatarInitial(selectedMembers[0]!.name)}</AvatarFallback>
                    <AvatarImage src={selectedMembers[0]!.avatar_url || undefined} alt="" />
                  </Avatar>
                  <Avatar
                    className="absolute inset-e-0 bottom-0 z-10"
                    size="xxs"
                    aria-hidden="true"
                  >
                    <AvatarFallback>{getAvatarInitial(selectedMembers[1]!.name)}</AvatarFallback>
                    <AvatarImage src={selectedMembers[1]!.avatar_url || undefined} alt="" />
                  </Avatar>
                </>
              )}
            </div>
            <div
              id={selectedValueId}
              title={selectedMemberNames}
              className="min-w-0 grow truncate p-1 system-sm-regular text-components-input-text-filled"
            >
              {selectedMemberNames}
            </div>
          </>
        )}
        <span
          aria-hidden="true"
          className={cn(
            'i-ri-arrow-down-s-line size-4 shrink-0 text-text-quaternary',
            'group-hover/permission-trigger:text-text-secondary group-data-popup-open/permission-trigger:text-text-secondary',
            'group-data-disabled/permission-trigger:text-components-input-text-placeholder!',
          )}
        />
      </PopoverTrigger>
      <PopoverContent
        align="start"
        sideOffset={4}
        className="max-w-(--available-width) border-none bg-transparent shadow-none"
      >
        <PopoverTitle className="sr-only">{permissionLabel}</PopoverTitle>
        <div className="relative w-120 max-w-full rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg shadow-shadow-shadow-5">
          <RadioGroup<PermissionLevel>
            disabled={isDisabled || permissionChangeDisabled}
            value={permission}
            onValueChange={(nextPermission) => {
              if (isDisabled || permissionChangeDisabled) return
              onChange(nextPermission)
              if (nextPermission === PermissionLevel.partialMembers)
                onMemberSelect([userProfile.id])
            }}
            aria-label={permissionLabel}
            className="flex-col items-stretch gap-0 p-1"
          >
            <PermissionItem
              value={PermissionLevel.onlyMe}
              closeOnSelect
              leftIcon={
                <Avatar className="shrink-0" size="sm" aria-hidden="true">
                  <AvatarFallback>{getAvatarInitial(userProfile.name)}</AvatarFallback>
                  <AvatarImage src={userProfile.avatar_url || undefined} alt="" />
                </Avatar>
              }
              text={t(($) => $['form.permissionsOnlyMe'], { ns: 'datasetSettings' })}
              isSelected={isOnlyMe}
            />
            <PermissionItem
              value={PermissionLevel.allTeamMembers}
              closeOnSelect
              leftIcon={
                <div className="flex size-6 shrink-0 items-center justify-center">
                  <span
                    aria-hidden="true"
                    className="i-ri-group-2-line size-4 text-text-secondary"
                  />
                </div>
              }
              text={t(($) => $['form.permissionsAllMember'], { ns: 'datasetSettings' })}
              isSelected={isAllTeamMembers}
            />
            <PermissionItem
              value={PermissionLevel.partialMembers}
              leftIcon={
                <div className="flex size-6 shrink-0 items-center justify-center">
                  <span
                    aria-hidden="true"
                    className="i-ri-lock-2-line size-4 text-text-secondary"
                  />
                </div>
              }
              text={t(($) => $['form.permissionsInvitedMembers'], { ns: 'datasetSettings' })}
              isSelected={isPartialMembers}
            />
          </RadioGroup>
          {isPartialMembers && (
            <Combobox<Member['id'], true, Member>
              inline
              open
              multiple
              disabled={isDisabled}
              items={memberItems}
              value={selectedMemberIds}
              onValueChange={(memberIds) =>
                onMemberSelect(
                  value.includes(userProfile.id)
                    ? memberIds
                    : memberIds.filter((memberId) => memberId !== userProfile.id),
                )
              }
              filter={memberFilter}
            >
              <div className="border-t border-divider-regular px-1 pb-1">
                <div className="p-2 pb-1">
                  <ComboboxInputGroup>
                    <span
                      aria-hidden="true"
                      className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                    />
                    <ComboboxInput
                      name="member-search"
                      aria-label={t(($) => $['operation.search'], { ns: 'common' })}
                      placeholder={t(($) => $['operation.search'], { ns: 'common' })}
                    />
                  </ComboboxInputGroup>
                </div>
                <ComboboxList<Member>
                  aria-label={t(($) => $['form.permissionsInvitedMembers'], {
                    ns: 'datasetSettings',
                  })}
                >
                  {(member) => {
                    const isMe = member.id === userProfile.id
                    return (
                      <ComboboxItem<Member['id']> key={member.id} value={member.id} disabled={isMe}>
                        <ComboboxItemText className="flex items-center gap-2">
                          <Avatar className="shrink-0" size="sm" aria-hidden="true">
                            <AvatarFallback>{getAvatarInitial(member.name)}</AvatarFallback>
                            <AvatarImage src={member.avatar_url || undefined} alt="" />
                          </Avatar>
                          <span className="min-w-0 grow">
                            <span className="block truncate system-sm-medium">
                              {member.name}
                              {isMe && (
                                <span className="system-xs-regular text-text-tertiary">
                                  {t(($) => $['form.me'], { ns: 'datasetSettings' })}
                                </span>
                              )}
                            </span>
                            <span className="block truncate system-xs-regular text-text-tertiary">
                              {member.email}
                            </span>
                          </span>
                        </ComboboxItemText>
                        <ComboboxItemIndicator />
                      </ComboboxItem>
                    )
                  }}
                </ComboboxList>
                <ComboboxEmpty className="whitespace-pre-line">
                  {t(($) => $['form.onSearchResults'], { ns: 'datasetSettings' })}
                </ComboboxEmpty>
              </div>
            </Combobox>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default PermissionSelector
