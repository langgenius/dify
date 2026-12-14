# Plugin Management

## Purpose

Define how a workspace installs, upgrades, and uninstalls plugins, who may perform each operation, and how Cloud and Enterprise editions extend those rules. Community deployments enforce workspace-level plugin permissions. Cloud deployments additionally restrict local plugin package uploads/installations, GitHub release package operations, and remote plugin debugging to paid subscription plans, and always verify plugin signatures on Marketplace package fetches, installations, and upgrades so unsigned cached packages cannot bypass through Marketplace routes. Enterprise deployments add RBAC authorization when enabled, a deployment-wide installation policy resolved from the Enterprise control plane, and a pre-uninstall retention notification to the Enterprise plugin manager. Note: install-task listing and deletion routes currently lack an RBAC permission check when RBAC is enabled, and GitHub upgrades and bundle uploads currently skip verification-category rechecks (known gaps tracked separately). Plugin identifiers and package names in examples are synthetic.

## Requirements

### Requirement: Install plugins from supported sources

A workspace SHALL install plugins from the Marketplace, a GitHub release package, an uploaded local package, or a bundle whose dependencies resolve through those sources. Installations SHALL run asynchronously as plugin daemon install tasks, and any install, upgrade, or uninstall SHALL invalidate the workspace's cached model-provider list.

#### Scenario: Marketplace install downloads an uncached package

- **GIVEN** `MARKETPLACE_ENABLED` is on and a Marketplace package is not yet cached by the daemon
- **WHEN** a permitted member installs it
- **THEN** the package is downloaded, uploaded to the daemon, and an asynchronous install task is returned

#### Scenario: Marketplace operations fail when Marketplace is disabled

- **GIVEN** `MARKETPLACE_ENABLED` is off
- **WHEN** a member fetches, installs, or upgrades a plugin from the Marketplace
- **THEN** the request fails with "marketplace is not enabled" and no package is downloaded

#### Scenario: Upgrading to the same identifier is rejected

- **WHEN** a member upgrades a Marketplace plugin to its currently installed unique identifier
- **THEN** the request is rejected and the installed version remains unchanged

### Requirement: Verify plugin signatures on all Marketplace operations

On Cloud, Marketplace fetches, installs, and upgrades SHALL verify signatures during upload to the plugin daemon and reject any unverified package, including cached packages, before creating a task. Community and Enterprise SHALL preserve their installation scope and `restrict_to_marketplace_only` signature settings.

#### Scenario: Marketplace install verifies downloaded package signatures

- **GIVEN** a Cloud deployment with `MARKETPLACE_ENABLED` on and a Marketplace package is not yet cached by the daemon
- **WHEN** a permitted member fetches, installs, or upgrades it through a Marketplace endpoint
- **THEN** the downloaded package is uploaded with signature verification enabled and any unsigned package is rejected before installation or upgrade

#### Scenario: Marketplace routes reject unsigned cached packages

- **GIVEN** a Cloud deployment with `MARKETPLACE_ENABLED` on and an unsigned package is already cached by the daemon
- **WHEN** a member fetches, installs, or upgrades that identifier through a Marketplace endpoint
- **THEN** the request is rejected with a signature verification error and no install or upgrade task is created

#### Scenario: Non-Cloud Marketplace routes preserve existing signature policy

- **GIVEN** a Community or Enterprise deployment with `MARKETPLACE_ENABLED` on and `restrict_to_marketplace_only` off
- **WHEN** a permitted member fetches, installs, or upgrades a package through a Marketplace endpoint
- **THEN** uploaded packages follow `restrict_to_marketplace_only` and unsigned packages are not rejected solely for lacking a Marketplace signature when permitted by the installation scope

### Requirement: Restrict local plugin package installation to paid Cloud workspaces

Cloud SHALL require a paid plan (`professional` or `team`) for local package and bundle uploads, local installs, GitHub release uploads, installs and upgrades, and remote debugging keys. Sandbox and unresolved entitlements SHALL fail before any side effects. Other deployments SHALL apply their policies without Billing. Workspace features SHALL expose this access via `plugin_local_package_install_enabled`, `plugin_github_install_enabled`, and `plugin_debug_enabled`.

