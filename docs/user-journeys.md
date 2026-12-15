# User journeys and roles

What each kind of user does on the platform, what they may do, and what is out of their reach. This is the target design: the [gap with today's system](#gap-with-todays-system) lists what has to change. The tables behind it are in [db-schema.md](db-schema.md).

Scope for now: **one organization (tenant)**, one knowledge base per organization. Nothing here prevents more of either later.

## Principles

1. **Clerk proves who someone is; our database decides what they can do.**
2. **Invite-only access.** Open sign-up is off (Clerk Restricted mode). A person gets an account only because a super admin or org admin invited their email. There is no joining by company email domain.
3. **Each role has one scope.** The super admin runs the platform, the org admin runs an organization, the member uses it. The super admin can act inside an organization, and every such entry is written to the audit log.
4. **Organizations are isolated, including their people.** An org admin adds people by email, never by picking from the platform's list of users.
5. **One organization per person.** A person's persona (`super_admin`, `org_admin`, `org_member`) is stored on their user record and checked on every request.
6. **Clerk Organizations stay off.** Our database is the only record of organizations and their people.
7. **Nothing is deleted except content.** Organizations are suspended, people are disabled, and nobody leaves an organization once they've joined.
8. **There is exactly one super admin.**

## Decisions

Recorded 2026-12-16.

| Question | Decision |
|---|---|
| Can the super admin see an organization's documents? | **Yes**, for now. Entering an organization stays audited. |
| Can an org admin read members' questions? | **Yes**, including who asked them. |
| How do people join an organization? | **Invite only.** No automatic joining by email domain. |
| How many knowledge bases per organization? | **One** for now. Collections with their own access come later. |
| Can a person belong to more than one organization? | **No.** Persona is stored on the user, not per organization. |
| Clerk Organizations? | **Off.** Clerk's app-level invitations send the invite emails. |
| Who can disable a person? | **Org admins**, for anyone in their own organization. The super admin cannot disable anyone. People are disabled, never deleted. |
| Can organizations or people be deleted? | **No.** Organizations can be suspended, people disabled. |
| Can a person leave an organization? | **No**, once joined. |
| How many super admins? | **Exactly one.** |
| Can the super admin change a person's role? | **Yes**, between member and org admin, for example to promote a member when an organization has no admin left. |

## Personas

### Super Admin: platform owner

**Responsible for** the platform itself: organizations, models and indexing, evals, cost, health, and support. Not responsible for an organization's day-to-day work. There is exactly one super admin.

| # | Journey | Steps |
|---|---|---|
| S1 | Bootstrap the platform (once) | Seed script makes them super admin and creates the default organization → lands on `/admin` |
| S2 | Onboard an organization | Admin → Organizations → **New organization** (name, slug) → **Invite org admin** (email) → invite shows as *Pending* until accepted |
| S3 | Monitor the platform | Overview of organizations: documents, members, questions this month, token cost, failed ingestions |
| S4 | Run the RAG pipeline | Model choice, chunking and embedding settings → run evals → compare → activate a new index version per organization |
| S5 | Support an organization | Opens an organization from Admin (audited) → sees its documents and what its members see → retries stuck documents, fixes issues |
| S6 | Recover an organization | No active org admin left → promotes a member to org admin, or invites a new one |
| S7 | Organization lifecycle | Rename → suspend (access blocked, data kept) → make active again. Organizations are never deleted |
| S8 | Review the audit log | Filter by organization, person, action |

**Cannot:** disable people, delete organizations, or be granted super admin through any API or UI. Only the seed script sets it.

### Org Admin: runs one organization

**Responsible for** what is in the knowledge base, who has access, and the quality of answers. Also uses RAG like a member.

| # | Journey | Steps |
|---|---|---|
| A1 | Accept the invite | Invite email → sign up (email already filled in) → lands in the organization → first-run screen: *Upload your first documents*, *Invite your team* |
| A2 | Build the knowledge base | Documents → upload → watch status (processing → ready / failed) → retry failures → upload a newer version to replace an old one → delete outdated documents |
| A3 | Invite people | Members → **Invite** (email, role: org admin or member) → pending invites → resend or cancel. An email that already has an account is refused |
| A4 | Manage people | Change a role → disable a member (access ends at once) → re-enable later. An org admin can't disable themselves, and the last active org admin can't be disabled or demoted |
| A5 | Ask questions | Same as M2 |
| A6 | Review questions and improve answers | Insights → all members' questions with who asked, plus usage → finds questions the system could not answer → uploads the missing documents |
| A7 | Access control *(later)* | Group documents into collections → choose which members use each one |

**Cannot:** create organizations, change models or index settings, see other organizations, see the platform's user list.

### Org Member: uses the knowledge base

**Responsible for** nothing beyond their own use: asking questions and checking answers against sources.

| # | Journey | Steps |
|---|---|---|
| M1 | Accept the invite | Invite email → sign up → lands directly in Chat |
| M2 | Ask a question | Asks → gets an answer with citations → opens a citation to see the source passage → asks a follow-up |
| M3 | Revisit past questions | Own history → opens an earlier answer |
| M4 | Browse sources | Documents (read-only): what the answers draw on |
| M5 | Give feedback *(later)* | 👍 / 👎 on an answer → shows up in the org admin's Insights (A6) |
| M6 | Lose access | Disabled by an admin → next action shows *Your account has been disabled* |

**Cannot:** upload or delete documents, invite people, see other members' questions.

Because org admins can read members' questions (see [Decisions](#decisions)), Chat should say so plainly, for example under the question box: *Your organization's admins can see your questions.*

## Edge cases

| Situation | Behaviour |
|---|---|
| Someone signs up without an invite | Blocked by Clerk Restricted mode. If they get through anyway, they see *You don't have access*; no user record is created and they appear in no list. |
| Invite sent to an email that already has an account | Refused: one organization per person |
| Invite expires or is cancelled | The link shows *This invite is no longer valid*; the admin can send a new one |
| Member disabled while signed in | Next request fails with 403 and they see M6 |
| The only org admin is disabled or unavailable | Super admin recovers the organization (S6) |
| A person wants to leave the organization | Not possible. An org admin can disable them |
| Organization suspended | Members and org admins see *This organization is suspended*; super admin keeps access |

## Permissions

Routes ask for a permission, never a role.

| Permission | Super Admin | Org Admin | Member |
|---|---|---|---|
| `query:run`: ask questions, see own history | ✅ (audited) | ✅ | ✅ |
| `documents:read`: list and view sources | ✅ (audited) | ✅ | ✅ |
| `documents:write`: upload, retry, delete | ✅ (audited) | ✅ | ❌ |
| `members:manage`: invite, change roles | ✅ | ✅ | ❌ |
| `members:disable`: disable and re-enable people | ❌ | ✅ (own organization) | ❌ |
| `queries:read_all`: every member's questions | ✅ (audited) | ✅ | ❌ |
| `insights:read`: organization usage | ✅ | ✅ | ❌ |
| Platform: organizations, models, index, evals, audit log | ✅ | ❌ | ❌ |

## Navigation

| Persona | Lands on | Menu |
|---|---|---|
| Super Admin | `/admin` | Admin (Overview · Organizations · Pipeline & Evals · Audit log), organization switcher (audited) |
| Org Admin | Their organization's Chat | Chat · Documents (manage) · Members · Insights |
| Member | Their organization's Chat | Chat (with history) · Documents (read-only) |

## Gap with today's system

| Today | Target |
|---|---|
| Anyone can sign up, then sees *You don't have access yet* | Invite-only; Clerk Restricted mode; user record created only on accepting an invite |
| A person can be in several organizations (`memberships` table) | One organization per person; persona on the user record |
| Super admin works through a *Waiting for access* queue | Queue removed; pending invites take its place |
| Members are added by picking from every user on the platform | Added by email invite, scoped to the organization |
| Only the super admin manages members (`/admin`) | Org admins manage members at `/t/{slug}/members`; `/admin` keeps inviting the first org admin and recovery |
| Members can only be removed | Members are disabled and can be re-enabled |
| Super admin can delete an organization | Organizations are suspended, never deleted |
| `org_admin` and `user` have the same permissions | Split as in [Permissions](#permissions) |
| Members can upload and delete documents | Read-only for members |
| No way to see others' questions | Org admins and super admin can |
| The UI only checks whether someone is super admin | Menus and buttons follow the role returned by `/me` |

## Build order

1. **Schema, roles and invites.** Fresh baseline from [db-schema.md](db-schema.md), permission split, invitations (accepted on first sign-in), disabling people, org Members page, role-aware UI, Clerk Restricted mode, waiting queue removed.
2. **Oversight.** Org Insights with members' questions (A6), super admin usage and cost overview (S3), audit log page (S8), organization suspension (S7).
3. **Growth.** Answer feedback (M5), collections with access control (A7).
