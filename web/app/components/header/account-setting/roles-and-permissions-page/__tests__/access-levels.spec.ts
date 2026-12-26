// @vitest-environment node

import type { AccessMatrixItem } from '@dify/contracts/api/console/workspaces/types.gen'
import { createAccessPolicyFixture } from '@/test/fixtures/access-policy'
import { getAccessLevels, getDefaultSetPermissions, getResourceAccess } from '../access-levels'

const builtinSet = (
  policyKey: string,
  keys: string[],
  roleIds: string[] = [],
): AccessMatrixItem => ({
  policy: createAccessPolicyFixture({
    id: policyKey,
    name: policyKey,
    policy_key: policyKey,
    is_builtin: true,
    permission_keys: keys,
  }),
  roles: roleIds.map((id) => ({ binding_id: `${policyKey}-${id}`, role_id: id, role_name: id })),
})

const matrix = [
  builtinSet('agent.full_access', ['preview', 'access_point', 'edit', 'run', 'delete']),
  builtinSet('agent.can_edit', ['edit', 'run'], ['editor']),
  builtinSet('agent.can_preview', ['preview'], ['editor', 'normal']),
  builtinSet('agent.can_view_access_point', ['access_point'], ['editor']),
]
const levels = getAccessLevels('agent', matrix, () => true)

it.each([
  { title: 'nothing', keys: [], level: null, extraKeys: [] },
  {
    title: 'only a permission outside every level',
    keys: ['create'],
    level: null,
    extraKeys: ['create'],
  },
  { title: 'part of the lowest level', keys: ['preview'], level: null, extraKeys: ['preview'] },
  { title: 'the lowest level', keys: ['preview', 'access_point'], level: 'view', extraKeys: [] },
  {
    title: 'editing without the lower level',
    keys: ['edit', 'run'],
    level: null,
    extraKeys: ['edit', 'run'],
  },
  {
    title: 'a level with a permission of a higher one',
    keys: ['preview', 'access_point', 'delete'],
    level: 'view',
    extraKeys: ['delete'],
  },
  {
    title: 'everything, and a permission of another resource',
    keys: ['preview', 'access_point', 'edit', 'run', 'delete', 'unrelated'],
    level: 'full',
    extraKeys: [],
  },
])('describes a role with $title', ({ keys, level, extraKeys }) => {
  expect(getResourceAccess(levels, ['create', ...levels.at(-1)!.keys], new Set(keys))).toEqual({
    level,
    extraKeys,
  })
})

it('leaves out a level whose permission sets are missing and ignores copies of them', () => {
  const copy = builtinSet('agent.can_edit', ['edit'])
  copy.policy!.is_builtin = false
  expect(
    getAccessLevels('agent', [matrix[2]!, copy], () => true).map(({ level }) => level),
  ).toEqual(['view'])
})

it('collects what a role holds through its default permission sets', () => {
  expect([...getDefaultSetPermissions('normal', matrix)]).toEqual([
    ['preview', 'agent.can_preview'],
  ])
  expect([...getDefaultSetPermissions('editor', matrix).keys()].sort()).toEqual([
    'access_point',
    'edit',
    'preview',
    'run',
  ])
})

it('omits hidden permissions from level definitions so visible grants still reach full control', () => {
  const hiddenMatrix = [
    builtinSet('app.full_access', ['app.acl.preview', 'app.acl.edit', 'app.acl.access_config']),
    builtinSet('app.can_edit', ['app.acl.edit']),
    builtinSet('app.can_preview', ['app.acl.preview']),
  ]
  const visibleLevels = getAccessLevels(
    'app',
    hiddenMatrix,
    (key) => key !== 'app.acl.access_config',
  )
  expect(
    getResourceAccess(
      visibleLevels,
      ['app.acl.preview', 'app.acl.edit'],
      new Set(['app.acl.preview', 'app.acl.edit']),
    ),
  ).toEqual({ level: 'full', extraKeys: [] })
})
