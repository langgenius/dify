import { zGetAgentQuery } from '@dify/contracts/api/console/agent/zod.gen'
import { debounce, parseAsArrayOf, parseAsBoolean, parseAsString, parseAsStringLiteral } from 'nuqs'
import { validate as isUuid } from 'uuid'
import { ROSTER_FILTER_VALUES } from './components/roster-filter'

export const rosterQueryParamNames = {
  type: 'agent_type',
  keyword: 'keyword',
  filter: 'filter',
  tagIds: 'tag_ids',
  createdByMe: 'created_by_me',
  sortBy: 'sort_by',
  guide: 'guide',
} as const

export const rosterTagIdsQueryParser = parseAsArrayOf(
  { parse: (id) => (isUuid(id) ? id.toLowerCase() : null) },
  ';',
).withDefault([])

export const rosterGuideQueryParsers = {
  [rosterQueryParamNames.guide]: parseAsBoolean,
}

export const externalRosterQueryParsers = {
  external_keyword: parseAsString.withDefault(''),
  external_tag_ids: rosterTagIdsQueryParser,
  external_status: parseAsStringLiteral(['all', 'enabled', 'disabled']).withDefault('all'),
  external_connected_by_me: parseAsBoolean.withDefault(false),
  external_sort_by: parseAsStringLiteral([
    'last_modified',
    'recently_created',
    'earliest_created',
  ]).withDefault('last_modified'),
}

export const rosterKeywordQueryParser = parseAsString.withDefault('').withOptions({
  limitUrlUpdates: debounce(300),
})

export const rosterFilterQueryParser = parseAsStringLiteral(ROSTER_FILTER_VALUES).withDefault('all')

export const rosterCreatedByMeQueryParser = parseAsBoolean.withDefault(false)

export const rosterSortByQueryParser = parseAsStringLiteral(
  zGetAgentQuery.shape.sort_by.unwrap().unwrap().options,
).withDefault(zGetAgentQuery.shape.sort_by.parse(undefined))

export const rosterTabQueryParsers = {
  [rosterQueryParamNames.type]: parseAsStringLiteral(['dify', 'external']).withDefault('external'),
  [rosterQueryParamNames.keyword]: rosterKeywordQueryParser,
  [rosterQueryParamNames.filter]: rosterFilterQueryParser,
  [rosterQueryParamNames.tagIds]: rosterTagIdsQueryParser,
  [rosterQueryParamNames.createdByMe]: rosterCreatedByMeQueryParser,
  [rosterQueryParamNames.sortBy]: rosterSortByQueryParser,
  ...externalRosterQueryParsers,
}
