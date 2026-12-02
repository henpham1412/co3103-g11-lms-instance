package vn.edu.hcmut.co3103.lms.service.classmanagement;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import vn.edu.hcmut.co3103.lms.entity.Class;
import vn.edu.hcmut.co3103.lms.entity.ClassMember;
import vn.edu.hcmut.co3103.lms.entity.ClassMember.MembershipStatus;
import vn.edu.hcmut.co3103.lms.domain.LmsUserAccess;
import vn.edu.hcmut.co3103.lms.dto.response.StudentClassPageResponse;
import vn.edu.hcmut.co3103.lms.entity.Chapter;
import vn.edu.hcmut.co3103.lms.entity.CompletionMark;
import vn.edu.hcmut.co3103.lms.entity.Lesson;
import vn.edu.hcmut.co3103.lms.repository.LmsUserAccessRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.CompletionMarkRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.LessonRepository;
import vn.edu.hcmut.co3103.lms.repository.classmanagement.ClassMemberRepository;
import vn.edu.hcmut.co3103.lms.repository.classmanagement.ClassRepository;
import vn.edu.hcmut.co3103.lms.service.notification.NotificationEvents;
import vn.edu.hcmut.co3103.lms.service.notification.NotificationEvents.MembershipDecision;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

@Service
public class ClassMembershipService {

    private static final int MAX_SEARCH_QUERY_LENGTH = 100;

    private final ClassRepository classRepository;
    private final ClassMemberRepository classMemberRepository;
    private final LmsUserAccessRepository userAccessRepository;
    private final LessonRepository lessonRepository;
    private final CompletionMarkRepository completionMarkRepository;
    private final NotificationEvents notifications;

    public ClassMembershipService(
            ClassRepository classRepository,
            ClassMemberRepository classMemberRepository,
            LmsUserAccessRepository userAccessRepository,
            LessonRepository lessonRepository,
            CompletionMarkRepository completionMarkRepository,
            NotificationEvents notifications
    ) {
        this.classRepository = classRepository;
        this.classMemberRepository = classMemberRepository;
        this.userAccessRepository = userAccessRepository;
        this.lessonRepository = lessonRepository;
        this.completionMarkRepository = completionMarkRepository;
        this.notifications = notifications;
    }

    /**
     * Checks only the class-membership condition for access to learning activities.
     * Assessment eligibility also depends on activity visibility, class state,
     * quiz availability times, and the learner's remaining attempts.
     */
    @Transactional(readOnly = true)
    public boolean hasActiveMembership(UUID classId, UUID studentId) {
        return classMemberRepository.existsByClassIdAndStudentIdAndStatus(
                classId,
                studentId,
                MembershipStatus.ACTIVE
        );
    }

    /**
     * Requires an active class membership before accessing protected learning resources.
     * The caller must pass the student ID resolved from the authenticated identity.
     */
    @Transactional(readOnly = true)
    public void requireActiveMembership(UUID classId, UUID studentId) {
        if (!hasActiveMembership(classId, studentId)) {
            throw new ResponseStatusException(
                    HttpStatus.FORBIDDEN,
                    "MEMBERSHIP_REQUIRED"
            );
        }
    }

    /** Read-only ownership boundary shared with learner mastery; archived history is permitted. */
    @Transactional(readOnly = true)
    public void requireOwningTutorRead(UUID classId, UUID tutorId) {
        Class target = classRepository.findById(classId)
                .orElseThrow(() -> notFound("CLASS_OR_MEMBER_NOT_FOUND"));
        ensureTutorOwnsClass(target, tutorId);
    }

    @Transactional
    public MembershipResult requestToJoin(UUID classId, UUID studentId) {
        Class targetClass = requireClassForUpdate(classId);
        ensureClassCanEnroll(targetClass);

        if (targetClass.getEnrollmentPolicy() != Class.EnrollmentPolicy.APPROVAL_REQUIRED) {
            throw conflict("ENROLLMENT_POLICY_CHANGED");
        }

        Instant now = Instant.now();
        ClassMember membership = classMemberRepository
                .findByClassIdAndStudentId(classId, studentId)
                .orElse(null);

        boolean created;
        if (membership == null) {
            created = true;
            membership = new ClassMember(
                    classId,
                    studentId,
                    MembershipStatus.PENDING,
                    now,
                    null
            );
        } else {
            created = false;
            ensureReusableMembership(membership);
            membership.setStatus(MembershipStatus.PENDING);
            membership.setRequestedAt(now);
            membership.setJoinedAt(null);
        }

        return new MembershipResult(classMemberRepository.save(membership), created);
    }

