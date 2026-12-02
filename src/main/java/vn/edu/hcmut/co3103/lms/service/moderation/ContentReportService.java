package vn.edu.hcmut.co3103.lms.service.moderation;

import jakarta.persistence.EntityManager;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import vn.edu.hcmut.co3103.lms.domain.AuditLog;
import vn.edu.hcmut.co3103.lms.domain.LmsUserAccess;
import vn.edu.hcmut.co3103.lms.dto.request.moderation.CreateContentReportRequest;
import vn.edu.hcmut.co3103.lms.dto.response.AdminContentReportResponse;
import vn.edu.hcmut.co3103.lms.dto.response.ContentReportResponse;
import vn.edu.hcmut.co3103.lms.dto.response.ModerationTargetResponse;
import vn.edu.hcmut.co3103.lms.dto.response.PageResponse;
import vn.edu.hcmut.co3103.lms.entity.Chapter;
import vn.edu.hcmut.co3103.lms.entity.Class;
import vn.edu.hcmut.co3103.lms.entity.ContentReport;
import vn.edu.hcmut.co3103.lms.entity.Discussion;
import vn.edu.hcmut.co3103.lms.entity.Lesson;
import vn.edu.hcmut.co3103.lms.entity.Material;
import vn.edu.hcmut.co3103.lms.exception.AppException;
import vn.edu.hcmut.co3103.lms.exception.ErrorCode;
import vn.edu.hcmut.co3103.lms.repository.AuditLogRepository;
import vn.edu.hcmut.co3103.lms.repository.LmsUserAccessRepository;
import vn.edu.hcmut.co3103.lms.repository.classmanagement.ClassRepository;
import vn.edu.hcmut.co3103.lms.repository.interaction.DiscussionRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.ChapterRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.LessonRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.MaterialRepository;
import vn.edu.hcmut.co3103.lms.repository.moderation.ContentReportRepository;
import vn.edu.hcmut.co3103.lms.service.interaction.DiscussionService;
import vn.edu.hcmut.co3103.lms.service.learningcontent.ChapterService;

import java.time.Instant;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;

/**
 * Content reporting and moderation (DOC-05 sections 3.5 and 5.3, DOC-04 section 2.5.2, BR-6.5).
 * The reporter always comes from the authenticated actor, and only an Administrator may read or
 * review a report. Reporting never hides the target.
 */
@Service
public class ContentReportService {

    private static final Set<String> PATCHABLE_FIELDS = Set.of("status");

    private final ContentReportRepository contentReportRepository;
    private final DiscussionRepository discussionRepository;
    private final MaterialRepository materialRepository;
    private final DiscussionService discussionService;
    private final ChapterService chapterService;
    private final ClassRepository classRepository;
    private final AuditLogRepository auditLogs;
    private final EntityManager entityManager;
    private final ModerationTargetReader targetReader;
    private final LmsUserAccessRepository userAccessRepository;
    private final LessonRepository lessonRepository;
    private final ChapterRepository chapterRepository;

    public ContentReportService(ContentReportRepository contentReportRepository,
                                DiscussionRepository discussionRepository,
                                MaterialRepository materialRepository,
                                DiscussionService discussionService,
                                ChapterService chapterService, ClassRepository classRepository,
                                AuditLogRepository auditLogs, EntityManager entityManager,
                                ModerationTargetReader targetReader) {
        this(contentReportRepository, discussionRepository, materialRepository, discussionService,
                chapterService, classRepository, auditLogs, entityManager, targetReader, null, null, null);
    }

