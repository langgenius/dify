import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { RadioGroup } from '@langgenius/dify-ui/radio-group'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { PermissionLevel } from '@/models/permission'
import { getAvatarInitial } from '@/utils/avatar'
import MemberItem from './member-item'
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
  const [keywords, setKeywords] = useState('')
  const debouncedKeywords = useDebouncedValue(keywords, 500)
  const searchKeywords = keywords ? debouncedKeywords : ''
  const isDisabledByRbac = disableWhenRbacEnabled && isRbacEnabled
  const isDisabled = disabled || isDisabledByRbac
  const selectMember = (member: PermissionSelectorProps['memberList'][number]) => {
    if (isDisabled) return
    if (value.includes(member.id)) onMemberSelect(value.filter((id) => id !== member.id))
    else onMemberSelect([...value, member.id])
  }

  const selectedMembers = useMemo(
    () => [
      userProfile,
      ...memberList.filter((member) => member.id !== userProfile.id && value.includes(member.id)),
    ],
    [memberList, userProfile, value],
  )
  const filteredMemberList = useMemo(
    () =>
      memberList.filter(
        (member) =>
          member.id !== userProfile.id &&
          (member.name.includes(searchKeywords) || member.email.includes(searchKeywords)),
      ),
    [memberList, searchKeywords, userProfile.id],
  )

  const isOnlyMe = permission === PermissionLevel.onlyMe
  const isAllTeamMembers = permission === PermissionLevel.allTeamMembers
  const isPartialMembers = permission === PermissionLevel.partialMembers
  const showMe =
    userProfile.name.includes(searchKeywords) || userProfile.email.includes(searchKeywords)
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
            <div className="max-h-90 overflow-y-auto border-t border-divider-regular px-1 pb-1">
              <div className="sticky inset-s-0 top-0 z-10 bg-components-panel-on-panel-item-bg p-2 pb-1">
                <SearchInput
                  disabled={isDisabled}
                  name="member-search"
                  value={keywords}
                  placeholder={t(($) => $['operation.search'], { ns: 'common' })}
                  onValueChange={setKeywords}
                />
              </div>
              <div className="flex flex-col p-1">
                {showMe && (
                  <MemberItem
                    leftIcon={
                      <Avatar className="shrink-0" size="sm" aria-hidden="true">
                        <AvatarFallback>{getAvatarInitial(userProfile.name)}</AvatarFallback>
                        <AvatarImage src={userProfile.avatar_url || undefined} alt="" />
                      </Avatar>
                    }
                    name={userProfile.name}
                    email={userProfile.email}
                    isSelected
                    isMe
                  />
                )}
                {filteredMemberList.map((member) => (
                  <MemberItem
                    key={member.id}
                    disabled={isDisabled}
                    leftIcon={
                      <Avatar className="shrink-0" size="sm" aria-hidden="true">
                        <AvatarFallback>{getAvatarInitial(member.name)}</AvatarFallback>
                        <AvatarImage src={member.avatar_url || undefined} alt="" />
                      </Avatar>
                    }
                    name={member.name}
                    email={member.email}
                    isSelected={value.includes(member.id)}
                    onClick={() => selectMember(member)}
                  />
                ))}
                {!showMe && filteredMemberList.length === 0 && (
                  <div className="flex items-center justify-center px-1 py-6 text-center system-xs-regular whitespace-pre-wrap text-text-tertiary">
                    {t(($) => $['form.onSearchResults'], { ns: 'datasetSettings' })}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default PermissionSelector
