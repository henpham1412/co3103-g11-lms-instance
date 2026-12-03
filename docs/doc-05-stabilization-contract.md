# DOC-05 stabilization and Quality Polish reconciliation

## Local access and class lifecycle

`GET /api/v1/me/access` requires a valid Central Identity JWT. It returns the caller's UUID, `provisioned`, and `access_status` (`ACTIVE`, `SUSPENDED`, or `UNPROVISIONED`). The `lms_role` is the local active role or null. This read never provisions an account or uses a role claim from the token.

R02 uses the current class details response to enable assessment and curriculum writes. Loading, failed, mismatched, and archived statuses leave mutation controls locked. Independently authorized reads remain available. The backend continues to validate ownership, enrollment, visibility, and archive state for each operation.

## Quiz overview, results, and history

`GET /api/v1/activities/{activityId}/quiz/overview` provides the eligible Student's read-only quiz title, settings, class lifecycle, attempt totals, resume eligibility, submitted-attempt summaries, and final grade. It creates no attempts and supplies no answer key. A numeric score of zero remains distinct from an ungraded attempt.

`GET /api/v1/quiz-attempts/{attemptId}/result` retains the LMS-8 resource authorization and returns submitted result detail and final-grade fields when permitted. Eligible Students can read archived assessment summaries in Assessment History and the quiz overview. A direct archived quiz result request returns **409** under LMS-8, so the per-question drill-down is unavailable.

`GET /api/v1/me/assessment-history` (DOC-05 §4.4.6) lists the active Student caller's permitted Quiz attempts and Assignment submissions. Use `page`, `size`, optional `class_id`, and optional `type=QUIZ|ASSIGNMENT`. Rows and totals require ACTIVE membership in the same class and PUBLISHED chapter, lesson, and activity status. Archived classes can contribute read-only summaries. Retained records are visible again after access is restored. Out-of-range pages preserve the authorized total. Quiz final grade is distinct from attempt score. Assignment rows include status, score, feedback, and file metadata when available. Actual file downloads use the existing authorized submission endpoint.

The additive display fields in PR #46 include tutor-facing quiz attempt names and score summaries, assignment submitter names and emails, class member names and emails, moderation target and actor labels, and audit actor and entity labels. These values use LMS-local records. Audit responses contain no added email fields.

## Tutor Dashboard summary

`GET /api/v1/tutor/dashboard/summary` returns a current aggregate snapshot. It requires an authenticated, active local Tutor. Ownership is taken from the caller's UUID. The request accepts no tutor parameter. Unauthenticated callers receive 401. Suspended, unprovisioned, and other local roles receive 403.

| JSON field | Definition |
|---|---|
| `active_classes` | Owned classes with ACTIVE lifecycle status. |
| `archived_classes` | Owned classes with ARCHIVED lifecycle status. |
| `active_enrollments` | ACTIVE membership rows in owned ACTIVE classes. A student enrolled in two classes contributes two rows. |
| `pending_requests` | PENDING membership rows in owned ACTIVE classes. |
| `assignments_awaiting_grading` | SUBMITTED assignment rows in owned ACTIVE classes with a same-class membership reference. Membership changes retain submissions under the existing Tutor grading rules. |
| `completed_memberships` | Eligible ACTIVE memberships in which every published lesson is marked complete. |
| `eligible_active_memberships` | ACTIVE memberships in owned ACTIVE classes that have at least one published lesson under a published chapter. |

A Tutor with no classes receives all zeros. The completion display divides completed memberships by eligible active memberships and shows an unavailable percentage for a zero denominator. Admin Operational Reports retain their existing all-active-membership denominator and unchanged report formulas. The Tutor class list, UUID Admin report filter, and D1–D4 UI boundaries remain in effect.