#### Scenario: Cloud Sandbox cannot upload or install local packages

- **GIVEN** a Cloud deployment and a workspace on the `sandbox` plan whose member has workspace plugin install or debug permission
- **WHEN** the member uploads a local plugin package or bundle, installs from a local package, uploads, installs, or upgrades a plugin from GitHub, or requests a plugin debugging key
- **THEN** the request is rejected as requiring a paid plan and nothing is downloaded or sent to the plugin daemon

#### Scenario: Cloud paid workspace can upload and install local packages

- **GIVEN** a Cloud deployment and a workspace on a paid plan (`professional` or `team`) whose member has workspace plugin install or debug permission
- **WHEN** the member uploads a local plugin package or bundle, installs from a local package, uploads, installs, or upgrades a plugin from GitHub, or requests a plugin debugging key
- **THEN** the request proceeds to the plugin service

#### Scenario: Cloud billing outage fails closed for local packages

- **GIVEN** a Cloud deployment where Billing fails when resolving the workspace plan
- **WHEN** a permitted member uploads a local plugin package or bundle, installs from a local package, uploads, installs, or upgrades a plugin from GitHub, or requests a plugin debugging key
- **THEN** the request fails closed as temporarily unavailable and nothing is downloaded or sent to the plugin daemon

#### Scenario: Community and Enterprise skip billing for local packages

- **GIVEN** a Community or Enterprise deployment
- **WHEN** a permitted member uploads a local plugin package or bundle, installs from a local package, uploads, installs, or upgrades a plugin from GitHub, or requests a plugin debugging key
- **THEN** Billing is not consulted and the request proceeds subject to permission and installation policy checks

### Requirement: Show plugin installation sources according to workspace access

The installation menu SHALL honor Marketplace-only policy before offering GitHub or local package installation. For each otherwise permitted source, it SHALL use the workspace entitlement to determine whether to offer installation, show an upgrade action on Cloud, or hide the source on other deployments. Marketplace availability SHALL remain independent.

#### Scenario: Cloud offers an upgrade for unavailable plugin sources

- **GIVEN** a Cloud workspace without GitHub or local package installation access and a policy that allows both sources
- **WHEN** a member with install permission opens the installation menu
- **THEN** GitHub and Local Package File each show an Upgrade badge
- **AND** selecting either entry opens the pricing dialog without starting installation or opening a file picker

#### Scenario: Non-Cloud deployments hide unavailable plugin sources

- **GIVEN** a non-Cloud deployment where a workspace cannot install from GitHub or local packages
- **WHEN** a member with install permission views the installation options
- **THEN** neither source is offered and no upgrade action is shown
- **AND** if Marketplace is also unavailable the installation menu trigger is hidden

### Requirement: Gate the remote debugging entry by workspace access

The integrations sidebar SHALL offer remote debugging only to members with debug permission. If debugging is unavailable, the sidebar SHALL NOT request or display a debugging key.

#### Scenario: Cloud offers an upgrade for unavailable remote debugging

- **GIVEN** a member with debug permission in a Cloud workspace without remote debugging access
- **WHEN** the member views the integrations sidebar
- **THEN** Debugging shows an Upgrade badge and selecting it opens the pricing dialog without requesting a debugging key

#### Scenario: Non-Cloud deployments hide unavailable remote debugging

- **GIVEN** a member with debug permission on a non-Cloud deployment without remote debugging access
- **WHEN** the member views the integrations sidebar
- **THEN** Debugging is hidden and no debugging key is requested

### Requirement: Gate plugin operations by workspace plugin permission

When `RBAC_ENABLED` is off, install, upgrade, upload, and uninstall requests SHALL require the workspace install permission, and debugging-key requests SHALL require the workspace debug permission. Each permission SHALL be `everyone`, `admins`, or `nobody`, defaulting to `admins` for install and `everyone` for debug when no setting is stored. Only a workspace owner or admin SHALL change these permissions, even when `RBAC_ENABLED` is on.

#### Scenario: Default setting limits install to admins

