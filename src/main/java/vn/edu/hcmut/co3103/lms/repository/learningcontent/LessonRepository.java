package vn.edu.hcmut.co3103.lms.repository.learningcontent;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import vn.edu.hcmut.co3103.lms.entity.Chapter;
import vn.edu.hcmut.co3103.lms.entity.Lesson;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

public interface LessonRepository extends JpaRepository<Lesson, UUID> {
    @Query("""
            SELECT l FROM Lesson l JOIN Chapter ch ON ch.chapterId = l.chapterId
            WHERE ch.classId = :classId AND (:tutor = true OR
                (ch.status = vn.edu.hcmut.co3103.lms.entity.Chapter.VisibilityStatus.PUBLISHED
                AND l.status = vn.edu.hcmut.co3103.lms.entity.Chapter.VisibilityStatus.PUBLISHED))
            ORDER BY l.sequenceOrder
            """)
    List<Lesson> findOutlineItems(@Param("classId") UUID classId, @Param("tutor") boolean tutor);

    List<Lesson> findByChapterIdOrderBySequenceOrderAsc(UUID chapterId);
    List<Lesson> findByChapterIdAndStatusOrderBySequenceOrderAsc(UUID chapterId, Chapter.VisibilityStatus status);
    Optional<Lesson> findByLessonIdAndChapterId(UUID lessonId, UUID chapterId);
    boolean existsByChapterIdAndLessonId(UUID chapterId, UUID lessonId);

    @Query("select c.classId from Lesson l, Chapter c where l.lessonId = :lessonId and l.chapterId = c.chapterId")
    Optional<UUID> findClassIdByLessonId(@Param("lessonId") UUID lessonId);

    @Query("select l from Lesson l, Chapter c where l.chapterId = c.chapterId "
            + "and c.classId = :classId and c.status = :published and l.status = :published "
            + "order by c.sequenceOrder, l.sequenceOrder")
    List<Lesson> findEligibleLessons(
            @Param("classId") UUID classId,
            @Param("published") Chapter.VisibilityStatus published
    );

    @Query("select coalesce(max(l.sequenceOrder) + 1, 0) from Lesson l where l.chapterId = :chapterId")
    int nextSequenceOrderForChapter(@Param("chapterId") UUID chapterId);
}