    @Transactional
    public MembershipResult joinOpenClass(UUID classId, UUID studentId) {
        Class targetClass = requireClassForUpdate(classId);
        ensureClassCanEnroll(targetClass);

        if (targetClass.getEnrollmentPolicy() != Class.EnrollmentPolicy.OPEN) {
            throw conflict("ENROLLMENT_POLICY_CHANGED");
        }

        ClassMember membership = classMemberRepository
                .findByClassIdAndStudentId(classId, studentId)
                .orElse(null);

        boolean created = membership == null;
        if (!created) {
            ensureReusableMembership(membership);
        }
        ensureHasCapacity(targetClass);

        Instant now = Instant.now();
        if (membership == null) {
            membership = new ClassMember(
                    classId,
                    studentId,
                    MembershipStatus.ACTIVE,
                    null,
                    now
            );
        } else {
            membership.setStatus(MembershipStatus.ACTIVE);
            membership.setRequestedAt(null);
            membership.setJoinedAt(now);
        }

        return new MembershipResult(classMemberRepository.save(membership), created);
    }

    @Transactional(readOnly = true)
    public Page<ClassMember> listMembers(
            UUID classId,
            UUID tutorId,
            String query,
            MembershipStatus status,
            Pageable pageable
    ) {
        Class targetClass = requireClass(classId);
        ensureTutorOwnsClass(targetClass, tutorId);

        if (query != null && (query.length() > MAX_SEARCH_QUERY_LENGTH || query.indexOf('\0') >= 0)) {
            throw new ResponseStatusException(
                    HttpStatus.BAD_REQUEST,
                    "INVALID_QUERY_PARAMETER"
            );
        }

        String normalizedQuery = query == null || query.isBlank() ? null : escapeLike(query.trim());
        return classMemberRepository.searchRoster(
                classId,
                status == null ? null : status.name(),
                normalizedQuery,
                pageable
        );
    }

    private static String escapeLike(String value) {
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_");
    }

    @Transactional(readOnly = true)
    public org.springframework.data.domain.Page<StudentClassPageResponse.Item> listStudentClasses(
            UUID studentId,
            Class.ClassStatus classStatus,
            Pageable pageable
    ) {
        Page<ClassMember> memberships = classMemberRepository.findStudentClassHistory(
                studentId,
                classStatus == null ? null : classStatus.name(),
                pageable
        );
        return memberships.map(this::toStudentClassItem);
    }

    private StudentClassPageResponse.Item toStudentClassItem(ClassMember membership) {
        Class targetClass = classRepository.findById(membership.getClassId()).orElseThrow();
        LmsUserAccess tutor = userAccessRepository.findById(targetClass.getTutorId()).orElse(null);
        StudentClassPageResponse.Tutor tutorResponse = new StudentClassPageResponse.Tutor(
                targetClass.getTutorId(),
                tutor == null ? null : tutor.getFullName(),
                tutor == null ? null : tutor.getEmail()
        );
        StudentClassPageResponse.Progress progress = membership.getStatus() == MembershipStatus.ACTIVE
                ? calculateProgress(membership)
                : null;
        return new StudentClassPageResponse.Item(
                targetClass.getClassId(),
                targetClass.getClassCode(),
                targetClass.getTitle(),
                targetClass.getDescription(),
                targetClass.getPrerequisitesDescription(),
                targetClass.getThumbnailUrl(),
                targetClass.getEnrollmentPolicy().name(),
                targetClass.getStatus().name(),
                membership.getStatus().name(),
                tutorResponse,
                progress
        );
    }

    private StudentClassPageResponse.Progress calculateProgress(ClassMember membership) {
        List<Lesson> eligibleLessons = lessonRepository.findEligibleLessons(
                membership.getClassId(), Chapter.VisibilityStatus.PUBLISHED
        );
        java.util.Set<UUID> eligibleIds = eligibleLessons.stream()
                .map(Lesson::getLessonId)
                .collect(java.util.stream.Collectors.toSet());
        long completed = completionMarkRepository.findByClassMemberId(membership.getClassMemberId())
                .stream()
                .map(CompletionMark::getLessonId)
                .filter(eligibleIds::contains)
                .distinct()
                .count();
        int eligible = eligibleLessons.size();
        int percentage = eligible == 0 ? 0 : (int) Math.round(completed * 100.0 / eligible);
        String status = eligible > 0 && completed == eligible ? "COMPLETED" : "IN_PROGRESS";
        return new StudentClassPageResponse.Progress((int) completed, eligible, percentage, status);
    }

    @Transactional
    public ClassMember approveJoinRequest(
            UUID classId,
            UUID classMemberId,
            UUID tutorId
    ) {
        Class targetClass = requireOwnedClassForUpdate(classId, tutorId);
        ensureClassCanEnroll(targetClass);

        ClassMember membership = requireMembership(classId, classMemberId);
        ensureStatus(membership, MembershipStatus.PENDING);
        ensureHasCapacity(targetClass);

        membership.setStatus(MembershipStatus.ACTIVE);
        membership.setJoinedAt(Instant.now());
        ClassMember saved = classMemberRepository.save(membership);
        notifications.membershipDecided(saved, MembershipDecision.APPROVED);
        return saved;
    }