- **GIVEN** `RBAC_ENABLED` is off and the workspace has no stored plugin permission
- **WHEN** a member without the owner or admin role uploads a plugin package
- **THEN** the request fails with 403 and nothing is uploaded

#### Scenario: Permission nobody blocks all installs

- **GIVEN** `RBAC_ENABLED` is off and the workspace install permission is `nobody`
- **WHEN** the workspace owner installs a Marketplace plugin
- **THEN** the request fails with 403

#### Scenario: Only owner or admin may change permissions

- **WHEN** a member without the owner or admin role updates the workspace plugin permission
- **THEN** the request fails with 403 and the stored setting remains unchanged

### Requirement: Replace workspace plugin gates with RBAC when enabled

When `RBAC_ENABLED` is on, workspace plugin permission checks SHALL be bypassed, and protected plugin routes SHALL require Enterprise RBAC permission: `plugin_install` for install and upload, `plugin_model_config` for upgrade and stored dynamic options, `credential_manage` for credential-supplied dynamic options, `plugin_delete` for uninstall, and `plugin_debug` for the debugging key.

#### Scenario: EE - RBAC overrides workspace plugin permission

- **GIVEN** `RBAC_ENABLED` is on, the workspace install permission is `nobody`, and RBAC grants the account `plugin_install`
- **WHEN** the account installs a Marketplace plugin
- **THEN** the workspace permission check is bypassed and installation proceeds to the deployment policy

#### Scenario: EE - RBAC denial stops the request

- **GIVEN** `RBAC_ENABLED` is on and RBAC denies the account `plugin_delete`
- **WHEN** the account uninstalls a plugin
- **THEN** the request fails with 403 and the plugin remains installed

### Requirement: Resolve the deployment plugin installation policy

The deployment-wide plugin installation policy SHALL consist of an installation scope (`none`, `official_only`, `official_and_specific_partners`, or `all`) and a marketplace-only flag. Non-Enterprise deployments SHALL resolve to scope `all` with marketplace-only off. Enterprise deployments SHALL read `PluginInstallationPermission` from Enterprise info and expose the resolved policy in system features as `plugin_installation_permission`.

#### Scenario: Community and Cloud are unrestricted

- **GIVEN** `DEPLOYMENT_EDITION` is not `ENTERPRISE`
- **THEN** the resolved policy is scope `all` with marketplace-only off, and no Enterprise request is made

#### Scenario: EE - Missing policy defaults to unrestricted

- **GIVEN** an Enterprise deployment whose Enterprise info omits `PluginInstallationPermission`
- **THEN** the resolved policy is scope `all` with marketplace-only off

#### Scenario: EE - Malformed policy denies all installs

- **GIVEN** an Enterprise deployment whose `PluginInstallationPermission` has an unknown scope or a non-boolean marketplace-only flag
- **THEN** the error is logged and the resolved policy falls back to scope `none` with marketplace-only on

### Requirement: Enforce installation scope before side effects

Install, upload, Marketplace fetch, and Marketplace upgrade SHALL reject scope `none` before side effects. Scope verification (`official_only`, `official_and_specific_partners`, `all`) SHALL apply to package installs, uploads, uncached Marketplace fetches, and Marketplace upgrades, including cached packages on Marketplace install and upgrade.

#### Scenario: EE - Official-only rejects a community package

- **GIVEN** an Enterprise policy with scope `official_only`
- **WHEN** a member uploads a package without Langgenius verification
- **THEN** the request fails with "Plugin installation is restricted to official only" and no install task is created

#### Scenario: EE - Partners are admitted when allowed

- **GIVEN** an Enterprise policy with scope `official_and_specific_partners`
- **WHEN** a member installs a Partner-verified Marketplace plugin
- **THEN** the install task is created

#### Scenario: EE - Cached packages are checked on install and upgrade

- **GIVEN** an Enterprise policy with scope `official_only` and a non-official package already cached by the daemon from an earlier upload
- **WHEN** a member installs or upgrades it from the Marketplace or installs the local package
- **THEN** the request is rejected before an install task is created

#### Scenario: EE - Deny-all blocks upgrades too

- **GIVEN** an Enterprise policy with scope `none`
- **WHEN** a member upgrades a Marketplace plugin
- **THEN** the request fails with "Installing plugins is not allowed" and the installed version remains unchanged