    @Autowired
    public ContentReportService(ContentReportRepository contentReportRepository,
                                DiscussionRepository discussionRepository,
                                MaterialRepository materialRepository,
                                DiscussionService discussionService,
                                ChapterService chapterService, ClassRepository classRepository,
                                AuditLogRepository auditLogs, EntityManager entityManager,
                                ModerationTargetReader targetReader,
                                LmsUserAccessRepository userAccessRepository,
                                LessonRepository lessonRepository,
                                ChapterRepository chapterRepository) {
        this.contentReportRepository = contentReportRepository;
        this.discussionRepository = discussionRepository;
        this.materialRepository = materialRepository;
        this.discussionService = discussionService;
        this.chapterService = chapterService;
        this.classRepository = classRepository;
        this.auditLogs = auditLogs;
        this.entityManager = entityManager;
        this.targetReader = targetReader;
        this.userAccessRepository = userAccessRepository;
        this.lessonRepository = lessonRepository;
        this.chapterRepository = chapterRepository;
    }

    @Transactional
    public ContentReportResponse create(UUID reporterId, boolean tutor, CreateContentReportRequest request) {
        if (!request.extraFields().isEmpty()) throw new AppException(ErrorCode.VALIDATION_ERROR);
        ContentReport.ContentType contentType = contentType(request.content_type());
        ContentReport.Reason reason = reason(request.reason());
        String description = optionalDescription(request.description());
        UUID contentId = request.content_id();
        UUID classId = (contentType == ContentReport.ContentType.DISCUSSION
                ? discussionRepository.findClassIdByDiscussionId(contentId)
                : materialRepository.findClassIdByMaterialId(contentId))
                .orElseThrow(() -> new AppException(ErrorCode.REPORTED_CONTENT_NOT_FOUND));
        // Creation and deletion serialize on Class before any target mutation. Reporting is a
        // moderation operation: retain canonical read rules, including archived read access.
        var lockedClass = classRepository.findByIdForUpdate(classId)
                .orElseThrow(() -> new AppException(ErrorCode.REPORTED_CONTENT_NOT_FOUND));
        entityManager.refresh(lockedClass);
        // Refresh only the relevant target; do not clear an enclosing transaction's context.
        try {
            java.lang.Class<?> targetType = contentType == ContentReport.ContentType.DISCUSSION
                    ? Discussion.class
                    : Material.class;
            Object target = entityManager.find(targetType, contentId);
            if (target == null) throw new AppException(ErrorCode.REPORTED_CONTENT_NOT_FOUND);
            entityManager.refresh(target);
            if (target instanceof Material material) {
                var lesson = entityManager.find(Lesson.class, material.getLessonId());
                entityManager.refresh(lesson);
                entityManager.refresh(entityManager.find(Chapter.class, lesson.getChapterId()));
            }
        } catch (jakarta.persistence.EntityNotFoundException deletedWhileWaiting) {
            throw new AppException(ErrorCode.REPORTED_CONTENT_NOT_FOUND);
        }
        requireTargetAccess(contentType, contentId, reporterId, tutor);
        if (contentReportRepository.existsByReporterIdAndContentTypeAndContentId(reporterId, contentType, contentId)) {
            throw new AppException(ErrorCode.DUPLICATE_CONTENT_REPORT);
        }
        ContentReport saved = contentReportRepository.saveAndFlush(
                new ContentReport(reporterId, contentType, contentId, reason, description));
        return ContentReportResponse.from(saved);
    }