    @Transactional
    public ClassMember rejectJoinRequest(
            UUID classId,
            UUID classMemberId,
            UUID tutorId
    ) {
        requireOwnedClassForUpdate(classId, tutorId);
        ClassMember membership = requireMembership(classId, classMemberId);
        ensureStatus(membership, MembershipStatus.PENDING);

        membership.setStatus(MembershipStatus.REJECTED);
        membership.setJoinedAt(null);
        ClassMember saved = classMemberRepository.save(membership);
        notifications.membershipDecided(saved, MembershipDecision.REJECTED);
        return saved;
    }

    @Transactional
    public ClassMember withdrawJoinRequest(UUID classId, UUID studentId) {
        requireClassForUpdate(classId);
        ClassMember membership = requireStudentMembership(classId, studentId);
        ensureStatus(membership, MembershipStatus.PENDING);

        membership.setStatus(MembershipStatus.INACTIVE);
        membership.setJoinedAt(null);
        return classMemberRepository.save(membership);
    }

    @Transactional
    public ClassMember leaveClass(UUID classId, UUID studentId) {
        requireClassForUpdate(classId);
        ClassMember membership = requireStudentMembership(classId, studentId);
        ensureStatus(membership, MembershipStatus.ACTIVE);

        membership.setStatus(MembershipStatus.INACTIVE);
        return classMemberRepository.save(membership);
    }

    @Transactional
    public ClassMember removeMember(
            UUID classId,
            UUID classMemberId,
            UUID tutorId
    ) {
        requireOwnedClassForUpdate(classId, tutorId);
        ClassMember membership = requireMembership(classId, classMemberId);
        ensureStatus(membership, MembershipStatus.ACTIVE);

        membership.setStatus(MembershipStatus.INACTIVE);
        ClassMember saved = classMemberRepository.save(membership);
        notifications.membershipDecided(saved, MembershipDecision.REMOVED);
        return saved;
    }

    private Class requireClass(UUID classId) {
        return classRepository.findById(classId)
                .orElseThrow(() -> notFound("CLASS_OR_MEMBERSHIP_NOT_FOUND"));
    }

    private Class requireClassForUpdate(UUID classId) {
        return classRepository.findByIdForUpdate(classId)
                .orElseThrow(() -> notFound("CLASS_OR_MEMBERSHIP_NOT_FOUND"));
    }

    private Class requireOwnedClassForUpdate(UUID classId, UUID tutorId) {
        Class targetClass = requireClassForUpdate(classId);
        ensureTutorOwnsClass(targetClass, tutorId);
        return targetClass;
    }

    private void ensureTutorOwnsClass(Class targetClass, UUID tutorId) {
        if (!targetClass.getTutorId().equals(tutorId)) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "FORBIDDEN");
        }
    }

    private ClassMember requireMembership(UUID classId, UUID classMemberId) {
        return classMemberRepository.findByClassMemberIdAndClassId(classMemberId, classId)
                .orElseThrow(() -> notFound("CLASS_OR_MEMBERSHIP_NOT_FOUND"));
    }

    private ClassMember requireStudentMembership(UUID classId, UUID studentId) {
        return classMemberRepository.findByClassIdAndStudentId(classId, studentId)
                .orElseThrow(() -> notFound("CLASS_OR_MEMBERSHIP_NOT_FOUND"));
    }

    private void ensureClassCanEnroll(Class targetClass) {
        if (targetClass.getStatus() == Class.ClassStatus.ARCHIVED) {
            throw conflict("CLASS_ARCHIVED");
        }
    }

    private void ensureHasCapacity(Class targetClass) {
        Integer maxCapacity = targetClass.getMaxCapacity();
        if (maxCapacity == null) {
            return;
        }

        long activeCount = classMemberRepository.countByClassIdAndStatus(
                targetClass.getClassId(),
                MembershipStatus.ACTIVE
        );
        if (activeCount >= maxCapacity) {
            throw conflict("CLASS_FULL");
        }
    }

    private void ensureReusableMembership(ClassMember membership) {
        if (membership.getStatus() == MembershipStatus.ACTIVE
                || membership.getStatus() == MembershipStatus.PENDING) {
            throw conflict("INVALID_MEMBERSHIP_STATE");
        }
    }

    private void ensureStatus(ClassMember membership, MembershipStatus expectedStatus) {
        if (membership.getStatus() != expectedStatus) {
            throw conflict("INVALID_MEMBERSHIP_STATE");
        }
    }

    private ResponseStatusException notFound(String errorCode) {
        return new ResponseStatusException(HttpStatus.NOT_FOUND, errorCode);
    }

    private ResponseStatusException conflict(String errorCode) {
        return new ResponseStatusException(HttpStatus.CONFLICT, errorCode);
    }

    public record MembershipResult(ClassMember membership, boolean created) {
    }
}
