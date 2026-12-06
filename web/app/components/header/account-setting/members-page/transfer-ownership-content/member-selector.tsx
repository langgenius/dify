'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import {
  Combobox,
  ComboboxEmpty,
  ComboboxIcon,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxLabel,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxTrigger,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'

type Member = AccountWithRoleResponse

type Props = Readonly<{
  value?: string
  onSelect: (value: string) => void
  exclude?: readonly string[]
}>

const matchesMember = (member: Member, query: string) => {
  const normalizedQuery = query.toLocaleLowerCase()
  return (
    member.name.toLocaleLowerCase().includes(normalizedQuery) ||
    member.email.toLocaleLowerCase().includes(normalizedQuery)
  )
}

function MemberIdentity({ member }: { member: Member }) {
  return (
    <>
      <Avatar size="sm" aria-hidden="true">
        <AvatarFallback>{getAvatarInitial(member.name)}</AvatarFallback>
        <AvatarImage src={member.avatar_url || undefined} alt="" />
      </Avatar>
      <span className="min-w-0 grow truncate system-sm-medium">{member.name}</span>
      <span dir="ltr" className="min-w-0 truncate system-xs-regular text-text-quaternary">
        {member.email}
      </span>
    </>
  )
}

export function MemberSelector({ value, onSelect, exclude }: Props) {
  const { t } = useTranslation(['common', 'workspaceMembers'])
  const label = t(($) => $['members.transferModal.transferLabel'], { ns: 'workspaceMembers' })
  const searchLabel = t(($) => $['operation.search'], { ns: 'common' })

  const { data } = useQuery(consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }))

  const selectedMember = useMemo(() => {
    if (!data?.accounts || !value) return null
    return data.accounts.find((account) => account.id === value) ?? null
  }, [data, value])

  const memberItems = useMemo(
    () =>
      createComboboxItems(
        (data?.accounts ?? []).filter((account) => !exclude?.includes(account.id)),
        {
          getValue: (account) => account.id,
          getLabel: (account) => account.name || account.email,
        },
      ),
    [data, exclude],
  )

  return (
    <Combobox<string, false, Member>
      items={memberItems}
      filter={matchesMember}
      value={value || null}
      onValueChange={(memberId) => {
        if (memberId) onSelect(memberId)
      }}
    >
      <ComboboxLabel>{label}</ComboboxLabel>
      <ComboboxTrigger className="flex w-full items-center gap-1.5 rounded-lg bg-components-input-bg-normal px-2 py-1 text-start text-text-secondary hover:bg-state-base-hover-alt data-popup-open:bg-state-base-hover-alt">
        {selectedMember ? (
          <MemberIdentity member={selectedMember} />
        ) : (
          <span className="grow p-1 system-sm-regular text-components-input-text-placeholder">
            {t(($) => $['members.transferModal.transferPlaceholder'], { ns: 'workspaceMembers' })}
          </span>
        )}
        <ComboboxIcon />
      </ComboboxTrigger>
      <ComboboxPortal>
        <ComboboxPositioner>
          <ComboboxPopup aria-label={label}>
            <ComboboxInputGroup>
              <span
                aria-hidden="true"
                className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
              />
              <ComboboxInput aria-label={searchLabel} placeholder={searchLabel} />
            </ComboboxInputGroup>
            <ComboboxEmpty>{t(($) => $.noData, { ns: 'common' })}</ComboboxEmpty>
            <ComboboxList<Member>>
              {(member) => (
                <ComboboxItem<string> key={member.id} value={member.id}>
                  <ComboboxItemText className="flex items-center gap-2">
                    <MemberIdentity member={member} />
                  </ComboboxItemText>
                  <ComboboxItemIndicator />
                </ComboboxItem>
              )}
            </ComboboxList>
          </ComboboxPopup>
        </ComboboxPositioner>
      </ComboboxPortal>
    </Combobox>
  )
}