    @Transactional(readOnly = true)
    public PageResponse<AdminContentReportResponse> list(ContentReport.ReportStatus status,
                                                         ContentReport.ContentType contentType,
                                                         int page, int size) {
        long offset = (page - 1L) * size;
        if (offset > Integer.MAX_VALUE) {
            throw new AppException(ErrorCode.VALIDATION_ERROR);
        }
        Page<ContentReport> reports = contentReportRepository.search(status, contentType,
                PageRequest.of(page - 1, size, Sort.by(Sort.Direction.DESC, "createdAt", "reportId")));
        List<ContentReport> content = reports.getContent();

        Set<UUID> userIds = new HashSet<>();
        List<UUID> discussionIds = content.stream()
                .filter(r -> r.getContentType() == ContentReport.ContentType.DISCUSSION)
                .map(ContentReport::getContentId).distinct().toList();
        List<UUID> materialIds = content.stream()
                .filter(r -> r.getContentType() == ContentReport.ContentType.MATERIAL)
                .map(ContentReport::getContentId).distinct().toList();
        for (ContentReport report : content) {
            if (report.getReporterId() != null) userIds.add(report.getReporterId());
            if (report.getReviewedBy() != null) userIds.add(report.getReviewedBy());
        }

        Map<UUID, Discussion> discussionsById = discussionIds.isEmpty()
                ? Map.of()
                : discussionRepository.findAllById(discussionIds).stream()
                        .collect(Collectors.toMap(Discussion::getDiscussionId, Function.identity()));
        Map<UUID, Material> materialsById = materialIds.isEmpty()
                ? Map.of()
                : materialRepository.findAllById(materialIds).stream()
                        .collect(Collectors.toMap(Material::getMaterialId, Function.identity()));

        Map<UUID, UUID> classIdByMaterialId = resolveMaterialClassIds(materialsById);

        Set<UUID> classIds = new HashSet<>();
        discussionsById.values().forEach(d -> { if (d.getClassId() != null) classIds.add(d.getClassId()); });
        classIdByMaterialId.values().forEach(cid -> { if (cid != null) classIds.add(cid); });
        Map<UUID, Class> classesById = classIds.isEmpty()
                ? Map.of()
                : classRepository.findAllById(classIds).stream()
                        .collect(Collectors.toMap(Class::getClassId, Function.identity()));

        Map<UUID, LmsUserAccess> usersById = loadUsersById(userIds);

        List<AdminContentReportResponse> items = content.stream().map(report -> {
            boolean targetAvailable;
            String targetTitle = null;
            UUID targetClassId = null;
            if (report.getContentType() == ContentReport.ContentType.DISCUSSION) {
                Discussion d = discussionsById.get(report.getContentId());
                targetAvailable = d != null;
                if (d != null) {
                    targetTitle = d.getTitle() != null && !d.getTitle().isBlank()
                            ? d.getTitle() : truncateSnippet(d.getContent());
                    targetClassId = d.getClassId();
                }
            } else {
                Material m = materialsById.get(report.getContentId());
                targetAvailable = m != null;
                if (m != null) {
                    targetTitle = m.getTitle();
                    targetClassId = classIdByMaterialId.get(m.getMaterialId());
                }
            }
            Class targetClass = targetClassId == null ? null : classesById.get(targetClassId);
            return buildAdminResponse(report, targetAvailable, null, targetTitle, targetClassId,
                    targetClass == null ? null : targetClass.getTitle(), usersById);
        }).toList();

        return new PageResponse<>(items, page, size, reports.getTotalElements(), reports.getTotalPages());
    }

    @Transactional(readOnly = true)
    public AdminContentReportResponse get(UUID reportId) {
        ContentReport report = requireReport(reportId);
        ModerationTargetResponse target = targetReader.inspect(report);
        Set<UUID> userIds = new HashSet<>();
        if (report.getReporterId() != null) userIds.add(report.getReporterId());
        if (report.getReviewedBy() != null) userIds.add(report.getReviewedBy());
        Map<UUID, LmsUserAccess> usersById = loadUsersById(userIds);
        String targetTitle = target == null ? null
                : (target.title() != null && !target.title().isBlank() ? target.title() : truncateSnippet(target.content()));
        return buildAdminResponse(report, target != null, target, targetTitle,
                target == null ? null : target.classId(),
                target == null ? null : target.classTitle(),
                usersById);
    }

