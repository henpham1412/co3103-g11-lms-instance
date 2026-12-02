package vn.edu.hcmut.co3103.lms.service.moderation;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import vn.edu.hcmut.co3103.lms.domain.LmsUserAccess;
import vn.edu.hcmut.co3103.lms.dto.response.ModerationTargetResponse;
import vn.edu.hcmut.co3103.lms.entity.Class;
import vn.edu.hcmut.co3103.lms.entity.ContentReport;
import vn.edu.hcmut.co3103.lms.entity.Lesson;
import vn.edu.hcmut.co3103.lms.repository.LmsUserAccessRepository;
import vn.edu.hcmut.co3103.lms.repository.classmanagement.ClassRepository;
import vn.edu.hcmut.co3103.lms.repository.interaction.DiscussionRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.LessonRepository;
import vn.edu.hcmut.co3103.lms.repository.learningcontent.MaterialRepository;
import vn.edu.hcmut.co3103.lms.service.learningcontent.ChapterService;
import java.net.URI;
import java.util.UUID;

/** Called only after a report has been loaded by the Administrator moderation boundary. */
@Component
public class ModerationTargetReader {
    private final DiscussionRepository discussions;
    private final MaterialRepository materials;
    private final ClassRepository classes;
    private final ChapterService chapters;
    private final LessonRepository lessons;
    private final LmsUserAccessRepository users;

    public ModerationTargetReader(DiscussionRepository discussions, MaterialRepository materials,
                                  ClassRepository classes, ChapterService chapters) {
        this(discussions, materials, classes, chapters, null, null);
    }

    @Autowired
    public ModerationTargetReader(DiscussionRepository discussions, MaterialRepository materials,
                                  ClassRepository classes, ChapterService chapters,
                                  LessonRepository lessons, LmsUserAccessRepository users) {
        this.discussions = discussions;
        this.materials = materials;
        this.classes = classes;
        this.chapters = chapters;
        this.lessons = lessons;
        this.users = users;
    }

    public ModerationTargetResponse inspect(ContentReport report) {
        if (report.getContentType() == ContentReport.ContentType.DISCUSSION) {
            return discussions.findById(report.getContentId()).map(d -> {
                Class targetClass = d.getClassId() == null ? null : classes.findById(d.getClassId()).orElse(null);
                Lesson lesson = d.getLessonId() == null || lessons == null ? null : lessons.findById(d.getLessonId()).orElse(null);
                LmsUserAccess author = d.getAuthorId() == null || users == null ? null : users.findById(d.getAuthorId()).orElse(null);
                return new ModerationTargetResponse(
                        d.getDiscussionId(),
                        d.getClassId(),
                        targetClass == null ? null : targetClass.getTitle(),
                        d.getLessonId(),
                        lesson == null ? null : lesson.getTitle(),
                        d.getAuthorId(),
                        author == null ? null : author.getFullName(),
                        author == null ? null : author.getEmail(),
                        d.getParentId(),
                        d.getTitle(),
                        d.getContent(),
                        null,
                        null,
                        targetClass == null ? null : targetClass.getStatus().name(),
                        null,
                        null);
            }).orElse(null);
        }
        return materials.findById(report.getContentId()).map(m -> {
            UUID classId = materials.findClassIdByMaterialId(m.getMaterialId()).orElse(null);
            Class targetClass = classId == null ? null : classes.findById(classId).orElse(null);
            Lesson lesson = m.getLessonId() == null || lessons == null ? null : lessons.findById(m.getLessonId()).orElse(null);
            UUID authorId = targetClass == null ? null : targetClass.getTutorId();
            LmsUserAccess author = authorId == null || users == null ? null : users.findById(authorId).orElse(null);
            String url = null;
            Boolean available = null;
            if (m.getFileUrl() != null) {
                try {
                    URI external = URI.create(m.getFileUrl());
                    if (("https".equalsIgnoreCase(external.getScheme()) || "http".equalsIgnoreCase(external.getScheme()))
                            && external.getHost() != null && external.getUserInfo() == null) url = external.toString();
                } catch (IllegalArgumentException invalidStoredUrl) { /* Never expose physical or malformed paths. */ }
            }
            if (url == null && (m.getMaterialType() == vn.edu.hcmut.co3103.lms.entity.Material.MaterialType.DOCUMENT
                    || m.getMaterialType() == vn.edu.hcmut.co3103.lms.entity.Material.MaterialType.VIDEO)) {
                available = chapters.findModerationMaterialFile(m.getMaterialId()).isPresent();
                if (available) url = "/api/v1/admin/content-reports/" + report.getReportId() + "/target/file";
            }
            return new ModerationTargetResponse(
                    m.getMaterialId(),
                    classId,
                    targetClass == null ? null : targetClass.getTitle(),
                    m.getLessonId(),
                    lesson == null ? null : lesson.getTitle(),
                    authorId,
                    author == null ? null : author.getFullName(),
                    author == null ? null : author.getEmail(),
                    null,
                    m.getTitle(),
                    m.getContent(),
                    m.getMaterialType().name(),
                    m.getStatus().name(),
                    targetClass == null ? null : targetClass.getStatus().name(),
                    url,
                    available);
        }).orElse(null);
    }
}
