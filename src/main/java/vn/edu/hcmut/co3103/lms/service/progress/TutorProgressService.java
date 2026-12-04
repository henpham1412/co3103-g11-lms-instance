package vn.edu.hcmut.co3103.lms.service.progress;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import vn.edu.hcmut.co3103.lms.domain.LmsUserAccess;
import vn.edu.hcmut.co3103.lms.dto.response.AssessmentHistoryItem;
import vn.edu.hcmut.co3103.lms.dto.response.ClassProgressResponse;
import vn.edu.hcmut.co3103.lms.dto.response.TutorClassProgressResponse;
import vn.edu.hcmut.co3103.lms.dto.response.TutorMemberProgressResponse;
import vn.edu.hcmut.co3103.lms.entity.Chapter;
import vn.edu.hcmut.co3103.lms.entity.Class;
import vn.edu.hcmut.co3103.lms.entity.ClassMember;
import vn.edu.hcmut.co3103.lms.entity.CompletionMark;
import vn.edu.hcmut.co3103.lms.entity.Lesson;
import vn.edu.hcmut.co3103.lms.entity.QuizAttempt;
import vn.edu.hcmut.co3103.lms.repository.LmsUserAccessRepository;
import vn.edu.hcmut.co3103.lms.repository.assessment.QuizAttemptRepository;
import vn.edu.hcmut.co3103.lms.repository.classmanagement.ClassMemberRepository;
import vn.edu.hcmut.co3103.lms.repository.classmanagement.ClassRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.ActivityRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.ChapterRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.CompletionMarkRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.LessonRepository;
import vn.edu.hcmut.co3103.lms.service.adaptive.MasteryReadService;

import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Collectors;

@Service
public class TutorProgressService {
    private final ClassRepository classRepository;
    private final ClassMemberRepository classMemberRepository;
    private final LmsUserAccessRepository userAccessRepository;
    private final ChapterRepository chapterRepository;
    private final LessonRepository lessonRepository;
    private final ActivityRepository activityRepository;
    private final CompletionMarkRepository completionMarkRepository;
    private final QuizAttemptRepository quizAttemptRepository;
    private final MasteryReadService mastery;

    @Autowired
    public TutorProgressService(
            ClassRepository classRepository,
            ClassMemberRepository classMemberRepository,
            LmsUserAccessRepository userAccessRepository,
            ChapterRepository chapterRepository,
            LessonRepository lessonRepository,
            ActivityRepository activityRepository,
            CompletionMarkRepository completionMarkRepository,
            QuizAttemptRepository quizAttemptRepository,
            MasteryReadService mastery
    ) {
        this.classRepository = classRepository;
        this.classMemberRepository = classMemberRepository;
        this.userAccessRepository = userAccessRepository;
        this.chapterRepository = chapterRepository;
        this.lessonRepository = lessonRepository;
        this.activityRepository = activityRepository;
        this.completionMarkRepository = completionMarkRepository;
        this.quizAttemptRepository = quizAttemptRepository;
        this.mastery = mastery;
    }

    @Transactional(readOnly = true)
    public TutorClassProgressResponse getClassProgress(UUID classId, UUID tutorId) {
        requireOwnedClass(classId, tutorId);
        List<ClassMember> members = classMemberRepository
                .findByClassIdAndStatusOrderByJoinedAtAsc(classId, ClassMember.MembershipStatus.ACTIVE);
        if (members.isEmpty()) return new TutorClassProgressResponse(classId, List.of());

        var countsByMember = classMemberRepository.findPublishedProgressCounts(
                        members.stream().map(ClassMember::getClassMemberId).toList())
                .stream().collect(Collectors.toMap(ClassMemberRepository.ProgressCounts::getMemberId, row -> row));
        var students = userAccessRepository.findAllById(members.stream().map(ClassMember::getStudentId).toList())
                .stream().collect(Collectors.toMap(LmsUserAccess::getUserId, user -> user));
        var summaries = members.stream().map(member -> {
            var counts = countsByMember.get(member.getClassMemberId());
            int completed = counts == null ? 0 : counts.getCompleted();
            int eligible = counts == null ? 0 : counts.getEligible();
            LmsUserAccess student = students.get(member.getStudentId());
            return new TutorClassProgressResponse.MemberSummary(member.getClassMemberId(),
                    member.getStudentId(), student == null ? null : student.getFullName(), completed, eligible,
                    percentage(completed, eligible), progressStatus(completed, eligible));
        }).toList();
        return new TutorClassProgressResponse(classId, summaries);
    }

