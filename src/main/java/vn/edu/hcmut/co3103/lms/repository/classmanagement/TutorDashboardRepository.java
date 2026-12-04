package vn.edu.hcmut.co3103.lms.repository.classmanagement;

import com.fasterxml.jackson.annotation.JsonProperty;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

import java.util.Map;
import java.util.UUID;

@Repository
public class TutorDashboardRepository {
    private static final String SUMMARY = """
            WITH owned AS (
                SELECT class_id, status FROM class WHERE tutor_id = :tutorId
            ), active_classes AS (
                SELECT class_id FROM owned WHERE status = 'ACTIVE'
            ), members AS (
                SELECT cm.class_member_id, cm.class_id, cm.status
                FROM class_member cm JOIN active_classes c USING (class_id)
            ), eligible_lessons AS (
                SELECT ch.class_id, l.lesson_id
                FROM active_classes c JOIN chapter ch USING (class_id)
                JOIN lesson l USING (chapter_id)
                WHERE ch.status = 'PUBLISHED' AND l.status = 'PUBLISHED'
            ), progress AS (
                SELECT cm.class_member_id, COUNT(mark.lesson_id) = COUNT(*) AS completed
                FROM members cm JOIN eligible_lessons l USING (class_id)
                LEFT JOIN completion_mark mark
                    ON mark.class_member_id = cm.class_member_id AND mark.lesson_id = l.lesson_id
                WHERE cm.status = 'ACTIVE'
                GROUP BY cm.class_member_id
            ), grading_queue AS (
                SELECT COUNT(*) AS awaiting
                FROM active_classes c JOIN chapter ch USING (class_id)
                JOIN lesson l USING (chapter_id) JOIN activity a USING (lesson_id)
                JOIN assignment asgn USING (activity_id)
                JOIN submission s USING (assignment_id)
                JOIN members cm ON cm.class_member_id = s.class_member_id AND cm.class_id = c.class_id
                WHERE s.status = 'SUBMITTED'
            )
            SELECT (SELECT COUNT(*) FROM active_classes) AS active_classes,
                   (SELECT COUNT(*) FROM owned WHERE status = 'ARCHIVED') AS archived_classes,
                   (SELECT COUNT(*) FROM members WHERE status = 'ACTIVE') AS active_enrollments,
                   (SELECT COUNT(*) FROM members WHERE status = 'PENDING') AS pending_requests,
                   (SELECT awaiting FROM grading_queue) AS assignments_awaiting_grading,
                   COUNT(*) FILTER (WHERE completed) AS completed_memberships,
                   COUNT(*) AS eligible_active_memberships
            FROM progress
            """;

    private final NamedParameterJdbcTemplate jdbc;

    public TutorDashboardRepository(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Summary summarize(UUID tutorId) {
        return jdbc.queryForObject(SUMMARY, Map.of("tutorId", tutorId), (rs, row) -> new Summary(
                rs.getLong("active_classes"), rs.getLong("archived_classes"),
                rs.getLong("active_enrollments"), rs.getLong("pending_requests"),
                rs.getLong("assignments_awaiting_grading"), rs.getLong("completed_memberships"),
                rs.getLong("eligible_active_memberships")));
    }

    public record Summary(
            @JsonProperty("active_classes") long activeClasses,
            @JsonProperty("archived_classes") long archivedClasses,
            @JsonProperty("active_enrollments") long activeEnrollments,
            @JsonProperty("pending_requests") long pendingRequests,
            @JsonProperty("assignments_awaiting_grading") long assignmentsAwaitingGrading,
            @JsonProperty("completed_memberships") long completedMemberships,
            @JsonProperty("eligible_active_memberships") long eligibleActiveMemberships
    ) {}
}
