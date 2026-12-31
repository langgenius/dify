// @vitest-environment node

import { findMissingRequirement } from '../permission-requirements'

const groups = [
  {
    group_key: 'all',
    group_name: 'All',
    permissions: ['app.acl.preview', 'app.acl.edit', 'skill.view', 'skill.edit'].map((key) => ({
      key,
      name: key,
      description: '',
    })),
  },
]

it.each([
  { title: 'a new permission', baselineKeys: [], keys: ['skill.edit'], requiredKey: 'skill.view' },
  {
    title: 'a requirement that was cleared',
    baselineKeys: ['skill.edit', 'skill.view'],
    keys: ['skill.edit'],
    requiredKey: 'skill.view',
  },
  {
    title: 'the permission selected last',
    baselineKeys: [],
    keys: ['skill.edit', 'app.acl.edit'],
    requiredKey: 'app.acl.preview',
  },
  {
    title: 'nothing for a gap of the baseline',
    baselineKeys: ['skill.edit'],
    keys: ['skill.edit'],
    requiredKey: undefined,
  },
  {
    title: 'nothing that cannot be granted',
    baselineKeys: [],
    keys: ['billing.manage'],
    requiredKey: undefined,
  },
  {
    title: 'nothing that a default set grants',
    baselineKeys: [],
    keys: ['app.acl.edit'],
    defaultKeys: ['app.acl.preview'],
    requiredKey: undefined,
  },
  {
    title: 'what a default set needs once it is cleared',
    baselineKeys: ['app.acl.preview'],
    keys: [],
    defaultKeys: ['app.acl.edit'],
    requiredKey: 'app.acl.preview',
  },
  {
    title: 'nothing for a hidden key kept in the draft when preview is cleared',
    baselineKeys: ['app.acl.preview', 'app.acl.access_config'],
    keys: ['app.acl.access_config'],
    requiredKey: undefined,
  },
  {
    title: 'nothing for a hidden key inherited from a default set when preview is cleared',
    baselineKeys: ['app.acl.preview'],
    keys: [],
    defaultKeys: ['app.acl.access_config'],
    requiredKey: undefined,
  },
])('reports $title', ({ baselineKeys, keys, defaultKeys, requiredKey }) => {
  expect(
    findMissingRequirement(new Set(keys), baselineKeys, { defaultKeys, groups, needsPreview: true })
      ?.requiredKey,
  ).toBe(requiredKey)
})