### Requirement: Restrict installation to the Marketplace when required

When marketplace-only is enabled, uploading a local package or bundle, uploading or installing from GitHub, installing a local package, and upgrading from GitHub SHALL fail with "Plugin installation is restricted to marketplace only". Marketplace installs and upgrades SHALL remain permitted, and packages uploaded during Marketplace operations SHALL require signature verification.

#### Scenario: EE - Marketplace-only rejects a local package

- **GIVEN** an Enterprise policy with marketplace-only on
- **WHEN** a member uploads a local plugin package
- **THEN** the request is rejected and the package is not sent to the daemon

#### Scenario: EE - Marketplace-only still allows the Marketplace

- **GIVEN** an Enterprise policy with marketplace-only on and scope `all`
- **WHEN** a member installs a Marketplace plugin
- **THEN** the package is uploaded with signature verification and the install task is created

### Requirement: Notify the Enterprise plugin manager before dropping a version

On Enterprise deployments, uninstalling a plugin or upgrading it from the Marketplace or GitHub SHALL first send the tenant ID and outgoing plugin unique identifier to the Enterprise plugin manager's pre-uninstall endpoint, synchronously within `ENTERPRISE_REQUEST_TIMEOUT`. A failed notification SHALL be logged and SHALL NOT block the operation. Non-Enterprise deployments SHALL NOT send this notification.

#### Scenario: EE - Uninstall notifies the plugin manager first

- **GIVEN** an Enterprise deployment
- **WHEN** a member uninstalls an installed plugin
- **THEN** the plugin manager is notified of the outgoing version before the daemon removes it

#### Scenario: EE - Notification failure does not block

- **GIVEN** an Enterprise deployment whose plugin manager is unreachable
- **WHEN** a member upgrades a plugin
- **THEN** the failure is logged and the upgrade proceeds

#### Scenario: Community does not notify

- **GIVEN** a Community deployment
- **WHEN** a member uninstalls a plugin
- **THEN** no Enterprise request is made

### Requirement: Clean up model-provider credentials on uninstall

Uninstalling a plugin SHALL delete the workspace's provider-level model credentials and preferred-provider settings for that plugin's providers and clear provider references to them, unless `preserve_credentials` is set. Custom-model credentials, load-balancing entries, and tool, datasource, or trigger credentials are not removed on uninstall. Preserved credentials SHALL remain usable by a replacement plugin.

#### Scenario: Default uninstall removes provider-level model credentials

- **GIVEN** a workspace with saved provider-level model credentials for plugin `acme/llm`
- **WHEN** a member uninstalls the plugin without preserving credentials
- **THEN** those provider-level credentials and preferred-provider settings are deleted

#### Scenario: Replacement keeps credentials

- **WHEN** a member uninstalls the plugin with `preserve_credentials` enabled
- **THEN** its provider-level model credentials remain stored

#### Scenario: Uninstall keeps custom-model and tool credentials

- **GIVEN** a workspace with custom-model credentials, load-balancing entries, or tool credentials belonging to an uninstalled plugin
- **WHEN** a member uninstalls the plugin
- **THEN** those records remain stored

### Requirement: Apply installation policy to automatic upgrades

Automatic plugin upgrades SHALL evaluate only Marketplace-sourced installations eligible under the workspace's category and selection strategy, using the same Marketplace upgrade path as member-initiated upgrades. They SHALL inherit the deployment installation policy and Enterprise pre-uninstall notification, logging rejections without changing the installed version.

#### Scenario: EE - Policy blocks an automatic upgrade

- **GIVEN** an Enterprise policy with scope `official_only` and an installed non-official Marketplace plugin that has a newer version
- **WHEN** the automatic upgrade check runs for the workspace
- **THEN** the upgrade is rejected, the error is logged, and the installed version remains unchanged

#### Scenario: Non-Marketplace plugins are skipped by automatic upgrades

- **GIVEN** a plugin installed from GitHub or a local package
- **WHEN** the automatic upgrade check runs for the workspace
- **THEN** that plugin is not evaluated for automatic upgrade
