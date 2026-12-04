package vn.edu.hcmut.co3103.lms.repository.classmanagement;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import vn.edu.hcmut.co3103.lms.entity.ClassMember;
import vn.edu.hcmut.co3103.lms.entity.ClassMember.MembershipStatus;
import vn.edu.hcmut.co3103.lms.entity.Class;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

public interface ClassMemberRepository
        extends JpaRepository<ClassMember, UUID> {

    Optional<ClassMember> findByClassIdAndStudentId(
            UUID classId,
            UUID studentId
    );

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select cm from ClassMember cm where cm.classId = :classId and cm.studentId = :studentId")
    Optional<ClassMember> findLockedByClassIdAndStudentId(
            @Param("classId") UUID classId,
            @Param("studentId") UUID studentId
    );

    boolean existsByClassIdAndStudentIdAndStatus(
            UUID classId,
            UUID studentId,
            MembershipStatus status
    );

    Optional<ClassMember> findByClassMemberIdAndClassId(
            UUID classMemberId,
            UUID classId
    );

    List<ClassMember> findByClassIdAndStatusOrderByJoinedAtAsc(
            UUID classId,
            MembershipStatus status
    );

    @Query(value = """
            SELECT cm.*
            FROM class_member cm
            LEFT JOIN lms_user_access u ON u.user_id = cm.student_id
            WHERE cm.class_id = :classId
              AND (:status IS NULL OR cm.status = :status)
              AND (:q IS NULL
                   OR LOWER(u.full_name) LIKE LOWER(CONCAT('%', :q, '%')) ESCAPE '\\'
                   OR LOWER(u.email) LIKE LOWER(CONCAT('%', :q, '%')) ESCAPE '\\')
            """,
            countQuery = """
                    SELECT COUNT(*)
                    FROM class_member cm
                    LEFT JOIN lms_user_access u ON u.user_id = cm.student_id
                    WHERE cm.class_id = :classId
                      AND (:status IS NULL OR cm.status = :status)
                      AND (:q IS NULL
                           OR LOWER(u.full_name) LIKE LOWER(CONCAT('%', :q, '%')) ESCAPE '\\'
                           OR LOWER(u.email) LIKE LOWER(CONCAT('%', :q, '%')) ESCAPE '\\')
                    """,
            nativeQuery = true
    )
    Page<ClassMember> searchRoster(
            @Param("classId") UUID classId,
            @Param("status") String status,
            @Param("q") String query,
            Pageable pageable
    );

    Page<ClassMember> findByStudentIdAndStatus(
            UUID studentId,
            MembershipStatus status,
            Pageable pageable
    );

    List<ClassMember> findByStudentIdAndStatusInOrderByRequestedAtDesc(
            UUID studentId,
            java.util.Collection<MembershipStatus> statuses
    );

    @Query(value = """
            SELECT cm.class_member_id AS "memberId", cm.status AS "membershipStatus",
                   c.class_id AS "classId", c.class_code AS "classCode", c.title,
                   c.description, c.prerequisites_description AS "prerequisitesDescription",
                   c.thumbnail_url AS "thumbnailUrl", c.enrollment_policy AS "enrollmentPolicy",
                   c.status AS "classStatus", c.tutor_id AS "tutorId", tutor.full_name AS "tutorName",
                   tutor.email AS "tutorEmail"
            FROM class_member cm
            JOIN class c ON c.class_id = cm.class_id
            LEFT JOIN lms_user_access tutor ON tutor.user_id = c.tutor_id
            WHERE cm.student_id = :studentId
              AND cm.status IN ('ACTIVE', 'PENDING')
              AND (:classStatus IS NULL OR c.status = :classStatus)
            ORDER BY c.created_at DESC, cm.requested_at DESC NULLS LAST, cm.class_member_id
            """,
            countQuery = """
                    SELECT COUNT(*)
                    FROM class_member cm
                    JOIN class c ON c.class_id = cm.class_id
                    WHERE cm.student_id = :studentId
                      AND cm.status IN ('ACTIVE', 'PENDING')
                      AND (:classStatus IS NULL OR c.status = :classStatus)
                    """,
            nativeQuery = true
    )
    Page<StudentClassRow> findStudentClassHistory(
            @Param("studentId") UUID studentId,
            @Param("classStatus") String classStatus,
            Pageable pageable
    );

    interface StudentClassRow {
        UUID getMemberId();
        String getMembershipStatus();
        UUID getClassId();
        String getClassCode();
        String getTitle();
        String getDescription();
        String getPrerequisitesDescription();
        String getThumbnailUrl();
        String getEnrollmentPolicy();
        String getClassStatus();
        UUID getTutorId();
        String getTutorName();
        String getTutorEmail();
    }

    interface ProgressCounts {
        UUID getMemberId();
        int getEligible();
        int getCompleted();
    }

    @Query(value = """
            SELECT cm.class_member_id AS "memberId",
                   CAST(COUNT(l.lesson_id) AS integer) AS eligible,
                   CAST(COUNT(mark.lesson_id) AS integer) AS completed
            FROM class_member cm
            LEFT JOIN chapter ch ON ch.class_id = cm.class_id AND ch.status = 'PUBLISHED'
            LEFT JOIN lesson l ON l.chapter_id = ch.chapter_id AND l.status = 'PUBLISHED'
            LEFT JOIN completion_mark mark
                ON mark.class_member_id = cm.class_member_id AND mark.lesson_id = l.lesson_id
            WHERE cm.class_member_id IN (:memberIds)
            GROUP BY cm.class_member_id
            """, nativeQuery = true)
    List<ProgressCounts> findPublishedProgressCounts(@Param("memberIds") List<UUID> memberIds);

    long countByClassIdAndStatus(
            UUID classId,
            MembershipStatus status
    );
}
