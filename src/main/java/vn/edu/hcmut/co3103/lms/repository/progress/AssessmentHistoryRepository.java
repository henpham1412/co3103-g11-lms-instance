package vn.edu.hcmut.co3103.lms.repository.progress;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/**
 * Combined paginated query for Student Assessment History (UC4.7 / DOC-05 §4.4.6 / F12).
 * Merges Quiz attempts and Assignment submissions inside PostgreSQL via UNION ALL so total counts,
 * deterministic ordering, and pagination remain exact without cross-page merge defects.
 */
@Repository
public class AssessmentHistoryRepository {

    // Archiving preserves read-only history for active members under the same visibility rules.
    private static final String PERMITTED_HISTORY = """
            WHERE cm.student_id = ?
              AND cm.class_id = c.class_id
              AND cm.status = 'ACTIVE'
              AND ch.status = 'PUBLISHED'
              AND l.status = 'PUBLISHED'
              AND a.status = 'PUBLISHED'
              AND (CAST(? AS UUID) IS NULL OR c.class_id = CAST(? AS UUID))
            """;

    private static final String QUIZ_BRANCH = """
            SELECT
                qa.attempt_id AS item_id,
                qa.attempt_id AS attempt_id,
                CAST(NULL AS UUID) AS submission_id,
                c.class_id AS class_id,
                c.title AS class_title,
                c.status AS class_status,
                l.lesson_id AS lesson_id,
                a.activity_id AS activity_id,
                a.title AS activity_title,
                q.quiz_id AS assessment_id,
                qa.attempt_number AS attempt_number,
                'QUIZ' AS type,
                qa.status AS status,
                qa.started_at AS started_at,
                qa.submitted_at AS submitted_at,
                qa.graded_at AS graded_at,
                COALESCE(qa.submitted_at, qa.started_at) AS sort_ts,
                qa.score AS score,
                q.required_score AS required_score,
                q.grading_method AS grading_method,
                qa.auto_submitted AS auto_submitted,
                CAST(NULL AS BOOLEAN) AS is_late,
                CAST(NULL AS TEXT) AS feedback,
                CAST(NULL AS VARCHAR) AS file_name,
                CAST(NULL AS VARCHAR) AS mime_type,
                CAST(NULL AS BIGINT) AS size_bytes
            FROM quiz_attempt qa
            JOIN quiz q ON q.quiz_id = qa.quiz_id
            JOIN activity a ON a.activity_id = q.activity_id
            JOIN lesson l ON l.lesson_id = a.lesson_id
            JOIN chapter ch ON ch.chapter_id = l.chapter_id
            JOIN class c ON c.class_id = ch.class_id
            JOIN class_member cm ON cm.class_member_id = qa.class_member_id
            """ + PERMITTED_HISTORY;

    private static final String ASSIGNMENT_BRANCH = """
            SELECT
                s.submission_id AS item_id,
                CAST(NULL AS UUID) AS attempt_id,
                s.submission_id AS submission_id,
                c.class_id AS class_id,
                c.title AS class_title,
                c.status AS class_status,
                l.lesson_id AS lesson_id,
                a.activity_id AS activity_id,
                a.title AS activity_title,
                asgn.assignment_id AS assessment_id,
                CAST(NULL AS INTEGER) AS attempt_number,
                'ASSIGNMENT' AS type,
                s.status AS status,
                s.submitted_at AS started_at,
                s.submitted_at AS submitted_at,
                s.graded_at AS graded_at,
                s.submitted_at AS sort_ts,
                s.score AS score,
                CAST(NULL AS NUMERIC(5,2)) AS required_score,
                CAST(NULL AS VARCHAR) AS grading_method,
                CAST(NULL AS BOOLEAN) AS auto_submitted,
                s.is_late AS is_late,
                s.feedback AS feedback,
                s.file_name AS file_name,
                s.mime_type AS mime_type,
                s.size_bytes AS size_bytes
            FROM submission s
            JOIN assignment asgn ON asgn.assignment_id = s.assignment_id
            JOIN activity a ON a.activity_id = asgn.activity_id
            JOIN lesson l ON l.lesson_id = a.lesson_id
            JOIN chapter ch ON ch.chapter_id = l.chapter_id
            JOIN class c ON c.class_id = ch.class_id
            JOIN class_member cm ON cm.class_member_id = s.class_member_id
            """ + PERMITTED_HISTORY;