    @Transactional(readOnly = true)
    public TutorMemberProgressResponse getMemberProgress(UUID classId, UUID classMemberId, UUID tutorId) {
        requireOwnedClass(classId, tutorId);
        ClassMember member = classMemberRepository.findByClassMemberIdAndClassId(classMemberId, classId)
                .filter(candidate -> candidate.getStatus() == ClassMember.MembershipStatus.ACTIVE)
                .orElseThrow(() -> notFound("CLASS_OR_MEMBER_NOT_FOUND"));
        OffsetDateTime now = OffsetDateTime.now();
        ProgressCounts counts = counts(member);
        var marksByLesson = completionMarkRepository.findByClassMemberId(member.getClassMemberId()).stream()
                .collect(Collectors.toMap(CompletionMark::getLessonId, mark -> mark, (left, right) -> left));
        List<QuizAttempt> memberAttempts = quizAttemptRepository
                .findByClassMember_ClassMemberId(member.getClassMemberId());
        Map<UUID, List<QuizAttempt>> attemptsByActivity = StudentProgressService
                .groupAttemptsByActivity(memberAttempts);

        List<ClassProgressResponse.ChapterProgress> chapters = new ArrayList<>();
        for (Chapter chapter : chapterRepository.findByClassIdAndStatusOrderBySequenceOrderAsc(
                classId, Chapter.VisibilityStatus.PUBLISHED)) {
            List<Lesson> lessons = lessonRepository.findByChapterIdAndStatusOrderBySequenceOrderAsc(
                    chapter.getChapterId(), Chapter.VisibilityStatus.PUBLISHED);
            List<ClassProgressResponse.LessonProgress> lessonItems = lessons.stream().map(lesson ->
                    new ClassProgressResponse.LessonProgress(
                            lesson.getLessonId(),
                            lesson.getTitle(),
                            lesson.getSequenceOrder(),
                            marksByLesson.containsKey(lesson.getLessonId()),
                            marksByLesson.containsKey(lesson.getLessonId())
                                    ? marksByLesson.get(lesson.getLessonId()).getMarkedAt() : null,
                            StudentProgressService.buildLessonAssessmentStatuses(
                                    activityRepository, lesson.getLessonId(), attemptsByActivity, now
                            )
                    )).toList();
            int completed = (int) lessons.stream()
                    .filter(lesson -> marksByLesson.containsKey(lesson.getLessonId()))
                    .count();
            chapters.add(new ClassProgressResponse.ChapterProgress(chapter.getChapterId(), chapter.getTitle(),
                    completed, lessons.size(), percentage(completed, lessons.size()), lessonItems));
        }
        List<AssessmentHistoryItem> assessments = memberAttempts.stream()
                .sorted(Comparator.comparing(QuizAttempt::getStartedAt, Comparator.nullsLast(Comparator.reverseOrder()))
                        .thenComparing(QuizAttempt::getId, Comparator.nullsLast(Comparator.reverseOrder())))
                .map(AssessmentHistoryItem::from)
                .toList();
        return new TutorMemberProgressResponse(classId, member.getClassMemberId(), member.getStudentId(),
                member.getStatus().name(), counts.completed(), counts.eligible(),
                percentage(counts.completed(), counts.eligible()), progressStatus(counts.completed(), counts.eligible()),
                chapters, assessments, mastery.readForTutor(classId, classMemberId, tutorId).stream()
                        .map(t -> new TutorMemberProgressResponse.SkillMastery(t.skillTopicId(), t.name(),
                                t.level() == null ? null : t.level().name())).toList());
    }

    private ProgressCounts counts(ClassMember member) {
        List<Lesson> lessons = lessonRepository.findEligibleLessons(member.getClassId(), Chapter.VisibilityStatus.PUBLISHED);
        Set<UUID> eligibleIds = lessons.stream().map(Lesson::getLessonId).collect(Collectors.toSet());
        int completed = (int) completionMarkRepository.findByClassMemberId(member.getClassMemberId()).stream()
                .map(CompletionMark::getLessonId).filter(eligibleIds::contains).distinct().count();
        return new ProgressCounts(completed, lessons.size());
    }

    private void requireOwnedClass(UUID classId, UUID tutorId) {
        Class targetClass = classRepository.findById(classId)
                .orElseThrow(() -> notFound("CLASS_OR_MEMBER_NOT_FOUND"));
        if (!targetClass.getTutorId().equals(tutorId)) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "FORBIDDEN");
        }
    }

    private int percentage(int completed, int eligible) {
        return eligible == 0 ? 0 : (int) Math.round(completed * 100.0 / eligible);
    }

    private String progressStatus(int completed, int eligible) {
        return eligible > 0 && completed == eligible ? "COMPLETED" : "IN_PROGRESS";
    }

    private ResponseStatusException notFound(String code) {
        return new ResponseStatusException(HttpStatus.NOT_FOUND, code);
    }

    private record ProgressCounts(int completed, int eligible) { }
}