    @Transactional
    public AdminContentReportResponse review(UUID reportId, UUID administratorId, Map<String, Object> patch) {
        ContentReport report = contentReportRepository.findForReview(reportId)
                .orElseThrow(() -> new AppException(ErrorCode.CONTENT_REPORT_NOT_FOUND));
        entityManager.refresh(report);
        if (patch == null || patch.isEmpty() || !PATCHABLE_FIELDS.containsAll(patch.keySet())) {
            throw new AppException(ErrorCode.INVALID_REPORT_STATUS);
        }
        ContentReport.ReportStatus outcome = reviewOutcome(patch.get("status"));
        ContentReport.ReportStatus before = report.getStatus();
        if (before == ContentReport.ReportStatus.RESOLVED || before == ContentReport.ReportStatus.DISMISSED
                || (before == ContentReport.ReportStatus.REVIEWED && outcome == ContentReport.ReportStatus.REVIEWED)) {
            throw new AppException(ErrorCode.REPORT_ALREADY_UPDATED);
        }
        report.markReviewed(outcome, administratorId, Instant.now());
        auditLogs.saveAndFlush(AuditLog.contentReportReviewed(administratorId, reportId, before, outcome));
        ContentReport saved = contentReportRepository.saveAndFlush(report);
        return toAdminResponse(saved);
    }

    @Transactional(readOnly = true)
    public ChapterService.DownloadableMaterial targetFile(UUID reportId) {
        ContentReport report = requireReport(reportId);
        if (report.getContentType() != ContentReport.ContentType.MATERIAL)
            throw new AppException(ErrorCode.REPORTED_CONTENT_NOT_FOUND);
        return chapterService.getModerationMaterialFile(report.getContentId());
    }

    private AdminContentReportResponse toAdminResponse(ContentReport report) {
        ModerationTargetResponse target = targetReader.inspect(report);
        Set<UUID> userIds = new HashSet<>();
        if (report.getReporterId() != null) userIds.add(report.getReporterId());
        if (report.getReviewedBy() != null) userIds.add(report.getReviewedBy());
        Map<UUID, LmsUserAccess> usersById = loadUsersById(userIds);
        String targetTitle = target == null ? null
                : (target.title() != null && !target.title().isBlank() ? target.title() : truncateSnippet(target.content()));
        return buildAdminResponse(report, target != null, null, targetTitle,
                target == null ? null : target.classId(),
                target == null ? null : target.classTitle(),
                usersById);
    }

    private AdminContentReportResponse buildAdminResponse(
            ContentReport report,
            boolean targetAvailable,
            ModerationTargetResponse target,
            String targetTitle,
            UUID classId,
            String classTitle,
            Map<UUID, LmsUserAccess> usersById
    ) {
        LmsUserAccess reporter = report.getReporterId() == null ? null : usersById.get(report.getReporterId());
        LmsUserAccess reviewer = report.getReviewedBy() == null ? null : usersById.get(report.getReviewedBy());
        return new AdminContentReportResponse(
                report.getReportId(),
                report.getReporterId(),
                reporter == null ? null : reporter.getFullName(),
                reporter == null ? null : reporter.getEmail(),
                report.getContentType(),
                report.getContentId(),
                targetTitle,
                classId,
                classTitle,
                report.getReason(),
                report.getDescription(),
                report.getStatus(),
                report.getReviewedBy(),
                reviewer == null ? null : reviewer.getFullName(),
                reviewer == null ? null : reviewer.getEmail(),
                report.getReviewedAt(),
                report.getCreatedAt(),
                targetAvailable,
                target
        );
    }

    private Map<UUID, UUID> resolveMaterialClassIds(Map<UUID, Material> materialsById) {
        if (materialsById.isEmpty() || lessonRepository == null || chapterRepository == null) {
            return Map.of();
        }
        Set<UUID> lessonIds = materialsById.values().stream()
                .map(Material::getLessonId).filter(Objects::nonNull).collect(Collectors.toSet());
        if (lessonIds.isEmpty()) return Map.of();
        Map<UUID, Lesson> lessonsById = lessonRepository.findAllById(lessonIds).stream()
                .collect(Collectors.toMap(Lesson::getLessonId, Function.identity()));
        Set<UUID> chapterIds = lessonsById.values().stream()
                .map(Lesson::getChapterId).filter(Objects::nonNull).collect(Collectors.toSet());
        if (chapterIds.isEmpty()) return Map.of();
        Map<UUID, Chapter> chaptersById = chapterRepository.findAllById(chapterIds).stream()
                .collect(Collectors.toMap(Chapter::getChapterId, Function.identity()));
        Map<UUID, UUID> result = new HashMap<>();
        for (Material m : materialsById.values()) {
            Lesson lesson = lessonsById.get(m.getLessonId());
            Chapter chapter = lesson == null ? null : chaptersById.get(lesson.getChapterId());
            if (chapter != null && chapter.getClassId() != null) {
                result.put(m.getMaterialId(), chapter.getClassId());
            }
        }
        return result;
    }

