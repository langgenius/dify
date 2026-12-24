/** Permissions that open only part of what they name until another one is granted. */
export const PERMISSION_REQUIREMENTS: Readonly<Record<string, string>> = {
  'agent.acl.edit': 'agent.acl.test_and_run',
  'agent.acl.import_export_dsl': 'agent.create',
  'app.acl.import_export_dsl': 'app.create_and_management',
  'app.acl.log_and_annotation': 'app.create_and_management',
  'billing.manage': 'billing.view',
  'billing.subscription.manage': 'billing.view',
  'credential.create': 'credential.manage',
  'dataset.acl.pipeline_release': 'dataset.acl.edit',
  'plugin.install': 'plugin.model_config',
  'plugin.model_config': 'plugin.plugin_preferences',
  'skill.delete': 'skill.view',
  'skill.edit': 'skill.view',
  'skill.publish': 'skill.view',
  'workspace.member.manage': 'workspace.role.manage',
}
