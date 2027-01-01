# Cloud Notices and Explore Publishing

## Purpose

Define how Cloud operators deliver in-product notices and maintain localized Explore recommendations and banners. [Explore Recommendations and Trials](../explore-recommendations-and-trials/spec.md) defines catalog selection and end-user trial eligibility.

## Requirements

### Requirement: Respect notice audience and effective dates

Cloud SHALL deliver active notices to all accounts for a global announcement and only to selected accounts for a targeted announcement. A configured start or end instant SHALL be included in the delivery window. Eligible notices SHALL appear newest first.

#### Scenario: Global and targeted notices reach different audiences

- **GIVEN** an active global notice is followed by an active notice targeting only one of two accounts
- **WHEN** both accounts retrieve their notices within the delivery window
- **THEN** the targeted account sees both, newest first, and the other account sees only the global notice

#### Scenario: Only active notices within the delivery window appear

- **GIVEN** an eligible account has an active notice with a start and end time and an inactive notice for the same period
- **WHEN** the account checks before, at and after the boundaries
- **THEN** the active notice is available from the start through the end instant and absent outside that interval, and the inactive notice stays hidden

### Requirement: Distinguish reading, dismissing and localizing notices

Retrieval alone SHALL NOT dismiss a Cloud notice. Dismissing a one-time notice SHALL suppress subsequent delivery to that account. A notice intended for every page load SHALL remain eligible while active. Cloud SHALL prefer the requested supported language, then US English, then an available translation.

#### Scenario: Reading a one-time notice leaves it available

- **GIVEN** a member has an eligible one-time notice
- **WHEN** the member retrieves it twice without closing it
- **THEN** both reads return the notice

#### Scenario: Closing a one-time notice affects only that account

- **GIVEN** two accounts can see the same global one-time notice
- **WHEN** the first account closes it and both reload
- **THEN** the notice is absent for the first account and remains available to the second

#### Scenario: A recurring notice returns on reload

- **GIVEN** a notice is active and configured for every page load
- **WHEN** a recipient closes the notice and loads the page again
- **THEN** the notice is eligible for delivery again

#### Scenario: A missing translation falls back consistently

- **GIVEN** one notice has US English and another has only one other translation
- **WHEN** the account requests a language missing from both
- **THEN** the first uses US English and the second uses its available translation

### Requirement: Keep localized drafts separate from published content

Cloud SHALL maintain separate recommendation and banner drafts per supported publishing language. Creating, editing or discarding a draft SHALL leave published content in place. Publishing SHALL validate the chosen draft before replacing the corresponding language's entries.

#### Scenario: Editing and discarding preserve the live catalog

- **GIVEN** an operator has published recommendations and banners for two languages
- **WHEN** the operator creates, edits and then discards drafts for one language
- **THEN** neither language's published entries change and the discarded drafts are no longer available for publication

#### Scenario: A draft cannot be published under a conflicting language

- **GIVEN** the draft declares a language different from the selected publishing language
- **WHEN** the operator attempts to publish it
- **THEN** publication is rejected and the existing entries remain available

### Requirement: Publish the selected recommendation set

Publishing a valid Cloud recommendation draft SHALL update the chosen language's entries, positions and categories, remove entries omitted from that set, apply trial selections and clear the published draft. Cloud SHALL reject invalid references, duplicate apps and enabled trials without a positive limit.

#### Scenario: A valid recommendation draft replaces the selected set

- **GIVEN** a draft adds a listed eligible app, changes an existing position and omits an older recommendation
- **WHEN** publication succeeds
- **THEN** the selected language reflects the new membership, positions and categories, its draft is cleared and other languages retain their recommendation lists

#### Scenario: A bad recommendation prevents a partial replacement

- **GIVEN** a draft contains a valid change alongside a missing app or site, a repeated app or an enabled trial with a zero limit
- **WHEN** the operator tries to publish it
- **THEN** validation fails, the live recommendation set remains unchanged and the draft remains available for correction

#### Scenario: A missing recommendation language uses the default catalog

- **GIVEN** Explore uses the managed catalog, the requested language has no recommendations and the default language has eligible entries
- **WHEN** a member requests recommendations for the unconfigured language
- **THEN** the member receives the default catalog's eligible recommendations

### Requirement: Publish and order localized banners

Cloud SHALL replace the chosen language's banner set with a valid published draft and clear that draft. Invalid banner entries SHALL prevent replacement. With banners enabled, Explore SHALL show enabled entries in configured order and use US English if the requested language has none.

#### Scenario: Only enabled published banners are shown

- **GIVEN** a banner draft contains two enabled entries in distinct sort positions, a disabled entry and omits an old banner
- **WHEN** the operator publishes it and a member opens Explore in that language
- **THEN** the member sees the enabled entries in order, the omitted and disabled entries are absent and the draft is cleared

#### Scenario: Invalid banner references cannot overwrite live content

- **GIVEN** a draft contains a duplicate banner, an unknown existing banner reference or a missing destination
- **WHEN** the operator submits it for publication
- **THEN** publication fails and the previous live set remains intact

#### Scenario: An unconfigured banner language uses the English set

- **GIVEN** the requested language has no enabled banners and US English has enabled banners
- **WHEN** a member opens Explore with banners enabled
- **THEN** the member sees the enabled US English banners in configured order