    private Map<UUID, LmsUserAccess> loadUsersById(Set<UUID> userIds) {
        if (userAccessRepository == null || userIds.isEmpty()) {
            return Map.of();
        }
        return userAccessRepository.findAllById(userIds).stream()
                .collect(Collectors.toMap(LmsUserAccess::getUserId, Function.identity()));
    }

    private static String truncateSnippet(String content) {
        if (content == null || content.isBlank()) return null;
        String trimmed = content.trim();
        return trimmed.length() <= 80 ? trimmed : trimmed.substring(0, 77) + "...";
    }

    /**
     * Reuses the read paths of the reported module so a reporter can only report content they are
     * already allowed to see, then reports the outcome with the codes of DOC-05 section 3.5.
     */
    private void requireTargetAccess(ContentReport.ContentType contentType, UUID contentId,
                                     UUID reporterId, boolean tutor) {
        try {
            if (contentType == ContentReport.ContentType.DISCUSSION) {
                discussionService.getDiscussion(contentId, reporterId, tutor);
            } else {
                chapterService.getMaterial(contentId, reporterId, tutor);
            }
        } catch (AppException exception) {
            if (exception.getErrorCode() == ErrorCode.DISCUSSION_NOT_FOUND
                    || exception.getErrorCode() == ErrorCode.CLASS_NOT_FOUND) {
                throw new AppException(ErrorCode.REPORTED_CONTENT_NOT_FOUND, exception);
            }
            throw exception;
        } catch (ResponseStatusException exception) {
            if (exception.getStatusCode() == HttpStatus.NOT_FOUND) {
                throw new AppException(ErrorCode.REPORTED_CONTENT_NOT_FOUND, exception);
            }
            if (exception.getStatusCode() == HttpStatus.FORBIDDEN) {
                throw new AppException(ErrorCode.FORBIDDEN, exception);
            }
            throw exception;
        }
    }

    private ContentReport requireReport(UUID reportId) {
        return contentReportRepository.findById(reportId)
                .orElseThrow(() -> new AppException(ErrorCode.CONTENT_REPORT_NOT_FOUND));
    }

    private ContentReport.ContentType contentType(String value) {
        try {
            return ContentReport.ContentType.valueOf(value);
        } catch (IllegalArgumentException | NullPointerException exception) {
            throw new AppException(ErrorCode.VALIDATION_ERROR);
        }
    }

    private ContentReport.Reason reason(String value) {
        try {
            return ContentReport.Reason.valueOf(value);
        } catch (IllegalArgumentException | NullPointerException exception) {
            throw new AppException(ErrorCode.VALIDATION_ERROR);
        }
    }

    private ContentReport.ReportStatus reviewOutcome(Object value) {
        if (!(value instanceof String text)) throw new AppException(ErrorCode.INVALID_REPORT_STATUS);
        ContentReport.ReportStatus status;
        try {
            status = ContentReport.ReportStatus.valueOf(text);
        } catch (IllegalArgumentException exception) {
            throw new AppException(ErrorCode.INVALID_REPORT_STATUS);
        }
        // PENDING is the initial state, not a review outcome an Administrator can record.
        if (status == ContentReport.ReportStatus.PENDING) throw new AppException(ErrorCode.INVALID_REPORT_STATUS);
        return status;
    }

    private String optionalDescription(String description) {
        if (description == null) return null;
        if (description.isBlank()) throw new AppException(ErrorCode.VALIDATION_ERROR);
        return description.trim();
    }
}