    private final JdbcTemplate jdbcTemplate;

    public AssessmentHistoryRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public HistoryPage findStudentHistory(UUID studentId, UUID classId, String type, int page, int size) {
        String unionSql;
        List<Object> params = new ArrayList<>();
        if ("QUIZ".equals(type)) {
            unionSql = QUIZ_BRANCH;
            params.add(studentId);
            params.add(classId);
            params.add(classId);
        } else if ("ASSIGNMENT".equals(type)) {
            unionSql = ASSIGNMENT_BRANCH;
            params.add(studentId);
            params.add(classId);
            params.add(classId);
        } else {
            unionSql = QUIZ_BRANCH + " UNION ALL " + ASSIGNMENT_BRANCH;
            params.add(studentId);
            params.add(classId);
            params.add(classId);
            params.add(studentId);
            params.add(classId);
            params.add(classId);
        }

        String countSql = "SELECT COUNT(*) FROM (" + unionSql + ") history";
        Long totalObj = jdbcTemplate.queryForObject(countSql, Long.class, params.toArray());
        long totalItems = totalObj == null ? 0L : totalObj;
        if (totalItems == 0L) {
            return new HistoryPage(List.of(), 0L);
        }

        long offset = (long) (page - 1) * size;
        if (offset >= totalItems) {
            return new HistoryPage(List.of(), totalItems);
        }

        String pageSql = "SELECT * FROM (" + unionSql + ") history "
                + "ORDER BY history.sort_ts DESC NULLS LAST, history.item_id DESC "
                + "LIMIT ? OFFSET ?";
        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(size);
        pageParams.add(offset);

        List<HistoryRow> rows = jdbcTemplate.query(pageSql, AssessmentHistoryRepository::mapRow, pageParams.toArray());
        return new HistoryPage(rows, totalItems);
    }

    private static HistoryRow mapRow(ResultSet rs, int rowNum) throws SQLException {
        return new HistoryRow(
                rs.getObject("attempt_id", UUID.class),
                rs.getObject("submission_id", UUID.class),
                rs.getObject("class_id", UUID.class),
                rs.getString("class_title"),
                rs.getString("class_status"),
                rs.getObject("lesson_id", UUID.class),
                rs.getObject("activity_id", UUID.class),
                rs.getString("activity_title"),
                rs.getObject("assessment_id", UUID.class),
                rs.getObject("attempt_number", Integer.class),
                rs.getString("type"),
                rs.getString("status"),
                rs.getObject("started_at", OffsetDateTime.class),
                rs.getObject("submitted_at", OffsetDateTime.class),
                rs.getObject("graded_at", OffsetDateTime.class),
                rs.getBigDecimal("score"),
                rs.getBigDecimal("required_score"),
                rs.getString("grading_method"),
                rs.getObject("auto_submitted", Boolean.class),
                rs.getObject("is_late", Boolean.class),
                rs.getString("feedback"),
                rs.getString("file_name"),
                rs.getString("mime_type"),
                rs.getObject("size_bytes", Long.class)
        );
    }

    public record HistoryPage(List<HistoryRow> rows, long totalItems) {}

    public record HistoryRow(
            UUID attemptId,
            UUID submissionId,
            UUID classId,
            String classTitle,
            String classStatus,
            UUID lessonId,
            UUID activityId,
            String activityTitle,
            UUID assessmentId,
            Integer attemptNumber,
            String type,
            String status,
            OffsetDateTime startedAt,
            OffsetDateTime submittedAt,
            OffsetDateTime gradedAt,
            BigDecimal score,
            BigDecimal requiredScore,
            String gradingMethod,
            Boolean autoSubmitted,
            Boolean late,
            String feedback,
            String fileName,
            String mimeType,
            Long sizeBytes
    ) {}
}
